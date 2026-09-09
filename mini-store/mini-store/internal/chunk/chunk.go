// Package chunk —— mini-store 项目 10：ChunkServer 集群的数据面。
//
// 把项目 7 的哈希环、项目 8 的副本语义、项目 9 的 EC 装进一个多进程集群：
// 每个 ministored -mode=chunk 进程 = 一个 ChunkServer，同时兼任协调器
// （client 请求打到任何一个节点都能服务）。单机三进程即三节点集群。
//
// 节点间协议：HTTP（教学取舍——接口语义与 gRPC 一致，但不需要 protoc
// 工具链；生产系统此处是 gRPC，见实验 README 的取舍说明）。
//
//	PUT /kv/{key}?v={ver}&d={0|1}          写本节点对象副本
//	PUT /kv/{key}#s{i}?v={ver}&len={n}     写本节点 EC 分片 i（len=原始对象长度）
//	GET /kv/{key} / GET /kv/{key}#s{i}     读（头带 X-Version / X-Deleted / X-Length）
//	GET /healthz /stats                    探活 / 本地条目数
//
// 数据布局：每节点一个 bitcask 目录。
// 对象副本 value = [version u64][flags u8][data]；
// EC 分片条目的 key 是 "obj#s{i}"，value = [len u32][分片字节]。
package chunk

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"mini-store/internal/bitcask"
	"mini-store/internal/ec"
	"mini-store/internal/placement"
)

// Peer 描述集群里的一个节点。
type Peer struct {
	ID   string
	Addr string // host:port
}

// Strategy 数据放置策略。
type Strategy string

const (
	StrategyReplica Strategy = "replica" // 多副本（rf 可配，默认 2）
	StrategyEC      Strategy = "ec"      // 纠删码 EC(2,1)：3 节点各存 1 片
)

// Cluster 是数据面：哈希环 + 本地 bitcask + 节点间 HTTP 客户端。
// metaHTTP 非空时（项目 15）：放置决策改为元数据下发——
// Put 先问 /alloc 拿目标节点，Get 先问 /lookup；本地哈希环退化为
// 节点注册与直连模式（A/B 回归）的兜底。
type Cluster struct {
	Self     Peer
	Peers    []Peer // 含自身
	ring     *placement.Ring
	rf       int
	strategy Strategy
	ecCoder  *ec.Coder // EC 时非 nil
	db       *bitcask.DB
	client   *http.Client
	metaHTTP string
	bucket   string // 元数据模式下的命名空间（固定 "objects"）
	// placements 是元数据放置结果的本地缓存：元数据不可用时读走缓存
	// （控制面与数据面解耦——元数据挂了不能拖死已有对象的读）。
	placements sync.Map // obj → []string（节点 id）
}

// New 建集群数据面。
func New(self Peer, peers []Peer, rf int, strategy Strategy, db *bitcask.DB) (*Cluster, error) {
	nodes := make([]placement.Node, 0, len(peers))
	for _, p := range peers {
		nodes = append(nodes, placement.Node{ID: p.ID, Weight: 1})
	}
	c := &Cluster{Self: self, Peers: peers,
		ring:     placement.NewRing(nodes, 160),
		rf:       rf,
		strategy: strategy,
		db:       db,
		client:   &http.Client{Timeout: 2 * time.Second},
	}
	if strategy == StrategyEC {
		ecd, err := ec.New(2, 1)
		if err != nil {
			return nil, err
		}
		c.ecCoder = ecd
		c.rf = 3 // 每对象 3 个分片，正好一片一节点
	}
	return c, nil
}

// SetMetaHTTP 启用元数据接管：注册本节点并让放置决策走元数据。
func (c *Cluster) SetMetaHTTP(addr string) error {
	c.metaHTTP = addr
	c.bucket = "objects"
	reg := fmt.Sprintf(`{"kind":"register_node","key":%q,"addr":%q,"rf":%d}`,
		c.Self.ID, c.Self.Addr, c.rf)
	resp, err := c.client.Post("http://"+addr+"/apply", "application/json",
		strings.NewReader(reg))
	if err != nil {
		return err
	}
	resp.Body.Close()
	return nil
}

// metaAlloc 向元数据申请放置（返回目标节点 id 列表）。
func (c *Cluster) metaAlloc(obj string, size int64) ([]string, error) {
	body := fmt.Sprintf(`{"kind":"alloc_object","bucket":%q,"key":%q,"size":%d,"rf":%d}`,
		c.bucket, obj, size, c.rf)
	resp, err := c.client.Post("http://"+c.metaHTTP+"/apply", "application/json",
		strings.NewReader(body))
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var res struct {
		Version uint64   `json:"Version"`
		Chunks  []string `json:"Chunks"`
		Err     string   `json:"-"`
	}
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("meta alloc: %s", resp.Status)
	}
	if err := json.NewDecoder(resp.Body).Decode(&res); err != nil {
		return nil, err
	}
	if len(res.Chunks) == 0 {
		return nil, fmt.Errorf("meta alloc: 未返回目标节点")
	}
	c.placements.Store(obj, res.Chunks)
	return res.Chunks, nil
}

