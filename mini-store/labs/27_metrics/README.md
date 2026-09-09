# 27 · 可观测性：让系统看得见

> 系统跑起来了，但它是个黑盒：QPS 多少？P99 几毫秒？慢在哪一步？补齐
> 队列积压了吗？**可观测性**回答这些问题。本实验自实现 Prometheus 文本
> 格式的最小集合（计数器/直方图/慢请求追踪）+ 单页 dashboard——不引依赖，
> 顺带讲清 `/metrics` 里每一行是什么。

## 1. 为什么需要它

分布式系统的故障大多是"统计显著的退化"而非"进程崩溃"：P99 从 5ms 涨到
50ms、补齐队列持续增长、某节点读放大升高。这些只能靠**持续采集的指标**
发现。三大件：

> 指标（Metrics）回答"系统现在怎么样"，慢请求追踪（Tracing）回答
> "这次为什么慢"，dashboard 把两者变成人能看的画面。

> 验收：/metrics 可抓取（QPS/延迟直方图/P99/补齐队列）；慢请求能查到
> 各阶段耗时。

## 2. 总览：从请求到画面

![可观测性](images/metrics_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/27_metrics/images/metrics_flow.html)
> （或本地打开 [`images/metrics_flow.html`](images/metrics_flow.html)）。

一句话心智模型：**中间件打点，直方图聚合，/metrics 暴露，dashboard
渲染，慢请求单独留档。**

## 3. 快速开始

```bash
cd ../../mini-store && go test -race ./internal/metrics/ -v
# 真机：起 ministored 后
curl http://127.0.0.1:9000/metrics | head       # Prometheus 文本
curl http://127.0.0.1:9000/debug/slow | python3 -m json.tool   # 慢请求
go run ./cmd/dashboard -target http://127.0.0.1:9000 -addr :19800
open http://127.0.0.1:19800                      # 单页 dashboard
```

真实输出（/metrics 节选）：

```
# HELP requests_total 请求总数
# TYPE requests_total counter
requests_total 1
# HELP request_duration_seconds 请求耗时（秒）
# TYPE request_duration_seconds histogram
request_duration_seconds_bucket{le="0.001"} 0
request_duration_seconds_bucket{le="0.005"} 1
```

## 4. 核心概念

### Prometheus 文本格式：指标即协议

`/metrics` 输出的每一行都有规矩：`# HELP` 解释、`# TYPE` 声明类型、
`name{label="v"} value` 是数据点。任何 Prometheus server 抓取即可入库
——**兼容格式 = 接入生态**，与实验 20 实现 S3 协议接入 S3 生态同理。
自实现 50 行代码换来对格式的彻底理解。

### 直方图与 P99 的诚实声明

延迟直方图用固定桶（1ms~10s）累计计数。P99 用桶内线性插值**估计**——
实测 99 个值 ≤0.1s + 1 个 0.9s 的长尾，P99 估计 0.1s 而非真实 0.9s。
这是直方图 vs Summary 的经典取舍：直方图可聚合（多实例合并）但分位数
是估计；Summary 精确但不可聚合。生产系统默认直方图。

### 慢请求追踪：阶段分解

超过阈值（200ms）的请求进入环形缓冲（最近 50 条），记录各阶段耗时
（读体/写引擎/落盘）。"慢"从感觉变成可分解的数字：是 body 读得慢
（客户端问题）还是落盘慢（磁盘问题）。

### 读放大与补齐队列：跨实验的指标复用

实验 18 的读放大、实验 22 的补齐进度、实验 16 的成员状态——在各自包里
实现，在 dashboard 汇总。**指标定义在产生处，展示在消费处**。

## 5. 关键代码

```go
// 中间件：计数 + 延迟直方图 + 慢请求判定
func (r *Registry) Middleware(next http.Handler) http.Handler {
    return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
        start := time.Now()
        rec := &statusRecorder{ResponseWriter: w, status: 200}
        next.ServeHTTP(rec, req)
        r.ObserveRequest(req.Method, fmt.Sprint(rec.status),
            req.URL.Path, time.Since(start), nil)
    })
}

// 直方图分位数：桶内线性插值的估计（非精确值）
func (h *Histogram) Quantile(p float64) float64 { ... }
```

坑清单：

- **中间件别双层包裹**：`mux.Handle("/fast", r.Middleware(...))` 再
  `r.Middleware(mux)` 外层再包 → 同一请求计两次（真实踩坑，测试抓出）；
- 直方图分位数是估计值：桶边界决定精度，长尾在最高桶里时只能给出
  "≤最高桶"的结论（要精确 P99.9 得用 Summary 或更多桶）；
- Go 的 `Header().Set("LastModified")` 会规范化成非法头名（实验 20 踩过），
  标准头永远写规范名。

## 6. 文件结构

```
labs/27_metrics/
├── README.md              # 本文档
└── images/                # metrics_flow 三件套

mini-store/internal/metrics/metrics.go       # Counter/Gauge/Histogram/Ring/Registry
mini-store/internal/metrics/metrics_test.go  # 格式/分位数/中间件/慢追踪
mini-store/cmd/ministored/main.go            # /metrics + /debug/slow + 中间件接入
mini-store/cmd/dashboard/main.go             # 单页 dashboard（fetch /metrics 渲染）
```

## 7. 深入要点

**Q：直方图和 summary 的区别？怎么选？**
直方图：服务端分桶计数，客户端（Prometheus）查询时用 `histogram_quantile`
插值估计——可跨实例聚合，分位数是估计。summary：客户端精确算分位数——
精确但不可聚合（多实例的分位数不能相加）。默认直方图；只有单实例精确
分位数需求才用 summary。

**Q：白盒监控（指标埋点）与黑盒监控（探针）的区别？**
白盒（/metrics）回答"为什么慢/哪里退化"；黑盒（定时探活/真实请求探测）
回答"服务现在能不能用"。两者缺一不可：白盒指标再好，端口没监听也无人
知晓。生产用 Prometheus 抓白盒 + Blackbox/云探针做黑盒。

**Q：慢请求追踪的"阶段分解"为什么重要？**
总耗时只回答"慢"，阶段分解回答"哪一段慢"：读 body 慢=客户端问题；
引擎写慢=磁盘问题；元数据查询慢=锁竞争。没有分解的慢请求日志只是
更贵的计数器。

**Q：补齐队列深度持续增长说明什么？**
补齐速度 < 降级产生速度：要么故障太频繁（稳定性问题），要么限速太保守
（容量问题），要么候选节点不足（架构问题）。队列深度是自愈系统最重要
的单一健康指标——持续增长意味着系统在"失血"。

## 8. 总结

mini-store 学会了表达自己：/metrics 的每个数字有名字有类型，慢请求
各阶段耗时留档，dashboard 把它们画成人能看的画面。可观测性不是功能，
是运维的前提。下一篇 [28_chaos](../28_chaos/README.md)：有了可观测性，
就可以放心搞破坏了——混沌测试框架。
