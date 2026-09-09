// Package placement —— mini-store 项目 7：一致性哈希与数据放置。
//
// 问题：mod-N 哈希（hash(key) % nodeNum）在节点增减时会移动几乎全部
// key；一致性哈希把节点和 key 放到同一个哈希环上，key 顺时针找最近的
// 节点——增减节点只影响相邻弧段，迁移量 ≈ 1/N。
//
// 虚拟节点（vnode）：每个物理节点在环上放 vnodeReplicas 个虚影，
// 两个作用：① 结果更均匀（物理节点少时哈希采样噪声大）；
// ② 支持权重（权重 2 的节点放 2 倍虚影，承担 2 倍数据）。
//
// GetN 沿环取 N 个**不同物理节点**的 vnode——副本防同点的基础
// （项目 8 的多副本、项目 10 的集群都靠它决定摆放）。
package placement

import (
	"crypto/sha256"
	"encoding/binary"
	"sort"
	"strconv"
)

// Node 是环上的一个物理节点。
type Node struct {
	ID     string
	Weight int // 权重 ≥1：承担 Weight 倍的数据
}

type vnode struct {
	hash uint64
	node Node
}

// Ring 是一致性哈希环。并发安全由调用方保证（配置变更应在启动/管理面做）。
type Ring struct {
	vnodes []vnode // 按 hash 升序
	nodes  []Node  // 物理节点（去重）
}

// NewRing 建环：每个物理节点按权重展开 vnodeReplicas×Weight 个虚影。
func NewRing(nodes []Node, vnodeReplicas int) *Ring {
	if vnodeReplicas <= 0 {
		vnodeReplicas = 160
	}
	var vs []vnode
	for _, n := range nodes {
		w := n.Weight
		if w < 1 {
			w = 1
		}
		for i := 0; i < vnodeReplicas*w; i++ {
			vs = append(vs, vnode{hash: hashKey(n.ID + "#" + strconv.Itoa(i)), node: n})
		}
	}
	sort.Slice(vs, func(i, j int) bool { return vs[i].hash < vs[j].hash })
	return &Ring{vnodes: vs, nodes: append([]Node(nil), nodes...)}
}

func hashKey(s string) uint64 {
	sum := sha256.Sum256([]byte(s))
	return binary.BigEndian.Uint64(sum[:8])
}

// GetN 返回 key 应放置的 N 个不同物理节点（沿环顺时针，跳过已选节点）。
func (r *Ring) GetN(key string, n int) []string {
	if n <= 0 || len(r.vnodes) == 0 {
		return nil
	}
	h := hashKey(key)
	i := sort.Search(len(r.vnodes), func(i int) bool { return r.vnodes[i].hash >= h })
	chosen := make([]string, 0, n)
	seen := make(map[string]bool, n)
	for step := 0; step < len(r.vnodes) && len(chosen) < n; step++ {
		v := r.vnodes[(i+step)%len(r.vnodes)]
		if !seen[v.node.ID] {
			seen[v.node.ID] = true
			chosen = append(chosen, v.node.ID)
		}
	}
	return chosen
}

// Nodes 返回环上的物理节点 ID 列表。
func (r *Ring) Nodes() []string {
	out := make([]string, 0, len(r.nodes))
	for _, n := range r.nodes {
		out = append(out, n.ID)
	}
	return out
}

// TransferStats 是一次环变更的迁移统计：oldRing 上的 key 在 newRing 里
// 换了主人，就要搬一次。
type TransferStats struct {
	Moved      int            // 需要迁移的 key 数
	Total      int            // key 总数
	PerNewNode map[string]int // 各新节点接收的迁移量
}

// PlanTransfer 计算从 old 到 new 的迁移计划（keys 是全部 key 的样本）。
func PlanTransfer(old, new *Ring, keys []string) TransferStats {
	st := TransferStats{Total: len(keys), PerNewNode: map[string]int{}}
	for _, k := range keys {
		o := old.GetN(k, 1)
		n := new.GetN(k, 1)
		if len(o) != len(n) || o[0] != n[0] {
			st.Moved++
			if len(n) > 0 {
				st.PerNewNode[n[0]]++
			}
		}
	}
	return st
}
