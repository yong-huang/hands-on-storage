# 28 · 故障检测与恢复：迟滞防误判，判死即重建

> 实验 27 的 EC(4,2) 连丢 2 片都能算回来——但那道数学题有个前提：
> 系统得先知道**谁丢了**。磁盘坏掉不发讣告，唯一的线索是心跳停了，
> 可停两拍就判死、网络一抖就拆组，自己把自己折腾死。本实验把心跳、
> 怀疑、判死、重建做成闭环：迟滞阈值区分"抖动"与"真宕机"，
> 判死后从幸存副本补齐，全程读不中断。

## 1. 为什么需要它

容错的第一步不是恢复，是**发现**。分布式系统里没有全知的裁判：
每个节点只能靠"别人还在不在发心跳"来猜测对方的生死。猜太急
（miss 一拍就判死）会把网络抖动、GC 停顿误杀成宕机，触发无谓的
数据搬迁；猜太懒（等 30 拍）真宕机后数据一直缺副本，再坏一台就丢。
本实验把"猜"做成状态机，判死之后的重建与恢复读完整跑通——
Ceph monitor 与 HDFS DataNode 心跳的缩小版。

## 2. 总览：核心机制一图看懂

![故障检测与恢复工作流](images/failure_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/28_failure_recovery/images/failure_flow.html)
> （或本地打开 [`images/failure_flow.html`](images/failure_flow.html)）。

看图方法：跟着 miss 计数走——每 tick 收不到心跳 streak 加一，连续
2 miss 只进 suspect 观察带（心跳回来就清零），连续 4 miss 才判 down
并触发重建，串行把丢失副本补到替换节点后 healed。

一句话心智模型：**心跳停了先怀疑、再判死；判死即重建，重建期间
读改走幸存副本，可用性不降级。**

## 3. 快速开始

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

observe 产出 `output/detection_timeline.png`（5 节点心跳点阵 +
suspect/down 状态条带）与 `output/rebuild_gantt.png`（重建甘特 +
每 tick 恢复读次数柱状）。

## 4. 核心概念

### 心跳与 miss 计数

每 tick 全员上报一拍心跳，收到就 `miss_streak = 0`，收不到就 +1。
计数是迟滞的原料：单拍丢失不改变状态，**连续**丢失才升级。

### 迟滞阈值：suspect 是 down 前的缓冲带

```python
if v.miss_streak >= DOWN_AFTER:       # 连续 4 miss：真宕机
    v.state = "down"
elif v.miss_streak >= SUSPECT_AFTER:  # 连续 2 miss：先怀疑
    v.state = "suspect"
```

两级阈值就是迟滞（hysteresis）：抖动 miss 2 拍最多走到 suspect，
心跳回来 streak 清零、状态回 alive，**从不误判 down**；真宕机则
一路走到 down。suspect 还有副业——读流量立刻避开它，不等判决。

### 判死即重建：串行补齐到替换节点

down 一确认，`RecoveryManager` 给该节点身上的每个副本组排重建
（PG1/PG2/PG3，PG0 不含 n3 无需重建），单工人串行、每组 2 tick，
从幸存副本拷到替换节点、核对一致才标 healed——27 的恢复读放大
在这里就是"重建要拷几个片"。

### 恢复读：健康感知转发

读按轮询挑目标节点，目标不是 alive 就改读幸存副本并计一次恢复读。
120 次读全程 100% 成功：**副本缺着不等于数据不可用**，转发兜住了。

## 5. 关键代码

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

坑清单（开发中真实踩到）：

- **`CRASH_FROM_TICK` 是不存在的常量**（实际叫 `CRASH_FROM`）：viz 一跑就 NameError——跨文件引用常量别凭记忆拼名字；
- **down 事件每 tick 都追加一条**：判死后 events 里堆了 12 个 down，断言和标注都得取首条 `next(t for t, k in events ...)`；
- **想当然给 4 个组排重建**：PG0 的副本根本不在 n3 上，`on_down`
  只排 `node in holders` 的 3 组——重建范围=丢失范围；
- **healed 后不删 n3 的读目标**：轮询游标对齐后恢复读自然归零（tick 22 后 per_tick 全 0），不是 bug——读已落在新位置上。

## 6. 文件结构

```
28_failure_recovery/
├── README.md                            # 本文档
├── failure_recovery.sh                  # 主演示脚本：apply/observe/verify/clean
├── failure_recovery.py                  # 核心：FailureDetector/RecoveryManager + 演示剧本
├── viz.py                               # 独立可视化：检测时间线 + 重建甘特图
├── images/
│   ├── failure_flow.workflow.json       # 图源（Typed JSON IR，schema v2）
│   └── failure_flow.html / .svg         # 交互版工作流图 + 矢量版（README 内嵌）
└── output/                              # 运行产物（脚本生成）
    └── detection_timeline.png / rebuild_gantt.png   # 时间线 + 甘特图
```

## 7. 深入要点

**Q：为什么 miss 2 拍就 suspect，却要 miss 4 拍才 down？**
suspect 只改读路由，误判代价小；down 触发数据搬迁，代价大——
两道阈值把"可逆"与"不可逆"动作分开定价，对应生产上标记 out
的两级超时。

**Q：检测延迟为什么是 3（DOWN_AFTER-1）而不是 4？**
宕机发生在 tick 15 的心跳之后，15/16/17/18 四拍 miss 到第 4 拍
（tick 18）才满阈值——延迟 = 阈值 - 1 拍计数 + 最多 1 拍相位差。

**Q：重建为什么串行一个组一个组做？**
单工人限流：重建的带宽和 IO 都压在幸存副本上，并行全补会把
健康节点拖垮，反而制造下一个故障。生产里对应 backfill 限速。

**Q：恢复读和实验 27 的 EC 恢复是什么关系？**
同一个兜底思想的两种实现：副本组转发=读幸存副本（读 1 份）；EC 组=凑
k 片解方程——把 `read()` 换到 EC 池，恢复路径就是 27 的 `_solve`。

## 8. 总结

本实验把"发现故障"做成可验证的闭环：**迟滞阈值让抖动止步于
suspect（零误判），真宕机 3 拍判死、3 组重建 tick 24 全 healed，
120 次读 100% 可用**——检测、判死、重建、恢复读四环相扣。

下一篇 [29_consistent_hash](../29_consistent_hash/README.md)：数据
知道怎么补了，还差知道**放哪**——一致性哈希用环形空间让节点增删
只搬邻居的数据，看虚拟节点怎么把分布抹匀。
