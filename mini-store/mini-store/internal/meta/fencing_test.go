package meta

import (
	"fmt"
	"sync"
	"testing"
	"time"
)

// TestLeaseGrantRenewExpire：租约的发放 / 续期 / 过期 / 禁止并发持有。
func TestLeaseGrantRenewExpire(t *testing.T) {
	lm := NewLeaseManager()
	l1, err := lm.Grant("A", 100*time.Millisecond)
	if err != nil || l1.Epoch != 1 {
		t.Fatalf("首次发放: %+v %v", l1, err)
	}
	// 有效期内他人不可获得租约
	if _, err := lm.Grant("B", 100*time.Millisecond); err != ErrLeaseHeld {
		t.Fatalf("有效期内外人申请应 ErrLeaseHeld: %v", err)
	}
	// 持有者可续期，epoch 不变
	l2, err := lm.Renew("A", 200*time.Millisecond)
	if err != nil || l2.Epoch != 1 {
		t.Fatalf("续期: %+v %v", l2, err)
	}
	// 过期后他人可获得，epoch 单调 +1
	lm.SetNow(func() time.Time { return time.Now().Add(300 * time.Millisecond) })
	l3, err := lm.Grant("B", time.Second)
	if err != nil || l3.Epoch != 2 {
		t.Fatalf("过期后转授: %+v %v", l3, err)
	}
	// 旧持有者自查：已过期
	if _, err := lm.Check("A"); err == nil {
		t.Fatal("A 的自查应报过期")
	}
}

// TestFencingRejectsStaleEpoch：脑裂的核心剧本。
// A 拿到 epoch1 → 停顿（租约过期）→ B 拿到 epoch2 并写入 →
// A 恢复后携 epoch1 的写被状态机拒绝。
func TestFencingRejectsStaleEpoch(t *testing.T) {
	m := NewModel()
	lm := NewLeaseManager()

	m.ApplyCommand(Command{Kind: "create_bucket", Bucket: "b"})
	leaseA, _ := lm.Grant("A", 50*time.Millisecond)

	// A 在租约内正常写
	if _, err := m.ApplyCommand(Command{Kind: "put_object", Bucket: "b",
		Key: "from-a", Size: 1, Epoch: leaseA.Epoch}); err != nil {
		t.Fatalf("租约内的写应成功: %v", err)
	}

	// A 停顿（模拟 GC/分区）：租约过期，B 获得新 epoch 并写
	lm.SetNow(func() time.Time { return time.Now().Add(100 * time.Millisecond) })
	leaseB, err := lm.Grant("B", time.Second)
	if err != nil || leaseB.Epoch <= leaseA.Epoch {
		t.Fatalf("B 应拿到更大的 epoch: %+v %v", leaseB, err)
	}
	if _, err := m.ApplyCommand(Command{Kind: "put_object", Bucket: "b",
		Key: "from-b", Size: 1, Epoch: leaseB.Epoch}); err != nil {
		t.Fatalf("新 epoch 的写应成功: %v", err)
	}

	// A 恢复，自以为还是 leader，携旧 epoch 的写 → 必须被拒
	_, err = m.ApplyCommand(Command{Kind: "put_object", Bucket: "b",
		Key: "stale-write", Size: 1, Epoch: leaseA.Epoch})
	if err != ErrStaleEpoch {
		t.Fatalf("旧 epoch 写应被 fencing 拒绝，得到: %v", err)
	}
	// 且这条写没有落进模型
	if _, ok := m.GetObject("b", "stale-write"); ok {
		t.Fatal("被拒绝的写不应出现在模型里")
	}
}

// TestEpochMonotonicViaRaft：epoch 判定规则本身随命令日志复制——
// 在两个独立模型上按同一命令序列重放，fencing 结论一致。
func TestEpochMonotonicViaRaft(t *testing.T) {
	m1, m2 := NewModel(), NewModel()
	var log []Command
	// 模拟 raft 日志：A(epoch1) 写 → B(epoch2) 写 → A(epoch1) 再写
	lm := NewLeaseManager()
	leaseA, _ := lm.Grant("A", 50*time.Millisecond)
	lm.SetNow(func() time.Time { return time.Now().Add(100 * time.Millisecond) }) // A 失联超时
	leaseB, _ := lm.Grant("B", time.Second)
	log = append(log,
		Command{Kind: "create_bucket", Bucket: "b", Epoch: leaseA.Epoch},
		Command{Kind: "put_object", Bucket: "b", Key: "x", Size: 1, Epoch: leaseA.Epoch},
		Command{Kind: "put_object", Bucket: "b", Key: "y", Size: 1, Epoch: leaseB.Epoch},
		Command{Kind: "put_object", Bucket: "b", Key: "z", Size: 1, Epoch: leaseA.Epoch},
	)
	var res1, res2 []error
	for _, c := range log { // 两个"节点"重放同一条日志
		_, e1 := m1.ApplyCommand(c)
		_, e2 := m2.ApplyCommand(c)
		res1 = append(res1, e1)
		res2 = append(res2, e2)
	}
	for i := range res1 {
		if (res1[i] == nil) != (res2[i] == nil) {
			t.Fatalf("两个模型对第 %d 条命令判定不一致: %v vs %v", i, res1[i], res2[i])
		}
	}
	if res1[3] != ErrStaleEpoch {
		t.Fatalf("最后一条（旧 epoch）应被拒: %v", res1[3])
	}
	if _, ok := m1.GetObject("b", "z"); ok {
		t.Fatal("被 fencing 拒绝的写不应生效")
	}
}

// 并发 Grant 不会发出重复 epoch（租约发放自身的线程安全）。
func TestLeaseConcurrentGrant(t *testing.T) {
	lm := NewLeaseManager()
	epochs := make(chan uint64, 100)
	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			if l, err := lm.Grant(fmt.Sprint(i), time.Millisecond); err == nil {
				epochs <- l.Epoch
			}
		}(i)
	}
	wg.Wait()
	seen := map[uint64]bool{}
	close(epochs)
	for e := range epochs {
		if seen[e] {
			t.Fatalf("epoch %d 被发放了两次", e)
		}
		seen[e] = true
	}
}
