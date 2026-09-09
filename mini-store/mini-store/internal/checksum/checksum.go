// Package checksum —— mini-store 项目 6：块级校验与 Scrub。
//
// bitcask 底层的 WAL 帧校验（实验 02/03）保护的是"存储里的记录"；
// 本包提供的是第二层、也是更高一层的**端到端**校验：
//
//   - 对象按 4KiB 切块，每块存一份 CRC32C（Manifest）；
//   - Manifest 与数据**分开存放**（meta:<key> 条目），数据在节点间
//     搬运（副本补齐、EC 重建）时校验能力跟着对象走；
//   - Scrub 周期性全量核对，能精确报告"哪个 key 的第几块坏了"——
//     这是存储层帧 CRC 做不到的（它只在读到的瞬间报错，不定位清单）。
//
// 两层各司其职：帧 CRC 拦"读到的这条记录坏没坏"，块 Manifest 答
// "整个对象完不完整、坏在哪"。
package checksum

import (
	"encoding/binary"
	"errors"
	"fmt"
	"hash/crc32"
	"strings"

	"mini-store/internal/bitcask"
)

const DefaultBlockSize = 4 << 10 // 4KiB：与真实系统（GFS chunk / MinIO 分片）同量级

// ErrCorrupted 数据未通过块校验；ErrNoManifest 有数据但清单丢失。
var ErrCorrupted = errors.New("数据损坏")
var ErrNoManifest = errors.New("校验清单丢失")

var crcTable = crc32.MakeTable(crc32.Castagnoli)

// Manifest 是一个对象的块级校验清单。
type Manifest struct {
	Key       string   `json:"key"`
	Size      int64    `json:"size"`
	BlockSize int      `json:"block_size"`
	CRCs      []uint32 `json:"crcs"` // 第 i 块的 CRC32C
}

// NewManifest 对数据切块并逐块计算 CRC32C。
func NewManifest(key string, data []byte, blockSize int) Manifest {
	if blockSize <= 0 {
		blockSize = DefaultBlockSize
	}
	m := Manifest{Key: key, Size: int64(len(data)), BlockSize: blockSize,
		CRCs: make([]uint32, 0, (len(data)+blockSize-1)/blockSize)}
	for off := 0; off < len(data); off += blockSize {
		end := off + blockSize
		if end > len(data) {
			end = len(data)
		}
		m.CRCs = append(m.CRCs, crc32.Checksum(data[off:end], crcTable))
	}
	return m
}

// Verify 逐块核对，返回坏块的块号列表（空 = 完好）。
func (m Manifest) Verify(data []byte) []int {
	if int64(len(data)) != m.Size {
		return []int{-1} // 长度都不对：整体损坏
	}
	var bad []int
	for i, off := 0, 0; off < len(data); i, off = i+1, off+m.BlockSize {
		end := off + m.BlockSize
		if end > len(data) {
			end = len(data)
		}
		if crc32.Checksum(data[off:end], crcTable) != m.CRCs[i] {
			bad = append(bad, i)
		}
	}
	return bad
}

// Issue 是 Scrub 扫出的一条损坏记录。
type Issue struct {
	Key    string // 坏了的 key
	Detail string // 损坏描述（坏块号 / 读失败原因）
}

func (i Issue) String() string { return fmt.Sprintf("%s: %s", i.Key, i.Detail) }

// ProtectedStore 在 bitcask 之上加端到端校验：
// 数据存 key，Manifest 存 "meta:"+key。
type ProtectedStore struct {
	db        *bitcask.DB
	BlockSize int
}

func New(db *bitcask.DB) *ProtectedStore {
	return &ProtectedStore{db: db, BlockSize: DefaultBlockSize}
}

// Put 写对象 + Manifest。二者是两条独立记录：坏一个不代表坏另一个。
func (s *ProtectedStore) Put(key string, value []byte) error {
	if err := s.db.Put(key, value); err != nil {
		return err
	}
	m := NewManifest(key, value, s.BlockSize)
	return s.db.Put(metaKey(key), encodeManifest(m))
}

