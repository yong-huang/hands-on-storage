// Package metrics —— mini-store 项目 27：可观测性。
//
// 自实现 Prometheus 文本格式（text/plain; version=0.0.4）的最小集合：
// Counter / Gauge / Histogram + /metrics 端点 + 慢请求环形追踪。
// 不引入 client_golang 依赖——顺带把"Prometheus 指标长什么样"讲清楚：
//
//	# HELP requests_total 收到的请求总数
//	# TYPE requests_total counter
//	requests_total{method="PUT",code="200"} 1558
//	# TYPE request_duration_seconds histogram
//	request_duration_seconds_bucket{le="0.01"} 1203
//	...
//	request_duration_seconds_sum 12.4
//	request_duration_seconds_count 1558
//
// 任何 Prometheus server 抓取 /metrics 都能直接解析——这就是兼容。
package metrics

import (
	"fmt"
	"net/http"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Counter 单调递增计数器。
type Counter struct {
	v int64
}

func (c *Counter) Inc()         { atomic.AddInt64(&c.v, 1) }
func (c *Counter) Add(n int64)  { atomic.AddInt64(&c.v, n) }
func (c *Counter) Value() int64 { return atomic.LoadInt64(&c.v) }

// Gauge 可增可减的仪表。
type Gauge struct {
	v int64
}

func (g *Gauge) Set(n int64)  { atomic.StoreInt64(&g.v, n) }
func (g *Gauge) Add(n int64)  { atomic.AddInt64(&g.v, n) }
func (g *Gauge) Value() int64 { return atomic.LoadInt64(&g.v) }

// Histogram 直方图：固定桶 + sum/count。桶边界必须升序。
type Histogram struct {
	mu      sync.Mutex
	buckets []float64 // 上边界（不含 +Inf）
	counts  []int64   // 各桶累计（含之前所有桶，Prom 语义）
	sum     float64
	count   int64
}

// NewHistogram 建直方图（空桶用默认延迟桶）。
func NewHistogram(buckets []float64) *Histogram {
	if len(buckets) == 0 {
		buckets = []float64{.001, .005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10}
	}
	return &Histogram{buckets: buckets, counts: make([]int64, len(buckets))}
}

// Observe 记录一个观测值。
func (h *Histogram) Observe(v float64) {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.sum += v
	h.count++
	for i, b := range h.buckets {
		if v <= b {
			h.counts[i]++
		}
	}
}

// Snapshot 返回（桶上边界, 累计计数）与 sum/count。
func (h *Histogram) Snapshot() (bounds []float64, counts []int64, sum float64, count int64) {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.buckets, append([]int64(nil), h.counts...), h.sum, h.count
}

// Quantile 从累计桶线性插值估计分位数（p 介于 0~1）。
func (h *Histogram) Quantile(p float64) float64 {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.count == 0 {
		return 0
	}
	target := p * float64(h.count)
	var prev float64
	for i, c := range h.counts {
		if float64(c) >= target {
			lo := prev
			if i > 0 {
				lo = h.buckets[i-1]
			}
			if c == 0 || h.buckets[i] == lo {
				return h.buckets[i]
			}
			// 桶内线性插值
			frac := (target - float64(prevIf(i, h.counts))) / float64(c-prevIf(i, h.counts))
			return lo + frac*(h.buckets[i]-lo)
		}
		prev = h.buckets[i]
	}
	return h.buckets[len(h.buckets)-1]
}

func prevIf(i int, counts []int64) int64 {
	if i == 0 {
		return 0
	}
	return counts[i-1]
}

// SlowTrace 一条慢请求追踪：各阶段耗时。
type SlowTrace struct {
	Time   time.Time          `json:"time"`
	Method string             `json:"method"`
	Path   string             `json:"path"`
	Total  time.Duration      `json:"total_us"`
	Stages map[string]float64 `json:"stages_us"` // 阶段名 → 微秒
}

// Ring 慢请求环形缓冲（只保留最近 N 条）。
type Ring struct {
	mu   sync.Mutex
	buf  []SlowTrace
	next int
	max  int
}

// NewRing 建容量 N 的环形缓冲。
func NewRing(n int) *Ring { return &Ring{buf: make([]SlowTrace, n), max: n} }

// Add 记录一条（超过阈值才调用的逻辑在调用方）。
func (r *Ring) Add(t SlowTrace) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.buf[r.next%r.max] = t
	r.next++
}

// List 按时间倒序列出全部记录。
func (r *Ring) List() []SlowTrace {
	r.mu.Lock()
	defer r.mu.Unlock()
	n := r.next
	if n > r.max {
		n = r.max
	}
	out := make([]SlowTrace, 0, n)
	for i := 0; i < n; i++ {
		out = append(out, r.buf[(r.next-n+i)%r.max])
	}
	for i, j := 0, len(out)-1; i < j; i, j = i+1, j-1 { // 倒序：最新在前
		out[i], out[j] = out[j], out[i]
	}
	return out
}

