// Package rebalancer —— mini-store 项目 23：在线扩容与再平衡。
//
// 新节点入环后，按新环重新计算放置：约 1/N 的对象需要搬家。Rebalancer 把
// 搬家做成**可中断、可续传、限速、双读**的后台任务：
//
//   - 计划：old 环 vs new 环的归属差集 = 迁移清单（确定性，可重放）；
//   - 分批限速：BatchSize 个对象一批，批间 Interval 间隔；
//   - 断点续迁：Done 集合经 Save 回调持久化，重启后跳过已迁移对象；
//   - 双读语义：迁移期间对象在新旧两个主人都存在，读任何一侧都正确
//     （Move 回调里由调用方实现"复制到新家 → 验证 → 删旧家"）。
package rebalancer

import (
	"fmt"
	"sort"
	"sync/atomic"
	"time"

	"mini-store/internal/placement"
)

// Stats 迁移统计。
type Stats struct {
	Planned   int64 // 计划迁移数
	Moved     int64 // 已迁移
	Failed    int64 // 失败
	Skipped   int64 // 续传跳过（已迁移过）
	Batches   int64 // 批次数
	LoadAfter map[string]int64
}

func (s Stats) String() string {
	return fmt.Sprintf("迁移 %d/%d（失败 %d，续传跳过 %d）批次 %d",
		atomic.LoadInt64(&s.Moved), s.Planned, s.Failed, s.Skipped, s.Batches)
}

// Rebalancer 在线扩容迁移器。
type Rebalancer struct {
	Old, New  *placement.Ring
	BatchSize int           // 每批对象数
	Interval  time.Duration // 批间间隔（限速）

	// Keys 迁移候选对象全集（注入）
	Keys func() []string
	// Move 迁移一个对象：复制到新归属 → 验证 → 删旧（双读语义由实现保证）
	Move func(key string) error
	// Save / Load 迁移进度持久化（断点续迁）。Save 增量回调；Load 返回已完成集合。
	Save func(key string)
	Load func() map[string]bool
}

// Plan 计算迁移清单：old 环与 new 环归属不同的 key（确定性排序）。
func (r *Rebalancer) Plan() []string {
	var out []string
	for _, k := range r.Keys() {
		o := r.Old.GetN(k, 1)
		n := r.New.GetN(k, 1)
		if len(o) == 0 || len(n) == 0 || o[0] != n[0] {
			out = append(out, k)
		}
	}
	sort.Strings(out)
	return out
}

// Run 执行迁移（阻塞至完成或 ctx/stop 取消）。
func (r *Rebalancer) Run(stop <-chan struct{}) (*Stats, error) {
	batch := r.BatchSize
	if batch < 1 {
		batch = 100
	}
	st := &Stats{LoadAfter: map[string]int64{}}
	done := map[string]bool{}
	if r.Load != nil {
		done = r.Load()
	}
	all := r.Plan()
	st.Planned = int64(len(all))

	moved := int64(0)
	for _, k := range all {
		select { // 取消优先检查
		case <-stop:
			r.recordLoad(st, done)
			return st, nil
		default:
		}
		if done[k] {
			atomic.AddInt64(&st.Skipped, 1)
			continue
		}
		if err := r.Move(k); err != nil {
			atomic.AddInt64(&st.Failed, 1)
			r.recordLoad(st, done)
			return st, fmt.Errorf("rebalancer: 迁移 %s: %w", k, err)
		}
		done[k] = true
		if r.Save != nil {
			r.Save(k)
		}
		atomic.AddInt64(&st.Moved, 1)
		moved++
		if moved%int64(batch) == 0 { // 批间限速
			atomic.AddInt64(&st.Batches, 1)
			select {
			case <-stop:
				r.recordLoad(st, done)
				return st, nil
			case <-time.After(r.Interval):
			}
		}
	}
	r.recordLoad(st, done)
	return st, nil
}

func (r *Rebalancer) recordLoad(st *Stats, done map[string]bool) {
	// 迁移完成后的负载分布：按 new 环归属统计
	counts := map[string]int64{}
	for _, k := range r.Keys() {
		if done != nil && !done[k] {
			// 未迁移的按旧归属计
			if o := r.Old.GetN(k, 1); len(o) > 0 {
				counts[o[0]]++
			}
			continue
		}
		if n := r.New.GetN(k, 1); len(n) > 0 {
			counts[n[0]]++
		}
	}
	st.LoadAfter = counts
}
