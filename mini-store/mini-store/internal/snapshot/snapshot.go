// Package snapshot —— mini-store 项目 26：快照与写时复制（COW）。
//
// 快照 = "某一时刻对象集的只读视图"。朴素做法是全量复制——贵。
// 正确做法是**内容寻址存储（CAS）+ 引用计数**：
//
//   - 每个对象的数据按 SHA-256 存成不可变 chunk（c:<sha>）——内容不变则
//     物理块不变；
//   - 写对象 = 写新 chunk + 更新索引（i:<bucket>/<key> → sha）——旧 chunk
//     仍被快照引用，天然不丢；
//   - 快照 = 冻结一份索引清单（m:<name>）——零数据复制，创建 O(对象数)
//     的元数据写入；
//   - 覆盖写只增加"被改对象"的新 chunk——快照只占被改动部分的空间（COW）；
//   - 回滚 = 把快照清单重新写回索引——O(对象数) 元数据操作；
//   - 删除引用（GC 视角）后引用计数归零的 chunk 才可物理回收
//     （与实验 24 的 GC 接力）。
//
// 这就是 ZFS/btrfs 快照、Docker 镜像层、BoldDB 事务的同一思想。
package snapshot

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
	"sync"

	"mini-store/internal/bitcask"
)

// Store 基于 bitcask 的 COW 快照存储。
//
// 物理布局（单 bitcask 目录内按 key 前缀分区）：
//
//	c:<sha>          不可变数据 chunk（内容寻址，全局去重）
//	i:<bucket>/<key> 索引：值 = chunk sha
//	m:<name>         快照清单：值 = "bucket/key=sha" 多行文本
type Store struct {
	db *bitcask.DB
	mu sync.RWMutex // 序列化索引写（快照一致性）
}

// New 打开（或创建）快照存储。
func New(dir string) (*Store, error) {
	db, err := bitcask.Open(dir, bitcask.Options{SyncEach: true})
	if err != nil {
		return nil, err
	}
	return &Store{db: db}, nil
}

// Close 收尾。
func (s *Store) Close() error { return s.db.Close() }

func chunkKey(sha string) string  { return "c:" + sha }
func indexKey(b, k string) string { return "i:" + b + "/" + k }
func manKey(name string) string   { return "m:" + name }

// Put 写对象（COW）：写新 chunk（若内容未存在），索引指向新 sha。
// 被快照引用的旧 chunk 不受影响——这就是写时复制。
func (s *Store) Put(bucket, key string, value []byte) error {
	sum := sha256.Sum256(value)
	sha := hex.EncodeToString(sum[:])

	s.mu.Lock()
	defer s.mu.Unlock()
	if _, err := s.db.Get(chunkKey(sha)); err != nil { // 内容不存在才写（全局去重）
		if err := s.db.Put(chunkKey(sha), value); err != nil {
			return err
		}
	}
	return s.db.Put(indexKey(bucket, key), []byte(sha))
}

// Get 读对象当前值。
func (s *Store) Get(bucket, key string) ([]byte, error) {
	sha, err := s.db.Get(indexKey(bucket, key))
	if err != nil {
		return nil, fmt.Errorf("snapshot: %w", err)
	}
	return s.db.Get(chunkKey(string(sha)))
}

// Delete 删除对象：只删索引。chunk 是否可回收由 Chunks/引用计数暴露给 GC。
func (s *Store) Delete(bucket, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.db.Delete(indexKey(bucket, key))
}

// Snapshot 创建快照：冻结当前全部索引为一份清单（零数据复制）。
func (s *Store) Snapshot(name string) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, err := s.db.Get(manKey(name)); err == nil {
		return 0, fmt.Errorf("snapshot: 快照 %q 已存在", name)
	}
	var keys []string
	for _, k := range s.db.Keys() {
		if strings.HasPrefix(k, "i:") {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	var lines []string
	for _, k := range keys {
		sha, err := s.db.Get(k)
		if err != nil {
			continue // 竞态删除：跳过
		}
		lines = append(lines, fmt.Sprintf("%s=%s", strings.TrimPrefix(k, "i:"), string(sha)))
	}
	if err := s.db.Put(manKey(name), []byte(strings.Join(lines, "\n"))); err != nil {
		return 0, err
	}
	return len(lines), nil
}

// loadManifest 读快照清单为有序的 (bucket/key → sha) 列表。
func (s *Store) loadManifest(name string) ([]struct{ K, SHA string }, error) {
	raw, err := s.db.Get(manKey(name))
	if err != nil {
		return nil, fmt.Errorf("snapshot: 快照 %q 不存在", name)
	}
	var out []struct{ K, SHA string }
	for _, line := range strings.Split(string(raw), "\n") {
		if line == "" {
			continue
		}
		i := strings.Index(line, "=")
		if i < 0 {
			continue
		}
		out = append(out, struct{ K, SHA string }{line[:i], line[i+1:]})
	}
	return out, nil
}

// Read 从快照读对象（旧值——即使原对象已被覆盖/删除）。
func (s *Store) Read(name, bucket, key string) ([]byte, error) {
	entries, err := s.loadManifest(name)
	if err != nil {
		return nil, err
	}
	want := bucket + "/" + key
	for _, e := range entries {
		if e.K == want {
			return s.db.Get(chunkKey(e.SHA))
		}
	}
	return nil, fmt.Errorf("snapshot: 快照 %q 中无 %s", name, want)
}

// Rollback 回滚到快照：把清单逐条写回索引（O(对象数) 元数据操作）。
// 当前索引里多出来的对象保留（S3 风格的对象级回滚），被覆盖的对象恢复旧值。
func (s *Store) Rollback(name string) (int, error) {
	entries, err := s.loadManifest(name)
	if err != nil {
		return 0, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	n := 0
	for _, e := range entries {
		if err := s.db.Put(indexKeyOf(e.K), []byte(e.SHA)); err != nil {
			return n, err
		}
		n++
	}
	return n, nil
}

func indexKeyOf(qualified string) string { return "i:" + qualified }

// Stats 空间统计：物理 chunk 数 vs 引用数（差值 = 可被 GC 回收的死 chunk）。
type Stats struct {
	Chunks       int // 物理 chunk 总数
	IndexRefs    int // 索引引用数
	ManifestRefs int // 快照引用数
	DeadChunks   int // 无引用 chunk（GC 可回收）
}

// Stats 计算（遍历索引与清单的引用集合，与物理 chunk 对账）。
func (s *Store) Stats() (Stats, error) {
	st := Stats{}
	referenced := map[string]bool{}
	for _, k := range s.db.Keys() {
		switch {
		case strings.HasPrefix(k, "c:"):
			st.Chunks++
		case strings.HasPrefix(k, "i:"):
			st.IndexRefs++
			if sha, err := s.db.Get(k); err == nil {
				referenced[string(sha)] = true
			}
		case strings.HasPrefix(k, "m:"):
			st.ManifestRefs++
			if raw, err := s.db.Get(k); err == nil {
				for _, line := range strings.Split(string(raw), "\n") {
					if i := strings.Index(line, "="); i >= 0 {
						referenced[line[i+1:]] = true
					}
				}
			}
		}
	}
	for _, k := range s.db.Keys() {
		if strings.HasPrefix(k, "c:") && !referenced[k[2:]] {
			st.DeadChunks++
		}
	}
	return st, nil
}
