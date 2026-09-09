// 状态机 —— 项目 21：故障检测的精细状态机（升级实验 16 的 Up/Down 两态）。
//
// 两态的心跳检测有个致命问题：一次心跳失败就 Down，GC 停顿 2 秒就会引发
// 数据迁移。引入 Suspect（存疑）中间态：
//
//	Up ──错过 suspectAfter──→ Suspect ──错过 timeout──→ Down
//	 ↑                          │
//	 └───── 心跳恢复 ───────────┘
//
//	任意态 ──运维发起──→ Draining（排水中：不再接新数据，心跳维持）
//
// 状态转移广播为事件（Event），补齐器/再平衡/告警订阅它而不是轮询。
//
// 关键正确性规则：**Down 的节点不能被迟到的心跳复活**——它必须重新注册。
// 否则分区恢复后，分区一侧的"幽灵"节点会带着过期认知重新入环。
package cluster

import (
	"fmt"
	"time"
)

// 扩展状态集合。
const (
	StateSuspect  State = "Suspect"
	StateDraining State = "Draining"
)

// Event 一次状态转移。
type Event struct {
	NodeID string
	From   State
	To     State
	At     time.Time
	Reason string
}

func (e Event) String() string {
	return fmt.Sprintf("%s: %s → %s (%s)", e.NodeID, e.From, e.To, e.Reason)
}

// OnTransition 订阅状态转移事件（补齐器/告警用）。并发安全。
func (r *Registry) OnTransition(fn func(Event)) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.hooks = append(r.hooks, fn)
}

func (r *Registry) emit(e Event) {
	for _, fn := range r.hooks {
		fn(e)
	}
}

// setState 仅在持锁状态下调用：改状态并发事件。
func (r *Registry) setState(n *NodeInfo, to State, reason string) {
	if n.State == to {
		return
	}
	from := n.State
	n.State = to
	switch to {
	case StateDown:
		n.DownAt = r.now()
	case StateUp:
		n.DownAt = time.Time{}
	}
	r.emit(Event{NodeID: n.ID, From: from, To: to, At: r.now(), Reason: reason})
}

// Drain 运维发起排水：节点不再接收新写入（由放置决策遵守），
// 已有数据迁走后由运维下线。Draining 的节点心跳仍在，不会被 Sweep 判 Down。
func (r *Registry) Drain(id string) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	n, ok := r.nodes[id]
	if !ok {
		return fmt.Errorf("cluster: 未注册的节点 %q", id)
	}
	if n.State == StateDown {
		return fmt.Errorf("cluster: 节点 %s 已 Down，无需排水", id)
	}
	r.setState(n, StateDraining, "运维发起排水")
	return nil
}

// InPlacement 成员是否应参与新数据的放置（Down/Draining 都不参与）。
func (n *NodeInfo) InPlacement() bool {
	return n.State == StateUp
}
