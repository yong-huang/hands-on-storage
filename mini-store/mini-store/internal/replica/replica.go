// Package replica —— mini-store 项目 8：主备同步复制与读修复。
//
// 三副本（1 主 2 备）的最小完整实现，回答三个问题：
//
//  1. 写怎么走？—— client → primary：取三副本最大版本 +1，**同步**推给两个备，
//     可配确认数 W（默认 3=全部确认；备挂了按 WritePolicy 降级或报错）。
//  2. 读怎么走？—— 读其一（round-robin 分摊负载）。
//  3. 谁来兜底不一致？—— 读修复：读到旧值（或协调读）时，向版本落后的副本
//     回写最新值，让"读"顺便把集群治好。这是 Dynamo 式最终一致性的日常。
//
// 版本号单调递增：value 的新旧只看 version，不看时钟——
// 分布式系统里唯一可信的顺序是自己维护的计数器。
//
// 本包用内存存储，聚焦复制协议本身；落盘（bitcask）在项目 10 接入集群时合体。
package replica

import (
	"fmt"
	"sort"
	"sync"
)

// WritePolicy 决定备副本确认不足时的行为。
type WritePolicy int

const (
	PolicyAll    WritePolicy = iota // 默认：全部副本确认才算写成功
	PolicyQuorum                    // 多数派（2/3）确认即成功
)

// node 是一个副本：key → versioned value。
type node struct {
	mu     sync.RWMutex
	data   map[string]entry
	down   bool // 故障注入开关
	name   string
	reads  int // 观察用：被读次数
	writes int
}

type entry struct {
	version uint64
	value   []byte
	deleted bool // 墓碑：版本要传播，删除不能被旧副本"复活"
}

func (n *node) get(key string) (entry, bool) {
	n.mu.RLock()
	defer n.mu.RUnlock()
	n.reads++
	e, ok := n.data[key]
	return e, ok
}

// repairPut 读修复专用：同版本的可信覆盖（值来自多数派中验证过的好副本）。
func (n *node) repairPut(key string, e entry) {
	n.mu.Lock()
	defer n.mu.Unlock()
	n.data[key] = e
}

func (n *node) put(key string, e entry) {
	n.mu.Lock()
	defer n.mu.Unlock()
	n.writes++
	if cur, ok := n.data[key]; !ok || e.version > cur.version {
		// 各副本独立持有字节：物理隔离是副本的意义所在，
		// 共享底层数组会让一个副本的损坏传染全部
		e.value = append([]byte(nil), e.value...)
		n.data[key] = e
	}
}

func (n *node) maxVersion(key string) uint64 {
	n.mu.RLock()
	defer n.mu.RUnlock()
	return n.data[key].version
}

// Cluster 是一主多备的复制组。第一个节点为 primary。
type Cluster struct {
	mu     sync.RWMutex
	nodes  []*node
	policy WritePolicy
	rr     int // 读 round-robin 指针
}

// New 建 N 副本集群，names[0] 为 primary。
func New(policy WritePolicy, names ...string) (*Cluster, error) {
	if len(names) < 2 {
		return nil, fmt.Errorf("replica: 至少 2 个副本")
	}
	c := &Cluster{policy: policy}
	for _, name := range names {
		c.nodes = append(c.nodes, &node{name: name, data: map[string]entry{}})
	}
	return c, nil
}

// Put 同步复制写：版本 = 三副本最大版本 + 1。
// 返回实际确认的副本数。降级策略下 ≥quorum 即成功并触发修复路径补齐。
func (c *Cluster) Put(key string, value []byte) (version uint64, acked int, err error) {
	c.mu.RLock()
	primary, secondaries := c.nodes[0], c.nodes[1:]
	policy := c.policy
	c.mu.RUnlock()

	if primary.down {
		return 0, 0, fmt.Errorf("replica: primary %s 不可用（写拒绝）", primary.name)
	}

	// 版本号取"所有可达副本的最大版本 +1"：保证单调，不依赖时钟
	for _, n := range append([]*node{primary}, secondaries...) {
		if !n.down && n.maxVersion(key) >= version {
			version = n.maxVersion(key) + 1
		}
	}
	e := entry{version: version, value: append([]byte(nil), value...)}

	primary.put(key, e)
	acked = 1
	var stale []*node
	for _, s := range secondaries {
		if s.down {
			continue
		}
		s.put(key, e)
		acked++
	}
	quorum := len(c.nodes)/2 + 1
	switch {
	case acked == len(c.nodes):
		return version, acked, nil
	case policy == PolicyQuorum && acked >= quorum:
		return version, acked, nil // 降级写成功：未确认副本靠读修复追
	case policy == PolicyAll:
		// 严格策略下未全确认 → 明确报错（客户端决定重试或放弃），
		// 已写入的副本保留新版本——下次写会基于它继续，不会回退
		for _, s := range secondaries {
			if s.down {
				stale = append(stale, s)
			}
		}
		return version, acked, fmt.Errorf("replica: 仅 %d/%d 副本确认（不可用: %v）",
			acked, len(c.nodes), names(stale))
	default:
		return version, acked, fmt.Errorf("replica: 仅 %d/%d 副本确认", acked, len(c.nodes))
	}
}

// Get 读其一 + 读修复。返回值与版本。
// 修复逻辑：读到的副本版本落后于集群已知最大版本时，回写最新值。
func (c *Cluster) Get(key string) ([]byte, uint64, error) {
	return c.getWithRepair(key, false)
}

// GetQuorum 协调读：问全部副本取最大版本（更贵，但读到最新）。
func (c *Cluster) GetQuorum(key string) ([]byte, uint64, error) {
	return c.getWithRepair(key, true)
}

func (c *Cluster) getWithRepair(key string, coordinate bool) ([]byte, uint64, error) {
	c.mu.Lock()
	c.rr++
	start := c.rr
	nodes := append([]*node(nil), c.nodes...)
	c.mu.Unlock()

	// 从某个副本开始轮转读（负载分摊）；coordinate 时全问
	var best entry
	found := false
	for i := 0; i < len(nodes); i++ {
		n := nodes[(start+i)%len(nodes)]
		if n.down {
			continue
		}
		e, ok := n.get(key)
		if ok && (!found || e.version > best.version) {
			best, found = e, true
		}
		if !coordinate && found {
			break // 读其一：找到即返回，修复在下面做
		}
	}
	if !found {
		return nil, 0, fmt.Errorf("replica: key %q 不存在或全部副本不可用", key)
	}

	// 读修复：把最新版本回写给所有落后/缺失的副本
	for _, n := range nodes {
		if n.down {
			continue
		}
		if e, ok := n.get(key); !ok || e.version < best.version {
			n.put(key, best)
		}
	}
	if best.deleted {
		return nil, best.version, fmt.Errorf("replica: key %q 已删除", key)
	}
	return best.value, best.version, nil
}

// SetDown 手工注入节点故障（演练/测试用）。
func (c *Cluster) SetDown(name string, down bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	for _, n := range c.nodes {
		if n.name == name {
			n.down = down
		}
	}
}

// Versions 返回 key 在各副本的版本号（观察复制/修复状态）。
func (c *Cluster) Versions(key string) map[string]uint64 {
	out := map[string]uint64{}
	for _, n := range c.nodes {
		n.mu.RLock()
		out[n.name] = n.data[key].version
		n.mu.RUnlock()
	}
	return out
}

func names(ns []*node) []string {
	out := make([]string, 0, len(ns))
	for _, n := range ns {
		out = append(out, n.name)
	}
	sort.Strings(out)
	return out
}
