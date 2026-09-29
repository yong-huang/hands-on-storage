# 22 · 分布式事务：2PC 的阻塞与 Saga 的补偿

> 一笔"转账"（一个事务：一组要么整体成功、要么整体不生效的操作）要同时
> 改 A、B、C 三台机器上的数据。"要么全成、要么全不"，单机数据库里是一条
> undo log（先把旧值记下来、失败时照着撤销的日志），分布式里是两套协议：
> **2PC**（Two-Phase Commit，两阶段提交：先问各台机器能否提交、再统一
> 下令的协议）用原子性（要么全部生效、要么全部不生效）换阻塞风险；
> **Saga**（把长事务拆成一串单机小事务、失败时逐个反向补偿的模式）用
> 可用性换中间态（外界看得见的半完成状态）。本实验把两种命运各跑一遍。

## Background

单机时代，"要么全成、要么全不"是数据库的现成能力：把多条写操作包进一个
事务提交，数据库靠 undo log 保证——半路失败就按旧值全部撤销，谁也看不见
半笔交易。

微服务（把单体应用拆成一组独立部署、各自持有存储的小服务的架构）把这个
前提打破了。一笔转账 = 扣款服务减钱 + 入账服务加钱 + 记账服务写流水，
三步落在三个独立存储上，每步都只是一个单机事务。

痛点随之而来：没有协调，任何一步失败都会留下半笔交易——钱扣了，账没记，
对账时才发现。

工程界的两派解法：一派用一个中间人先问全员、再统一下令，代价是中间人
失联时全员干等；另一派放弃"整体生效"，把流程拆成小步骤、失败时倒着逐步
撤销，代价是中间状态外界可见。本实验给参与者注入故障，看两派各自的结局。

## What

**定义**：分布式事务是一种协调机制，让分布在多台机器上的多个本地事务
（每台数据库内部"要么全成、要么全不"的执行单元）作为一个整体生效，
或者作为一个整体取消。

它的两条经典路线：

- **2PC**：一种两阶段提交协议。协调者（负责询问与下发决定的角色）先让
  每个参与者（被协调的节点）锁定资源并投票，全员 YES 才统一下发
  commit（正式生效的指令）。
- **Saga**：一种拆步补偿模式。每步本地事务立刻生效，某步失败时按相反
  顺序执行补偿动作（如 credit-back 退钱，抵消之前的 debit 扣钱）。

可以把 2PC 想象成一场婚礼：司仪先问全场"有人反对吗"，全员沉默才宣布
礼成。但和婚礼不同的是，宣布完司仪就晕倒的话，宾客会举着问题永远站在
原地——阻塞风险就长在这里。

可以把 Saga 想象成网购失败后的自动退款：订单流程走一半断掉，系统把已扣
的钱逐笔退回。但和"时光倒流"不同的是，退款本身是新的真实交易，退完之前
账户一直处于中间态，外界看得见。

![2PC 与 Saga](images/two_protocols.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/22_distributed_txn/images/two_protocols.html)
> （或本地打开 [`images/two_protocols.html`](images/two_protocols.html)）。

看图方法：事务起点分岔。上（2PC）：Phase 1 锁定+投票、Phase 2 下发决定
——协调者在 Phase 2 挂掉，参与者会永远卡在"已锁定"。下（Saga）：本地
事务链立刻生效，失败时逆序冲正——但生效的那几步，外界早就看见了。

一句话心智模型：**2PC 把不确定锁在协议里（阻塞），Saga 把不确定暴露在
业务里（中间态）。**

## When to Use

三个真实场景：

- **微服务转账/下单要"同时生效"**，且所有参与方都是支持 XA（X/Open XA，
  数据库厂商遵循的两阶段提交接口标准，MySQL XA 是其实现）的数据库——选
  2PC，用阻塞换原子性
- **跨服务长流程**：订票 = 扣款 → 锁座 → 出票。扣款成功后出票失败，
  业务上退钱即可接受——选 Saga，用中间态换可用性
- **资金/库存要求中间态不可见**，又嫌 2PC 慢——选 TCC（Try-Confirm-
  Cancel：预留资源、确认、释放预留三个显式接口的补偿模式）

