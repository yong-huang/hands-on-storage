// Package chaos —— mini-store 项目 28：混沌测试框架。
//
// 三块积木：
//
//   - Proxy：TCP 代理，可在运行中注入 断连（cut）/ 慢盘（delay）——
//     把"网络分区"和"慢盘"变成可编程的开关；
//   - Schedule：种子化伪随机调度——同样的种子重放同样的故障序列
//     （复现是混沌测试的生命线）；
//   - Verifier：一致性校验器——记录每个确认过的写，随时全量对账，
//     0 误报（读不到/内容错都算丢失）。
//
// 十分钟混沌方案（docs 级别的标准剧本）：
//
//	0-2min  基线负载（读写删混合），无故障
//	2-4min  每隔 20s 随机 kill -9 一个节点，drill 式自动复活
//	4-6min  随机对一条 client→node 链路注入 Proxy 分区 10s
//	6-8min  随机对链路注入 200ms 慢盘延迟
//	8-9min  全部故障叠加
//	9-10min 停止注入，集群愈合，全量对账：RPO=0、无未确认的脏数据
package chaos

import (
	"encoding/json"
	"fmt"
	"io"
	"math/rand"
	"net"
	"sync"
	"time"
)

// Proxy 是一条 client → target 的 TCP 链路，带故障注入开关。
type Proxy struct {
	listen net.Listener
	target string

	mu    sync.Mutex
	cut   bool          // 分区：新连接与既有转发全部断开
	delay time.Duration // 每次转发的注入延迟（慢盘/慢网）
	conns []net.Conn
	stop  chan struct{}
}

// NewProxy 启动代理：listen 是对客户端暴露的地址，target 是真实后端。
func NewProxy(listen, target string) (*Proxy, error) {
	ln, err := net.Listen("tcp", listen)
	if err != nil {
		return nil, err
	}
	p := &Proxy{listen: ln, target: target, stop: make(chan struct{})}
	go p.acceptLoop()
	return p, nil
}

// Addr 代理的实际监听地址。
func (p *Proxy) Addr() string { return p.listen.Addr().String() }

func (p *Proxy) acceptLoop() {
	for {
		conn, err := p.listen.Accept()
		if err != nil {
			return // 已关闭
		}
		p.mu.Lock()
		cut := p.cut
		p.mu.Unlock()
		if cut {
			conn.Close()
			continue
		}
		go p.pipe(conn)
	}
}

// pipe 双向转发（每方向一个 goroutine），注入延迟并在 cut 时断链。
func (p *Proxy) pipe(client net.Conn) {
	backend, err := net.Dial("tcp", p.target)
	if err != nil {
		client.Close()
		return
	}
	p.mu.Lock()
	p.conns = append(p.conns, client, backend)
	p.mu.Unlock()

	go func() { // client → backend（请求方向：慢盘延迟注入在这条）
		p.mu.Lock()
		d := p.delay
		p.mu.Unlock()
		if d > 0 {
			p.pumpDelayed(client, backend, d)
			backend.Close()
			client.Close()
			return
		}
		io.Copy(backend, client)
		backend.Close()
		client.Close()
	}()
	io.Copy(client, backend) // backend → client（响应方向）
	client.Close()
	backend.Close()
}

// pumpDelayed 按缓冲块转发并注入延迟。
func (p *Proxy) pumpDelayed(src, dst net.Conn, d time.Duration) {
	buf := make([]byte, 32<<10)
	for {
		n, rerr := src.Read(buf)
		if n > 0 {
			time.Sleep(d)
			if _, werr := dst.Write(buf[:n]); werr != nil {
				return
			}
		}
		if rerr != nil {
			return
		}
	}
}

// Cut 注入分区：断开全部既有连接，新连接直接拒绝。
func (p *Proxy) Cut() {
	p.mu.Lock()
	p.cut = true
	conns := p.conns
	p.conns = nil
	p.mu.Unlock()
	for _, c := range conns {
		c.Close()
	}
}

// Heal 解除分区。
func (p *Proxy) Heal() {
	p.mu.Lock()
	p.cut = false
	p.mu.Unlock()
}

// SetDelay 注入慢盘/慢网延迟（每次转发块）。
func (p *Proxy) SetDelay(d time.Duration) {
	p.mu.Lock()
	p.delay = d
	p.mu.Unlock()
}

// Close 关闭代理。
func (p *Proxy) Close() error {
	close(p.stop)
	return p.listen.Close()
}

// ---- 种子化调度 ----

// Schedule 种子化伪随机故障调度。同样的种子 → 同样的故障序列（可复现）。
type Schedule struct {
	seed   int64
	rnd    *rand.Rand
	mu     sync.Mutex
	Events []string // 已发生的故障序列（复现比对的凭据）
}

// NewSchedule 建调度器。
func NewSchedule(seed int64) *Schedule {
	return &Schedule{seed: seed, rnd: rand.New(rand.NewSource(seed))}
}

// Pick 从动作表里伪随机挑一个，并记录序列。
func (s *Schedule) Pick(actions []string) string {
	s.mu.Lock()
	defer s.mu.Unlock()
	a := actions[s.rnd.Intn(len(actions))]
	s.Events = append(s.Events, a)
	return a
}

// DelayMs 伪随机返回一个延迟毫秒数（慢盘强度）。
func (s *Schedule) DelayMs(lo, hi int) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return lo + s.rnd.Intn(hi-lo+1)
}

// SequenceHash 故障序列的指纹（同种子同序列 → 同指纹；复现验证用）。
func (s *Schedule) SequenceHash() string {
	h := fmt.Sprint(s.Events)
	sum := uint64(14695981039346656037)
	for _, c := range []byte(h) {
		sum = (sum ^ uint64(c)) * 1099511628211
	}
	return fmt.Sprintf("%016x", sum)
}

// ---- 一致性校验器 ----

// Verifier 记录确认过的写，随时全量对账。
type Verifier struct {
	mu       sync.Mutex
	expected map[string]string
}

// NewVerifier 建校验器。
func NewVerifier() *Verifier { return &Verifier{expected: map[string]string{}} }

// Ack 服务端确认过一次写：记入台账。
func (v *Verifier) Ack(key, value string) {
	v.mu.Lock()
	defer v.mu.Unlock()
	v.expected[key] = value
}

// Deleted key 被合法删除：移出台账。
func (v *Verifier) Deleted(key string) {
	v.mu.Lock()
	defer v.mu.Unlock()
	delete(v.expected, key)
}

// Lost 全量对账：返回丢失/内容不符的 key（0 误报的前提：
// 只对账"服务端确认过"的写，未确认的不做承诺）。
func (v *Verifier) Lost(get func(key string) (string, bool)) []string {
	v.mu.Lock()
	defer v.mu.Unlock()
	var lost []string
	for k, want := range v.expected {
		got, ok := get(k)
		if !ok || got != want {
			lost = append(lost, k)
		}
	}
	return lost
}

// Size 台账规模。
func (v *Verifier) Size() int {
	v.mu.Lock()
	defer v.mu.Unlock()
	return len(v.expected)
}

// SnapshotJSON 导出台账（复现排障用）。
func (v *Verifier) SnapshotJSON() string {
	v.mu.Lock()
	defer v.mu.Unlock()
	b, _ := json.MarshalIndent(v.expected, "", " ")
	return string(b)
}
