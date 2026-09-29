# 28 · 故障检测与恢复：迟滞防误判，判死即重建

> 纠删码与副本都回答了"怎么补数据"，但补的前提是先知道**谁丢了**。
> 磁盘坏掉不发讣告，唯一线索是心跳（节点周期性发送的存活信号）停了
> ——可停两拍就判死，网络一抖就拆组，自己把自己折腾死。本实验把心跳、
> 怀疑、判死、重建做成闭环：迟滞阈值区分"抖动"与"真宕机"，判死后从
> 幸存副本补齐，全程读不中断。读完你将掌握 miss 计数、两级迟滞阈值、
> 判死即重建与恢复读四个机制，并能跑通一次完整的故障演练。

## Background

分布式系统里没有全知的裁判：每个节点只能靠"别人还在不在发心跳"来
猜测对方的生死。检测就是把"猜"变成一套可调参数的机制。

猜太急会误杀：miss（连续丢失的心跳拍数）一拍就判死，网络抖动、GC 停顿
（编程语言运行时暂停程序做垃圾回收的停顿）都会被当成宕机，触发无谓的
数据搬迁——搬完对方其实还活着。

猜太懒会漏杀：等 30 拍才判死，真宕机后数据长时间缺副本，冗余降档，
再坏一台就可能真丢数据。

它如何应运而生：生产系统用两级阈值化解——低级阈值只把节点标记为
"可疑"（改读路由，代价可逆），高级阈值才判死（触发重建，代价大）。
判死之后的重建与恢复读也一并成套。

Ceph monitor（Ceph 集群的监控决策组件）与 HDFS DataNode（HDFS 存数据
的工作节点）的心跳机制都是这个思路的完整版，本实验做的是可验证的
缩小版。

## What

**定义**：故障检测器是这样一台状态机——按周期统计每个节点的连续心跳
丢失数（miss streak），用两级迟滞阈值（hysteresis，用两个门槛把"可逆
动作"与"不可逆动作"分开的防抖设计）驱动它在 alive → suspect → down
三态间迁移，down 一确认就触发重建。

可以把迟滞阈值想象成空调温控的死区：26 度开始制冷、28 度才回温，温度
在 26~28 度之间晃动时压缩机不会反复启停。但和空调不同的是，suspect 档
不只是"不动作"——读流量要立刻避开可疑节点，不等最终判决下来。

![故障检测与恢复工作流](images/failure_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/28_failure_recovery/images/failure_flow.html)
> （或本地打开 [`images/failure_flow.html`](images/failure_flow.html)）。

看图方法：跟着 miss 计数走——每 tick 收不到心跳 streak 加一；连续
2 miss 只进 suspect 观察带（心跳回来就清零回 alive），连续 4 miss 才
判 down 并触发重建，串行把丢失副本补到替换节点后 healed（痊愈，重建
完成的标记）。

一句话心智模型：**心跳停了先怀疑、再判死；判死即重建，重建期间读改
走幸存副本，可用性不降级。**

## When to Use

三个真实场景：

- **给多副本或 EC 集群做监控组件**：判死事件直接触发重建（补齐丢失
  副本），迟滞阈值决定误重建率
- **读路由与负载均衡**：suspect 名单让读流量提前避开可疑节点，不等
  判死就开始兜底
- **调"检测太敏感 / 太迟钝"的参数**：阈值由"抖动分布 × 可接受的
  检测延迟"共同决定，本实验的 2/4 是可演算的最小样本

何时不适用：单机进程监控（进程退出有明确通知，不需要"猜"）；已有
租约或共识层的系统（成员变更由那一层裁决）。

同类检测方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 单阈值判死 | 一条线，抖动误判多 | 抖动极少的稳定内网 |
| 两级迟滞阈值（本实验） | suspect 缓冲带，误判少 | 生产集群通用起点 |
| 租约（lease，带期限的授权） | 授权到期自然失效 | 需要明确的主备切换 |
| 共识组成员协议 | 全组投票裁决成员 | 强一致的成员管理 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./failure_recovery.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./failure_recovery.sh verify       # 只跑断言：迟滞防误判 / 检测延迟 / 重建一致 / 恢复读
./failure_recovery.sh observe      # 只出图：检测时间线 + 重建甘特图
```

apply 重演演示剧本：n3 抖动两拍 → tick 15 真宕机 → 检测 → 重建 →
读统计（每次运行确定一致，节选）：

```
[tick 18] n3 连续 4 miss -> DOWN（检测延迟 3 = DOWN_AFTER-1）
  PG1: n3 -> n0 (tick 18~20) 数据一致=True
  3/3 个副本组 healed，最晚 tick 24
  总读 120 次，成功 120 次（100.0%），其中恢复读 7 次
