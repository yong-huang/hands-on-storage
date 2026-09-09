// Package wal —— mini-store 项目 2：崩溃一致性的根。
//
// WAL（Write-Ahead Log）是一切存储引擎的地基：把"修改状态"变成"追加一条
// 不可变记录"。追加只顺序写盘，天然抗随机 I/O；每条记录带 CRC32C 校验，
// 崩溃时最多留下"正在写的那半条"，重放时从第一个坏帧截断即可恢复一致。
//
// 记录帧格式（小端）：
//
//	+--------------+-----------------+--------------+
//	| len  uint32  | payload []byte  | crc  uint32  |
//	+--------------+-----------------+--------------+
//	crc = CRC32C(len 的 4 字节 || payload)
//
// len 和 payload 都参与 CRC：长度字段被翻转会立刻被发现，而不是把后面的
// 数据错位读成"合法"记录。
//
// 段（segment）：日志按大小切成 seg-000001.wal、seg-000002.wal…，单段写满
// 就滚动新段。重放按段号顺序读；"坏尾"只可能出现在最后一个段——前面的段
// 已定稿（finalized），其中途损坏属于静默 data corruption，由项目 6 的
// scrub 课题处理，本包的 Scan 会把中段坏帧作为错误报告而不是默默截断。
package wal

import (
	"encoding/binary"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"os"
	"path/filepath"
	"sort"
	"sync"
)

const (
	headerLen  = 4 // len 字段
	crcLen     = 4 // crc 字段
	MaxPayload = 64 << 20
)

var crcTable = crc32.MakeTable(crc32.Castagnoli) // CRC32C：SSE4.2 硬件指令加速

// ErrCorrupt 表示帧内容非法（长度与缓冲区不符 / CRC 不符）。
var ErrCorrupt = errors.New("wal: 记录损坏")

// EncodeRecord 把 payload 编成一帧。帧大小 = len(payload) + 8。
func EncodeRecord(payload []byte) []byte {
	frame := make([]byte, headerLen+len(payload)+crcLen)
	binary.LittleEndian.PutUint32(frame[:headerLen], uint32(len(payload)))
	copy(frame[headerLen:], payload)
	sum := crc32.Checksum(frame[:headerLen+len(payload)], crcTable)
	binary.LittleEndian.PutUint32(frame[headerLen+len(payload):], sum)
	return frame
}

// FrameSize 返回 payload 对应的帧大小（bitcask 索引里存它）。
func FrameSize(payloadLen int) int32 { return int32(payloadLen + headerLen + crcLen) }

// DecodeRecord 校验并解开一帧。返回的 payload 直接引用 frame，别修改。
func DecodeRecord(frame []byte) ([]byte, error) {
	if len(frame) < headerLen+crcLen {
		return nil, ErrCorrupt
	}
	n := binary.LittleEndian.Uint32(frame[:headerLen])
	if int(n)+headerLen+crcLen != len(frame) {
		return nil, ErrCorrupt
	}
	want := binary.LittleEndian.Uint32(frame[headerLen+int(n):])
	if crc32.Checksum(frame[:headerLen+int(n)], crcTable) != want {
		return nil, ErrCorrupt
	}
	return frame[headerLen : headerLen+int(n)], nil
}

// Options 控制日志行为。
type Options struct {
	MaxSegmentSize int64            // 段滚动阈值，默认 64MB
	SyncEach       bool             // 每次 Append 都 fsync（"确认即持久"语义，代价见项目 1）
	OnCorrupt      func(msg string) // 重放发现坏尾时的告警回调（nil = 静默截断）
}

// Position 定位一条记录：哪个段 + 段内偏移。bitcask 的内存索引存的就是它。
type Position struct {
	Segment uint64
	Offset  int64
}

// Log 是一个可追加、可重放、可恢复的预写日志。
type Log struct {
	dir        string
	opts       Options
	activeID   uint64              // 当前追加中的段号
	activeFile *os.File            // 追加句柄（O_APPEND）
	activeSize int64               // 追加段当前字节数
	finalized  map[uint64]bool     // 已定稿的段（不会再追加）
	sizes      map[uint64]int64    // 段号 -> 字节数（观察用）
	reads      map[uint64]*os.File // 读句柄缓存（Get 路径用）
	mu         sync.Mutex
}

