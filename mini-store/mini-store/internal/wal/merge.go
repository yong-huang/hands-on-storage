// 本文件是项目 4（Bitcask Merge）在 WAL 侧的支撑：
//
// 核心难题是"合并产物插在哪"。重放永远按段号升序、同 key 后者胜：
//
//	旧段(1..K) < 合并段(K+1..K+n) < 合并期间的追加(K+n+1..)
//
// 只要段号按这个顺序排，任何时刻断电重启，重放结果都正确：
//   - 合并中的 .merging 未提交 → 直接扔（旧数据还在）；
//   - 合并已提交、旧段未删 → 旧记录与合并副本内容相同，重复无害，
//     合并期间的新写入在更大的段号里，天然压住旧值；
//   - 一切正常 → 旧段已删，只剩合并段+新段。
package wal

import (
	"fmt"
	"os"
	"sync"
)

// ReserveMerge 为一次合并预留段号并滚动当前段：
// 返回值 mergeStart 是合并产物的起始段号（共 estimateFiles 个），
// 当前追加段被滚到 mergeStart+estimateFiles 之后的空位上。
// 期间所有 Append 都落在"比合并产物更大"的段号里。
func (l *Log) ReserveMerge(estimateFiles int) (mergeStart uint64, err error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	mergeStart = l.activeID + 1
	// 跳过预留区间，把追加段安到它后面：之后 Append 自动落在这里
	newActive := l.activeID + uint64(estimateFiles) + 1
	if err := l.openForAppend(newActive, 0); err != nil {
		return 0, err
	}
	return mergeStart, nil
}

// MergeWriter 把"活记录的重写副本"写成一串新的定稿段。
// 文件先写成 seg-XXXXXX.merging，Commit 时统一 fsync + 原子改名，
// 任何时刻崩溃都不会留下"改名了一半"的段。
type MergeWriter struct {
	l     *Log
	start uint64
	limit uint64
	cur   *os.File
	curID uint64
	curSz int64
	files []uint64 // 已写出（未提交）的段号
	bytes int64
	mu    sync.Mutex
}

func (l *Log) NewMergeWriter(start, limit uint64) *MergeWriter {
	return &MergeWriter{l: l, start: start, limit: limit}
}

// Append 写入一条记录，段写满自动滚到下一个预留段号。
// 超出预留范围报错（调用方应 Abort 后扩大估算重试）。
func (mw *MergeWriter) Append(payload []byte) (Position, error) {
	frame := EncodeRecord(payload)
	mw.mu.Lock()
	defer mw.mu.Unlock()
	if mw.cur == nil || mw.curSz+int64(len(frame)) > mw.l.opts.MaxSegmentSize {
		if err := mw.roll(); err != nil {
			return Position{}, err
		}
	}
	pos := Position{Segment: mw.curID, Offset: mw.curSz}
	if _, err := mw.cur.Write(frame); err != nil {
		return Position{}, err
	}
	mw.curSz += int64(len(frame))
	mw.bytes += int64(len(frame))
	return pos, nil
}

func (mw *MergeWriter) roll() error {
	if mw.cur != nil {
		if err := mw.cur.Sync(); err != nil {
			return err
		}
		mw.cur.Close()
	}
	next := mw.start + uint64(len(mw.files))
	if next >= mw.limit {
		return fmt.Errorf("wal: 合并预留段号不够用（估算 < 实际），需要 Abort 后重试")
	}
	f, err := os.OpenFile(mw.mergingPath(next), os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o644)
	if err != nil {
		return err
	}
	mw.cur, mw.curID, mw.curSz = f, next, 0
	mw.files = append(mw.files, next)
	return nil
}

// WrittenBytes 迄今写出的字节数（merge 统计用）。
func (mw *MergeWriter) WrittenBytes() int64 {
	mw.mu.Lock()
	defer mw.mu.Unlock()
	return mw.bytes
}

// Commit 提交：fsync 全部产物并原子改名为正式段，纳入日志管理。
// 提交后、旧段删除前若崩溃，重放顺序依然正确（见文件头注释）。
func (mw *MergeWriter) Commit() error {
	mw.mu.Lock()
	defer mw.mu.Unlock()
	if mw.cur != nil {
		if err := mw.cur.Sync(); err != nil {
			return err
		}
		mw.cur.Close()
		mw.cur = nil
	}
	l := mw.l
	l.mu.Lock()
	defer l.mu.Unlock()
	for _, id := range mw.files {
		if err := os.Rename(mw.mergingPath(id), l.segPath(id)); err != nil {
			return err
		}
		info, err := os.Stat(l.segPath(id))
		if err != nil {
			return err
		}
		l.sizes[id] = info.Size()
		l.finalized[id] = true // 合并产物直接定稿，不会再追加
	}
	return nil
}

// Abort 丢弃全部半成品（Open 时也会清理残留的 .merging，双保险）。
func (mw *MergeWriter) Abort() {
	mw.mu.Lock()
	defer mw.mu.Unlock()
	if mw.cur != nil {
		mw.cur.Close()
		mw.cur = nil
	}
	for _, id := range mw.files {
		os.Remove(mw.mergingPath(id))
	}
	mw.files = nil
}

func (mw *MergeWriter) mergingPath(id uint64) string {
	return fmt.Sprintf("%s/seg-%06d.merging", mw.l.dir, id)
}

// DeleteSegmentsBefore 删除所有段号 < bound 的段（及其读句柄缓存条目）。
// 注意：fd 不在这里关闭——merge 换索引的瞬间可能有并发读还握着旧位置，
// POSIX 语义下 unlink 后已打开的 fd 依然可读；句柄统一在 Close 释放。
func (l *Log) DeleteSegmentsBefore(bound uint64) {
	l.mu.Lock()
	defer l.mu.Unlock()
	for id := range l.sizes {
		if id < bound {
			os.Remove(l.segPath(id))
			os.Remove(fmt.Sprintf("%s/seg-%06d.hint", l.dir, id))
			delete(l.sizes, id)
			delete(l.finalized, id)
		}
	}
}

// MaxSegmentSize 返回段滚动阈值（merge 估算产物文件数用）。
func (l *Log) MaxSegmentSize() int64 { return l.opts.MaxSegmentSize }

// Segments 返回 MergeWriter 已写出的段号列表（Commit 后即正式段）。
func (mw *MergeWriter) Segments() []uint64 {
	mw.mu.Lock()
	defer mw.mu.Unlock()
	return append([]uint64(nil), mw.files...)
}