// Registry 指标注册表：收集全部指标并渲染 /metrics。
type Registry struct {
	mu            sync.Mutex
	counters      map[string]*Counter
	gauges        map[string]*Gauge
	histograms    map[string]*Histogram
	comments      map[string]string // name → HELP 文案
	slow          *Ring
	slowThreshold time.Duration
}

// NewRegistry 建注册表（附带慢请求环形缓冲）。
func NewRegistry(slowN int, slowThreshold time.Duration) *Registry {
	return &Registry{
		counters:      map[string]*Counter{},
		gauges:        map[string]*Gauge{},
		histograms:    map[string]*Histogram{},
		comments:      map[string]string{},
		slow:          NewRing(slowN),
		slowThreshold: slowThreshold,
	}
}

// Counter 注册一个计数器（带 label 集合时用 name 即可，label 在渲染时给）。
func (r *Registry) Counter(name, help string) *Counter {
	r.mu.Lock()
	defer r.mu.Unlock()
	if c, ok := r.counters[name]; ok {
		return c
	}
	r.comments[name] = help
	c := &Counter{}
	r.counters[name] = c
	return c
}

// Gauge 注册一个仪表。
func (r *Registry) Gauge(name, help string) *Gauge {
	r.mu.Lock()
	defer r.mu.Unlock()
	if g, ok := r.gauges[name]; ok {
		return g
	}
	r.comments[name] = help
	g := &Gauge{}
	r.gauges[name] = g
	return g
}

// Histogram 注册一个直方图。
func (r *Registry) Histogram(name, help string, buckets []float64) *Histogram {
	r.mu.Lock()
	defer r.mu.Unlock()
	if h, ok := r.histograms[name]; ok {
		return h
	}
	r.comments[name] = help
	h := NewHistogram(buckets)
	r.histograms[name] = h
	return h
}

// ObserveRequest 记录一次请求（计数 + 延迟直方图 + 慢请求追踪）。
// labels 固定为 method/code（教学足够）。
func (r *Registry) ObserveRequest(method, code, path string, d time.Duration, stages map[string]time.Duration) {
	r.Counter("requests_total", "请求总数").Inc()
	r.Histogram("request_duration_seconds", "请求耗时（秒）", nil).Observe(d.Seconds())
	if d >= r.slowThreshold && r.slow != nil {
		ms := map[string]float64{}
		for k, v := range stages {
			ms[k] = float64(v.Microseconds())
		}
		r.slow.Add(SlowTrace{Time: time.Now(), Method: method, Path: path,
			Total: d, Stages: ms})
	}
}

// SlowTraces 慢请求列表。
func (r *Registry) SlowTraces() []SlowTrace { return r.slow.List() }

// Render 输出 Prometheus 文本格式。
func (r *Registry) Render() string {
	r.mu.Lock()
	defer r.mu.Unlock()
	var b strings.Builder
	names := make([]string, 0)
	for n := range r.counters {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s counter\n%s %d\n", n, r.comments[n], n, n, r.counters[n].Value())
	}
	names = names[:0]
	for n := range r.gauges {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", n, r.comments[n], n, n, r.gauges[n].Value())
	}
	names = names[:0]
	for n := range r.histograms {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		h := r.histograms[n]
		bounds, counts, sum, count := h.Snapshot()
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s histogram\n", n, r.comments[n], n)
		for i, bound := range bounds {
			fmt.Fprintf(&b, "%s_bucket{le=\"%g\"} %d\n", n, bound, counts[i])
		}
		fmt.Fprintf(&b, "%s_bucket{le=\"+Inf\"} %d\n", n, count)
		fmt.Fprintf(&b, "%s_sum %g\n%s_count %d\n", n, sum, n, count)
	}
	return b.String()
}

// Handler /metrics 的 HTTP 端点。
func (r *Registry) Handler() http.HandlerFunc {
	return func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		fmt.Fprint(w, r.Render())
	}
}

// Middleware 记录请求指标与慢请求（包一个 http.Handler）。
func (r *Registry) Middleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		start := time.Now()
		rec := &statusRecorder{ResponseWriter: w, status: 200}
		next.ServeHTTP(rec, req)
		r.ObserveRequest(req.Method, fmt.Sprint(rec.status), req.URL.Path, time.Since(start), nil)
	})
}

type statusRecorder struct {
	http.ResponseWriter
	status int
	wrote  bool
}

func (s *statusRecorder) WriteHeader(code int) {
	if !s.wrote {
		s.status = code
		s.wrote = true
	}
	s.ResponseWriter.WriteHeader(code)
}
