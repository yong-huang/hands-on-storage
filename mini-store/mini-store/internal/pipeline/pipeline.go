// Package pipeline —— mini-store 项目 17：GFS 风格流水线写。
//
// 一份数据要落到 3 个副本，两种组织方式：
//
//	串行（client 逐个推）：client → P，等 P 收完 → client → S1，等收完 → client → S2
//	  总耗时 ≈ 3 × 单跳传输时间，client 上行带宽被用 3 次；
//	流水线（GFS 式链式）：client → P → S1 → S2，数据沿链流动，每跳一边收一边转发
//	  总耗时 ≈ 1 次传输 + 2 次传播延迟，client 只发一份。
//
// 大文件场景流水线完胜：client 的上行带宽不再是瓶颈，三跳传输被重叠起来。
// 代价是故障处理复杂：链上任何一环断掉，都要决定"报错"还是"降级"——
// 本实现可配（PolicyAll = 明确报错；PolicyQuorum = 降级并标记）。
//
// chunk 版本号由 primary 统一分配（= 各副本当前最大版本 + 1），
// 部分成功时已写的副本带着新版本，下一次写会在其上继续——不会回退。
package pipeline

import (
	"fmt"
	"sync"
	"time"
)

// WritePolicy 链上副本失败时的策略（与实验 08 的取舍一致）。
type WritePolicy int

const (
	PolicyAll    WritePolicy = iota // 任一副本失败 → 明确报错
	PolicyQuorum                    // 多数派成功 → 降级成功（缺口靠读修复）
)

// node 是链上的一个副本。failAfter 模拟"写到第 N 个 chunk 时进程死亡"。
type node struct {
	name      string
	store     map[string][]byte
	vers      map[string]uint64
	failAfter int // -1 = 不故障
	written   int
	mu        sync.Mutex
}

func (n *node) write(key string, chunkIdx int, data []byte, version uint64) error {
	n.mu.Lock()
	defer n.mu.Unlock()
	if n.failAfter >= 0 && n.written >= n.failAfter { // 已写到上限：进程死亡
		return fmt.Errorf("pipeline: %s 进程死亡", n.name)
	}
	n.written++ // 只计成功的写：死掉的节点不算"完整副本"
	n.store[fmt.Sprintf("%s#%d", key, chunkIdx)] = append([]byte(nil), data...)
	n.vers[fmt.Sprintf("%s#%d", key, chunkIdx)] = version
	return nil
}

// Result 一次链式写的观察数据。
type Result struct {
	Version    uint64        // 分配的 chunk 版本
	Acked      []string      // 确认的副本
	Elapsed    time.Duration // 端到端耗时
	Bytes      int
	Degraded   bool // 降级成功（未满副本）
	ChunksSent int  // 发出的 chunk 数
}

// Chain 是一条写链：Nodes[0] 为 primary。
// HopDelay 模拟每跳链路的传输时延（每 MB；真实系统里就是网络带宽的倒数），
// 串行路径付 3 次，流水线把 3 条链路重叠起来只付约 1 次——收益的来源。
type Chain struct {
	Nodes    []*node
	Policy   WritePolicy
	HopDelay time.Duration // 每 MB 每跳的传输时延
	ver      uint64
	mu       sync.Mutex
}

func (c *Chain) hopCost(nBytes int) time.Duration {
	mb := c.HopDelay * time.Duration(nBytes) / (1 << 20)
	if mb < time.Microsecond {
		mb = time.Microsecond
	}
	return mb
}

// NewChain 建 n 副本的链。
func NewChain(n int, policy WritePolicy) *Chain {
	c := &Chain{Policy: policy}
	for i := 0; i < n; i++ {
		c.Nodes = append(c.Nodes, &node{
			name:      fmt.Sprintf("node%d", i+1),
			store:     map[string][]byte{},
			vers:      map[string]uint64{},
			failAfter: -1,
		})
	}
	return c
}

// SetFailAfter 给指定节点注入"写到第 N 个 chunk 死亡"。
func (c *Chain) SetFailAfter(nodeIdx, n int) {
	c.Nodes[nodeIdx].mu.Lock()
	c.Nodes[nodeIdx].failAfter = n
	c.Nodes[nodeIdx].mu.Unlock()
}

// Replicas 副本数。
func (c *Chain) Replicas() int { return len(c.Nodes) }

