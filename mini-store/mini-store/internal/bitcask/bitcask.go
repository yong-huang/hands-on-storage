// Package bitcask —— mini-store 项目 3：以 WAL 为地基的 KV 引擎。
//
// 三句话版原理：
//
//	写 = 追加一条记录到数据文件 + 更新内存索引（key → 位置），O(1)；
//	读 = 查内存索引拿到 (段, 偏移, 帧长)，一次读盘 + 验 CRC，O(1)；
//	删 = 追加一条墓碑，旧记录从此变死字节，空间留给 Merge（项目 4）回收。
//
// 磁盘布局完全复用 internal/wal：数据文件就是一段段 seg-XXXXXX.wal，
// 帧里装的是 bitcask 自己的条目格式（小端）：
//
//	keyLen uint32 | valueLen uint32 | key []byte | value []byte
//	valueLen == 0xFFFFFFFF 表示墓碑（删除标记），后面只跟 key
//
// 启动恢复：逐段重建索引（后写覆盖先写）；有 hint 文件时直接吃 hint
// 跳过数据扫描——恢复耗时从"全量"降到"近零"（对比见 hint.go 与实验 03）。
package bitcask

import (
	"encoding/binary"
	"errors"
	"fmt"
	"sync"

	"mini-store/internal/wal"
)

// ErrNotFound 请求的 key 不存在。
var ErrNotFound = errors.New("bitcask: key 不存在")

const tombstoneFlag = uint32(0xFFFFFFFF)

// Options 引擎选项。
type Options struct {
	SyncEach       bool  // 每次 Put/Delete 都落盘（对象存储的"确认即持久"靠它）
	MaxSegmentSize int64 // 数据段滚动阈值
}

// indexEntry 是内存索引的一个槽位：这条记录在哪、多大、value 多长。
type indexEntry struct {
	pos     wal.Position
	frameSz int32 // 完整帧大小（含 len+crc 头尾）
	valLen  int32 // value 长度（读时直接切，不用再解析头）
}

// DB 是一个可持久化的 bitcask KV 引擎。
type DB struct {
	dir string
	log *wal.Log

	mu  sync.RWMutex          // 保护 idx
	idx map[string]indexEntry // 全量 key 的内存索引
}

// Open 打开（或创建）一个引擎目录并完成索引恢复。
func Open(dir string, opts Options) (*DB, error) {
	log, err := wal.Open(dir, wal.Options{
		MaxSegmentSize: opts.MaxSegmentSize,
		SyncEach:       opts.SyncEach,
	})
	if err != nil {
		return nil, err
	}
	db := &DB{dir: dir, log: log, idx: make(map[string]indexEntry)}
	if err := db.rebuild(opts); err != nil {
		log.Close()
		return nil, err
	}
	return db, nil
}

// rebuild 重建内存索引。定稿段优先吃 hint（跳过数据扫描），
// 当前追加段永远全扫（它可能还在长，hint 未必覆盖到最新）。
func (db *DB) rebuild(opts Options) error {
	apply := func(seg uint64, off int64, payload []byte, frameSize int) error {
		key, vlen, tomb, err := decodeEntry(payload)
		if err != nil {
			return fmt.Errorf("seg-%06d@%d: %w", seg, off, err)
		}
		if tomb {
			delete(db.idx, string(key))
			return nil
		}
		db.idx[string(key)] = indexEntry{
			pos:     wal.Position{Segment: seg, Offset: off},
			frameSz: int32(frameSize),
			valLen:  vlen,
		}
		return nil
	}

	for _, seg := range db.log.FinalizedSegments() {
		if entries, ok := loadHint(db.dir, seg); ok { // hint 快速路径
			for _, e := range entries {
				db.idx[e.key] = indexEntry{pos: e.pos, frameSz: e.frameSz, valLen: e.valLen}
			}
			continue
		}
		if err := db.log.ScanSegment(seg, wrapApply(seg, apply)); err != nil { // 全扫兜底
			return err
		}
	}
	return db.log.ScanSegment(db.log.ActiveID(), wrapApply(db.log.ActiveID(), apply))
}

// Put 写入一个 KV 对。
func (db *DB) Put(key string, value []byte) error {
	payload := encodeEntry(key, value, false)
	pos, err := db.log.Append(payload)
	if err != nil {
		return err
	}
	db.mu.Lock()
	db.idx[key] = indexEntry{pos: pos, frameSz: wal.FrameSize(len(payload)), valLen: int32(len(value))}
	db.mu.Unlock()
	return nil
}

