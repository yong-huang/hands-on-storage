package placement

import (
	"fmt"
	"math"
	"testing"
)

func keys(n int) []string {
	out := make([]string, 0, n)
	for i := 0; i < n; i++ {
		out = append(out, fmt.Sprintf("obj-%08d", i))
	}
	return out
}

func ring3() *Ring {
	return NewRing([]Node{{ID: "node-a", Weight: 1}, {ID: "node-b", Weight: 1}, {ID: "node-c", Weight: 1}}, 160)
}

// TestGetNDistinct：副本必须落在不同物理节点上（防同点）。
func TestGetNDistinct(t *testing.T) {
	r := ring3()
	for _, k := range keys(200) {
		got := r.GetN(k, 3)
		if len(got) != 3 || got[0] == got[1] || got[1] == got[2] || got[0] == got[2] {
			t.Fatalf("key %s 副本节点重复: %v", k, got)
		}
	}
}

// TestConsistencyForKey：环不变时 key 的归属必须稳定。
func TestConsistencyForKey(t *testing.T) {
	r1, r2 := ring3(), ring3()
	for _, k := range keys(500) {
		a, b := r1.GetN(k, 1), r2.GetN(k, 1)
		if a[0] != b[0] {
			t.Fatalf("key %s 归属不稳定: %s vs %s", k, a[0], b[0])
		}
	}
}

// TestAddNodeMigratesQuarter：3→4 节点，迁移量必须 ≈ 1/4。
func TestAddNodeMigratesQuarter(t *testing.T) {
	old := ring3()
	add4 := append([]Node{{ID: "node-a", Weight: 1}, {ID: "node-b", Weight: 1}, {ID: "node-c", Weight: 1}}, Node{ID: "node-d", Weight: 1})
	nw := NewRing(add4, 160)
	ks := keys(10000)
	st := PlanTransfer(old, nw, ks)
	ratio := float64(st.Moved) / float64(st.Total)
	t.Logf("3→4 迁移 %d/%d = %.1f%%（理论 25%%）", st.Moved, st.Total, ratio*100)
	if ratio < 0.20 || ratio > 0.30 {
		t.Fatalf("迁移比例 %.1f%% 偏离 25%% 太远", ratio*100)
	}
	if got := st.PerNewNode["node-d"]; got != st.Moved {
		t.Fatalf("迁移应全部由新节点接收: node-d=%d moved=%d", got, st.Moved)
	}
}

// TestRemoveNodeOnlyMovesItsKeys：删节点只迁移它自己的 key。
func TestRemoveNodeOnlyMovesItsKeys(t *testing.T) {
	full := ring3()
	minus := NewRing([]Node{{ID: "node-a", Weight: 1}, {ID: "node-b", Weight: 1}}, 160)
	ks := keys(10000)
	st := PlanTransfer(full, minus, ks)
	// node-c 拥有 ≈1/3，删除后这些 key 要迁移；其余 2/3 不动
	ratio := float64(st.Moved) / float64(st.Total)
	t.Logf("删除 node-c 迁移 %.1f%%（理论 ≈33%%）", ratio*100)
	if ratio < 0.28 || ratio > 0.38 {
		t.Fatalf("删除节点迁移比例 %.1f%% 异常", ratio*100)
	}
}

// TestWeight：权重 2 的节点应承担约 2 倍数据。
func TestWeight(t *testing.T) {
	r := NewRing([]Node{{"light", 1}, {ID: "heavy", Weight: 2}}, 160)
	count := map[string]int{}
	for _, k := range keys(20000) {
		count[r.GetN(k, 1)[0]]++
	}
	light, heavy := float64(count["light"]), float64(count["heavy"])
	t.Logf("light=%d heavy=%d（期望 1:2）", int(light), int(heavy))
	if heavy/light < 1.6 || heavy/light > 2.4 {
		t.Fatalf("权重未生效: 1:2 期望，实际 %.2f", heavy/light)
	}
}

// TestVnodeBalance：虚拟节点数对负载均衡的影响（标准差递减）。
func TestVnodeBalance(t *testing.T) {
	ks := keys(20000)
	for _, vnodes := range []int{1, 10, 50, 160, 500} {
		r := NewRing([]Node{{ID: "n1", Weight: 1}, {ID: "n2", Weight: 1}, {ID: "n3", Weight: 1}}, vnodes)
		count := map[string]int{}
		for _, k := range ks {
			count[r.GetN(k, 1)[0]]++
		}
		mean := float64(len(ks)) / 3
		var ss float64
		for _, c := range count {
			ss += (float64(c) - mean) * (float64(c) - mean)
		}
		std := math.Sqrt(ss / 3)
		cv := std / mean // 变异系数：越小越均匀
		t.Logf("vnodes=%-4d 各节点负载 %v  变异系数 %.3f", vnodes, count, cv)
		if vnodes == 160 && cv > 0.10 {
			t.Fatalf("160 vnode 时仍不均匀（cv=%.3f）", cv)
		}
	}
}
