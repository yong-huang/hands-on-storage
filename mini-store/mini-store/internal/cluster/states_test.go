package cluster

import (
	"testing"
	"time"
)

func newSM() (*Registry, *time.Time) {
	reg := NewRegistry(9 * time.Second) // suspect=3s, down=9s
	now := time.Now()
	reg.SetNow(func() time.Time { return now })
	return reg, &now
}

// TestSuspectIntermediate：抖动容忍——错过部分心跳先 Suspect，
// 心跳恢复回到 Up；持续超时才 Down。这就是 Suspect 态存在的意义。
func TestSuspectIntermediate(t *testing.T) {
	reg, now := newSM()
	var events []Event
	reg.OnTransition(func(e Event) { events = append(events, e) })

	reg.Register("node1", "a")
	reg.Heartbeat("node1", 1, 1)
	*now = now.Add(5 * time.Second) // 超过 suspect(3s) 未超 down(9s)
	reg.Sweep()
	if n, _ := reg.Get("node1"); n.State != StateSuspect {
		t.Fatalf("应 Suspect，实际 %s", n.State)
	}
	// 心跳恢复 → 回 Up
	reg.Heartbeat("node1", 2, 2)
	if n, _ := reg.Get("node1"); n.State != StateUp {
		t.Fatalf("心跳恢复应回 Up，实际 %s", n.State)
	}
	// 事件序列：Up→Suspect→Up
	if len(events) != 2 ||
		events[0].From != StateUp || events[0].To != StateSuspect ||
		events[1].To != StateUp {
		t.Fatalf("事件序列不符: %v", events)
	}
	t.Logf("状态机事件: %v → %v", events[0], events[1])
}

// TestDownPath：持续超时走完 Suspect → Down。
func TestDownPath(t *testing.T) {
	reg, now := newSM()
	reg.Register("node1", "a")
	reg.Heartbeat("node1", 1, 1)
	*now = now.Add(4 * time.Second)
	reg.Sweep()
	if n, _ := reg.Get("node1"); n.State != StateSuspect {
		t.Fatalf("4s 应 Suspect")
	}
	*now = now.Add(10 * time.Second)
	downed := reg.Sweep()
	if len(downed) != 1 || downed[0] != "node1" {
		t.Fatalf("应有 node1 被 Down: %v", downed)
	}
	if n, _ := reg.Get("node1"); n.State != StateDown {
		t.Fatal("10s 应 Down")
	}
}

// TestDownNotRevivedByHeartbeat：**关键正确性规则**——Down 的节点
// 不能被迟到的心跳复活（分区的幽灵心跳必须重新注册）。
func TestDownNotRevivedByHeartbeat(t *testing.T) {
	reg, now := newSM()
	reg.Register("node1", "a")
	reg.Heartbeat("node1", 1, 1)
	*now = now.Add(15 * time.Second)
	reg.Sweep()
	if n, _ := reg.Get("node1"); n.State != StateDown {
		t.Fatal("前置：应已 Down")
	}
	if err := reg.Heartbeat("node1", 2, 2); err == nil {
		t.Fatal("Down 节点的迟到心跳必须被拒绝")
	}
	if n, _ := reg.Get("node1"); n.State != StateDown {
		t.Fatal("迟到心跳复活了 Down 节点——脑裂隐患！")
	}
	// 重新注册（重新自证身份）才能复活
	reg.Register("node1", "a")
	if n, _ := reg.Get("node1"); n.State != StateUp {
		t.Fatal("重新注册应复活")
	}
}

// TestDrainFlow：排水——Draining 不被 Sweep 判死、不参与放置；Down 后拒绝再排水。
func TestDrainFlow(t *testing.T) {
	reg, now := newSM()
	reg.Register("node1", "a")
	reg.Register("node2", "b")
	reg.Drain("node1")
	if n, _ := reg.Get("node1"); n.State != StateDraining {
		t.Fatal("应 Draining")
	}
	if n, _ := reg.Get("node1"); n.InPlacement() {
		t.Fatal("Draining 不应参与放置")
	}
	*now = now.Add(30 * time.Second)
	reg.Sweep() // node1 停止心跳也不会被误杀（排水是主动行为）
	if n, _ := reg.Get("node1"); n.State != StateDraining {
		t.Fatalf("Draining 不应被 Sweep 判死: %s", n.State)
	}
	if n, _ := reg.Get("node2"); n.State != StateDown {
		t.Fatal("node2 应正常超时 Down")
	}
	if err := reg.Drain("node2"); err == nil {
		t.Fatal("Down 节点无需排水")
	}
}

// TestEventBroadcast：事件广播可被多个订阅者接收（补齐器/告警各一份）。
func TestEventBroadcast(t *testing.T) {
	reg, now := newSM()
	var a, b []string
	reg.OnTransition(func(e Event) { a = append(a, e.NodeID) })
	reg.OnTransition(func(e Event) { b = append(b, string(e.To)) })
	reg.Register("node1", "a")
	reg.Heartbeat("node1", 1, 1)
	*now = now.Add(15 * time.Second)
	reg.Sweep()
	if len(a) != 1 || a[0] != "node1" {
		t.Fatalf("订阅者 A 收到 %v", a)
	}
	if len(b) != 1 || b[0] != string(StateDown) {
		t.Fatalf("订阅者 B 收到 %v", b)
	}
}
