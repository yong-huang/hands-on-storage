# 21 · 故障检测状态机：在"活着"与"死了"之间加一个"存疑"

> 实验 16 的两态检测（Up/Down）有个致命脾气：一次心跳失败就 Down。GC 停顿
> 2 秒、网络抖动一下，活节点被误判死亡 → 触发数据迁移 → 迁移完节点又活了。
> 解法是加一个**中间态 Suspect（存疑）**：先存疑观察，持续超时才判死。
> 另补运维语义 Draining（排水）：节点主动退役时不再接新数据但服务旧数据。

## 1. 为什么需要它

故障检测的全部难点在**误判的代价不对称**：

| 错误 | 后果 |
|---|---|
| 把活节点判死（误报） | 触发无谓的副本迁移 + 放置抖动 |
| 把死节点判活（漏报） | 写请求持续打进黑洞 |

Up/Suspect/Down 三态让误判有缓冲：错过少量心跳只是 Suspect（降级观察），
心跳恢复自动回 Up（**无需任何人工干预**）；持续超时才 Down。另外一条
**关键正确性规则**：Down 的节点不能被迟到的心跳复活——分区恢复后的
"幽灵心跳"必须重新注册（重新自证身份），否则带着过期认知的节点会重新
污染集群。

## 2. 总览：状态机全图

![故障检测状态机](images/state_machine.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/21_heartbeat_state/images/state_machine.html)
> （或本地打开 [`images/state_machine.html`](images/state_machine.html)）。

一句话心智模型：**Suspect 是抖动缓冲，Down 是单向门（只能重注册穿过），
Draining 是优雅退场的缓冲带。**

## 3. 快速开始

```bash
./heartbeat_state.sh      # 五组验收：抖动缓冲 / Down 路径 / 幽灵心跳 / 排水 / 事件广播
```

真实输出（事件序列断言）：

```
=====> [apply] 抖动容忍：错过部分心跳 → Suspect；心跳恢复 → 回 Up
    状态机事件: node1: Up → Suspect (错过部分心跳（抖动缓冲）) → node1: Suspect → Up (心跳恢复)
--- PASS: TestSuspectIntermediate
```

## 4. 核心概念

### Suspect：可自我恢复的降级态

超 suspectAfter（timeout 的 1/3）未心跳 → Suspect：不参与新放置（保守），
但心跳一来立即回 Up。对比两态方案：同样一次 4s 的 GC 停顿，两态直接 Down
（触发迁移），三态只是 Suspect→Up（无事发生）。

### Down 是单向门

Down 只能被**重新注册**穿过，不能被迟到的心跳穿过。原因：心跳超时意味着
"我们已判定它死亡并可能做了处置"（副本已补齐到别处）；此时一个迟到的
心跳若能复活它，这个节点带着的旧数据视图会污染集群。重新注册 = 声明
"我是新实例"，才能重新入环。

### Draining：主动退役协议

运维想下线一台机器：直接 kill 会造成副本缺口（触发实验 22 的补齐）。
Draining 先声明"不要给我新数据"，等数据迁走再物理下线。Draining 节点
心跳照常（不会被 Sweep 误杀），但不参与放置（`InPlacement()` 返回 false）。

### 事件广播：订阅而非轮询

每次状态转移广播 Event{Node, From, To, Reason}。副本补齐器（22）订阅
Down 事件触发补齐，告警系统订阅全部转移——**状态变化推给关心的人**，
比各组件轮询成员表干净得多。

## 5. 关键代码

```go
// Sweep 的状态机核心： Up → Suspect → Down
switch n.State {
case StateUp:
    if late > r.timeout { r.setState(n, StateDown, "心跳超时"); ... }
    else if late > r.suspectAfter { r.setState(n, StateSuspect, "抖动缓冲") }
case StateSuspect:
    if late > r.timeout { r.setState(n, StateDown, "存疑持续超时"); ... }
}

// Heartbeat：Down 不可被心跳复活（关键规则）
if n.State == StateDown {
    return fmt.Errorf("节点 %s 已 Down，迟到心跳不予复活（请重新注册）", id)
}
if n.State == StateSuspect { r.setState(n, StateUp, "心跳恢复") }
```

坑清单：

- Heartbeat 不能无条件把状态设回 Up——Suspect→Up 合法，Down→Up 是事故；
- 事件广播在持锁的 setState 里同步调用，订阅者必须快（或投递到队列）；
- Draining 与 Down 的互斥：对 Down 节点发起 Drain 报错（都已死，排什么水）。

## 6. 文件结构

```
labs/21_heartbeat_state/
├── README.md              # 本文档
├── heartbeat_state.sh     # 主演示脚本：五组验收
└── images/                # state_machine 三件套

mini-store/internal/cluster/states.go       # Suspect/Draining/Event/OnTransition/Drain
mini-store/internal/cluster/cluster.go      # Sweep/Heartbeat 的状态机逻辑
mini-store/internal/cluster/states_test.go  # 五个状态机场景
```

## 7. 深入要点

**Q：为什么需要 Suspect 中间态？**
误判代价不对称：误报触发昂贵且可能不必要的迁移，漏报只是延迟发现。
Suspect 让"短暂失联"与"确定死亡"分开处理，显著降低误报率，代价只是
检测延迟分级。

**Q：为什么 Down 不能被心跳复活？**
心跳超时后集群可能已经做出处置（补齐副本、重新放置）。迟到心跳可能来自
一个与集群长期分区的节点，它的数据视图是过期的。重新注册等于重新入环
申请，可以附带版本/世代校验（配合实验 14 的 fencing token）。

**Q：Draining 和直接 kill 的区别？**
Draining 是优雅退役：先停写入、迁走数据、再下线，全程无副本缺口；
kill 是故障注入：立即产生缺口、依赖补齐。生产摘除节点永远应该走 Draining。

**Q：事件广播和轮询的取舍？**
广播：低延迟、无重复扫描，但订阅者需要管理生命周期与顺序；轮询：简单、
幂等，但有延迟且浪费。本实现广播用于"触发动作"（补齐/告警），视图查询
仍保留（读最新全量状态）。

## 8. 总结

三态 + 排水 + 事件广播，让"感知故障"从粗糙的两值判断变成带缓冲、带语义、
可订阅的完整机制。感知到 Down 之后该做什么？把数据补回来——下一篇
[22_healer](../22_healer/README.md)：副本补齐器。
