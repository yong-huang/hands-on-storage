package replica

import (
	"bytes"
	"fmt"
	"testing"
)

func readCluster(t *testing.T) (*Cluster, *ReadPath) {
	t.Helper()
	c, err := New(PolicyAll, "p", "s1", "s2")
	if err != nil {
		t.Fatal(err)
	}
	return c, NewReadPath(c)
}

var _ = bytes.MinRead

// TestReadPathBasics：写读全对，读放大 1.0（健康集群零浪费）。
func TestReadPathBasics(t *testing.T) {
	_, rp := readCluster(t)
	for i := 0; i < 100; i++ {
		if err := rp.Put(fmt.Sprintf("k-%03d", i), []byte(fmt.Sprintf("v-%03d", i))); err != nil {
			t.Fatal(err)
		}
	}
	for i := 0; i < 100; i++ {
		v, err := rp.Get(fmt.Sprintf("k-%03d", i))
		if err != nil || string(v) != fmt.Sprintf("v-%03d", i) {
			t.Fatalf("读 %d = (%s, %v)", i, v, err)
		}
	}
	amp := rp.ReadAmplification()
	t.Logf("读放大 %.2f（CRC %d 次 / 修复 %d 次）", amp, rp.CRCErrs, rp.Repairs)
	if amp > 1.01 {
		t.Fatalf("健康集群读放大应 ≈1: %.2f", amp)
	}
}

// TestCorruptReplicaAutoFailover：验收核心——手工砸坏一个副本的值
// （bit rot），读自动切到好副本返回正确数据，客户端无感；坏副本被顺手修复。
func TestCorruptReplicaAutoFailover(t *testing.T) {
	c, rp := readCluster(t)
	rp.Put("k", []byte("precious"))

	// 砸坏 s1 的值字节（CRC 封装内的数据位）
	s1 := c.nodes[1]
	s1.mu.Lock()
	raw := s1.data["k"].value
	raw[4] ^= 0xFF // 数据区第一字节翻转
	s1.mu.Unlock()

	// 轮询会扫到坏副本：多读几轮，客户端每一次都必须无感拿到正确数据
	for i := 0; i < 5; i++ {
		got, err := rp.Get("k")
		if err != nil || string(got) != "precious" {
			t.Fatalf("客户端应无感读到正确数据: (%s, %v)", got, err)
		}
	}
	t.Logf("CRC 失败 %d 次，自动换副本成功", rp.CRCErrs)
	if rp.CRCErrs == 0 {
		t.Fatal("应记录 CRC 失败")
	}
	// 读修复：s1 被好值覆盖，再次读回到它时数据已完好
	s1.mu.Lock()
	fixed := string(s1.data["k"].value[4:])
	s1.mu.Unlock()
	if fixed != "precious" {
		t.Fatalf("读修复未生效: %q", fixed)
	}
	if rp.ReadAmplification() > 1.5 {
		t.Fatalf("一次坏副本不应显著放大: %.2f", rp.ReadAmplification())
	}
}

// TestAllReplicasCorrupt：全部副本都坏时明确报错——绝不返回未校验的数据。
func TestAllReplicasCorrupt(t *testing.T) {
	c, rp := readCluster(t)
	rp.Put("k", []byte("v1"))
	for _, n := range c.nodes {
		n.mu.Lock()
		n.data["k"] = entry{version: n.data["k"].version, value: []byte("garbage-no-crc")}
		n.mu.Unlock()
	}
	if _, err := rp.Get("k"); err != ErrAllReplicasBad {
		t.Fatalf("应 ErrAllReplicasBad，得到 %v", err)
	}
}

// TestStaleEpochSkipped：副本上残留旧 epoch 的写，读侧跳过不采纳。
func TestStaleEpochSkipped(t *testing.T) {
	c, rp := readCluster(t)
	rp.Put("k", []byte("v1"))
	// 旧 leader 的残留：版本更低（旧 epoch 写）
	p := c.nodes[0]
	p.mu.Lock()
	p.data["old"] = entry{version: 1, value: seal([]byte("stale"))}
	p.mu.Unlock()
	// 新写把集群推到更高 epoch
	rp.Put("new", []byte("v2"))
	rp.ObserveEpoch(100)

	// 读 "old"：唯一副本的版本(1) < 已见 epoch(100) → 跳过 → 视为不存在
	if _, err := rp.Get("old"); err == nil {
		t.Fatal("旧 epoch 数据应被跳过")
	}
	_ = bytes.MinRead
}