// Open 打开（或创建）一个日志目录，并做崩溃恢复：
// 只体检最后一个段、把坏尾截断到最后一个完整帧——前面的段写成功时就已
// 通过 CRC，中途坏掉属于静默损坏，这里不扫描（全量体检走 Scan/scrub）。
func Open(dir string, opts Options) (*Log, error) {
	opts.MaxSegmentSize = defaultSegSize(opts.MaxSegmentSize)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	// 上次 merge 若死在提交前，会留下 .merging 半成品：旧数据完好，直接扔
	stale, _ := filepath.Glob(filepath.Join(dir, "*.merging"))
	for _, m := range stale {
		_ = os.Remove(m)
	}

	l := &Log{dir: dir, opts: opts,
		finalized: map[uint64]bool{}, sizes: map[uint64]int64{}, reads: map[uint64]*os.File{}}

	segs := listSegments(dir)
	if len(segs) == 0 {
		if err := l.createSegment(1); err != nil {
			return nil, err
		}
		return l, nil
	}

	// 恢复：体检最后一个段，坏尾截到最后一个完整帧
	last := segs[len(segs)-1]
	goodEnd, _, serr := scanSegmentFile(l.segPath(last), last, nil)
	if torn := (*tornTail)(nil); errors.As(serr, &torn) {
		if l.opts.OnCorrupt != nil {
			l.opts.OnCorrupt(fmt.Sprintf("seg-%06d 偏移 %d 发现坏尾（%s），截断到 %d",
				last, torn.offset, torn.reason, goodEnd))
		}
		f, err := os.OpenFile(l.segPath(last), os.O_WRONLY, 0)
		if err != nil {
			return nil, err
		}
		if err := f.Truncate(goodEnd); err != nil {
			f.Close()
			return nil, err
		}
		f.Close()
	} else if serr != nil {
		return nil, serr
	}

	for _, id := range segs[:len(segs)-1] {
		l.finalized[id] = true
		info, err := os.Stat(l.segPath(id))
		if err != nil {
			return nil, err
		}
		l.sizes[id] = info.Size()
	}
	if err := l.openForAppend(last, goodEnd); err != nil {
		return nil, err
	}
	return l, nil
}

func defaultSegSize(v int64) int64 {
	if v <= 0 {
		return 64 << 20
	}
	return v
}

func (l *Log) segPath(id uint64) string {
	return filepath.Join(l.dir, fmt.Sprintf("seg-%06d.wal", id))
}

// createSegment 建一个新段并设为当前追加段。
func (l *Log) createSegment(id uint64) error {
	if err := l.openForAppend(id, 0); err != nil {
		return err
	}
	return nil
}

func (l *Log) openForAppend(id uint64, size int64) error {
	f, err := os.OpenFile(l.segPath(id), os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o644)
	if err != nil {
		return err
	}
	if l.activeFile != nil {
		l.finalized[l.activeID] = true
		l.activeFile.Close()
	}
	l.activeID, l.activeFile, l.activeSize = id, f, size
	l.sizes[id] = size
	return nil
}

// Append 追加一条记录，返回它的位置。SyncEach 开启时返回即已落盘。
func (l *Log) Append(payload []byte) (Position, error) {
	if len(payload) > MaxPayload {
		return Position{}, fmt.Errorf("wal: 记录 %d 字节超过单条上限 %d", len(payload), MaxPayload)
	}
	frame := EncodeRecord(payload)
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.activeSize+int64(len(frame)) > l.opts.MaxSegmentSize {
		if err := l.Roll(); err != nil { // 写满滚动新段
			return Position{}, err
		}
	}
	pos := Position{Segment: l.activeID, Offset: l.activeSize}
	if _, err := l.activeFile.Write(frame); err != nil {
		return Position{}, err
	}
	l.activeSize += int64(len(frame))
	l.sizes[l.activeID] = l.activeSize
	if l.opts.SyncEach {
		if err := l.activeFile.Sync(); err != nil {
			return pos, err
		}
	}
	return pos, nil
}

// Sync 把当前追加段刷盘。
func (l *Log) Sync() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.activeFile.Sync()
}

// Roll 手动滚动新段（bitcask Close 前调用，让所有段定稿以便写 hint）。
func (l *Log) Roll() error { return l.openForAppend(l.activeID+1, 0) }

// ReadRecord 读取指定位置的一条完整记录并验 CRC（bitcask 的 Get 走这里）。
// 返回的 payload 是新分配的缓冲区，可安全持有。
func (l *Log) ReadRecord(pos Position, frameSize int32) ([]byte, error) {
	l.mu.Lock()
	f, ok := l.reads[pos.Segment]
	if !ok {
		var err error
		if f, err = os.Open(l.segPath(pos.Segment)); err != nil {
			l.mu.Unlock()
			return nil, err
		}
		l.reads[pos.Segment] = f
	}
	l.mu.Unlock()

	buf := make([]byte, frameSize)
	if _, err := f.ReadAt(buf, pos.Offset); err != nil {
		return nil, err
	}
	payload, err := DecodeRecord(buf)
	if err != nil {
		return nil, err
	}
	out := make([]byte, len(payload))
	copy(out, payload)
	return out, nil
}

