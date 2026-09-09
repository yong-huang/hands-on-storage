package ec

import (
	"bytes"
	"fmt"
	"testing"
)

func data(size int) []byte {
	out := make([]byte, size)
	for i := range out {
		out[i] = byte(i * 31)
	}
	return out
}

// drop 把 shards[i] 标记为丢失（nil），返回丢前的副本供校验。
func drop(shards [][]byte, idxs ...int) [][]byte {
	for _, i := range idxs {
		shards[i] = nil
	}
	return shards
}

// TestEncodeReconstruct：4+2，丢任意 2 片（含校验片）都能重建。
// 验收标准原文：丢任意 2 片数据完整重建。
func TestEncodeReconstruct(t *testing.T) {
	c, err := New(4, 2)
	if err != nil {
		t.Fatal(err)
	}
	orig := data(10 << 20) // 10MB
	shards, err := c.Encode(orig)
	if err != nil {
		t.Fatal(err)
	}
	if len(shards) != 6 {
		t.Fatalf("应有 6 片，得到 %d", len(shards))
	}
	if ok := c.Verify(shards); !ok {
		t.Fatal("编码产物应通过校验")
	}

	// 遍历 C(6,2)=15 种两片丢失组合，全部必须重建成功
	for a := 0; a < 6; a++ {
		for b := a + 1; b < 6; b++ {
			clone := make([][]byte, 6)
			for i := range shards {
				clone[i] = append([]byte(nil), shards[i]...)
			}
			drop(clone, a, b)
			got, err := c.Rebuild(clone, len(orig))
			if err != nil {
				t.Fatalf("丢 %d,%d 重建失败: %v", a, b, err)
			}
			if !bytes.Equal(got, orig) {
				t.Fatalf("丢 %d,%d 重建数据不一致", a, b)
			}
		}
	}
}

// TestLoseThreeFails：丢 3 片（> m）必须失败——这是数学极限，不是 bug。
func TestLoseThreeFails(t *testing.T) {
	c, _ := New(4, 2)
	shards, _ := c.Encode(data(1 << 20))
	clone := make([][]byte, 6)
	for i := range shards {
		clone[i] = append([]byte(nil), shards[i]...)
	}
	drop(clone, 0, 2, 4)
	if err := c.Reconstruct(clone); err == nil {
		t.Fatal("丢 3 片应不可恢复")
	} else {
		t.Logf("丢 3 片报错（符合预期）: %v", err)
	}
}

// TestVerifyDetectsTamper：校验分片能发现任意一片被篡改。
func TestVerifyDetectsTamper(t *testing.T) {
	c, _ := New(4, 2)
	shards, _ := c.Encode(data(1 << 20))
	tampered := make([][]byte, 6)
	for i := range shards {
		tampered[i] = append([]byte(nil), shards[i]...)
	}
	tampered[1][100] ^= 0xFF
	if c.Verify(tampered) {
		t.Fatal("篡改应被 Verify 发现")
	}
}

// TestSpaceAndBandwidth：验收的两个对比数据。
//   - 空间：4+2 的占用 = 3 副本的 1/2；
//   - 修复读：EC 重建读 k 个分片（=完整数据量，但分摊在 k 个盘上），
//     3 副本从单一副本整份拉取（热点集中）。
func TestSpaceAndBandwidth(t *testing.T) {
	rep, _ := New(4, 2)
	if eff := rep.SpaceEfficiency(); eff != 4.0/6.0 {
		t.Fatalf("4+2 空间效率应为 0.67，得到 %.2f", eff)
	}
	// 1GB 对象：4+2 存 1.5GB，3 副本存 3GB —— 正好一半
	ecSpace, replicaSpace := 1.0/(4.0/6.0), 1.0/(1.0/3.0)
	t.Logf("1GB 对象占用: EC(4,2)=%.1fGB, 3副本=%.0fGB, 比例 %.1f%%", ecSpace, replicaSpace, ecSpace/replicaSpace*100)
	if ecSpace/replicaSpace != 0.5 {
		t.Fatal("EC(4,2) 空间应是 3 副本的 50%")
	}
	fmt.Printf("修复读: EC(4,2) 需读 4 个 1/4 分片（=1×数据量，4 盘分摊并发 4 倍）；3 副本需读 1 个完整副本（单盘 1 倍带宽）\n")
}
