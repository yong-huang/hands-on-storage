package metrics

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// TestCounterGaugeFormat：计数器与仪表渲染成合法的 Prometheus 文本。
func TestCounterGaugeFormat(t *testing.T) {
	r := NewRegistry(10, time.Second)
	r.Counter("requests_total", "请求总数").Add(1558)
	r.Gauge("heal_queue_depth", "补齐队列深度").Set(42)
	out := r.Render()
	for _, want := range []string{
		"# HELP requests_total 请求总数",
		"# TYPE requests_total counter",
		"requests_total 1558",
		"# TYPE heal_queue_depth gauge",
		"heal_queue_depth 42",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("输出缺少 %q:\n%s", want, out)
		}
	}
}

// TestHistogramQuantile：直方图桶累计与分位数估计。
func TestHistogramQuantile(t *testing.T) {
	h := NewHistogram([]float64{.01, .05, .1, .5, 1})
	// 90 个 5ms + 9 个 80ms + 1 个 900ms → P99 应落在 1s 桶内
	for i := 0; i < 90; i++ {
		h.Observe(0.005)
	}
	for i := 0; i < 9; i++ {
		h.Observe(0.08)
	}
	h.Observe(0.9)
	_, counts, sum, count := h.Snapshot()
	if count != 100 || sum < 2.0 || sum > 2.1 {
		t.Fatalf("count=%d sum=%v", count, sum)
	}
	// 累计桶：≤10ms 的 90 个、≤100ms 的 99 个、≤1s 的 100 个
	if counts[0] != 90 || counts[2] != 99 || counts[4] != 100 {
		t.Fatalf("累计桶不符: %v", counts)
	}
	// 直方图分位数是桶内插值的估计值：99 个值落在 ≤0.1s 桶 → 估计 ≈0.1s。
	// （真实 0.9s 的长尾要看更高的桶——这就是直方图 vs summary 的经典取舍）
	p99 := h.Quantile(0.99)
	t.Logf("P99 估计 %.3fs", p99)
	if p99 < 0.05 || p99 > 0.1 {
		t.Fatalf("P99 估计异常: %v", p99)
	}
}

// TestMiddlewareAndSlowTrace：中间件记录指标；慢请求进入环形追踪。
func TestMiddlewareAndSlowTrace(t *testing.T) {
	r := NewRegistry(20, 30*time.Millisecond) // 慢阈值 30ms
	mux := http.NewServeMux()
	mux.HandleFunc("/slow", func(w http.ResponseWriter, _ *http.Request) {
		time.Sleep(50 * time.Millisecond)
		w.WriteHeader(200)
	})
	mux.HandleFunc("/fast", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(200)
	})
	slowHandler := r.Middleware(mux)

	httptest.NewRequest("GET", "/fast", nil)
	rec := httptest.NewRecorder()
	slowHandler.ServeHTTP(rec, httptest.NewRequest("GET", "/fast", nil))
	rec = httptest.NewRecorder()
	slowHandler.ServeHTTP(rec, httptest.NewRequest("GET", "/slow", nil))
	time.Sleep(10 * time.Millisecond)

	out := r.Render()
	if !strings.Contains(out, "requests_total 2") {
		t.Fatalf("请求计数不符:\n%s", out)
	}
	traces := r.SlowTraces()
	if len(traces) != 1 || traces[0].Path != "/slow" {
		t.Fatalf("慢请求追踪不符: %+v", traces)
	}
	t.Logf("慢请求追踪: %s %s 耗时 %v", traces[0].Method, traces[0].Path, traces[0].Total)
}