// Scan 全量重放：按段号顺序读每条记录并验 CRC。发现坏帧即报错——
// 全量体检入口（项目 6 的 scrub 由它扩展而来）。fn 返回错误则中止。
func (l *Log) Scan(fn func(seg uint64, off int64, payload []byte, frameSize int) error) error {
	l.mu.Lock()
	segs := l.sortedSegIDs()
	last := segs[len(segs)-1]
	l.mu.Unlock()
	for _, id := range segs {
		wrapped := func(off int64, payload []byte, frameSize int) error {
			return fn(id, off, payload, frameSize)
		}
		_, _, err := scanSegmentFile(l.segPath(id), id, wrapped)
		if torn := (*tornTail)(nil); errors.As(err, &torn) {
			if id != last { // 中段坏帧不能默默截断：数据可能已被后续段引用
				return fmt.Errorf("wal: 段 seg-%06d 中部损坏（%s）——静默损坏，需 scrub/副本修复", id, torn.reason)
			}
			return fmt.Errorf("wal: 末段 seg-%06d 有坏尾（%s），请重新 Open 让其截断", id, torn.reason)
		}
		if err != nil {
			return err
		}
	}
	return nil
}

// ScanSegment 重放单个段文件（bitcask 重建索引用）。
// 坏帧视为该段损坏并报错——定稿段的静默损坏由上层（scrub/副本）处理。
func (l *Log) ScanSegment(seg uint64, fn func(off int64, payload []byte, frameSize int) error) error {
	_, _, err := scanSegmentFile(l.segPath(seg), seg, fn)
	if torn := (*tornTail)(nil); errors.As(err, &torn) {
		return fmt.Errorf("wal: 段 seg-%06d 损坏（%s）", seg, torn.reason)
	}
	return err
}

// Stats 返回观察用统计。
type Stats struct {
	Segments int   // 段文件数
	Bytes    int64 // 日志总字节数
}

func (l *Log) Stats() Stats {
	l.mu.Lock()
	defer l.mu.Unlock()
	var total int64
	for _, n := range l.sizes {
		total += n
	}
	return Stats{Segments: len(l.sizes), Bytes: total}
}

// ActiveID 返回当前追加段号；FinalizedSegments 返回已定稿段号（升序）。
// bitcask 恢复时用它决定"哪些段可以吃 hint、哪些必须全扫"。
func (l *Log) ActiveID() uint64 {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.activeID
}

func (l *Log) FinalizedSegments() []uint64 {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.sortedFinalized()
}

func (l *Log) Close() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.activeFile != nil {
		err := l.activeFile.Sync()
		if cerr := l.activeFile.Close(); err == nil {
			err = cerr
		}
		l.activeFile = nil
		for _, f := range l.reads {
			f.Close()
		}
		l.reads = map[uint64]*os.File{}
		return err
	}
	return nil
}

// ---- 内部工具 ----

func (l *Log) sortedSegIDs() []uint64 {
	ids := make([]uint64, 0, len(l.sizes))
	for id := range l.sizes {
		ids = append(ids, id)
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	return ids
}

func (l *Log) sortedFinalized() []uint64 {
	ids := make([]uint64, 0, len(l.finalized))
	for id := range l.finalized {
		ids = append(ids, id)
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	return ids
}

func listSegments(dir string) []uint64 {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	var ids []uint64
	for _, e := range entries {
		var id uint64
		if n, _ := fmt.Sscanf(e.Name(), "seg-%06d.wal", &id); n == 1 {
			ids = append(ids, id)
		}
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	return ids
}

// tornTail 描述坏尾：在 offset 之后的数据不可信。
type tornTail struct {
	offset int64
	reason string
}

func (e *tornTail) Error() string { return fmt.Sprintf("坏尾 @%d: %s", e.offset, e.reason) }

// scanSegmentFile 逐帧读一个段文件，返回最后一个完整帧的结束偏移。
// 尾部残缺/CRC 不符以 *tornTail 报告；fn 的错误原样上抛。
func scanSegmentFile(path string, seg uint64, fn func(off int64, payload []byte, frameSize int) error) (int64, int, error) {
	f, err := os.Open(path)
	if err != nil {
		return 0, 0, err
	}
	defer f.Close()

	var head [headerLen]byte
	off, n := int64(0), 0
	for {
		if _, err := io.ReadFull(f, head[:]); err != nil {
			if err == io.EOF {
				return off, n, nil // 干净的文件结尾
			}
			return off, n, &tornTail{off, "头部残缺（写一半）"}
		}
		plen := binary.LittleEndian.Uint32(head[:])
		if plen > MaxPayload {
			return off, n, &tornTail{off, "长度字段非法（数据错位或损坏）"}
		}
		frame := make([]byte, headerLen+int(plen)+crcLen)
		copy(frame, head[:])
		if _, err := io.ReadFull(f, frame[headerLen:]); err != nil {
			return off, n, &tornTail{off, "尾部残缺（写一半）"}
		}
		payload, derr := DecodeRecord(frame)
		if derr != nil {
			return off, n, &tornTail{off, "CRC 校验失败"}
		}
		if fn != nil {
			if ferr := fn(off, payload, len(frame)); ferr != nil {
				return off, n, ferr
			}
		}
		off += int64(len(frame))
		n++
	}
}

// ActiveSize 当前追加段的字节数（bitcask Close 判断是否值得滚动）。
func (l *Log) ActiveSize() int64 {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.activeSize
}
