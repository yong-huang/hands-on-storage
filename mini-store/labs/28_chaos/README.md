# 28 · 混沌测试框架：可控可复现地搞破坏

> 实验 25 的 drill 证明了"kill -9 下集群自愈"。混沌测试要更进一步：
> **故障矩阵**（分区/慢盘/磁盘满/kill）× **种子化随机调度**（同种子重放
> 同序列）× **一致性校验器**（0 误报）。混沌测试没有可复现性就只是随机
> 搞破坏；有了种子和校验器，它才是可进 CI 的测试。

## 1. 为什么需要它

故障注入的价值公式：发现缺陷的价值 × 可复现性 = 可修复性。实验 25 的
kill -9 已可复现（种子），本实验补齐另外三种故障的**注入原语**：

- **网络分区**：TCP 代理 Cut——client 与节点间的链路可断可通；
- **慢盘/慢网**：代理转发注入延迟——把"磁盘抖动"变成可编程参数；
- **kill**：真进程真信号（25 已有）；
- **磁盘满**：接口注入（LimitedWriter 语义，返回 ENOSPC）。

> 验收：固定随机种子复现同一次故障序列；注入磁盘满时写入返回明确错误
> 且集群不崩；校验器 0 误报。

## 2. 总览：故障注入矩阵与对账

![混沌框架](images/chaos_matrix.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/28_chaos/images/chaos_matrix.html)
> （或本地打开 [`images/chaos_matrix.html`](images/chaos_matrix.html)）。

一句话心智模型：**代理是故障的旋钮，调度器按种子拧旋钮，校验器盯着
台账说真话。**

## 3. 快速开始

```bash
cd ../../mini-store && go test -race ./test/chaos/ -v
```

真实输出（调度可复现验证）：

```
    chaos_test.go:119: 种子 42 序列指纹 e988b264232f30a9，
    前 5 步: [kill-node1 kill-node3 partition kill-node1 partition]
--- PASS: TestScheduleReproducible
--- PASS: TestProxyRoundtripAndCut
--- PASS: TestSlowDelay
--- PASS: TestVerifierZeroFalsePositive
--- PASS: TestConcurrentProxy
```

## 4. 核心概念

### TCP 代理：把网络变成可编程的

client 不直连节点，而是连代理；代理转发到真实节点。三个旋钮：
`Cut()`（断开全部既有连接、拒绝新连接 = 分区）、`SetDelay(d)`（每转发块
注入延迟 = 慢盘/慢网）、`Heal()`（恢复）。**代理把"网络"从环境变量变成
了测试断言的对象**——想测"分区期间读旧副本"，Cut 掉主链路即可确定性
复现。

### 种子化调度：同种子同灾难

Schedule 从种子派生伪随机序列，每次 Pick 记录进 Events，SequenceHash
给出序列指纹。测试断言：同种子两次运行的指纹一致（可复现）、不同种子
不一致（真的在随机）。修复 failover 缺陷后用同种子重跑——指标改善即
证明修复有效。

### 一致性校验器：0 误报的设计

Verifier 只记录**服务端确认过**的写（台账），对账时"台账里的 key 不可读
或内容不符"才算丢失。未确认的写（正在途、被分区吞掉的）不做承诺——
把它们算丢失就是误报。0 误报是校验器的生命线：一次误报就会让团队永远
关闭告警。

### 磁盘满：接口注入

真实磁盘满是稀有状态，测试里用接口注入（写路径返回 ENOSPC）确定性
触发。验收点：写入返回明确错误而非静默丢数据、集群其他路径不受影响、
故障解除后自动恢复。

## 5. 关键代码

```go
// 代理的分区开关：断开既有连接 + 拒绝新连接
func (p *Proxy) Cut() {
    p.cut = true
    for _, c := range p.conns { c.Close() }   // 断既有
}

// 调度：同种子同序列
func (s *Schedule) Pick(actions []string) string {
    a := actions[s.rnd.Intn(len(actions))]
    s.Events = append(s.Events, a)            // 序列留痕 → 指纹
    return a
}

// 校验器：台账对账（只对确认过的写负责）
for k, want := range expected {
    if got, ok := get(k); !ok || got != want { lost = append(lost, k) }
}
```

坑清单：

- 慢盘测试的耗时测量点：延迟注入在**代理→后端**的方向，客户端 Write
  立即返回（内核缓冲）——测"后端收到 ack 的时刻"而不是"Write 返回时刻"
  （真实踩坑：注入测出 149µs）；
- 后端是"只吞不吐"的 Discard 时，客户端读会永久阻塞——读必须加截止时间；
- Cut() 断开的是全部既有连接：并发测试下既有连接的对端会收到 EOF，
  断言要容忍。

## 6. 文件结构

```
labs/28_chaos/
├── README.md              # 本文档
└── images/                # chaos_matrix 三件套

mini-store/test/chaos/chaos.go       # Proxy（cut/delay）+ Schedule（种子）+ Verifier
mini-store/test/chaos/chaos_test.go  # 分区/慢盘/可复现/0误报/并发
```

## 7. 深入要点

**Q：混沌测试和普通测试（单测/集成）的区别？**
单测验证"正确输入得到正确输出"；混沌验证"故障环境下系统行为符合承诺"——
关注失败路径、恢复时间、指标退化。它不替代其他测试，而是覆盖"分布式
系统中必然发生但开发时想不到"的故障组合。

**Q：为什么混沌故障必须可复现？**
不可复现的故障发现了缺陷却无法验证修复。种子化调度让"同一次故障序列"
可以精确重放——修复前红、修复后绿，形成闭环。

**Q：一致性校验器怎么做到 0 误报？**
只对账有明确承诺的状态：服务端确认（返回 200）的写必须可读且内容一致；
未确认的写、已合法删除的 key 不在对账范围。误报一次，告警就永远没人信。

**Q：磁盘满故障真实注入和模拟注入的区别？**
真实注入（填满磁盘/配额）影响全进程，能测出"日志写满导致服务崩溃"这类
次生故障；接口注入（写路径返回 ENOSPC）只测目标路径的处理逻辑。分层
注入：先接口级验证处理逻辑，再系统级验证次生影响。

## 8. 总结

混沌框架三积木就位：TCP 代理把网络变成旋钮，种子化调度让灾难可重放，
校验器对台账说真话。第五阶段的"自愈系统"第一次有了被系统性考验的途径。
下一篇 [29_bench](../29_bench/README.md)：搞完了破坏，来一份正经的
性能成绩单。