// WriteSerial 对照组：client 逐副本串行推送——client 的链路被用 3 次。
func (c *Chain) WriteSerial(key string, data []byte, chunkSize int) (Result, error) {
	res := Result{}
	start := time.Now()
	c.mu.Lock()
	c.ver++
	version := c.ver
	c.mu.Unlock()

	acked := 0
	var err error
	for _, n := range c.Nodes {
		for off := 0; off < len(data); off += chunkSize {
			end := off + chunkSize
			if end > len(data) {
				end = len(data)
			}
			time.Sleep(c.hopCost(end - off)) // client→副本 的链路传输
			if err = n.write(key, res.ChunksSent, data[off:end], version); err != nil {
				goto done
			}
			res.ChunksSent++
		}
		acked++
		res.Acked = append(res.Acked, n.name)
	}
done:
	res.Version, res.Elapsed, res.Bytes = version, time.Since(start), len(data)
	res.Degraded = acked < len(c.Nodes) && acked >= len(c.Nodes)/2+1
	if acked == 0 || (c.Policy == PolicyAll && acked < len(c.Nodes)) {
		return res, fmt.Errorf("serial: 仅 %d/%d 副本确认: %w", acked, len(c.Nodes), err)
	}
	if acked < len(c.Nodes) {
		return res, fmt.Errorf("serial: 降级 %d/%d（%w）", acked, len(c.Nodes), err)
	}
	return res, nil
}

// WritePipeline 实验组：client → P → S1 → S2 链式流动。
//
// 与 GFS 一致的两个要点：
//  1. 每跳"本地写 + 转发下游"，ack 从链尾逐级回流；
//  2. chunk 以流的方式在链上重叠——chunk k 在第二跳时，chunk k+1 已进入
//     第一跳（有界在途控制内存）。三条链路因此并行忙碌，
//     总耗时 ≈ 单跳传输 × 1，而串行要 × 3。
func (c *Chain) WritePipeline(key string, data []byte, chunkSize int) (Result, error) {
	res := Result{}
	start := time.Now()
	c.mu.Lock()
	c.ver++
	version := c.ver
	c.mu.Unlock()

	const maxInFlight = 4
	sem := make(chan struct{}, maxInFlight)
	var wg sync.WaitGroup
	var errMu sync.Mutex
	var firstErr error
	var failNode string

	for off := 0; off < len(data); off += chunkSize {
		end := off + chunkSize
		if end > len(data) {
			end = len(data)
		}
		chunk := data[off:end]
		chunkIdx := res.ChunksSent // 捕获：goroutine 里不能读还在自增的计数器
		res.ChunksSent++
		sem <- struct{}{}
		wg.Add(1)
		go func(chunk []byte, chunkIdx int) {
			defer wg.Done()
			defer func() { <-sem }()
			var walk func(i int) error
			walk = func(i int) error {
				if i >= len(c.Nodes) {
					return nil
				}
				time.Sleep(c.hopCost(len(chunk))) // 链路传输时延
				if err := c.Nodes[i].write(key, chunkIdx, chunk, version); err != nil {
					return err
				}
				return walk(i + 1) // 下游 ack 后本级才向上游 ack
			}
			if err := walk(0); err != nil {
				errMu.Lock()
				if firstErr == nil {
					firstErr, failNode = err, c.Nodes[0].name+"→"+err.Error()
				}
				errMu.Unlock()
			}
		}(chunk, chunkIdx)
	}
	wg.Wait()

	acked := 0
	for _, n := range c.Nodes {
		n.mu.Lock()
		got := n.written
		n.mu.Unlock()
		if firstErr == nil || got >= res.ChunksSent {
			acked++
			res.Acked = append(res.Acked, n.name)
		} else if got > 0 {
			res.Acked = append(res.Acked, n.name+"(部分)")
		}
	}
	res.Version, res.Elapsed, res.Bytes = version, time.Since(start), len(data)
	quorum := len(c.Nodes)/2 + 1
	if firstErr == nil {
		return res, nil
	}
	if c.Policy == PolicyQuorum && acked >= quorum {
		res.Degraded = true
		return res, nil // 降级成功：缺口由读修复/GC 收敛
	}
	return res, fmt.Errorf("pipeline: 链断开于 %s（%d/%d 副本完整）: %w",
		failNode, acked, len(c.Nodes), firstErr)
}

// Read 从任一副本读全量数据（按 chunk 序号拼接）。
func (c *Chain) Read(key string, size int) ([]byte, error) {
	for _, n := range c.Nodes {
		n.mu.Lock()
		var out []byte
		for i := 0; len(out) < size; i++ {
			chunk, ok := n.store[fmt.Sprintf("%s#%d", key, i)]
			if !ok {
				break
			}
			out = append(out, chunk...)
		}
		n.mu.Unlock()
		if len(out) == size {
			return out, nil
		}
	}
	return nil, fmt.Errorf("pipeline: key %q 副本不完整", key)
}

// Versions 各副本某 chunk 的版本（观察部分成功的收敛基础）。
// Versions 各副本第一个 chunk 的版本（观察部分成功的收敛基础）。
func (c *Chain) Versions(key string) map[string]uint64 {
	out := map[string]uint64{}
	for _, n := range c.Nodes {
		n.mu.Lock()
		out[n.name] = n.vers[fmt.Sprintf("%s#0", key)]
		n.mu.Unlock()
	}
	return out
}

// StoreSize 副本本地字节数（吞吐统计用）。
func (c *Chain) StoreSize(nodeIdx int) int {
	total := 0
	for _, v := range c.Nodes[nodeIdx].store {
		total += len(v)
	}
	return total
}