何时不适用：数据都在一个数据库里，直接用本地事务；异步链路能用幂等
（同一操作执行多次与执行一次效果相同）重试加事后对账解决的，不必引入
分布式协议的协调成本。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 本地事务 | 单库内保证，无跨机协调 | 数据全部在一个数据库里 |
| 2PC | 强原子；协调者失联则参与者阻塞 | 全员支持 XA，强一致是硬要求 |
| TCC | 显式预留，中间态不可见，业务改造量大 | 资金/库存，比 2PC 少锁资源 |
| Saga | 立即生效+逆序补偿，中间态可见 | 长流程，业务能容忍短暂中间态 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。本实验是单进程模拟，
不需要网络。

```bash
./distributed_txn.sh              # 一条龙：apply(三场景) -> observe(出图) -> verify(断言) -> clean
./distributed_txn.sh verify       # 只跑断言：原子性 / 一票否决 / 阻塞 / 补偿
```

apply 的真实输出（转账：A 扣 100、B 加 100、C 记流水，C 故障）：

```
--- 2PC：C 在 commit 阶段失败（更危险）---
  prepare(A) -> YES
  prepare(B) -> YES
  prepare(C) -> YES
  commit(A) -> OK
  commit(B) -> OK
  commit(C) -> FAIL
  !! 协调者已决定 commit，该参与者却失败：阻塞/需人工介入
  结局: IN-DOUBT | A 的 committed={'txn1': 'transfer-100@A'}

--- Saga：三步走，第 3 步失败，逆序补偿前两步 ---
  debit(A) -> OK
  credit(B) -> OK
  log(C) -> FAIL
  compensate: credit-back(A) -> OK
  compensate: debit-back(B) -> OK
  => COMPENSATED
  A 的最终 committed: {}（扣款被补偿退回）
```

两张"判决书"这样读：2PC 场景里 C 的失败发生在 commit 阶段，A、B 已经
生效、C 没生效，结局是 IN-DOUBT（参与者卡在"提交还是回滚"两不靠的
悬置状态），需要人工介入；Saga 场景里第 3 步失败触发逆序补偿，A 的扣款
被退回，结局 COMPENSATED（已补偿，回到事务前的状态）。

verify 步骤的真实输出：

```
[PASS] 2PC 提交: 三参与者同时生效——原子性
[PASS] 2PC 一票否决: 任一 prepare 为 NO，全员 ABORTED、零残留
[PASS] 2PC 脆弱点: commit 阶段失败 -> 部分提交+阻塞
[PASS] Saga 补偿: 失败后逆序冲正，A/B 回到事务前状态
[PASS] Saga 成功路径: 三步全部生效，无补偿触发
5/5 断言通过 —— 2PC 买原子性付阻塞，Saga 买可用性付中间态
```

observe 产出图（`output/viz_txn.png`）：左图 2PC 时序（commit 阶段断裂的
现场），右图 Saga 的前向执行与后向补偿链。

两个协议在输出里用到的动作速览：

| 动作 | 属于 | 含义 |
|---|---|---|
| `prepare(key, value)` | 2PC | Phase 1：锁定数据并投票 YES/NO |
| `commit(key)` | 2PC | Phase 2：正式生效 |
| `abort(key)` | 2PC | 一票否决后全员回滚、解锁 |
| `debit / credit / log` | Saga | 依次立刻生效的本地事务 |
| `credit-back / debit-back` | Saga | 失败时逆序执行的补偿动作 |

## How It Works

### 2PC：两阶段与一个脆弱点

Phase 1 全员锁定资源并投票，Phase 2 协调者下发唯一决定。核心代码
（`distributed_txn.py`）：

```python
def two_pc(participants, key, value):
    votes = [p.prepare(key, value) for p in participants]   # Phase 1
    if all(votes):
        for p in participants:                              # Phase 2
            if not p.commit(key):
                return {"outcome": "IN-DOUBT"}   # 协调者已决定，无法回头
        return {"outcome": "COMMITTED"}
    for p in participants:
        p.abort(key)                        # 一票否决 -> 全员回滚
    return {"outcome": "ABORTED"}
```

为什么这样写：commit 阶段失败时直接返回 IN-DOUBT，而不是尝试回滚——
因为协调者已在 Phase 2 对外宣布"提交"，A、B 可能已经生效，此时再发
回滚指令，同一个事务会在不同机器上走出相反的结局。把不确定交给人工，
是两阶段协议的诚实做法。

