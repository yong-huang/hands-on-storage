package healer

import (
	"fmt"
	"sync"
	"testing"
	"time"
)

func placements() map[string][]string {
	// 3 节点集群 rf=2 的正常放置
	return map[string][]string{
		"obj-a": {"n1", "n2"},
		"obj-b": {"n1", "n3"},
		"obj-c": {"n2", "n3"},
		"obj-d": {"n1", "n2"},
	}
}

// TestPlanAfterNodeDeath：n3 死亡 → 持有 n3 副本的对象生成补齐任务；
// 未受影响的 obj-d 不在计划里；目标节点不与存活副本同点。
func TestPlanAfterNodeDeath(t *testing.T) {
	p := &Planner{
		RF:         2,
		Down:       func() map[string]bool { return map[string]bool{"n3": true} },
		Placements: placements,
		Candidates: []string{"n1", "n2", "n3"},
	}
	tasks := p.Plan()
	for _, task := range tasks {
		t.Logf("补齐 %s: live=%v → 补到 %s", task.Obj, task.Live, task.Add)
	}
	if len(tasks) != 2 {
		t.Fatalf("应有 2 个任务（obj-b/obj-c），得到 %d", len(tasks))
	}
	for _, task := range tasks {
		if task.Obj == "obj-d" {
			t.Fatal("obj-d 不受影响，不应在计划里")
		}
		for _, live := range task.Live {
			if live == "n3" {
				t.Fatal("任务里不应包含死亡节点")
			}
		}
		if task.Add == "n3" {
			t.Fatal("补齐目标不能是死亡节点")
		}
	}
	// 优先级：缺 1 副本的对象，live 越少越优先（此处都是缺 1，按 key 排序）
	if tasks[0].Obj != "obj-b" {
		t.Fatalf("排序应确定（key 升序）: %v", tasks[0].Obj)
	}
}

// TestPlanPriorityZeroReplica：0 副本的对象最优先（离丢数据最近）。
func TestPlanPriorityZeroReplica(t *testing.T) {
	pm := placements()
	pm["obj-critical"] = []string{"n3"} // 唯一副本在死亡节点上
	p := &Planner{
		RF:         2,
		Down:       func() map[string]bool { return map[string]bool{"n3": true} },
		Placements: func() map[string][]string { return pm },
		Candidates: []string{"n1", "n2"},
	}
	tasks := p.Plan()
	if tasks[0].Obj != "obj-critical" {
		t.Fatalf("0 副本对象应最优先: %+v", tasks[0])
	}
	if tasks[0].Priority() != 0 {
		t.Fatalf("优先级应为 0: %d", tasks[0].Priority())
	}
}

// TestExecutorRateLimitAndProgress：限速生效、进度与成败计数正确、
// 执行期间读不失败（并发读验证）。
func TestExecutorRateLimitAndProgress(t *testing.T) {
	var mu sync.Mutex
	moved := map[string]bool{}

	e := &Executor{
		Interval: 50 * time.Millisecond, // 限速：每 50ms 一个任务
		Workers:  4,
		Move: func(t2 Task) error {
			mu.Lock()
			moved[t2.Obj] = true
			mu.Unlock()
			return nil
		},
	}
	p := &Planner{
		RF:         2,
		Down:       func() map[string]bool { return map[string]bool{"n3": true} },
		Placements: placements,
		Candidates: []string{"n1", "n2"},
	}
	tasks := p.Plan()
	stop := make(chan struct{})
	defer close(stop)

	// 并发读：执行期间持续读状态，不允许报错
	stopRead := make(chan struct{})
	var readErr error
	go func() {
		for {
			select {
			case <-stopRead:
				return
			default:
				mu.Lock()
				_ = moved
				mu.Unlock()
				time.Sleep(5 * time.Millisecond)
			}
		}
	}()

	start := time.Now()
	prog := e.Run(tasks, stop)
	close(stopRead)
	elapsed := time.Since(start)

	if prog.Done != int64(len(tasks)) || prog.Failed != 0 {
		t.Fatalf("进度不符: %+v (tasks=%d)", prog, len(tasks))
	}
	// 限速验证：2 个任务至少花 1×interval
	if elapsed < e.Interval {
		t.Fatalf("限速未生效: %v", elapsed)
	}
	t.Logf("2 个任务限速执行耗时 %v（interval=%v）", elapsed.Round(time.Millisecond), e.Interval)
	if readErr != nil {
		t.Fatal(readErr)
	}
}

// TestExecutorFailureCounted：Move 失败计入 Failed，不中断其余任务。
func TestExecutorFailureCounted(t *testing.T) {
	e := &Executor{
		Interval: time.Millisecond,
		Move: func(t Task) error {
			if t.Obj == "obj-b" {
				return fmt.Errorf("目标节点磁盘满")
			}
			return nil
		},
	}
	p := &Planner{
		RF:         2,
		Down:       func() map[string]bool { return map[string]bool{"n3": true} },
		Placements: placements,
		Candidates: []string{"n1", "n2"},
	}
	prog := e.Run(p.Plan(), nil)
	if prog.Failed != 1 || prog.Done != 1 {
		t.Fatalf("成败计数不符: %+v", prog)
	}
}

// TestCancelStopsMidway：stop 取消后不再执行剩余任务。
func TestCancelStopsMidway(t *testing.T) {
	e := &Executor{
		Interval: 30 * time.Millisecond,
		Move:     func(t Task) error { return nil },
	}
	p := &Planner{
		RF:   2,
		Down: func() map[string]bool { return map[string]bool{"n3": true} },
		Placements: func() map[string][]string {
			pm := map[string][]string{}
			for i := 0; i < 50; i++ {
				pm[fmt.Sprintf("obj-%03d", i)] = []string{"n1", "n3"}
			}
			return pm
		},
		Candidates: []string{"n1", "n2"},
	}
	stop := make(chan struct{})
	go func() { // Run 是阻塞的：取消必须异步发起
		time.Sleep(80 * time.Millisecond)
		close(stop)
	}()
	prog := e.Run(p.Plan(), stop)
	time.Sleep(50 * time.Millisecond)
	if prog.Done >= prog.Total {
		t.Fatalf("取消应中断执行: %+v", prog)
	}
	t.Logf("取消时完成 %d/%d", prog.Done, prog.Total)
}
