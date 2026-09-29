# 27 · 可观测性：让系统看得见

> 系统跑起来了，但它是个黑盒：QPS（每秒请求数）多少？P99（99% 请求的
> 耗时分位）几毫秒？慢在哪一步？可观测性（通过系统对外暴露的指标数据
> 理解其内部状态的能力）回答这些问题。本实验不引第三方依赖，自实现
> Prometheus 文本格式的最小集合与单页 dashboard——读完你能看懂
> /metrics 里的每一行，并亲手接上整套观测。

## Background

在没有指标体系之前，判断系统状态靠两样东西：进程还活着吗（探活，定时
发请求确认服务还能否响应）、日志里有没有报错。出了事登录机器翻日志，
靠经验猜。

痛点在于分布式系统的故障大多是"统计显著的退化"而非进程崩溃：P99 从
5ms 涨到 50ms、补齐队列（副本补齐任务的排队长度）持续增长、某节点读
放大（实际读流量被放大的倍数）升高——进程活着，日志无错，但服务质量
已经在退化。这类问题只有持续采集的数字能暴露。

监控体系的三大件因此成为标配：指标（Metrics）回答"系统现在怎么样"，
追踪（Tracing）回答"这次为什么慢"，dashboard（仪表盘）把两者变成人能
看的画面。Prometheus（云原生监控生态的事实标准）的文本格式成了
/metrics 端点的事实标准，本实验直接兼容它。

## What

**定义**：可观测性是系统主动暴露"现在怎么样、为什么慢"的量化数据的
能力。本实验的产出是一个约 50 行的自实现指标库：计数器（只增不减的
累计值）、直方图（把耗时切成区间分别计数）、慢请求环形缓冲，外加渲染
它们的单页 dashboard。

可以把指标系统想象成汽车的仪表盘：转速表对应计数器，时速曲线对应
直方图，行车记录仪对应慢请求留档。但和仪表盘不同的是，这里的每个数字
都能被外部程序按统一文本协议抓走——协议就是接入生态的门票。

![可观测性](images/metrics_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/27_metrics/images/metrics_flow.html)
> （或本地打开 [`images/metrics_flow.html`](images/metrics_flow.html)）。

看图方法：沿一条请求的路径读图——中间件打点，直方图聚合，/metrics
暴露，dashboard 渲染；慢请求另路进入环形缓冲留档。

一句话心智模型：**中间件打点，直方图聚合，/metrics 暴露，dashboard
渲染，慢请求单独留档。**

## When to Use

三个真实场景：

- **退化预警**：盯 P99 与队列深度（如 [22_healer](../22_healer/README.md)
  的补齐队列），在用户感知之前发现劣化
- **慢请求定位**：把一次慢请求分解到各阶段耗时，判断是客户端、磁盘
  还是锁的问题
- **接入监控生态**：/metrics 兼容 Prometheus 格式后，告警、图表与
  历史趋势无需额外开发即可复用

何时不用：一次性脚本与单机小工具，日志够用；黑盒探活也不能被指标替代
——指标再全，端口没监听也无人知晓，两者是互补关系（见下方问答）。

同类观测手段对比：

| 手段 | 回答什么问题 | 局限 |
|---|---|---|
| 白盒指标（/metrics） | 为什么慢、哪里在退化 | 端口没监听时无人知晓 |
| 黑盒探针（定时探活） | 服务现在能不能用 | 不知道为什么 |
| 日志 | 单次请求的细节 | 难以聚合出趋势 |

## Quick Start

前置：Go ≥ 1.22；单元测试在 mini-store 代码库目录执行；真机观测需要
先起一套集群（如 [10_chunk_cluster](../10_chunk_cluster/README.md) 的
`chunk.sh`）。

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

诚实预期：单元测试覆盖格式、分位数、中间件与慢追踪四组断言；/metrics
的计数随请求累积，刚启动时数字很小是正常的；dashboard 需要 Go 与
浏览器，`-addr` 指定监听地址。

## How It Works

### Prometheus 文本格式：指标即协议

`/metrics` 输出的每一行都有规矩：`# HELP` 解释含义，`# TYPE` 声明类型，
`name{label="v"} value` 是数据点。任何 Prometheus server 抓取即可入库。

兼容格式等于接入生态，与 [20_s3_gateway](../20_s3_gateway/README.md)
实现 S3（Amazon 对象存储服务，其 API 已成行业事实标准）协议接入其
生态是同一思路——自实现约 50 行，换来对格式的彻底理解。

### 直方图与 P99：一个诚实的估计值

延迟直方图用固定桶（1ms~10s 的耗时区间，各区间独立计数）累计，P99 用
桶内线性插值估计。实测一组数字：99 个值 ≤0.1s、1 个 0.9s 的长尾，P99
估计为 0.1s 而非真实的 0.9s——桶边界决定精度。直方图可跨实例聚合但
分位数是估计，生产系统默认直方图。

### 慢请求追踪：把"慢"分解成阶段

超过阈值（200ms）的请求进入环形缓冲（固定大小、覆盖最旧槽位的队列，
这里保留最近 50 条），记录读体/写引擎/落盘各阶段耗时。总耗时只回答
"慢"，阶段分解回答"哪一段慢"：读体慢是客户端问题，落盘慢是磁盘问题。

### 指标定义在产生处，展示在消费处

指标定义在产生处，展示在消费处：

- [18_read_path](../18_read_path/README.md) 的读放大
- [22_healer](../22_healer/README.md) 的补齐进度
- [16_heartbeat](../16_heartbeat/README.md) 的成员状态

三个指标都在各自包里实现，最后在 dashboard 汇总。打点代码离产生数据
的逻辑越近，指标口径越不容易漂移。

请求打点的入口是一个 HTTP 中间件（包一层处理函数、在请求前后插入
逻辑的机制），代码在 `internal/metrics/metrics.go`：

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

你在 Quick Start 看到的 `request_duration_seconds_bucket{le="0.005"} 1`
就是 ObserveRequest 写进直方图桶的计数。

## Pitfalls & Q&A

踩坑清单：

- **中间件别双层包裹**：先 `mux.Handle("/fast", r.Middleware(...))`
  再给整个 `mux` 外层再包一次，同一请求会计两次——真实踩坑，单测抓出
- **直方图分位数是估计值**：长尾落在最高桶里时只能给出"≤最高桶"的
  结论，要精确的 P99.9 需要更多桶或 Summary
- **HTTP 头名用规范拼写**：`Header().Set("LastModified")` 会被 Go
  规范化成非法头名（[20_s3_gateway](../20_s3_gateway/README.md) 踩过），
  标准头永远写规范名

深入问答：

**Q：直方图和 Summary 怎么选？**

直方图在服务端分桶计数，查询时插值估计分位数，可跨实例聚合；Summary
（在客户端精确计算分位数的指标类型）精确，但多实例的分位数无法相加。
默认选直方图，只有"单实例内精确分位数"的硬需求才用 Summary。

**Q：补齐队列深度持续增长说明什么？**

补齐速度小于故障产生速度：要么故障太频繁（稳定性问题），要么限速太
保守（容量问题），要么候选节点不足（架构问题）。队列深度是自愈系统
最重要的单一健康指标——持续增长意味着系统在"失血"。

**Q：有了白盒指标，为什么还要黑盒探活？**

两者回答不同问题：指标回答"为什么慢、哪里退化"，探活回答"现在还能不
能用"。生产的标准组合是 Prometheus 抓白盒指标，外加 Blackbox 探针
（主动发真实请求的探测工具）做黑盒探测，缺一不可。
