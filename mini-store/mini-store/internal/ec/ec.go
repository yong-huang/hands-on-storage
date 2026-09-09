// Package ec —— mini-store 项目 9：Reed-Solomon 纠删码。
//
// EC(k, m)：把对象切成 k 个数据分片，算出 m 个校验分片——
//   - 空间开销 (k+m)/k（4+2 = 1.5 倍），对比 3 副本的 3 倍省一半；
//   - 任意 m 个分片丢失/损坏，都能用剩余分片**重建完整数据**。
//
// 这是 MinIO / HDFS-EC / Ceph EC pool 的数据可靠性底座。
// 本包封装 klauspost/reedsolomon，聚焦工程语义：分片就绪判断、
// 缺失重建（不重编码）、损坏检测（校验分片可验真伪）。
package ec

import (
	"fmt"

	"github.com/klauspost/reedsolomon"
)

// Coder 是一个 EC(k, m) 编解码器。k+m ≤ 256（RS 域上限）。
type Coder struct {
	k, m    int
	encoder reedsolomon.Encoder
}

// New 建 EC(k, m)。需要 k ≥ 1、m ≥ 1。
func New(k, m int) (*Coder, error) {
	enc, err := reedsolomon.New(k, m, reedsolomon.WithLeopardGF(true))
	if err != nil {
		return nil, fmt.Errorf("ec: 参数非法 (k=%d m=%d): %w", k, m, err)
	}
	return &Coder{k: k, m: m, encoder: enc}, nil
}

// K 数据分片数；M 校验分片数。
func (c *Coder) K() int { return c.k }
func (c *Coder) M() int { return c.m }

// Encode 编码：返回 k+m 个分片（等长，末片自动补零，长度 = ceil(n/k)）。
func (c *Coder) Encode(data []byte) ([][]byte, error) {
	shards, err := c.encoder.Split(data)
	if err != nil {
		return nil, fmt.Errorf("ec: 切分失败: %w", err)
	}
	if err := c.encoder.Encode(shards); err != nil {
		return nil, fmt.Errorf("ec: 编码失败: %w", err)
	}
	return shards, nil
}

// ShardSize 返回 Encode 产出的单片大小。
func (c *Coder) ShardSize(dataLen int) int {
	size := (dataLen + c.k - 1) / c.k
	if size == 0 {
		size = 1
	}
	return size
}

// Verify 校验全部分片真伪（任何一片被篡改都返回 false）。
func (c *Coder) Verify(shards [][]byte) bool {
	ok, err := c.encoder.Verify(shards)
	return ok && err == nil
}

// Reconstruct 重建：shards 里 nil 的位置会被原地补上。
// 任意 ≤ m 个分片缺失都能重建；超过 m 个则不可能（数据不可恢复）。
func (c *Coder) Reconstruct(shards [][]byte) error {
	if err := c.encoder.Reconstruct(shards); err != nil {
		return fmt.Errorf("ec: 重建失败（丢失分片 > m=%d？）: %w", c.m, err)
	}
	return nil
}

// Rebuild 从幸存分片重建原始数据（自动补零回原始长度）。
func (c *Coder) Rebuild(shards [][]byte, dataLen int) ([]byte, error) {
	if err := c.Reconstruct(shards); err != nil {
		return nil, err
	}
	out := make([]byte, 0, dataLen)
	for _, s := range shards[:c.k] {
		out = append(out, s...)
	}
	return out[:dataLen], nil
}

// SpaceEfficiency 空间效率：有效载荷 / 总存储。4+2 = 0.67，3 副本 = 0.33。
func (c *Coder) SpaceEfficiency() float64 { return float64(c.k) / float64(c.k+c.m) }

// RepairReadAmplification 修复读放大：恢复 1 个丢片需要读的分量。
// RS(k,m) 需要读任意 k 个幸存分片 = 完整数据量；3 副本只需读 1 个完整副本。
func (c *Coder) RepairReadAmplification() float64 { return float64(c.k) }
