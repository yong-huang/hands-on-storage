// Merge —— 项目 4：bitcask 的空间回收。
//
// append-only 的代价是死字节：每次覆盖/删除都留下"没人再读"的旧记录。
// Merge 把所有"还活着"的记录重写进一组全新段，然后原子换索引、删旧段，
// 磁盘占用回落到 ≈ 活数据（空间放大系数 → 1）。
//
// 五步协议（每一步都考虑"这期间进程死了会怎样"）：
//
//  1. 快照    锁索引拷出全部活 key → 合并只看这个瞬时视图；
//  2. 预留段号 ReserveMerge 让合并产物插在"旧段 < 合并段 < 合并期间的追加"，
//     重放（按段号升序、后写胜）在任何崩溃点之后都给出正确结果；
//  3. 重写    活记录拷进 .merging 文件（此时崩溃 → Open 时直接扔，旧数据完好）；
//  4. 提交    fsync + 原子改名 + 条件换索引（绝不动合并期间的新写入）；
//  5. 回收    删旧段。此刻起空间才真正还给文件系统。
//
// 全程 Put/Get/Delete 不报错：Get 读的是索引指向的文件 fd（unlink 后
// 依旧可读），写落在比合并段号更大的活跃段，两条路互不相交。
package bitcask

import (
	"sort"
	"time"
)

// MergeStats 一次合并的观察数据。空间放大系数 = TotalBytes/LiveBytes，
// merge 前它明显大于 1，merge 后应 ≈ 1。
type MergeStats struct {
	LiveBytes      int64         // 快照时活记录字节数
	DeadBytes      int64         // 合并前的死字节（被本次回收）
	WrittenBytes   int64         // 重写输出的字节数
	SegmentsBefore int           // 合并前段数
	SegmentsAfter  int           // 合并后段数
	Duration       time.Duration // 合并耗时
}

// AmpFactor 空间放大系数：磁盘占用 / 活数据。
func (s MergeStats) AmpFactor() float64 {
	if s.LiveBytes == 0 {
		return 0
	}
	return float64(s.LiveBytes+s.DeadBytes) / float64(s.LiveBytes)
}

// Merge 执行一次完整合并，返回观察数据。
func (db *DB) Merge() (MergeStats, error) {
	start := time.Now()
	var stats MergeStats

	// 1) 快照：合并只服务这个瞬时视图，期间的新写/删都走更新的段
	db.mu.RLock()
	live := make(map[string]indexEntry, len(db.idx))
	var liveBytes int64
	for k, e := range db.idx {
		live[k] = e
		liveBytes += int64(e.frameSz)
	}
	db.mu.RUnlock()
	before := db.log.Stats()
	stats.LiveBytes, stats.SegmentsBefore = liveBytes, before.Segments
	stats.DeadBytes = before.Bytes - liveBytes
	if len(live) == 0 {
		stats.Duration = time.Since(start)
		return stats, nil // 空库无需合并
	}

	// 2) 预留段号：产物文件数可以精确估算（活字节 / 段上限，再留余量）
	maxSeg := db.log.MaxSegmentSize()
	nFiles := int(liveBytes/maxSeg) + 2
	mergeStart, err := db.log.ReserveMerge(nFiles)
	if err != nil {
		return stats, err
	}

	// 3) 重写活记录到 .merging。key 排序遍历：输出确定，测试可复现
	mw := db.log.NewMergeWriter(mergeStart, mergeStart+uint64(nFiles))
	keys := make([]string, 0, len(live))
	for k := range live {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	newIdx := make(map[string]indexEntry, len(live))
	for _, k := range keys {
		e := live[k]
		payload, err := db.log.ReadRecord(e.pos, e.frameSz) // 原帧原样搬运
		if err != nil {
			mw.Abort()
			return stats, err
		}
		pos, err := mw.Append(payload)
		if err != nil {
			mw.Abort()
			return stats, err
		}
		newIdx[k] = indexEntry{pos: pos, frameSz: e.frameSz, valLen: e.valLen}
	}
	if err := mw.Commit(); err != nil { // fsync + 原子改名
		mw.Abort()
		return stats, err
	}
	stats.WrittenBytes = mw.WrittenBytes()

	// 4) 条件换索引：只替换"指向旧段"的条目。
	//    合并期间的新写入落在 ≥ mergeStart 的段里，谁新谁留；
	//    被删除的 key 已经不在索引里，也绝不能借合并复活。
	db.mu.Lock()
	for k, ne := range newIdx {
		if cur, ok := db.idx[k]; !ok || cur.pos.Segment >= mergeStart {
			continue
		}
		db.idx[k] = ne
	}
	db.mu.Unlock()

	// 5) 写合并产物的 hint、删旧段（含旧 hint），空间落袋
	if err := db.writeHintsFor(mergeStart, mw.Segments()); err != nil {
		return stats, err
	}
	db.log.DeleteSegmentsBefore(mergeStart)

	after := db.log.Stats()
	stats.SegmentsAfter = after.Segments
	stats.Duration = time.Since(start)
	return stats, nil
}

// writeHintsFor 给指定的一组合并产物段写 hint（复用项目的 hint 机制）。
func (db *DB) writeHintsFor(from uint64, segs []uint64) error {
	db.mu.RLock()
	bySeg := map[uint64][]hintEntry{}
	for _, seg := range segs {
		bySeg[seg] = nil
	}
	for k, e := range db.idx {
		if e.pos.Segment < from {
			continue
		}
		if _, ok := bySeg[e.pos.Segment]; ok {
			bySeg[e.pos.Segment] = append(bySeg[e.pos.Segment], hintEntry{
				key: k, pos: e.pos, frameSz: e.frameSz, valLen: e.valLen,
			})
		}
	}
	db.mu.RUnlock()
	for seg, entries := range bySeg {
		if len(entries) == 0 {
			continue
		}
		if err := writeOneHint(db.dir, seg, entries); err != nil {
			return err
		}
	}
	return nil
}
