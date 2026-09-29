# 26 · 同步复制协议模拟：全部 ack 才返回

> 单机存储挡不住"机器会挂"：盘一坏、机器一宕，数据整体消失。可靠性
> 必须跨机器——同步复制让写请求同时落到多台：primary（主副本节点）写
> 本地，并行发给全部 replica（副本节点），收齐 ack（确认回执）才向客户
> 端返回成功。读完你将掌握"写路径为何等全部 ack、副本状态机、strict /
> degraded / resync 三种故障策略"三个核心概念，并能跑通 1 primary +
> 2 replica 的故障演练：杀副本、降级写、差量补齐全流程可复现。

## Background

磁盘会坏、机器会宕、电源会断。单机方案里最常用的是 RAID（把多块盘
组成一个逻辑盘、用冗余抗盘故障的技术），但它容得了盘错，容不了整台
机器故障——机器一挂，上面一切精打细算都是整体消失。

出路是把数据复制到多台机器。复制立刻撞上第一道分水岭：**什么时候向
客户端说"写成功"？**异步复制（primary 落盘就返回）快，但 primary 挂了
可能丢掉已确认的数据；同步复制（等全部副本 ack 才返回）慢一点，但只要
副本数够就不丢。

痛点在于同步不等于省心：写的过程中副本挂了怎么办？挂掉的副本救回来
数据是旧的，怎么补齐？拒写和续写各要付出什么代价？

它如何应运而生：成熟的复制协议给出三件套——副本不全时要么 strict
拒写保一致、要么 degraded 多数派续写记降级窗口，恢复后 resync 差量
补齐。本实验把这套机制做成可验证的 Python：故障注入、降级、补齐
真实跑通，逻辑时钟模拟可复现。

## What

**定义**：同步复制是一种写确认协议——primary 先写本地，再并行把写
请求发给所有存活副本，收到全部 ack 才向客户端返回成功；任何一条复制
没完成，这次写就不算数。

可以把 primary 想象成会议主持人：自己先落笔，再把决议同时发给两位
记录员，等两人都回"记好了"才宣布散会。但和会议不同的是，少一位
记录员时主持人还有第二个选择——标记"本次决议可能不全"继续开会，
并把这段"可能不全"的时间记进账本（存储里叫降级窗口）。

![同步复制时序](images/replication_seq.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/26_sync_replication/images/replication_seq.html)
> （或本地打开 [`images/replication_seq.html`](images/replication_seq.html)）。

看图方法：跟着一次 `write(lba, data)` 走——lba 是逻辑块地址（数据的
逻辑编号）。client 发请求，primary 先写本地、再**并行**发给两个
replica，ack 全回到 primary 才返回；半路任何一条复制箭头断了，就
走不到返回箭头。

一句话心智模型：**同步复制 = primary 写本地 + 并行发副本 + 全部 ack
才返回；少数派故障用降级窗口记账，恢复后 resync 还账。**

## When to Use

三个真实场景：

- **元数据、账务类数据**：丢一条就是事故，选同步复制，用确认数量换
  持久性
- **日志、指标类数据**：丢几条可以接受，异步复制更便宜，不必为
  用不上的强保证付延迟
- **评估分布式存储的持久性宣传**：追问"写成功"到底是几个副本落盘
  才返回——这是复制协议的第一参数

何时不适用：单机内抗盘故障用 RAID 已够；跨地域长距离同步复制的往返
延迟太大，通常退到半同步或仲裁节点方案。

同类复制方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| RAID | 单机内抗盘错，不容整机故障 | 单机服务器的盘保护 |
| 异步复制 | primary 落盘即返回，故障可能丢已确认写 | 可容忍丢失的日志/指标 |
| 同步复制（本实验） | 全部 ack 才返回，不丢已确认写 | 账务、元数据等强持久需求 |
| 半同步/仲裁 | 至少 k 个 ack 即返回 | 长距离跨机房部署 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./sync_replication.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./sync_replication.sh verify       # 只跑断言：逐字节一致 / 读回相同 / 降级窗口 / resync / strict
./sync_replication.sh observe      # 只出图：复制时序甘特 + 副本状态时间线
```

apply 重演演示剧本：正常写 10 条 → 杀 replica1 → 降级写 5 条 →
resync → 全员对账（每次运行确定一致，节选）：

```
  write(lba=10) degraded=True，完成于 tick 44（仅 1 个 ack）
  三副本逐字节一致: True
  总写入 15 条 / 最终时钟 tick 65 / 降级窗口 [40, 60)
