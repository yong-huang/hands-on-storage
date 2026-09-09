# 17 · GFS 流水线写：链式转发与吞吐

> 一份数据要写 3 个副本，client 逐个推是最朴素的做法——但 client 的上行链路
> 被用 3 次。GFS 的答案：**数据沿链流动**——client 只发给 primary，primary
> 本地落一份再转发 secondary，一环扣一环，ack 从链尾逐级回流。三条链路被
> 重叠起来，client 只付一次传输。本实验给出可测量的对比：同负载下流水线
> 快约 **4 倍**。

## 1. 为什么需要它

写副本慢，慢在传输：16MB 写 3 副本，串行 = client 推 3 次 = 48MB 的上行
流量；流水线 = client 推 1 次，P→S1、S1→S2 各自并行 = client 上行只有
16MB，且三条链路同时忙碌。GFS 论文里这是"分离控制流与数据流"的另一半：
元数据告诉链路成员，数据沿链路流动，控制信息（ack）走最短路径回流。

> 验收：3 副本流水线写吞吐高于逐副本串行写；kill secondary 中途，写要么
> 全成功要么明确报错，不产生"客户端以为成功"的半写。

## 2. 总览：串行、流水线与故障断点

![流水线写](images/pipeline_write.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/17_pipeline_write/images/pipeline_write.html)
> （或本地打开 [`images/pipeline_write.html`](images/pipeline_write.html)）。

一句话心智模型：**数据沿链前进，ack 沿链回流；链断在最弱一环，版本号
保证已写的不会回退。**

## 3. 快速开始

```bash
./pipeline.sh             # 正确性 → 吞吐对比 → kill secondary → 降级策略
```

真实输出（16MB × 3 副本，每跳注入 30ms/MB 链路时延）：

```
=====> [observe] 吞吐对比：16MB×3 副本，串行 vs 流水线
    串行 1.553s vs 流水线 389ms（加速 3.98x，各写 16MB×3 副本）

=====> [destroy] kill secondary：链中断 → 明确报错不产生半写
    报错（符合预期）: pipeline: 链断开于 node1→node2 进程死亡（1/3 副本完整）
```

## 4. 核心概念

### 重叠：收益的真正来源

流水线不是魔法，是**并行调度**：chunk k 在第二跳时，chunk k+1 已进入第一跳
（有界在途控制内存，本实现 4 个 in-flight）。三条链路同时传输，总耗时从
"3 × 总量/带宽"降到"≈ 总量/带宽"。测试注入与数据量成正比的每跳时延来模拟
真实链路，实测加速比稳定在 3.9~4.0×（理论 3× + 调度重叠的毛刺）。

### ack 语义：下游确认，上游才确认

每个 chunk 的确认沿链回流：S2 写稳 → 告诉 S1 → S1 告诉 P → P 告诉 client。
**任何一环失败，client 收到的是明确错误**，而不是一个"可能成功"的响应。
写策略可配：PolicyAll 报错；PolicyQuorum（多数派完整）降级成功并标记
Degraded——取舍与实验 08 完全一致。

### 版本号：失败写的遗产

链断时，已写副本带着新版本号。这不是污染而是遗产：下次写会取"各副本最大
版本+1"，在失败写的基础上继续单调推进。部分成功的副本（标记"部分"）靠
读修复/反熵补齐——失败的写不会被遗忘，也不会被错误地当作成功。

## 5. 关键代码

```go
// 链式转发：本地写 → 转发下游 → 下游 ack 后本级才 ack
walk = func(i int) error {
    if i >= len(c.Nodes) { return nil }
    time.Sleep(c.hopCost(len(chunk)))            // 链路传输时延
    if err := c.Nodes[i].write(key, idx, chunk, version); err != nil {
        return err
    }
    return walk(i + 1)
}

// chunk 以流的方式重叠：有界在途 + 并发转发
sem <- struct{}{}
go func(chunk []byte, idx int) { defer wg.Done(); walk(0) }(chunk, idx)
```

坑清单：

- **goroutine 里不能读还在自增的计数器**：chunk 序号必须在启动前捕获，
  否则 -race 下索引错乱、分片覆盖（真实踩坑）；
- `written` 计数只在**成功**写后自增——否则死亡节点会被误算成"完整副本"
  （真实踩坑，直接推翻了降级判断）；
- 每个 chunk 用独立存储键（`obj#3`），别用同名键互相覆盖——读侧按序拼接。

## 6. 文件结构

```
labs/17_pipeline_write/
├── README.md              # 本文档
├── pipeline.sh            # 主演示脚本：apply/observe/destroy
└── images/                # pipeline_write 三件套

mini-store/internal/pipeline/pipeline.go       # Chain：WriteSerial/WritePipeline
mini-store/internal/pipeline/pipeline_test.go  # 正确性/吞吐/故障/降级
```

## 7. 深入要点

**Q：流水线写为什么快？快在哪个资源上？**
快在把"client 上行链路"这个瓶颈从 3 次占用降为 1 次，同时让副本间链路并行
忙碌。本质是资源重叠调度，不是减少总传输量（副本间总传输不变）。

**Q：链式写的中途失败，怎么保证不产生"半写可见"？**
可见性由元数据提交决定（实验 11 的两阶段）：分片未全部落稳前对象元数据
不提交，客户端 GET 看不到它。链式失败产生的部分分片是 ORPHAN，等 GC。

**Q：为什么 ack 从链尾回流而不是 primary 直接 ack？**
primary 直接 ack 无法知道下游是否收到；链尾的 ack 意味着"整条链都持久了"，
一个信号携带全链信息。这是流水线协议的核心不变量。

**Q：GFS 的流水线与 Raft 日志复制有何异同？**
都是"leader → follower 传播"，但 GFS 流水线是数据管道（字节流，弱一致，
靠 lease+版本防混乱），Raft 是共识日志（强一致，多数派提交语义）。mini-store
两者都有：元数据走 Raft，数据面走流水线——不同的数据用不同的一致性等级。

## 8. 总结

写路径升级为流水线：同负载下吞吐 4 倍，失败语义依然清晰（明确报错或可标记
的降级）。写快了，读也要聪明——下一篇
[18_read_path](../18_read_path/README.md)：副本选择、损坏自动切换与读放大。
