// read.go —— 项目 18：读路径与副本选择。
//
// 在实验 08 的复制协议之上回答三个读侧问题：
//
//  1. 读哪个副本？——轮询（负载分摊）+ 失败/损坏自动换下一个（客户端无感）；
//  2. 读到坏数据怎么办？——每个副本的值带 CRC32C，校验失败即视为该副本
//     "暂时不可用"，换下一个副本重试，并立即触发读修复把坏副本治好；
//  3. 防止读到旧 epoch 数据？——写命令携带 epoch（项目 14），读侧记录
//     已见最大 epoch，副本返回的版本若属于更旧 epoch 的写则跳过。
//
// 读放大统计：一次成功读平均尝试了几个副本——坏副本越多，这个数字越大，
// 它是副本健康的实时仪表盘（实验 27 会暴露成 Prometheus 指标）。
package replica

import (
	"fmt"
	"hash/crc32"
	"sync"
)

// ErrAllReplicasBad 全部副本的值都未通过校验。
var ErrAllReplicasBad = fmt.Errorf("replica: 所有副本的值都未通过校验")

var crcTable = crc32.MakeTable(crc32.Castagnoli)

// ReadPath 是带校验与选择的读路径，包着一个 Cluster。
type ReadPath struct {
	c        *Cluster
	mu       sync.Mutex
	rr       int    // 轮询指针
	rrStart  int    // 每个 key 空间的起点（简化：全局一个）
	maxEpoch uint64 // 已见最大写 epoch（防旧 epoch 数据）
	Attempts int    // 读放大统计：总尝试次数
	Success  int    // 成功读次数
	Repairs  int    // 触发的读修复次数
	CRCErrs  int    // CRC 失败次数
}

// NewReadPath 包一个集群。
func NewReadPath(c *Cluster) *ReadPath { return &ReadPath{c: c} }

// ObserveEpoch 观察到更大的 epoch（客户端从元数据/写路径获知）。
func (rp *ReadPath) ObserveEpoch(epoch uint64) {
	rp.mu.Lock()
	if epoch > rp.maxEpoch {
		rp.maxEpoch = epoch
	}
	rp.mu.Unlock()
}

// corrupt 的值包装：CRC 存在值的头部。
func seal(value []byte) []byte {
	out := make([]byte, 4+len(value))
	sum := crc32.Checksum(value, crcTable)
	out[0], out[1], out[2], out[3] = byte(sum), byte(sum>>8), byte(sum>>16), byte(sum>>24)
	copy(out[4:], value)
	return out
}

// unseal 校验并取值；坏返回 false。
func unseal(raw []byte) ([]byte, bool) {
	if len(raw) < 4 {
		return nil, false
	}
	want := uint32(raw[0]) | uint32(raw[1])<<8 | uint32(raw[2])<<16 | uint32(raw[3])<<24
	value := raw[4:]
	if crc32.Checksum(value, crcTable) != want {
		return nil, false
	}
	return value, true
}

// Put 经读路径写：值加 CRC 封装后走集群同步复制。
// 版本号同时充当写 epoch——每次成功写后调用方即可 ObserveEpoch。
func (rp *ReadPath) Put(key string, value []byte) error {
	_, _, err := rp.c.Put(key, seal(value))
	return err
}

// Get 智能读：从轮询起点尝试各存活副本——
// CRC 失败换下一个（客户端无感），旧 epoch 的值跳过，最后读修复。
func (rp *ReadPath) Get(key string) ([]byte, error) {
	rp.c.mu.RLock()
	nodes := append([]*node(nil), rp.c.nodes...)
	rp.c.mu.RUnlock()

	rp.mu.Lock()
	start := rp.rr
	rp.rr++
	rp.mu.Unlock()

	var best struct {
		version uint64
		value   []byte
	}
	found := false
	tried := 0
	var badCRC []*node // 本次读实际碰到的坏副本（只修碰到的，其余交给反熵）

	for i := 0; i < len(nodes); i++ {
		n := nodes[(start+i)%len(nodes)]
		if n.down {
			continue
		}
		e, ok := n.get(key)
		if !ok {
			continue
		}
		tried++
		rp.mu.Lock()
		rp.Attempts++
		if e.version > rp.maxEpoch {
			rp.maxEpoch = e.version // 版本号同时充当本集群的写 epoch
		}
		max := rp.maxEpoch
		rp.mu.Unlock()
		if e.version < max {
			continue // 旧 epoch 的数据：跳过（防旧 leader 的残留写）
		}
		value, ok := unseal(e.value)
		if !ok {
			rp.mu.Lock()
			rp.CRCErrs++
			rp.mu.Unlock()
			badCRC = append(badCRC, n)
			continue // 坏值：换下一个副本（客户端无感）
		}
		if !found || e.version > best.version {
			best.version, best.value, found = e.version, value, true
		}
		break // 读其一：拿到好值就走（修复在下方统一做）
	}
	if !found {
		if tried > 0 {
			rp.mu.Lock()
			rp.Repairs++
			rp.mu.Unlock()
		}
		return nil, ErrAllReplicasBad
	}

	// 读修复：只修本次读实际碰到的坏副本——
	// 每次读都全量扫描修复是 O(N) 的隐藏成本，未碰到的缺口由后台反熵兜底
	good := entry{version: best.version, value: seal(best.value)}
	for _, n := range badCRC {
		n.repairPut(key, good)
		rp.mu.Lock()
		rp.Repairs++
		rp.mu.Unlock()
	}
	rp.mu.Lock()
	rp.Success++
	rp.mu.Unlock()
	return best.value, nil
}

// Stats 读放大观察。
type ReadStats struct {
	Attempts int // 副本尝试总数
	Success  int // 成功读次数
	CRCErrs  int // 校验失败数
	Repairs  int // 读修复次数
}

// ReadAmplification 平均每次成功读尝试了几个副本（1.0 = 零浪费）。
func (rp *ReadPath) ReadAmplification() float64 {
	rp.mu.Lock()
	defer rp.mu.Unlock()
	if rp.Success == 0 {
		return 0
	}
	return float64(rp.Attempts) / float64(rp.Success)
}
