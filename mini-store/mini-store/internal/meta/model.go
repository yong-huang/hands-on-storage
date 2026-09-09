// Package meta —— mini-store 项目 11/12：元数据模型。
//
// 元数据回答"数据在哪"：bucket/object → chunk 列表的映射、对象版本、
// chunk 状态机。它本身很小（一条映射几十字节），却是整个系统的权威——
// 所以它自己必须先做到"重启不丢"。
//
// 核心设计（Raft 的前提，也是本包的骨架）：
//
//	所有变更都表达为 Command，经 ApplyCommand 确定性地应用到内存模型。
//	命令是输入，模型是状态，Apply 是唯一的状态转移函数。
//
// 于是持久化只剩"命令日志存哪"的问题：
//   - 项目 11：单机，日志 = internal/wal（本包 Store）；
//   - 项目 12：三节点，日志 = Raft 日志（raftmeta 的 FSM 直接包 Model）。
//     两条持久化路径共用同一个模型与同一套命令语义，零第二套逻辑。
//
// chunk 状态机：
//
//	WRITING ──commit──→ COMMITTED
//	   │                    │
//	   └──超时/中断──→ ORPHAN ←──对象删除后残留──┘
//	（ORPHAN = 没有任何对象引用的分片，实验 24 GC 的清扫对象）
package meta

import (
	"encoding/json"
	"fmt"
	"strings"
	"sync"
	"time"

	"mini-store/internal/placement"
)

// ChunkState 分片状态机的三个状态。
type ChunkState int

const (
	StateWriting   ChunkState = iota // 写入中：分片在途，对象尚不可见
	StateCommitted                   // 已提交：对象可见，分片正式生效
	StateOrphan                      // 孤儿：无对象引用，等 GC 回收
)

func (s ChunkState) String() string {
	switch s {
	case StateWriting:
		return "WRITING"
	case StateCommitted:
		return "COMMITTED"
	default:
		return "ORPHAN"
	}
}

// Command 一次元数据变更。全部字段可 JSON 序列化——
// 它既是 WAL 的载荷，也是 Raft 日志的载荷。
type Command struct {
	Kind       string  `json:"kind"` // create_bucket/put_object/delete_object/undelete/purge_object/purge_chunk/commit_chunk/register_node/alloc_object
	Bucket     string  `json:"bucket,omitempty"`
	Key        string  `json:"key,omitempty"`
	Size       int64   `json:"size,omitempty"`
	ChunkSizes []int64 `json:"chunk_sizes,omitempty"` // put_object：每个 chunk 的大小
	ChunkID    string  `json:"chunk,omitempty"`       // commit_chunk
	Epoch      uint64  `json:"epoch,omitempty"`       // fencing token（项目 14）
	Addr       string  `json:"addr,omitempty"`        // register_node：节点数据面地址
	RF         int     `json:"rf,omitempty"`          // alloc_object：副本数
	Timestamp  int64   `json:"ts"`
}

// NodeInfo 注册进元数据的 ChunkServer（项目 15：哈希环退化为注册依据）。
type NodeInfo struct {
	ID       string `json:"id"`
	Addr     string `json:"addr"`
	LastSeen int64  `json:"last_seen"`
}

// Result ApplyCommand 的返回：分配出来的版本号与 chunk id。
type Result struct {
	Version uint64
	Chunks  []string
}

// ChunkRef 对象 → 分片的引用（顺序即条带序号）。
type ChunkRef struct {
	ChunkID string
	Index   int
}

// Object 一个对象 = 一组分片引用 + 版本。
type Object struct {
	Bucket    string
	Key       string
	Size      int64
	Version   uint64
	Chunks    []ChunkRef
	Deleted   bool  // 墓碑：删除也要占版本序
	DeletedAt int64 // 删除时间（GC 宽限期从这里起算）
}

// Chunk 一个分片的权威记录。
type Chunk struct {
	ID      string
	State   ChunkState
	Size    int64
	Version uint64
}

// Bucket 桶。
type Bucket struct {
	Name      string
	CreatedAt int64
}

// Model 是元数据的内存模型：ApplyCommand 是唯一状态转移函数。
// 线程安全（读多写少，RWMutex）。
type Model struct {
	mu      sync.RWMutex
	seq     uint64 // 全局序号发生器：版本/chunk id 都从它派生（确定性！）
	epoch   uint64 // 已见最大 epoch：低于它的写一律拒绝（fencing）
	buckets map[string]*Bucket
	objects map[string]*Object // key = bucket + "/" + key
	objVer  map[string]uint64  // 对象版本计数器
	chunks  map[string]*Chunk
	nodes   map[string]*NodeInfo // 注册的 ChunkServer（放置决策的对象）
}

