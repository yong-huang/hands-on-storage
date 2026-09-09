// Package healer —— mini-store 项目 22：副本补齐（Degraded Recovery）。
//
// 输入：成员视图（谁 Down 了）+ 放置表（每个对象在哪几个节点上）。
// 输出：补齐任务（为缺副本的对象挑一个新家），带优先级与限速地执行。
//
// 设计要点：
//   - 优先级：缺副本数多的对象先补（0 副本 > 1 副本 > ...）——
//     离数据丢失最近的对象最先脱离危险；
//   - 限速：补齐是后台 IO，不能打爆在线服务（令牌间隔控制）；
//   - 进度可查询：Total/Done/Failed 原子计数，dashboard 直接读；
//   - EC 对象走 Reconstruct 重建而不是复制（调用方在 MoveFn 里区分）。
package healer

import (
	"fmt"
	"sort"
	"sync"
	"sync/atomic"
	"time"
)

// Task 一个补齐任务：给对象补一个副本到 Add 节点。
type Task struct {
	Obj  string   // 对象 key
	Live []string // 仍存活的副本节点
	Add  string   // 补齐目标节点
}

// Priority 越小越优先：缺得越多越小。
func (t Task) Priority() int { return len(t.Live) }

// Planner 从成员健康与放置表生成补齐计划。
type Planner struct {
	RF int // 目标副本数

	// Down 返回当前不可用节点集合（注入，便于测试与对接成员视图）
	Down func() map[string]bool
	// Placements 返回 obj → 副本节点列表（注入，对接元数据）
	Placements func() map[string][]string
	// Candidates 返回可承接副本的节点（存活且未持有该对象副本者会被筛出）
	Candidates []string
}

// Plan 生成补齐任务：按缺副本数升序、对象 key 升序（确定性）。
func (p *Planner) Plan() []Task {
	down := p.Down()
	cand := make([]string, 0, len(p.Candidates))
	for _, c := range p.Candidates {
		if !down[c] {
			cand = append(cand, c)
		}
	}
	var tasks []Task
	for obj, nodes := range p.Placements() {
		var live []string
		for _, n := range nodes {
			if !down[n] {
				live = append(live, n)
			}
		}
		if len(live) >= p.RF {
			continue
		}
		// 目标节点：候选中未持有此对象副本的第一个（确定性遍历）
		has := map[string]bool{}
		for _, n := range nodes {
			has[n] = true
		}
		add := ""
		for _, c := range cand {
			if !has[c] {
				add = c
				break
			}
		}
		if add == "" {
			continue // 没有合法目标（候选不足），跳过
		}
		tasks = append(tasks, Task{Obj: obj, Live: live, Add: add})
	}
	sort.Slice(tasks, func(i, j int) bool {
		if tasks[i].Priority() != tasks[j].Priority() {
			return tasks[i].Priority() < tasks[j].Priority()
		}
		return tasks[i].Obj < tasks[j].Obj
	})
	return tasks
}

// Progress 执行进度（原子读）。
type Progress struct {
	Total  int64
	Done   int64
	Failed int64
}

func (p Progress) String() string {
	return fmt.Sprintf("补齐 %d/%d（失败 %d）", atomic.LoadInt64(&p.Done), p.Total, atomic.LoadInt64(&p.Failed))
}

// Executor 限速执行补齐任务。
type Executor struct {
	Interval time.Duration // 两个任务之间的最小间隔（限速）
	Workers  int           // 并发 worker 数（限速与并发双保险）
	Move     func(t Task) error
}

// Run 执行计划，返回进度（随执行递增，可被另一 goroutine 轮询）。
// ctx 通过 stop 通道取消。
func (e *Executor) Run(tasks []Task, stop <-chan struct{}) *Progress {
	if e.Workers < 1 {
		e.Workers = 1
	}
	prog := &Progress{Total: int64(len(tasks))}
	if len(tasks) == 0 {
		return prog
	}
	ch := make(chan Task)
	var wg sync.WaitGroup
	for w := 0; w < e.Workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for t := range ch {
				if err := e.Move(t); err != nil {
					atomic.AddInt64(&prog.Failed, 1)
				} else {
					atomic.AddInt64(&prog.Done, 1)
				}
			}
		}()
	}
	go func() {
		defer close(ch)
		for _, t := range tasks {
			select {
			case <-stop:
				return
			case <-time.After(e.Interval): // 限速：任务间强制间隔
			}
			select {
			case ch <- t:
			case <-stop:
				return
			}
		}
	}()
	wg.Wait()
	return prog
}
