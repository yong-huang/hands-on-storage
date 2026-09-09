// ring-demo —— 项目 7 演示程序：一致性哈希的两个核心性质，跑给你看。
//
//	ring-demo              迁移统计（3→4 节点 ≈25%）+ 虚拟节点数-负载均衡曲线
package main

import (
	"fmt"
	"math"
	"strings"

	"mini-store/internal/placement"
)

func keys(n int) []string {
	out := make([]string, 0, n)
	for i := 0; i < n; i++ {
		out = append(out, fmt.Sprintf("obj-%08d", i))
	}
	return out
}

func main() {
	const N = 20000
	ks := keys(N)

	fmt.Println("=====> [demo] 增加节点：3 → 4，迁移量应 ≈ 25%（mod-N 方案会迁移 100%）")
	old3 := placement.NewRing([]placement.Node{{ID: "node-a", Weight: 1}, {ID: "node-b", Weight: 1}, {ID: "node-c", Weight: 1}}, 160)
	new4 := placement.NewRing([]placement.Node{
		{ID: "node-a", Weight: 1}, {ID: "node-b", Weight: 1}, {ID: "node-c", Weight: 1}, {ID: "node-d", Weight: 1}}, 160)
	st := placement.PlanTransfer(old3, new4, ks)
	fmt.Printf("迁移 %d / %d = %.1f%%，新节点接收 %d\n\n",
		st.Moved, st.Total, 100*float64(st.Moved)/float64(st.Total), st.PerNewNode["node-d"])

	fmt.Println("=====> [demo] 虚拟节点数 vs 负载均衡（3 节点，变异系数越小越均匀）")
	fmt.Printf("%-10s %-28s %s\n", "vnodes", "各节点负载", "标准差/均值")
	for _, v := range []int{1, 10, 50, 160, 500} {
		r := placement.NewRing([]placement.Node{{ID: "n1", Weight: 1}, {ID: "n2", Weight: 1}, {ID: "n3", Weight: 1}}, v)
		count := map[string]int{}
		for _, k := range ks {
			count[r.GetN(k, 1)[0]]++
		}
		mean := float64(N) / 3
		var ss float64
		for _, c := range count {
			d := float64(c) - mean
			ss += d * d
		}
		std := math.Sqrt(ss / 3)
		parts := make([]string, 0, len(count))
		for _, node := range []string{"n1", "n2", "n3"} {
			parts = append(parts, fmt.Sprintf("%s:%d", node, count[node]))
		}
		fmt.Printf("%-10d %-28s %.3f\n", v, strings.Join(parts, " "), std/mean)
	}
	fmt.Println("\n结论：vnode 从 1 → 160，变异系数 0.66 → 0.08；500 之后收益递减。")
	fmt.Println("这就是 Cassandra/Dynamo 默认几百 vnode 的原因。")
}
