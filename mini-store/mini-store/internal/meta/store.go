// Store —— 项目 11 的持久化路径：Model + internal/wal 命令日志。
//
// 变更协议（顺序不可换）：
//  1. Command 追加进 WAL（fsync，确认即持久）；
//  2. Model.ApplyCommand 落内存。
//
// 启动 = 重放全部命令。Raft（项目 12）只替换第 1 步的日志载体，
// 模型与命令语义原封不动。
package meta

import (
	"encoding/json"
	"fmt"
	"sort"

	"mini-store/internal/wal"
)

// Store 持久化元数据存储。
type Store struct {
	model *Model
	wal   *wal.Log
}

// Open 打开元数据存储：重放 WAL 里的全部命令重建模型。
func Open(dir string) (*Store, error) {
	w, err := wal.Open(dir, wal.Options{})
	if err != nil {
		return nil, err
	}
	m := NewModel()
	err = w.Scan(func(_ uint64, _ int64, payload []byte, _ int) error {
		var c Command
		if err := json.Unmarshal(payload, &c); err != nil {
			return fmt.Errorf("meta: 命令解析失败: %w", err)
		}
		if _, err := m.ApplyCommand(c); err != nil {
			// 已提交日志里的命令必须可重放；失败说明日志被污染，宁可拒绝启动
			return fmt.Errorf("meta: 命令重放失败 (kind=%s): %w", c.Kind, err)
		}
		return nil
	})
	if err != nil {
		w.Close()
		return nil, err
	}
	return &Store{model: m, wal: w}, nil
}

// append 先落日志（带时间戳），成功才交给模型。
func (s *Store) append(c Command) (Result, error) {
	c.Timestamp = now().UnixNano()
	payload, err := json.Marshal(c)
	if err != nil {
		return Result{}, err
	}
	if _, err := s.wal.Append(payload); err != nil {
		return Result{}, err
	}
	if err := s.wal.Sync(); err != nil {
		return Result{}, err
	}
	return s.model.ApplyCommand(c)
}

// CreateBucket 建桶。
func (s *Store) CreateBucket(name string) error {
	_, err := s.append(Command{Kind: "create_bucket", Bucket: name})
	return err
}

// PutObject 写对象元数据：自动分配 chunk id（WRITING 状态）与对象版本。
func (s *Store) PutObject(bucket, key string, size int64, chunkSizes []int64) (uint64, []string, error) {
	res, err := s.append(Command{Kind: "put_object", Bucket: bucket, Key: key,
		Size: size, ChunkSizes: chunkSizes})
	if err != nil {
		return 0, nil, err
	}
	return res.Version, res.Chunks, nil
}

// DeleteObject 删对象（墓碑 + 分片转孤儿）。
func (s *Store) DeleteObject(bucket, key string) (uint64, error) {
	res, err := s.append(Command{Kind: "delete_object", Bucket: bucket, Key: key})
	if err != nil {
		return 0, err
	}
	return res.Version, nil
}

// CommitChunk 显式提交 WRITING 分片（大文件两阶段上传的后半段）。
func (s *Store) CommitChunk(id string) error {
	_, err := s.append(Command{Kind: "commit_chunk", ChunkID: id})
	return err
}

// Model 暴露内存模型（只读场景 / 测试）。
func (s *Store) Model() *Model { return s.model }

func (s *Store) GetBucket(name string) (Bucket, bool) { return s.model.GetBucket(name) }
func (s *Store) GetObject(b, k string) (Object, bool) { return s.model.GetObject(b, k) }
func (s *Store) GetChunk(id string) (Chunk, bool)     { return s.model.GetChunk(id) }
func (s *Store) Stats() Stats                         { return s.model.Stats() }

// Close 落盘收尾（滚动 WAL + hint，见实验 03）。
func (s *Store) Close() error { return s.wal.Close() }

// Tombstone 墓碑清单条目（GC 扫描用）。
type Tombstone struct {
	Bucket    string
	Key       string
	DeletedAt int64
	Chunks    []string
}

// Tombstones 列出全部墓碑对象（含分片 id）。
func (s *Store) Tombstones() []Tombstone {
	s.model.mu.RLock()
	defer s.model.mu.RUnlock()
	var out []Tombstone
	for _, o := range s.model.objects {
		if !o.Deleted {
			continue
		}
		t := Tombstone{Bucket: o.Bucket, Key: o.Key, DeletedAt: o.DeletedAt}
		for _, ref := range o.Chunks {
			t.Chunks = append(t.Chunks, ref.ChunkID)
		}
		out = append(out, t)
	}
	sortTombstones(out)
	return out
}

func sortTombstones(ts []Tombstone) {
	sort.Slice(ts, func(i, j int) bool { return ts[i].Key < ts[j].Key })
}

// Undelete 宽限期内反悔恢复。
func (s *Store) Undelete(bucket, key string) (uint64, error) {
	res, err := s.append(Command{Kind: "undelete", Bucket: bucket, Key: key})
	if err != nil {
		return 0, err
	}
	return res.Version, nil
}

// Purge 物理：元数据条目移除 + 分片转孤儿（数据删除由 GC 驱动数据面执行）。
func (s *Store) Purge(bucket, key string) error {
	_, err := s.append(Command{Kind: "purge_object", Bucket: bucket, Key: key})
	return err
}

// PurgeChunk 孤儿分片清扫（数据面删除成功后移除元数据记录）。
func (s *Store) PurgeChunk(id string) error {
	_, err := s.append(Command{Kind: "purge_chunk", ChunkID: id})
	return err
}

// OrphanChunks 当前孤儿分片清单。
func (s *Store) OrphanChunks() []string {
	s.model.mu.RLock()
	defer s.model.mu.RUnlock()
	var out []string
	for id, c := range s.model.chunks {
		if c.State == StateOrphan {
			out = append(out, id)
		}
	}
	return out
}

// KnownChunks 元数据已知的全部分片 id（GC 对账用）。
func (s *Store) KnownChunks() []string {
	s.model.mu.RLock()
	defer s.model.mu.RUnlock()
	out := make([]string, 0, len(s.model.chunks))
	for id := range s.model.chunks {
		out = append(out, id)
	}
	return out
}
