// Package cluster —— mini-store 项目 16：ChunkServer 身份、心跳与成员视图。
//
// 注册表是元数据侧的**软状态**：节点重启后重新注册即可，不需要持久化
// （持久的是元数据命令日志，见实验 11/12）。这正是 GFS master 的做法：
// chunkserver 的生死由心跳维持，master 重启后靠 chunkserver 重新注册
// 重建成员视图。
//
//	Register(id, addr)  注册/重新注册（State → Up）
//	Heartbeat(id, stat) 续命并上报磁盘用量与条目摘要
//	Sweep(now)          扫描超时：超过 HeartbeatTimeout 没心跳 → Down
//	Members()           成员视图（含状态与最近上报）
//
// 心跳由节点侧的 Agent 周期发起（HTTP POST /heartbeat），带重试：
// 一次失败不算死（网络抖动容忍），连续超时才被 Sweep 判 Down。
package cluster

import (
	"fmt"
	"sort"
	"sync"
	"time"
)

// State 成员状态（项目 21 会扩展为 Up/Suspect/Down/Draining）。
type State string

const (
	StateUp   State = "Up"
	StateDown State = "Down"
)

// NodeInfo 成员视图里的一条记录。
type NodeInfo struct {
	ID       string    `json:"id"`
	Addr     string    `json:"addr"`
	State    State     `json:"state"`
	LastSeen time.Time `json:"last_seen"`
	Entries  int       `json:"entries"` // 最近上报：本地条目数
	Bytes    int64     `json:"bytes"`   // 最近上报：本地字节数
	DownAt   time.Time `json:"down_at,omitempty"`
}

// Registry 成员注册表。now 可注入（测试超时场景）。
type Registry struct {
	mu           sync.RWMutex
	nodes        map[string]*NodeInfo
	now          func() time.Time
	timeout      time.Duration // 超过 → Down
	suspectAfter time.Duration // 超过 → Suspect（抖动缓冲）
	hooks        []func(Event)
	regCount     int
}

// NewRegistry 建注册表：timeout 为 Down 阈值，Suspect 阈值取其 1/3。
func NewRegistry(timeout time.Duration) *Registry {
	return &Registry{nodes: map[string]*NodeInfo{}, now: time.Now,
		timeout: timeout, suspectAfter: timeout / 3}
}

// SetSuspectAfter 覆盖 Suspect 阈值（测试/调优）。
func (r *Registry) SetSuspectAfter(d time.Duration) { r.suspectAfter = d }

// SetNow 注入时钟。
func (r *Registry) SetNow(f func() time.Time) { r.now = f }

// Register 注册（或重新注册）一个节点。
func (r *Registry) Register(id, addr string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.regCount++
	if n, ok := r.nodes[id]; ok {
		n.Addr, n.State, n.LastSeen, n.DownAt = addr, StateUp, r.now(), time.Time{}
		return
	}
	r.nodes[id] = &NodeInfo{ID: id, Addr: addr, State: StateUp, LastSeen: r.now()}
}

// Heartbeat 心跳：刷新 LastSeen 并更新上报数据。
// 身份规则：未注册的节点报错；**Down 的节点也不能靠迟到心跳复活**——
// 分区恢复后的幽灵心跳必须走重新注册（重新自证身份）。
func (r *Registry) Heartbeat(id string, entries int, bytes int64) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	n, ok := r.nodes[id]
	if !ok {
		return fmt.Errorf("cluster: 未注册的节点 %q", id)
	}
	if n.State == StateDown {
		return fmt.Errorf("cluster: 节点 %s 已 Down，迟到心跳不予复活（请重新注册）", id)
	}
	n.LastSeen = r.now()
	n.Entries, n.Bytes = entries, bytes
	if n.State == StateSuspect {
		r.setState(n, StateUp, "心跳恢复")
	}
	return nil
}

// Sweep 扫描超时，返回本轮被标记为 Down 的节点 id。
// 状态机：Up --(超 suspectAfter)--> Suspect --(超 timeout)--> Down。
// Draining 的节点靠心跳维持，不会被 Sweep 判死（排水是主动行为）。
func (r *Registry) Sweep() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	var downed []string
	now := r.now()
	for _, n := range r.nodes {
		late := now.Sub(n.LastSeen)
		switch n.State {
		case StateUp:
			if late > r.timeout {
				r.setState(n, StateDown, "心跳超时")
				downed = append(downed, n.ID)
			} else if late > r.suspectAfter {
				r.setState(n, StateSuspect, "错过部分心跳（抖动缓冲）")
			}
		case StateSuspect:
			if late > r.timeout {
				r.setState(n, StateDown, "存疑持续超时")
				downed = append(downed, n.ID)
			}
		}
	}
	return downed
}

// Members 成员视图（按 id 排序，Sweep 后快照）。
func (r *Registry) Members() []NodeInfo {
	r.Sweep()
	r.mu.RLock()
	defer r.mu.RUnlock()
	out := make([]NodeInfo, 0, len(r.nodes))
	for _, n := range r.nodes {
		out = append(out, *n)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

// Get 单个成员（Sweep 后）。
func (r *Registry) Get(id string) (NodeInfo, bool) {
	r.Sweep()
	r.mu.RLock()
	defer r.mu.RUnlock()
	n, ok := r.nodes[id]
	if !ok {
		return NodeInfo{}, false
	}
	return *n, true
}

// UpCount 存活节点数。
func (r *Registry) UpCount() int {
	r.Sweep()
	r.mu.RLock()
	defer r.mu.RUnlock()
	c := 0
	for _, n := range r.nodes {
		if n.State == StateUp {
			c++
		}
	}
	return c
}