// NewModel 建空模型。
func NewModel() *Model {
	return &Model{
		buckets: map[string]*Bucket{},
		objects: map[string]*Object{},
		objVer:  map[string]uint64{},
		chunks:  map[string]*Chunk{},
		nodes:   map[string]*NodeInfo{},
	}
}

func objKey(bucket, key string) string { return bucket + "/" + key }

func validName(s string) bool {
	return s != "" && len(s) <= 255 && !strings.ContainsAny(s, "/\\\x00")
}

// ApplyCommand 唯一的状态转移函数：校验 → 分配版本/chunk id → 落内存。
// 确定性是硬要求：同样的命令序列，任何节点重放出同一个模型
// （Raft 三副本一致、重启恢复一致，靠的都是它）。
func (m *Model) ApplyCommand(c Command) (Result, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	// fencing：epoch 高于已见值则采纳为最新，低于则拒绝——
	// 旧 leader 携旧 token 的写在这里被挡下（判定规则随日志复制到每个节点）
	if c.Epoch > 0 {
		if c.Epoch < m.epoch {
			return Result{}, ErrStaleEpoch
		}
		m.epoch = c.Epoch
	}
	m.seq++
	res := Result{}
	switch c.Kind {
	case "create_bucket":
		if !validName(c.Bucket) {
			return res, fmt.Errorf("meta: 非法桶名 %q", c.Bucket)
		}
		if _, ok := m.buckets[c.Bucket]; ok {
			return res, fmt.Errorf("meta: 桶 %q 已存在", c.Bucket)
		}
		m.buckets[c.Bucket] = &Bucket{Name: c.Bucket, CreatedAt: c.Timestamp}

	case "put_object":
		if _, ok := m.buckets[c.Bucket]; !ok {
			return res, fmt.Errorf("meta: 桶 %q 不存在", c.Bucket)
		}
		uk := objKey(c.Bucket, c.Key)
		version := m.objVer[uk] + 1
		refs := make([]ChunkRef, 0, len(c.ChunkSizes))
		ids := make([]string, 0, len(c.ChunkSizes))
		for _, cs := range c.ChunkSizes {
			m.seq++
			id := fmt.Sprintf("chunk-%08d", m.seq)
			ids = append(ids, id)
			refs = append(refs, ChunkRef{ChunkID: id, Index: len(refs)})
			m.chunks[id] = &Chunk{ID: id, State: StateWriting, Size: cs, Version: version}
		}
		m.objects[uk] = &Object{Bucket: c.Bucket, Key: c.Key, Size: c.Size,
			Version: version, Chunks: refs}
		m.objVer[uk] = version
		res.Version, res.Chunks = version, ids

	case "delete_object":
		uk := objKey(c.Bucket, c.Key)
		o, ok := m.objects[uk]
		if !ok || o.Deleted {
			return res, fmt.Errorf("meta: 对象 %s 不存在", uk)
		}
		version := m.objVer[uk] + 1
		o.Deleted = true
		o.DeletedAt = c.Timestamp
		o.Version = version
		m.objVer[uk] = version
		res.Version = version

	case "undelete":
		// 反悔：宽限期内恢复墓碑对象（分片从未被动过，直接复活）
		uk := objKey(c.Bucket, c.Key)
		o, ok := m.objects[uk]
		if !ok {
			return res, fmt.Errorf("meta: 对象 %s 不存在", uk)
		}
		if !o.Deleted {
			return res, fmt.Errorf("meta: 对象 %s 未被删除", uk)
		}
		version := m.objVer[uk] + 1
		o.Deleted = false
		o.DeletedAt = 0
		o.Version = version
		m.objVer[uk] = version
		res.Version = version

	case "purge_object":
		// GC 的物理回收：分片转孤儿（等 purge_chunk 清数据）、元数据条目移除
		uk := objKey(c.Bucket, c.Key)
		o, ok := m.objects[uk]
		if !ok {
			return res, fmt.Errorf("meta: 对象 %s 不存在", uk)
		}
		res.Version = o.Version
		for _, ref := range o.Chunks {
			if ch := m.chunks[ref.ChunkID]; ch != nil {
				ch.State = StateOrphan
			}
		}
		delete(m.objects, uk)

	case "purge_chunk":
		// 孤儿分片的元数据清扫（数据面删除成功后由 GC 调用）
		if _, ok := m.chunks[c.ChunkID]; !ok {
			return res, fmt.Errorf("meta: 分片 %q 不存在", c.ChunkID)
		}
		delete(m.chunks, c.ChunkID)

	case "register_node":
		m.nodes[c.Key] = &NodeInfo{ID: c.Key, Addr: c.Addr, LastSeen: c.Timestamp}

	case "alloc_object":
		// 放置决策移到元数据侧：按注册节点的哈希环取 rf 个不同节点
		if len(m.nodes) < c.RF {
			return res, fmt.Errorf("meta: 注册节点 %d 少于副本数 %d", len(m.nodes), c.RF)
		}
		ringNodes := make([]placement.Node, 0, len(m.nodes))
		for _, ni := range m.nodes {
			ringNodes = append(ringNodes, placement.Node{ID: ni.ID, Weight: 1})
		}
		ring := placement.NewRing(ringNodes, 160)
		ids := ring.GetN(objKey(c.Bucket, c.Key), c.RF)
		refs := make([]ChunkRef, 0, len(ids))
		version := m.objVer[objKey(c.Bucket, c.Key)] + 1
		for i, id := range ids {
			refs = append(refs, ChunkRef{ChunkID: id, Index: i})
		}
		m.objects[objKey(c.Bucket, c.Key)] = &Object{Bucket: c.Bucket, Key: c.Key,
			Size: c.Size, Version: version, Chunks: refs}
		m.objVer[objKey(c.Bucket, c.Key)] = version
		for _, id := range ids {
			res.Chunks = append(res.Chunks, id)
		}
		res.Version = version

	case "commit_chunk":
		ch, ok := m.chunks[c.ChunkID]
		if !ok {
			return res, fmt.Errorf("meta: 分片 %q 不存在", c.ChunkID)
		}
		ch.State = StateCommitted
		ch.Version = uint64(c.Timestamp)

	default:
		return res, fmt.Errorf("meta: 未知命令 %q", c.Kind)
	}
	return res, nil
}