```

verify 步骤的真实输出：

```
[PASS] 同步复制: 正常写 10 条，primary/replica1/replica2 逐字节一致
[PASS] 读路径: 任一副本读回 lba=7 与 primary 完全相同
[PASS] 降级写: 2/3 多数派继续写 5 条且健康副本一致，降级窗口 [tick 40, ?) 已记录
[PASS] resync: 补齐 5 条差量，三副本重新逐字节一致
[PASS] strict: 副本 2/3 时 write(lba=99) 被拒，primary 不留脏数据
5/5 断言通过 —— 同步复制 = 全部 ack 才返回，降级与补齐都有账可查
```

诚实预期：这是逻辑时钟（logical clock，用递增计数 tick 代替真实时间
推进事件）模拟，无真 socket、无真实网络延迟，输出每次运行确定一致；
4 tick 的写延迟是模型推演值，不是实测网络数字。

observe 产出 `output/replica_timeline.png`（写请求分叉到两副本的 ack
时序甘特——按时间轴展开的条形图，红底=降级窗口）与
`output/replica_state.png`（状态条带）。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `ReplicaGroup.write(lba, data)` | 发起一次写：按策略分发并等待 ack |
| `policy` | `"strict"` 副本不全拒写 / `"degraded"` 多数派续写 |
| `Replica.state` | 副本状态：alive / syncing / failed |
| `resync()` | 故障副本恢复后差量补齐 |

## How It Works

核心是 `ReplicaGroup.write()`（`sync_replication.py`）：

```python
def write(self, lba: int, data: bytes) -> WriteRecord:
    rec = WriteRecord(self._next_id, lba, issued_at=self.clock)
    targets = [r for r in self.replicas if r.state == ReplicaState.ALIVE]
    if len(targets) < len(self.replicas):
        if self.policy == "strict":
            rec.rejected = True          # 副本不全：拒绝写，保强一致
            return rec
        rec.degraded = True              # 多数派继续写，记降级窗口
    self.primary.write(lba, data)        # primary 先落本地
    for r in targets:                    # 并行发给所有存活副本
        self._send("write", "primary", r.name, rec.write_id, lba, data)
    self._drain_until(lambda r: len(r.acks) == len(targets))
    rec.done_at = self.clock             # 全部 ack 到齐才打完成时间戳
    return rec
```

为什么这样写：`done_at` 只在全部 ack 到齐后才打——"写成功"的定义
被压缩在这一行。你在 apply 输出里看到的"degraded=True，完成于 tick 44
（仅 1 个 ack）"，就是副本挂掉后 `len(targets)` 变小、ack 门槛随之
降低的现场。

三个机制解释你在输出里看到的数字与断言：

- **写延迟 4 tick**：链路单程 2 tick，复制 + ack 两跳共 4 tick——
  写延迟由最慢的副本决定。易错点：本地写与发副本并行，不在关键路径；
  若算成串行前置就是 5 tick
- **副本状态机**：`alive --kill--> failed --revive--> syncing
  --resync--> alive`。revive 不直接回 alive——上线时数据是旧的，
  补齐差量才配再收写
- **strict**：副本 3 → 2 时拒绝写（verify 第 5 条：`write(lba=99)` 被拒，
  primary 不留脏数据），在 CAP（一致性 Consistency、可用性 Availability、
  分区容错 Partition tolerance 不可兼得的权衡框架）里选一致性
- **degraded**：判定 2/3 仍是多数派（Quorum，超过半数的节点集合）继续
  写，把窗口 `[start, end)` 记进账本
- **resync**：恢复后逐条对账 SHA-256 校验和（给数据算的定长"指纹"），
  不一致就整块重抄

降级窗口的账要两头对：verify 第 3 条确认降级期间健康副本间仍逐字节
一致（一致性没坏），第 4 条确认 resync 后三副本重新一致（持久性收敛）。

## Pitfalls & Q&A

踩坑清单：

- **heapq（Python 标准库的最小堆，每次弹出最小元素）推 dataclass 报
  `'<' not supported`**：同 tick 消息无法比较大小。堆里改推
  `(deliver_at, seq, msg)` 三元组，seq 兜底同刻次序
- **revive 直接设 ALIVE 是错的**：复活节点数据是旧的，必须走
  FAILED → SYNCING → resync → ALIVE，状态机上不能抄近路
- **strict 拒写必须一事无成**：先写本地再判副本数，strict 就留了
  脏数据；判定要在任何写入之前
- **降级窗口 end=None 表示"未恢复"**：revive 时才回填终点，否则对账
  变成 `[40, None)`——verify 第 3 条专门卡这个

深入问答：

**Q：3 副本 200% 冗余，到底买了什么？**
容忍 2 台同时故障（2/3 是多数派下界）+ 读可分摊 3 份，代价是每字节
落 3 份。纠删码能用 50% 冗余容忍同样的 2 片丢失，见
[27_erasure_code](../27_erasure_code/README.md)。

**Q：degraded 写会破坏一致性吗？**
不会立刻——健康副本间仍同步一致；风险是**持久性**：窗口内再挂一台，
已确认的写就凑不齐多数派，所以窗口记录与 resync 收敛缺一不可。

**Q：resync 期间能服务读吗？**
可以读其他副本（或读旧值并标注），本节点在补齐前不参与写。"检测故障
→ 重建副本"的完整闭环见
[28_failure_recovery](../28_failure_recovery/README.md)。

**Q：写延迟为什么是 4 tick？**
链路单程 2 tick × 复制/ack 两跳；本地写与发副本并行、不在关键路径，
若串行就是 5 tick——并行是同步复制唯一的延迟补偿。