你在输出里看到的 `commit(C) -> FAIL` 之后紧跟的"阻塞/需人工介入"与
`结局: IN-DOUBT`，就来自这个分支；verify 第 3 条断言盯的正是"部分已
提交 + 部分阻塞"这个现场。

### Saga：补偿是业务语义

Saga 的每一步都是立刻生效的本地事务；失败时按已完成步骤的**逆序**执行
补偿（debit ↔ credit-back）：

```python
def saga(participants, steps, fail_at):
    done, failed = [], False
    for step, target, arg in steps:         # 前向：本地事务逐个生效
        if target == fail_at:
            failed = True; break
        participants[target].committed[step.action] = arg
        done.append((step, target, arg))
    if failed:
        for step, target, _ in reversed(done):   # 逆序补偿
            participants[target].committed.pop(step.action)
    return ...
```

为什么逆序：步骤之间有依赖（B 的入账以 A 的扣款为前提），撤销必须反着
走——先退 B 的入账、再退 A 的扣款。输出里 `compensate: credit-back(A)`
排在 `debit-back(B)` 之前，对应 `reversed(done)` 的遍历顺序。

补偿不是 undo——它是新的业务操作（退钱不是"没扣钱"），所以中间态可能
被外界观察到（钱已扣但账未入，过了 200ms）。这要求补偿**幂等且可重试**：
补偿本身也可能失败，重试到成功为止是唯一出路（对账系统是最后防线）。

### 协调者的日志决定生死

2PC 的协调者在下发 commit 前必须先把决定写入持久日志——WAL（预写日志：
先把操作记录落盘、再执行操作，崩溃后照日志恢复）的用法，机制见
[03_wal_journal](../03_wal_journal/README.md)。决定落盘的那一刻，就是
原子性"押上船"的一刻；日志丢了，所有参与者只能悬置等待。

## Pitfalls & Q&A

踩坑清单：

- **协调者日志必须持久化**：用 WAL（预写日志：先把操作落盘、再执行，
  崩溃后照日志恢复，见 [03_wal_journal](../03_wal_journal/README.md)）
  记下决定——决定丢了全船人等死；
- **Saga 步骤顺序要把补偿最难的放最后**：最后一步失败只需补偿一步，
  第一步失败却要补偿整条链
- **补偿的并发安全**：同一笔交易的重试与超时可能双发补偿，幂等键
  （业务里唯一标识一笔操作的编号，用于去重）是保命符
- **中间态窗口要向调用方如实暴露**：扣款到入账之间的 200ms，查询余额
  应返回"处理中"，而不是假装无事发生

深入问答：

**Q：为什么不用 Paxos 做事务提交？**
可以。Paxos（让多数节点就同一个值达成一致的共识协议）Commit 把"是否
提交"的决定本身做成共识，消除协调者单点——Spanner（Google 的全球分布式
数据库）、TiDB（开源分布式数据库）都是这个路数。

代价：每次事务多一轮多数派 RPC（跨机器的过程调用）。2PC 快而脆，
Paxos 慢而稳。

**Q：Saga 的中间态真的能容忍吗？**
看业务。扣款到入账之间的 200ms，用户看不到余额变化——可容忍；库存
超卖——不可容忍（需要改用预留/TCC）。中间态可见性是业务决策，不是
技术细节。

**Q：2PC 阻塞有多严重？**
参与者锁定资源等待协调者，理论上是无限期——协调者磁盘坏了就是全线
锁死。生产实现（MySQL XA）有启发式恢复（heuristic commit/abort）：运维
人工拍板"就当它提交了"，本质是打破协议、接受不一致风险。

**Q：三阶段提交（3PC）解决阻塞了吗？**
引入 PreCommit 阶段缓解，但多一轮 RTT（Round-Trip Time，一次网络往返
的耗时），且网络分区（网络被割成互不相通的几块）下仍可能不一致——
工程上几乎没人用 3PC，要么 2PC 加共识，要么 Saga/TCC。

**Q：和 Quorum 什么关系？**
Quorum（读写按多数派确认的一致性策略，见
[21_quorum](../21_quorum/README.md)）管同一份数据的横向一致：写 3 份、
读多数派。2PC 管跨多份数据的纵向一致：同时生效。