// metaLookup 向元数据查询对象位置。
func (c *Cluster) metaLookup(obj string) ([]string, error) {
	resp, err := c.client.Get(fmt.Sprintf("http://%s/lookup?bucket=%s&key=%s",
		c.metaHTTP, url.QueryEscape(c.bucket), url.QueryEscape(obj)))
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, errNotFound
	}
	var o struct {
		Chunks []struct {
			ChunkID string `json:"ChunkID"`
		} `json:"Chunks"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&o); err != nil {
		return nil, err
	}
	var ids []string
	for _, ch := range o.Chunks {
		ids = append(ids, ch.ChunkID)
	}
	c.placements.Store(obj, ids)
	return ids, nil
}

// cachedPlacement 元数据不可用时的本地回退。
func (c *Cluster) cachedPlacement(obj string) ([]string, bool) {
	v, ok := c.placements.Load(obj)
	if !ok {
		return nil, false
	}
	return v.([]string), true
}

// peerByID 按节点 id 找 Peer（元数据模式下发的是 id）。
func (c *Cluster) peerByID(id string) (Peer, bool) {
	for _, p := range c.Peers {
		if p.ID == id {
			return p, true
		}
	}
	return Peer{}, false
}

// ECInfo 返回 EC 参数（0 值表示未启用）。
func (c *Cluster) ECInfo() (k, m int) {
	if c.ecCoder != nil {
		return c.ecCoder.K(), c.ecCoder.M()
	}
	return 0, 0
}

// LocalCount 本节点存储的条目数（对象副本或分片）。
func (c *Cluster) LocalCount() int { return len(c.db.Keys()) }

// ---- 版本化记录编解码（对象副本） ----

const flagDeleted = 0x01

func encodeRecord(version uint64, deleted bool, data []byte) []byte {
	buf := make([]byte, 9+len(data))
	binary.BigEndian.PutUint64(buf[:8], version)
	if deleted {
		buf[8] = flagDeleted
	}
	copy(buf[9:], data)
	return buf
}

func decodeRecord(raw []byte) (version uint64, deleted bool, data []byte) {
	if len(raw) < 9 {
		return 0, false, nil
	}
	return binary.BigEndian.Uint64(raw[:8]), raw[8]&flagDeleted != 0, raw[9:]
}

// ---- 本地存储（HTTP handler 的后端） ----

// LocalKey 对象副本与 EC 分片共用一个命名空间：分片 key 带 #s{i} 后缀。
func LocalKey(obj string, shard int) string {
	if shard < 0 {
		return obj
	}
	return fmt.Sprintf("%s#s%d", obj, shard)
}

// LocalPut 写本地条目。shard ≥ 0 时 data 外面再包一层 [len u32]。
func (c *Cluster) LocalPut(key string, version uint64, deleted bool, data []byte, shard int, objLen int) error {
	payload := data
	if shard >= 0 {
		payload = make([]byte, 4+len(data))
		binary.BigEndian.PutUint32(payload[:4], uint32(objLen))
		copy(payload[4:], data)
	}
	return c.db.Put(LocalKey(key, shard), encodeRecord(version, deleted, payload))
}

// LocalGet 读本地条目，返回 (version, deleted, payload, objLen)。
func (c *Cluster) LocalGet(key string, shard int) (uint64, bool, []byte, int, error) {
	raw, err := c.db.Get(LocalKey(key, shard))
	if err != nil {
		return 0, false, nil, 0, err
	}
	v, d, payload := decodeRecord(raw)
	objLen := 0
	if shard >= 0 && len(payload) >= 4 {
		objLen = int(binary.BigEndian.Uint32(payload[:4]))
		payload = payload[4:]
	}
	return v, d, payload, objLen, nil
}

// ---- 节点间 HTTP 客户端 ----

var errNotFound = fmt.Errorf("chunk: 对象不存在")

func (c *Cluster) peerGet(p Peer, obj string, shard int) (version uint64, deleted bool, data []byte, objLen int, err error) {
	u := fmt.Sprintf("http://%s/kv/%s", p.Addr, url.PathEscape(obj))
	if shard >= 0 {
		u += fmt.Sprintf("?shard=%d", shard) // 注意：不能用 #s{i}，fragment 不会发给服务端
	}
	resp, err := c.client.Get(u)
	if err != nil {
		return 0, false, nil, 0, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNotFound {
		return 0, false, nil, 0, errNotFound
	}
	if resp.StatusCode != http.StatusOK {
		return 0, false, nil, 0, fmt.Errorf("peer %s: %s", p.ID, resp.Status)
	}
	version, _ = strconv.ParseUint(resp.Header.Get("X-Version"), 10, 64)
	deleted = resp.Header.Get("X-Deleted") == "1"
	objLen, _ = strconv.Atoi(resp.Header.Get("X-Length"))
	data, err = io.ReadAll(resp.Body)
	return version, deleted, data, objLen, err
}

func (c *Cluster) peerPut(p Peer, obj string, version uint64, deleted bool, data []byte, shard, objLen int) error {
	u := fmt.Sprintf("http://%s/kv/%s?v=%d&d=%d", p.Addr, url.PathEscape(obj), version, b2i(deleted))
	if shard >= 0 {
		u += fmt.Sprintf("&shard=%d&len=%d", shard, objLen)
	}
	req, err := http.NewRequest(http.MethodPut, u, bytes.NewReader(data))
	if err != nil {
		return err
	}
	resp, err := c.client.Do(req)
	if err != nil {
		return err
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("peer %s: %s", p.ID, resp.Status)
	}
	return nil
}

func b2i(b bool) int {
	if b {
		return 1
	}
	return 0
}

// targets 返回 obj 的目标节点（按环序）；EC 时即分片归属。
func (c *Cluster) targets(obj string) []Peer {
	ids := c.ring.GetN(obj, c.rf)
	out := make([]Peer, 0, len(ids))
	for _, id := range ids {
		for _, p := range c.Peers {
			if p.ID == id {
				out = append(out, p)
			}
		}
	}
	return out
}

// ---- 协调器：写 ----

// Put 写对象。副本策略：同步写全部目标，≥1 确认即成功（不足部分
// 靠读修复补齐——副本语义与项目 8 一致）；EC：编码后一片一节点。
func (c *Cluster) Put(obj string, value []byte) error {
	targets, err := c.resolvePutTargets(obj, value)
	if err != nil {
		return err
	}
	version := c.nextVersion(targets, obj)

	if c.strategy == StrategyEC {
		shards, err := c.ecCoder.Encode(value)
		if err != nil {
			return err
		}
		for i, p := range targets {
			if err := c.peerPut(p, obj, version, false, shards[i], i, len(value)); err != nil {
				return fmt.Errorf("chunk: EC 分片 %d → %s 失败: %w", i, p.ID, err)
			}
		}
		return nil
	}

	acked := 0
	for _, p := range targets {
		if err := c.peerPut(p, obj, version, false, value, -1, 0); err == nil {
			acked++
		}
	}
	if acked == 0 {
		return fmt.Errorf("chunk: 写 %s 失败（全部目标不可达）", obj)
	}
	return nil
}

// resolvePutTargets 决定写目标：元数据模式问 /alloc；直连模式用本地环。
func (c *Cluster) resolvePutTargets(obj string, value []byte) ([]Peer, error) {
	if c.metaHTTP == "" {
		return c.targets(obj), nil
	}
	ids, err := c.metaAlloc(obj, int64(len(value)))
	if err != nil {
		return nil, fmt.Errorf("chunk: 元数据放置失败: %w", err)
	}
	var out []Peer
	for _, id := range ids {
		if p, ok := c.peerByID(id); ok {
			out = append(out, p)
		}
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("chunk: 元数据下发的节点 %v 不在本节点视图里", ids)
	}
	return out, nil
}

// nextVersion 取目标副本当前最大版本 +1。
// 探测分片号按策略分流：EC 读 0 号分片头，副本读对象本体（-1）。
func (c *Cluster) nextVersion(targets []Peer, obj string) uint64 {
	probe := -1
	if c.strategy == StrategyEC {
		probe = 0
	}
	var maxV uint64
	for _, p := range targets {
		if v, _, _, _, err := c.peerGet(p, obj, probe); err == nil && v > maxV {
			maxV = v
		}
	}
	return maxV + 1
}

// ---- 协调器：读（读其一 + 读修复） ----

// Get 读对象：沿环序问目标，取最大版本；把缺失/落后的目标补齐。
// 节点重启后数据为空的场景，就靠这条路径自愈。
func (c *Cluster) Get(obj string) ([]byte, error) {
	targets := c.targets(obj)
	if c.metaHTTP != "" {
		ids, err := c.metaLookup(obj)
		if err != nil {
			// 元数据不可用：回退到本地放置缓存（读不受控制面故障拖累）
			if cached, ok := c.cachedPlacement(obj); ok {
				ids = cached
			} else {
				return nil, err
			}
		}
		targets = nil
		for _, id := range ids {
			if p, ok := c.peerByID(id); ok {
				targets = append(targets, p)
			}
		}
		if len(targets) == 0 {
			return nil, errNotFound
		}
	}

	if c.strategy == StrategyEC {
		return c.getEC(obj, targets)
	}

	var best struct {
		version uint64
		deleted bool
		data    []byte
	}
	found := false
	var missing []Peer
	for _, p := range targets {
		v, d, data, _, err := c.peerGet(p, obj, -1)
		if err != nil {
			missing = append(missing, p)
			continue
		}
		if !found || v > best.version {
			best.version, best.deleted, best.data, found = v, d, data, true
		}
	}
	if !found {
		return nil, errNotFound
	}
	for _, p := range missing { // 读修复
		_ = c.peerPut(p, obj, best.version, best.deleted, best.data, -1, 0)
	}
	if best.deleted {
		return nil, errNotFound
	}
	return best.data, nil
}

func (c *Cluster) getEC(obj string, targets []Peer) ([]byte, error) {
	shards := make([][]byte, len(targets))
	var missingIdx []int
	objLen := 0
	var version uint64
	have := 0
	for i, p := range targets {
		v, _, data, l, err := c.peerGet(p, obj, i)
		if err != nil {
			missingIdx = append(missingIdx, i)
			continue
		}
		shards[i] = data
		if l > objLen {
			objLen = l
		}
		if v > version {
			version = v
		}
		have++
	}
	if have < c.ecCoder.K() {
		return nil, errNotFound
	}
	if err := c.ecCoder.Reconstruct(shards); err != nil { // 就地补齐 nil 分片
		return nil, err
	}
	value := make([]byte, 0, objLen)
	for _, s := range shards[:c.ecCoder.K()] {
		value = append(value, s...)
	}
	// 读修复：把重建出的分片回写给缺失的节点
	for _, i := range missingIdx {
		_ = c.peerPut(targets[i], obj, version, false, shards[i], i, objLen)
	}
	if objLen > 0 && objLen <= len(value) {
		return value[:objLen], nil
	}
	return value, nil
}

// Delete 删除：写墓碑并传播（版本 +1，防旧副本复活）。
func (c *Cluster) Delete(obj string) error {
	targets := c.targets(obj)
	version := c.nextVersion(targets, obj) + 1
	acked := 0
	for _, p := range targets {
		if err := c.peerPut(p, obj, version, true, nil, -1, 0); err == nil {
			acked++
		}
	}
	if acked == 0 {
		return fmt.Errorf("chunk: 删除 %s 失败", obj)
	}
	return nil
}

// ---- HTTP 节点间协议的 handler（cmd/ministored 与测试共用） ----

// Attach 把节点间协议挂到一个 HTTP mux 上。
func (c *Cluster) Attach(mux *http.ServeMux) {
	mux.HandleFunc("/kv/", func(w http.ResponseWriter, r *http.Request) {
		raw, err := url.PathUnescape(r.URL.Path[len("/kv/"):])
		if err != nil {
			http.Error(w, "bad key", http.StatusBadRequest)
			return
		}
		obj := raw
		shard := -1
		if q := r.URL.Query(); q.Get("shard") != "" {
			shard, _ = strconv.Atoi(q.Get("shard"))
		}
		switch r.Method {
		case http.MethodPut:
			q := r.URL.Query()
			v, _ := strconv.ParseUint(q.Get("v"), 10, 64)
			deleted := q.Get("d") == "1"
			objLen, _ := strconv.Atoi(q.Get("len"))
			body, _ := io.ReadAll(r.Body)
			if err := c.LocalPut(obj, v, deleted, body, shard, objLen); err != nil {
				http.Error(w, err.Error(), http.StatusInternalServerError)
				return
			}
			w.WriteHeader(http.StatusOK)
		case http.MethodGet:
			v, d, data, objLen, err := c.LocalGet(obj, shard)
			if err != nil {
				http.Error(w, "not found", http.StatusNotFound)
				return
			}
			w.Header().Set("X-Version", strconv.FormatUint(v, 10))
			if d {
				w.Header().Set("X-Deleted", "1")
			}
			if shard >= 0 {
				w.Header().Set("X-Length", strconv.Itoa(objLen))
			}
			w.Write(data)
		default:
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		}
	})
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })
	mux.HandleFunc("/stats", func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprintf(w, `{"entries": %d, "node": %q}`, c.LocalCount(), c.Self.ID)
	})
}