```

verify 步骤的真实输出：

```
[PASS] 迟滞防误判: n3 抖动 2 拍只到 suspect（tick 9），tick 10 心跳回来streak 清零回 alive，全程零误判 down
[PASS] 检测延迟: tick 15 宕机 -> tick 16 suspect（连续 2 miss）-> tick 18 down（连续 4 miss，延迟 3 = DOWN_AFTER-1）
[PASS] 判死即重建: PG1/PG2/PG3 串行补齐到 n0/n1/n2，最晚 tick 24 全部 healed
[PASS] 数据一致: 3 个替换节点上的重建副本与原数据逐字节一致
[PASS] 恢复读兜底: 120 次读 100% 成功，恢复读 7 次全部发生在 tick 16（suspect）之后
5/5 断言通过 —— 抖动不误判、宕机必判死、判死即重建、读永远可达
```

诚实预期：这是逻辑时钟模拟——心跳由固定剧本生成，tick 是虚拟时间
单位，无真实网络，输出每次运行确定一致；"检测延迟 3 拍"是模型参数
（DOWN_AFTER-1）的推演值，不是实测故障恢复耗时。

observe 产出 `output/detection_timeline.png`（5 节点心跳点阵 +
suspect/down 状态条带）与 `output/rebuild_gantt.png`（重建甘特 +
每 tick 恢复读次数柱状）。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `FailureDetector.tick()` | 每拍更新各节点 miss_streak 并迁移状态 |
| `SUSPECT_AFTER / DOWN_AFTER` | 两级阈值：连续 2 拍怀疑，连续 4 拍判死 |
| `RecoveryManager.on_down(node)` | 判死即排重建：串行补齐到替换节点 |
| `read(group)` | 轮询挑读目标，目标非 alive 就转发幸存副本 |

## How It Works

状态迁移的核心代码只有两级判断（`failure_recovery.py`）：

```python
if v.miss_streak >= DOWN_AFTER:       # 连续 4 miss：真宕机
    v.state = "down"
elif v.miss_streak >= SUSPECT_AFTER:  # 连续 2 miss：先怀疑
    v.state = "suspect"
```

为什么这样写：suspect 只改读路由，误判代价小；down 触发数据搬迁，
代价大——两级阈值把"可逆"与"不可逆"动作分开定价。你在 verify 第 1
条看到的"tick 10 心跳回来 streak 清零回 alive，全程零误判"，就是
抖动最多走到 suspect、被清零拦下的现场。

三个机制解释你在输出里看到的数字：

- **检测延迟是 DOWN_AFTER-1**：宕机发生在 tick 15 的心跳之后，
  15/16/17/18 四拍 miss 到第 4 拍（tick 18）才满阈值——延迟 = 阈值
  减 1 拍计数，再加最多 1 拍相位差。verify 第 2 条逐拍钉住
- **判死即重建**：down 一确认，`RecoveryManager` 给该节点身上的每个
  副本组排重建。PG（placement group，把数据分组的副本管理单位）
  PG1/PG2/PG3 在 n3 上所以重建，PG0 不在就不用——重建范围 = 丢失
  范围。apply 输出"PG1: n3 -> n0 (tick 18~20)"每组 2 tick，最晚
  tick 24 全部 healed
- **恢复读**：读按轮询（依次轮流选择）挑目标节点，目标不是 alive 就
  改读幸存副本并计一次恢复读：

```python
def read(self, group: str) -> tuple[bool, bool]:
    holders = self.holders[group]
    target = holders[self._cursor % len(holders)]   # 轮询挑目标
    self._cursor += 1
    if self.detector.views[target].state == "alive":
        return True, False
    # 健康感知转发：目标 suspect/down，改读幸存副本（数据不丢所以必成功）
    return True, True
```

恢复读的账与 verify 第 5 条对上：120 次读 100% 成功，7 次恢复读全部
发生在 tick 16 进入 suspect 之后——**副本缺着不等于数据不可用**，
转发兜住了可用性。

重建要拷几个片，就是
[27_erasure_code](../27_erasure_code/README.md) 里恢复读放大 ×4 的
落地形态。

## Pitfalls & Q&A

踩坑清单：

- **`CRASH_FROM_TICK` 是不存在的常量**（实际叫 `CRASH_FROM`）：viz 一
  跑就 NameError。跨文件引用常量别凭记忆拼名字
- **down 事件每 tick 都追加一条**：判死后 events 里堆了 12 个 down，
  断言和标注都得取首条
- **想当然给 4 个组排重建**：PG0 的副本根本不在 n3 上，`on_down` 只排
  `node in holders` 的 3 组——重建范围必须等于丢失范围
- **healed 后没删 n3 的读目标**：轮询游标对齐后恢复读自然归零（tick 22
  后每拍恢复读全 0），这不是 bug——读已落在新位置上

深入问答：

**Q：为什么 miss 2 拍就 suspect，却要 miss 4 拍才 down？**
suspect 只改读路由，误判代价小；down 触发数据搬迁，代价大。两道阈值
把"可逆"与"不可逆"动作分开定价，对应生产上标记 out 的两级超时。

**Q：检测延迟为什么是 3（DOWN_AFTER-1）而不是 4？**
宕机发生在 tick 15 的心跳之后，四拍 miss 到第 4 拍（tick 18）才满
阈值——延迟 = 阈值 - 1 拍计数 + 最多 1 拍相位差。

**Q：重建为什么串行一个组一个组做？**
单工人限流：重建的带宽和 IO 都压在幸存副本上，并行全补会把健康节点
拖垮，反而制造下一个故障。生产里对应 backfill（后台批量补齐数据的
重建过程）限速。

**Q：恢复读和 EC 的恢复是一回事吗？**
同一个兜底思想的两种实现：副本组转发 = 读幸存副本（读 1 份）；EC 组
= 凑 k 片解方程，即 [27_erasure_code](../27_erasure_code/README.md)
的 `_solve`。

**Q：数据知道怎么补了，还差什么？**
还差"放哪"：新节点加进来、旧节点退出去时数据怎么搬——一致性哈希
（见 [29_consistent_hash](../29_consistent_hash/README.md)）让增删
节点只迁移一小部分。