// ---- 读 API（直接查内存，不加日志） ----

func (m *Model) GetBucket(name string) (Bucket, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	b, ok := m.buckets[name]
	if !ok {
		return Bucket{}, false
	}
	return *b, true
}

func (m *Model) GetObject(bucket, key string) (Object, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	o, ok := m.objects[objKey(bucket, key)]
	if !ok || o.Deleted {
		return Object{}, false
	}
	return *o, true
}

// GetNode 查注册节点。
func (m *Model) GetNode(id string) (NodeInfo, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	ni, ok := m.nodes[id]
	if !ok {
		return NodeInfo{}, false
	}
	return *ni, true
}

// NodeCount 注册节点数。
func (m *Model) NodeCount() int {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return len(m.nodes)
}

func (m *Model) GetChunk(id string) (Chunk, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	c, ok := m.chunks[id]
	if !ok {
		return Chunk{}, false
	}
	return *c, true
}

// Stats 巡检用统计：孤儿分片数是 GC 的信号。
type Stats struct {
	Buckets       int
	Objects       int
	Chunks        int
	OrphanChunks  int
	WritingChunks int
	Seq           uint64
}

func (m *Model) Stats() Stats {
	m.mu.RLock()
	defer m.mu.RUnlock()
	st := Stats{Buckets: len(m.buckets), Seq: m.seq}
	for _, c := range m.chunks {
		switch c.State {
		case StateOrphan:
			st.OrphanChunks++
		case StateWriting:
			st.WritingChunks++
		}
		st.Chunks++
	}
	for _, o := range m.objects {
		if !o.Deleted {
			st.Objects++
		}
	}
	return st
}

// snapshot 导出全量快照（Raft FSM 快照 / 调试）。
func (m *Model) Snapshot() ([]byte, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return json.Marshal(snapshotData{
		Seq:     m.seq,
		Epoch:   m.epoch,
		Buckets: m.buckets,
		Objects: m.objects,
		ObjVer:  m.objVer,
		Chunks:  m.chunks,
		Nodes:   m.nodes,
	})
}

func (m *Model) Restore(data []byte) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	var sd snapshotData
	if err := json.Unmarshal(data, &sd); err != nil {
		return err
	}
	m.seq, m.epoch, m.buckets, m.objects, m.objVer, m.chunks, m.nodes =
		sd.Seq, sd.Epoch, sd.Buckets, sd.Objects, sd.ObjVer, sd.Chunks, sd.Nodes
	return nil
}

// snapshotData 快照的序列化形态。
type snapshotData struct {
	Seq     uint64
	Epoch   uint64
	Buckets map[string]*Bucket
	Objects map[string]*Object
	ObjVer  map[string]uint64
	Chunks  map[string]*Chunk
	Nodes   map[string]*NodeInfo
}

// now 独立出来便于测试控制时间。
var now = time.Now
