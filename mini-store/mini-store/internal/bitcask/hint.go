// hint 文件——bitcask 恢复加速器（Riak bitcask 论文的原始设计）。
//
// 问题：重启要重建内存索引，朴素做法是全量扫描所有数据文件，
// 10 万 key 也得读几百 MB。hint 文件把"每个活 key 的位置"单独存成
// 一份极小的清单（不含 value），重启时只读 hint 就能建好索引。
//
//   - 数据段 seg-000007.wal 对应 hint 文件 seg-000007.hint；
//   - hint 只为"定稿"的段写——追加中的段随时在长，hint 会立刻过期；
//   - hint 损坏（写一半）就整体放弃、退回全扫该段：宁可慢，不可错。
//
// hint 条目复用 WAL 帧格式（len+payload+CRC32C），payload：
//
//	keyLen uint32 | key | segID uint64 | offset int64 | frameSz int32 | valLen int32
package bitcask

import (
	"encoding/binary"
	"fmt"
	"os"
	"path/filepath"

	"mini-store/internal/wal"
)

type hintEntry struct {
	key     string
	pos     wal.Position
	frameSz int32
	valLen  int32
}

func hintFileName(dir string, seg uint64) string {
	return filepath.Join(dir, fmt.Sprintf("seg-%06d.hint", seg))
}

// writeHints 给所有缺 hint 的定稿段补写 hint。
// bitcask.Close（收尾定稿）与 Merge（合并产物）都会调用。
func (db *DB) writeHints() error {
	db.mu.RLock()
	bySeg := map[uint64][]hintEntry{} // 按段分组，一个段一个 hint 文件
	for k, e := range db.idx {
		bySeg[e.pos.Segment] = append(bySeg[e.pos.Segment], hintEntry{
			key: k, pos: e.pos, frameSz: e.frameSz, valLen: e.valLen,
		})
	}
	db.mu.RUnlock()

	for _, seg := range db.log.FinalizedSegments() {
		entries := bySeg[seg]
		if len(entries) == 0 {
			continue // 该段没有活记录：无可写（死字节等 Merge 清算）
		}
		if err := writeOneHint(db.dir, seg, entries); err != nil {
			return err
		}
	}
	return nil
}

func writeOneHint(dir string, seg uint64, entries []hintEntry) error {
	f, err := os.OpenFile(hintFileName(dir, seg), os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	defer f.Close()
	for _, e := range entries {
		payload := make([]byte, 4+len(e.key)+24)
		binary.LittleEndian.PutUint32(payload[:4], uint32(len(e.key)))
		copy(payload[4:], e.key)
		off := 4 + len(e.key)
		binary.LittleEndian.PutUint64(payload[off:], e.pos.Segment)
		binary.LittleEndian.PutUint64(payload[off+8:], uint64(e.pos.Offset))
		binary.LittleEndian.PutUint32(payload[off+16:], uint32(e.frameSz))
		binary.LittleEndian.PutUint32(payload[off+20:], uint32(e.valLen))
		if _, err := f.Write(wal.EncodeRecord(payload)); err != nil {
			return err
		}
	}
	return f.Sync()
}

// loadHint 从 hint 文件读出该段全部活记录的位置。
// 文件不存在、格式不对或写了一半都返回 ok=false，调用方退回全扫。
func loadHint(dir string, seg uint64) (entries []hintEntry, ok bool) {
	raw, err := os.ReadFile(hintFileName(dir, seg))
	if err != nil {
		return nil, false
	}
	for len(raw) > 0 {
		if len(raw) < 8 {
			return nil, false // 残缺的帧头
		}
		frameLen := int(binary.LittleEndian.Uint32(raw[:4])) + 8
		if frameLen > len(raw) {
			return nil, false // 残缺的帧尾（写一半的 hint）
		}
		payload, err := wal.DecodeRecord(raw[:frameLen])
		if err != nil {
			return nil, false // 坏 hint：整体放弃，全扫兜底
		}
		e, herr := decodeHint(payload)
		if herr != nil {
			return nil, false
		}
		entries = append(entries, e)
		raw = raw[frameLen:]
	}
	return entries, true
}

func decodeHint(payload []byte) (hintEntry, error) {
	if len(payload) < 4 {
		return hintEntry{}, os.ErrInvalid
	}
	keyLen := int(binary.LittleEndian.Uint32(payload[:4]))
	if 4+keyLen+24 > len(payload) {
		return hintEntry{}, os.ErrInvalid
	}
	off := 4 + keyLen
	return hintEntry{
		key:     string(payload[4 : 4+keyLen]),
		pos:     wal.Position{Segment: binary.LittleEndian.Uint64(payload[off:]), Offset: int64(binary.LittleEndian.Uint64(payload[off+8:]))},
		frameSz: int32(binary.LittleEndian.Uint32(payload[off+16:])),
		valLen:  int32(binary.LittleEndian.Uint32(payload[off+20:])),
	}, nil
}
