package pipeline

import (
	"bytes"
	"fmt"
	"testing"
	"time"
)

func data(size int) []byte {
	out := make([]byte, size)
	for i := range out {
		out[i] = byte(i * 31)
	}
	return out
}

// TestPipelineCorrectness：流水线写 3 副本，数据与版本全一致。
func TestPipelineCorrectness(t *testing.T) {
	c := NewChain(3, PolicyAll)
	orig := data(1 << 20)
	res, err := c.WritePipeline("obj", orig, 256<<10)
	if err != nil {
		t.Fatal(err)
	}
	if res.Version != 1 || len(res.Acked) != 3 {
		t.Fatalf("res = %+v", res)
	}
	for i := range c.Nodes {
		got, err := c.Read("obj", len(orig))
		if err != nil || !bytes.Equal(got, orig) {
			t.Fatalf("副本 %d 数据不一致: %v", i, err)
		}
		if v := c.Versions("obj")[fmt.Sprintf("node%d", i+1)]; v != 1 {
			t.Fatalf("副本 %d 版本 %d ≠ 1", i, v)
		}
	}
}

// TestPipelineBeatsSerial：验收核心——同负载下流水线吞吐高于串行。
// 大 chunk + 模拟传输延迟（节点内 sleep 比例于数据量），流水线把三跳重叠。
func TestPipelineBeatsSerial(t *testing.T) {
	c1 := NewChain(3, PolicyAll)
	c2 := NewChain(3, PolicyAll)
	c1.HopDelay = 30 * time.Millisecond // 每跳每 MB 30ms（模拟 ~260Mbps 链路）
	c2.HopDelay = 30 * time.Millisecond
	const total = 16 << 20 // 16MB
	const chunk = 1 << 20
	orig := data(total)

	serialStart := time.Now()
	if _, err := c1.WriteSerial("obj", orig, chunk); err != nil {
		t.Fatal(err)
	}
	serial := time.Since(serialStart)

	pipeStart := time.Now()
	if _, err := c2.WritePipeline("obj", orig, chunk); err != nil {
		t.Fatal(err)
	}
	pipeline := time.Since(pipeStart)

	t.Logf("串行 %v vs 流水线 %v（加速 %.2fx，各写 %dMB×3 副本）",
		serial.Round(time.Microsecond), pipeline.Round(time.Microsecond),
		float64(serial)/float64(pipeline), total>>20)
	if pipeline >= serial {
		t.Fatalf("流水线应快于串行: %v vs %v", pipeline, serial)
	}
}

// TestKillSecondaryMidWrite：链中 secondary 中途死亡——
// PolicyAll 下明确报错、不产生"客户端以为成功"的半写；已写副本带新版本。
func TestKillSecondaryMidWrite(t *testing.T) {
	c := NewChain(3, PolicyAll)
	c.SetFailAfter(1, 1) // node2（secondary）写完 1 个 chunk 后死亡

	_, err := c.WritePipeline("obj", data(4<<20), 1<<20)
	if err == nil {
		t.Fatal("secondary 死亡时 PolicyAll 必须报错")
	}
	t.Logf("报错（符合预期）: %v", err)
	// 版本已推进：下次写在其上继续，不回退
	if vs := c.Versions("obj"); vs["node1"] == 0 {
		t.Fatal("primary 已写的 chunk 应带新版本")
	}
}

// TestQuorumDegradedOnFailure：quorum 策略下链断开 → 降级成功但标记 Degraded。
func TestQuorumDegradedOnFailure(t *testing.T) {
	c := NewChain(3, PolicyQuorum)
	c.SetFailAfter(1, 1) // 链中段 node2 死亡 → 链尾被饿死，只有 primary 完整
	res, err := c.WritePipeline("obj", data(2<<20), 1<<20)
	// 1 个完整副本 < 多数派(2) → 必须报错
	if err == nil {
		t.Fatalf("1/3 副本不应算降级成功: %+v", res)
	}
	// 让链尾 node3 死亡 → primary+node2 = 2/3 多数派 → 降级成功
	c3 := NewChain(3, PolicyQuorum)
	c3.Nodes[2].failAfter = 0
	res2, err2 := c3.WritePipeline("obj", data(2<<20), 2<<20)
	if err2 != nil {
		t.Fatalf("2/3 完整应降级成功: %v", err2)
	}
	if !res2.Degraded {
		t.Fatal("降级成功必须标记 Degraded")
	}
}

// TestVersionMonotonicAfterFailure：失败的写推进了版本，后续写继续单调。
func TestVersionMonotonicAfterFailure(t *testing.T) {
	c := NewChain(3, PolicyAll)
	c.SetFailAfter(1, 0) // primary 直接死？不——node1 是 primary，改为死 secondary
	c.Nodes[1].failAfter = -1
	c.SetFailAfter(2, 0)
	r1, err1 := c.WritePipeline("k", data(1<<20), 1<<20)
	if err1 == nil {
		t.Fatal("预期失败")
	}
	if r1.Version != 1 {
		t.Fatalf("失败写的版本应已分配: %d", r1.Version)
	}
	// 修复链路再写
	c.Nodes[2].failAfter = -1
	r2, err := c.WritePipeline("k", data(1<<20), 1<<20)
	if err != nil || r2.Version != 2 {
		t.Fatalf("恢复后版本应 = 2: %d %v", r2.Version, err)
	}
}