// Get 读取一个 key。两次加锁互不重叠：索引查询是内存操作，
// 读盘（可能很慢）不持有锁，merge 换索引时并发读才不会互相卡住。
func (db *DB) Get(key string) ([]byte, error) {
	db.mu.RLock()
	e, ok := db.idx[key]
	db.mu.RUnlock()
	if !ok {
		return nil, ErrNotFound
	}
	payload, err := db.log.ReadRecord(e.pos, e.frameSz)
	if err != nil {
		return nil, err
	}
	k, vlen, tomb, err := decodeEntry(payload)
	if err != nil || tomb || string(k) != key {
		return nil, fmt.Errorf("bitcask: 索引与数据不一致 @seg-%06d/%d: %w", e.pos.Segment, e.pos.Offset, err)
	}
	return payload[len(payload)-int(vlen):], nil
}

// Delete 写墓碑。即使 key 不存在也写：merge 需要靠墓碑压住
// 更早段里的旧副本，"没有"本身也是要持久化的状态。
func (db *DB) Delete(key string) error {
	_, err := db.log.Append(encodeEntry(key, nil, true))
	if err != nil {
		return err
	}
	db.mu.Lock()
	delete(db.idx, key)
	db.mu.Unlock()
	return nil
}

// Sync 手动落盘（SyncEach 关闭时批量确认用）。
func (db *DB) Sync() error { return db.log.Sync() }

// Stats 返回观察用统计：活/死字节的对比是项目 4 Merge 的主角。
type Stats struct {
	Keys       int   // 活 key 数
	LiveBytes  int64 // 活记录字节数（索引里登记的帧）
	DeadBytes  int64 // 死字节 = 磁盘占用 - 活记录（旧版本 + 墓碑 + 索引外残留）
	TotalBytes int64
	Segments   int
}

func (db *DB) Stats() Stats {
	db.mu.RLock()
	var live int64
	for _, e := range db.idx {
		live += int64(e.frameSz)
	}
	n := len(db.idx)
	db.mu.RUnlock()
	st := db.log.Stats()
	return Stats{Keys: n, LiveBytes: live, TotalBytes: st.Bytes, Segments: st.Segments,
		DeadBytes: st.Bytes - live}
}

// Close 收尾：滚动出新段让所有段定稿，给每个定稿段补写 hint，
// 下次启动就能走快速恢复路径。
func (db *DB) Close() error {
	if db.log.ActiveSize() > 0 { // 空的活跃段不值得滚动留档
		if err := db.log.Roll(); err != nil {
			return err
		}
	}
	if err := db.writeHints(); err != nil {
		return err
	}
	db.mu.Lock()
	db.idx = nil
	db.mu.Unlock()
	return db.log.Close()
}

// ---- 条目编解码 ----

// encodeEntry 编出帧内 payload：keyLen|valueLen|key|value。
// valueLen == 0xFFFFFFFF 表示墓碑，后面只跟 key。
func encodeEntry(key string, value []byte, tomb bool) []byte {
	vlen := uint32(len(value))
	if tomb {
		vlen = tombstoneFlag
	}
	buf := make([]byte, 8+len(key)+len(value))
	binary.LittleEndian.PutUint32(buf[:4], uint32(len(key)))
	binary.LittleEndian.PutUint32(buf[4:8], vlen)
	copy(buf[8:], key)
	copy(buf[8+len(key):], value)
	return buf
}

// decodeEntry 解 payload，返回 key、value 长度与墓碑标记。
// value 不单独返回：调用方拿 payload 尾部切片即可。
func decodeEntry(payload []byte) (key []byte, valLen int32, tomb bool, err error) {
	if len(payload) < 8 {
		return nil, 0, false, errors.New("条目头部残缺")
	}
	keyLen := binary.LittleEndian.Uint32(payload[:4])
	vlen := binary.LittleEndian.Uint32(payload[4:8])
	if vlen == tombstoneFlag {
		if 8+int(keyLen) > len(payload) {
			return nil, 0, false, errors.New("墓碑条目残缺")
		}
		return payload[8 : 8+keyLen], 0, true, nil
	}
	if 8+int(keyLen)+int(vlen) != len(payload) {
		return nil, 0, false, errors.New("条目长度与头部不符")
	}
	return payload[8 : 8+keyLen], int32(vlen), false, nil
}

// wrapApply 给逐段回调补上段号，让 apply 统一拿到 (seg, off) 定位。
func wrapApply(seg uint64, apply func(seg uint64, off int64, payload []byte, frameSize int) error) func(off int64, payload []byte, frameSize int) error {
	return func(off int64, payload []byte, frameSize int) error {
		return apply(seg, off, payload, frameSize)
	}
}

// AmpFactor 空间放大系数：磁盘占用 / 活数据。merge 前明显大于 1，merge 后 ≈ 1。
func (s Stats) AmpFactor() float64 {
	if s.LiveBytes == 0 {
		return 0
	}
	return float64(s.TotalBytes) / float64(s.LiveBytes)
}

// Keys 返回全部活 key 的快照（scrub / 遍历用）。
func (db *DB) Keys() []string {
	db.mu.RLock()
	keys := make([]string, 0, len(db.idx))
	for k := range db.idx {
		keys = append(keys, k)
	}
	db.mu.RUnlock()
	return keys
}
