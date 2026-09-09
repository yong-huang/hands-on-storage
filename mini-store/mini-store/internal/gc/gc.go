// Package gc —— mini-store 项目 24：删除与空间回收（三段式删除）。
//
// 删除不能一删了之——"用户手滑"需要反悔窗口，物理回收必须与数据面
// 确认联动。三段式：
//
//	① 墓碑     meta.DeleteObject：只写墓碑，数据原封不动（可反悔）
//	② 宽限期   Grace 内可 Undelete 恢复；到期进入可回收状态
//	③ 物理回收 Sweep：到期墓碑 → Purge 元数据 + 驱动数据面删除分片；
//	           对账清扫孤儿分片（元数据无引用但数据面还存着的）
//
// GC 的正确性铁律：**先确认元数据，再动数据**。孤儿判定以元数据为权威——
// 元数据里没有引用的分片才是孤儿；反向（元数据有引用而数据缺失）是事故，
// GC 无能为力，靠副本补齐（实验 22）。
package gc

import (
	"fmt"
	"time"

	"mini-store/internal/meta"
)

// DataCleaner 数据面的分片删除接口（由 chunk 集群/本地引擎实现）。
type DataCleaner interface {
	// DeleteObjectData 删除对象在数据面的全部分片。
	DeleteObjectData(bucket, key string, chunkIDs []string) error
	// DeleteOrphan 清扫一个孤儿分片。
	DeleteOrphan(chunkID string) error
	// ListChunks 列出数据面实际存着的全部分片 id（对账用）。
	ListChunks() []string
}

// Sweeper GC 扫描器。
type Sweeper struct {
	Grace time.Duration // 墓碑宽限期（反悔窗口）
	Meta  *meta.Store
	Data  DataCleaner
	now   func() time.Time
}

// New 建 GC 扫描器。
func New(grace time.Duration, metaStore *meta.Store, data DataCleaner) *Sweeper {
	return &Sweeper{Grace: grace, Meta: metaStore, Data: data, now: time.Now}
}

// SetNow 注入时钟（测试宽限期用）。
func (s *Sweeper) SetNow(f func() time.Time) { s.now = f }

// Report 一次 Sweep 的观察数据。
type Report struct {
	Recoverable    int // 宽限期内（仍可反悔）的墓碑数
	Purged         int // 到期物理回收的对象数
	OrphansCleaned int // 清扫的孤儿分片数
	Errors         []string
}

func (r Report) String() string {
	return fmt.Sprintf("宽限中 %d / 回收 %d 对象 / 清扫孤儿 %d / 错误 %d",
		r.Recoverable, r.Purged, r.OrphansCleaned, len(r.Errors))
}

// Sweep 执行一轮 GC：
//  1. 遍历墓碑：宽限期内 → 跳过（保持可反悔）；到期 → Purge + 数据面删除；
//  2. 对账孤儿：元数据孤儿分片 → 驱动数据面删除 + purge_chunk。
func (s *Sweeper) Sweep() (Report, error) {
	rep := Report{}
	now := s.now().UnixNano()

	for _, t := range s.Meta.Tombstones() {
		age := now - t.DeletedAt
		if age < s.Grace.Nanoseconds() {
			rep.Recoverable++ // 反悔窗口内：不动
			continue
		}
		if err := s.Data.DeleteObjectData(t.Bucket, t.Key, t.Chunks); err != nil {
			rep.Errors = append(rep.Errors, fmt.Sprintf("删除 %s/%s 数据: %v", t.Bucket, t.Key, err))
			continue // 数据删除失败：下次再试（元数据墓碑仍在）
		}
		if err := s.Meta.Purge(t.Bucket, t.Key); err != nil {
			rep.Errors = append(rep.Errors, fmt.Sprintf("purge %s/%s: %v", t.Bucket, t.Key, err))
			continue
		}
		rep.Purged++
	}

	// 对账清扫：数据面存着、但元数据不认领的分片 = 孤儿。
	// 元数据为权威：两类来源——purge 后转 ORPHAN 的，和从未注册的（停机
	// 注入/上传残留）。已知但 ORPHAN 的同时清掉元数据记录。
	known := map[string]bool{}
	for _, id := range s.Meta.KnownChunks() {
		known[id] = true
	}
	for _, id := range s.Meta.OrphanChunks() { // 已知且标记孤儿：清数据+清记录
		if err := s.Data.DeleteOrphan(id); err != nil {
			rep.Errors = append(rep.Errors, fmt.Sprintf("清扫孤儿 %s: %v", id, err))
			continue
		}
		if err := s.Meta.PurgeChunk(id); err != nil {
			rep.Errors = append(rep.Errors, fmt.Sprintf("purge_chunk %s: %v", id, err))
			continue
		}
		rep.OrphansCleaned++
	}
	for _, id := range s.Data.ListChunks() { // 数据有、元数据无：真孤儿
		if known[id] {
			continue
		}
		if err := s.Data.DeleteOrphan(id); err != nil {
			rep.Errors = append(rep.Errors, fmt.Sprintf("清扫孤儿 %s: %v", id, err))
			continue
		}
		rep.OrphansCleaned++
	}
	return rep, nil
}
