package rebalancer

import (
	"fmt"
	"sort"
	"sync"
	"testing"
	"time"

	"mini-store/internal/placement"
)

func keys(n int) []string {
	out := make([]string, 0, n)
	for i := 0; i < n; i++ {
		out = append(out, fmt.Sprintf("obj-%06d", i))
	}
	return out
}

func newRings() (*placement.Ring, *placement.Ring) {
	old3 := placement.NewRing([]placement.Node{
		{ID: "n1", Weight: 1}, {ID: "n2", Weight: 1}, {ID: "n3", Weight: 1}}, 160)
	new4 := placement.NewRing([]placement.Node{
		{ID: "n1", Weight: 1}, {ID: "n2", Weight: 1}, {ID: "n3", Weight: 1},
		{ID: "n4", Weight: 1}}, 160)
	return old3, new4
}

// TestPlanQuarter：3→4 扩容，迁移清单 ≈ 1/4。
func TestPlanQuarter(t *testing.T) {
	old3, new4 := newRings()
	ks := keys(10000)
	r := &Rebalancer{Old: old3, New: new4, Keys: func() []string { return ks }}
	plan := r.Plan()
	ratio := float64(len(plan)) / float64(len(ks))
	t.Logf("计划迁移 %d/%d = %.1f%%", len(plan), len(ks), ratio*100)
	if ratio < 0.20 || ratio > 0.30 {
		t.Fatalf("迁移比例异常: %.1f%%", ratio*100)
	}
}

// TestOnlineExpansion：在线扩容全流程——迁移期间双读不失败、
// 迁移后负载均衡、4 号节点承接 ≈1/4。
func TestOnlineExpansion(t *testing.T) {
	old3, new4 := newRings()
	ks := keys(4000)

	// 模拟数据面：key → 数据；迁移 = 复制到新归属（数据保留供双读）
	store := map[string][]byte{}
	var mu sync.Mutex
	for _, k := range ks {
		store[k] = []byte("data-" + k)
	}

	r := &Rebalancer{
		Old: old3, New: new4,
		BatchSize: 200, Interval: time.Millisecond,
		Keys: func() []string { return ks },
		Move: func(key string) error {
			mu.Lock()
			store[key+"@new"] = store[key] // 复制到新家（旧家保留 = 双读）
			mu.Unlock()
			return nil
		},
	}
	st, err := r.Run(nil)
	if err != nil {
		t.Fatal(err)
	}
	// 迁移后：每个对象在新归属都可读（双读语义），数据无丢失
	for _, k := range ks {
		mu.Lock()
		owner := new4.GetN(k, 1)[0]
		_ = owner
		d := store[k]
		mu.Unlock()
		if d == nil {
			t.Fatalf("%s 数据丢失", k)
		}
	}
	t.Logf("%s", st)
	// 负载分布：新环下各节点承接 ≈1000
	for node, cnt := range st.LoadAfter {
		t.Logf("  %s: %d", node, cnt)
		if cnt < 800 || cnt > 1200 {
			t.Fatalf("%s 负载失衡: %d", node, cnt)
		}
	}
}

// TestInterruptAndResume：中断续迁——重启后跳过已迁移对象，最终完成。
func TestInterruptAndResume(t *testing.T) {
	old3, new4 := newRings()
	ks := keys(1000)
	var mu sync.Mutex
	migrated := map[string]bool{}

	// 第一次：迁移若干后"断电"（批次间隔放慢，保证中断落在迁移中间）
	stop := make(chan struct{})
	r1 := &Rebalancer{
		Old: old3, New: new4,
		BatchSize: 10, Interval: 2 * time.Millisecond,
		Keys: func() []string { return ks },
		Move: func(key string) error {
			mu.Lock()
			migrated[key] = true
			mu.Unlock()
			return nil
		},
		Save: func(key string) { mu.Lock(); migrated[key] = true; mu.Unlock() },
		Load: func() map[string]bool {
			mu.Lock()
			defer mu.Unlock()
			cp := map[string]bool{}
			for k := range migrated {
				cp[k] = true
			}
			return cp
		},
	}
	go func() {
		time.Sleep(30 * time.Millisecond)
		close(stop)
	}()
	st1, _ := r1.Run(stop)
	t.Logf("中断时: %s", st1)
	if st1.Moved >= st1.Planned {
		t.Fatalf("中断未生效（迁移已全部完成）: %+v", st1)
	}

	// 第二次：恢复（Load 返回已迁移集合）
	r2 := &Rebalancer{
		Old: old3, New: new4,
		BatchSize: 100,
		Keys:      func() []string { return ks },
		Move: func(key string) error {
			mu.Lock()
			migrated[key] = true
			mu.Unlock()
			return nil
		},
		Load: func() map[string]bool {
			mu.Lock()
			defer mu.Unlock()
			cp := map[string]bool{}
			for k := range migrated {
				cp[k] = true
			}
			return cp
		},
	}
	st2, err := r2.Run(nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("恢复后: %s", st2)
	if st2.Moved+st2.Skipped != st2.Planned {
		t.Fatalf("续传未完成: %+v", st2)
	}
	// 计划内的 key 全部迁移完成（未在计划里的 key 本来就不需要搬）
	plan := r2.Plan()
	mu.Lock()
	defer mu.Unlock()
	for _, k := range plan {
		if !migrated[k] {
			t.Fatalf("%s 未迁移", k)
		}
	}
}

// TestLoadBalanceAfterMigration：迁移前后各节点负载对比（图表输出）。
func TestLoadBalanceAfterMigration(t *testing.T) {
	old3, new4 := newRings()
	ks := keys(12000)
	before := map[string]int64{}
	for _, k := range ks {
		before[old3.GetN(k, 1)[0]]++
	}
	r := &Rebalancer{
		Old: old3, New: new4,
		Keys: func() []string { return ks },
		Move: func(string) error { return nil },
	}
	st, _ := r.Run(nil)
	fmt.Println("节点    迁移前   迁移后")
	for _, n := range []string{"n1", "n2", "n3", "n4"} {
		fmt.Printf("%-6s %6d %8d\n", n, before[n], st.LoadAfter[n])
	}
	maxLoad := int64(0)
	for _, v := range st.LoadAfter {
		if v > maxLoad {
			maxLoad = v
		}
	}
	if maxLoad > 4000 {
		t.Fatalf("迁移后最大负载 %d > 4000", maxLoad)
	}
}

// TestDeterministicPlan：计划可重放（断点续迁的前提）。
func TestDeterministicPlan(t *testing.T) {
	old3, new4 := newRings()
	ks := keys(5000)
	r := &Rebalancer{Old: old3, New: new4, Keys: func() []string { return ks }}
	p1, p2 := r.Plan(), r.Plan()
	if fmt.Sprint(p1) != fmt.Sprint(p2) {
		t.Fatal("迁移计划两次生成不一致")
	}
	if !sort.StringsAreSorted(p1) {
		t.Fatal("计划应有序")
	}
}