// Get 读对象并逐块校验。损坏时返回 ErrCorrupted（含坏块号）。
func (s *ProtectedStore) Get(key string) ([]byte, error) {
	value, err := s.db.Get(key)
	if err != nil {
		return nil, err
	}
	raw, err := s.db.Get(metaKey(key))
	if errors.Is(err, bitcask.ErrNotFound) {
		return value, fmt.Errorf("checksum: %w（Manifest 丢失，数据无法背书）", ErrNoManifest)
	}
	if err != nil {
		return value, fmt.Errorf("checksum: Manifest 读取失败: %w", err)
	}
	m, err := decodeManifest(raw)
	if err != nil {
		return value, fmt.Errorf("checksum: Manifest 解析失败: %w", err)
	}
	if bad := m.Verify(value); len(bad) > 0 {
		return value, fmt.Errorf("checksum: %w key=%s 坏块=%v", ErrCorrupted, key, bad)
	}
	return value, nil
}

// Scrub 全量核对：逐 key 读回 + 块校验，返回损坏清单。
// 离线/后台均可跑（只读操作）；这就是生产存储"数据巡检"的原型。
func (s *ProtectedStore) Scrub() ([]Issue, error) {
	var issues []Issue
	for _, key := range s.db.Keys() {
		if strings.HasPrefix(key, "meta:") {
			continue // 内部校验清单不是巡检对象
		}
		if _, err := s.Get(key); err != nil {
			issues = append(issues, Issue{Key: key, Detail: err.Error()})
		}
	}
	return issues, nil
}

func metaKey(key string) string { return "meta:" + key }

var magic = [4]byte{'M', 'A', 'N', '1'}

// encodeManifest: magic | keyLen u32 | key | size i64 | blockSize i32 | n u32 | n×crc u32
func encodeManifest(m Manifest) []byte {
	n := len(m.CRCs)
	buf := make([]byte, 4+4+len(m.Key)+8+4+4+n*4)
	off := 0
	copy(buf, magic[:])
	off = 4
	binary.LittleEndian.PutUint32(buf[off:], uint32(len(m.Key)))
	off += 4
	copy(buf[off:], m.Key)
	off += len(m.Key)
	binary.LittleEndian.PutUint64(buf[off:], uint64(m.Size))
	off += 8
	binary.LittleEndian.PutUint32(buf[off:], uint32(m.BlockSize))
	off += 4
	binary.LittleEndian.PutUint32(buf[off:], uint32(n))
	off += 4
	for _, c := range m.CRCs {
		binary.LittleEndian.PutUint32(buf[off:], c)
		off += 4
	}
	return buf
}

func decodeManifest(raw []byte) (Manifest, error) {
	if len(raw) < 20 || string(raw[:4]) != string(magic[:]) {
		return Manifest{}, fmt.Errorf("manifest 头非法")
	}
	keyLen := int(binary.LittleEndian.Uint32(raw[4:]))
	if 8+keyLen+16 > len(raw) {
		return Manifest{}, fmt.Errorf("manifest 长度越界")
	}
	m := Manifest{Key: string(raw[8 : 8+keyLen])}
	off := 8 + keyLen
	m.Size = int64(binary.LittleEndian.Uint64(raw[off:]))
	off += 8
	m.BlockSize = int(binary.LittleEndian.Uint32(raw[off:]))
	off += 4
	n := int(binary.LittleEndian.Uint32(raw[off:]))
	off += 4
	if off+n*4 != len(raw) {
		return Manifest{}, fmt.Errorf("manifest CRC 数不符")
	}
	m.CRCs = make([]uint32, n)
	for i := 0; i < n; i++ {
		m.CRCs[i] = binary.LittleEndian.Uint32(raw[off+i*4:])
	}
	return m, nil
}
