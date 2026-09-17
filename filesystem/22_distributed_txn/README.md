# 22 · 分布式事务：2PC 的阻塞与 Saga 的补偿

> 一个事务要同时改 A、B、C 三台机器——"要么全成、要么全不"这八个字，
> 在单机数据库里是一条 undo log，在分布式里是两套协议的血泪史：**2PC**
> 用原子性换阻塞风险，**Saga** 用可用性换隔离性。本实验把两种命运各跑
> 一遍——2PC 的 IN-DOUBT 现场与 Saga 的逆序补偿现场。

## 1. 为什么需要它

微服务下单笔"转账"横跨三个服务（扣款、入账、记账），每一步都是独立
存储上的本地事务。**没有协调，任何一步失败都会留下半笔交易**——钱扣了
账没记。两派解法：

- **2PC（Two-Phase Commit）**：协调者先问全员"能提交吗"，全 Yes 才下发
  Commit。X/Open XA、MySQL XA 事务、Kafka 的事务协调都是它的化身；
- **Saga**：把事务拆成一串本地事务，每步失败就逆序执行"语义补偿"。
  Seata、Temporal、微服务的编排引擎全是它的现代化身。

本实验给三个参与者注入故障，看两种协议各自走向什么结局。

## 2. 总览：核心机制一图看懂

![2PC 与 Saga](images/two_protocols.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/22_distributed_txn/images/two_protocols.html)
> （或本地打开 [`images/two_protocols.html`](images/two_protocols.html)）。

看图方法：事务起点分岔。上（2PC）：Phase1 锁定+投票、Phase2 下发决定——
协调者在 Phase2 挂掉，参与者会永远卡在"已锁定"（IN-DOUBT）。下（Saga）：
本地事务链立刻生效，失败时逆序冲正——但生效的那几步，外界早就看见了。

一句话心智模型：**2PC 把不确定锁在协议里（阻塞），Saga 把不确定暴露在
业务里（中间态）。**

## 3. 快速开始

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

## 4. 核心概念

### 2PC：两阶段与一个脆弱点

Phase1 全员锁定资源并投票；Phase2 协调者下发唯一决定。**全 Yes 才提交、
一票 No 即全员回滚**——原子性由此而来。脆弱点在 Phase2：协调者下发
commit 后宕机，收不到指令的参与者永远锁着资源等询问——IN-DOUBT 状态，
本实验断言了"部分已提交 + 部分阻塞"的现场。

### Saga：补偿是业务语义

Saga 的每一步都是**立刻生效**的本地事务；失败时逆序执行补偿动作
（debit ↔ credit-back）。补偿不是 undo——它是新的业务操作（退钱不是
"没扣钱"），所以中间态可能被外界观察到（钱已扣但账未入，过了 200ms）。

### TCC：Saga 的显式版本

Try（预留资源）-Confirm（确认）-Cancel（释放预留）把补偿写成三个显式
接口。比 Saga 多一次交互，但把"预留"与"生效"分开，中间态更可控。

易错点：Saga 的补偿必须**幂等且可重试**——补偿本身也可能失败，重试到
成功为止是唯一出路（对账系统是最后防线）。

## 5. 关键代码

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

坑清单：

- 2PC 的协调者日志必须持久化（实验 03 的 WAL）——它决定 commit 的那一刻
  就是"原子性被押上船"的一刻，决定丢了全船人等死；
- Saga 的步骤顺序要**把补偿最难的放最后**——最后一步失败只需补偿一步；
- 补偿动作的并发安全：同一笔交易的重试与超时可能双发补偿，幂等键是
  保命符。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                               # 本文档
├── distributed_txn.sh                      # 主演示脚本：apply/observe/verify/clean
├── distributed_txn.py                      # 核心：2PC + Saga + 故障注入
├── viz.py                                  # 独立可视化：2PC 时序 + Saga 补偿链
├── images/
│   ├── two_protocols.workflow.json         # 图源（Typed JSON IR）
│   ├── two_protocols.html                  # 交互版流程图
│   └── two_protocols.svg                   # 双主题矢量版（README 内嵌）
└── output/
    └── viz_txn.png                         # observe：两种协议的命运图
```

## 7. 深入要点

**Q：为什么不用 Paxos 做事务提交？**
可以——Paxos Commit 把"是否提交"的决定本身做成共识，消除协调者单点
（这就是 Spanner、TiDB 的做法：2PC + 每个参与者的决定由 Paxos 组复制）。
代价是每次事务多一轮多数派 RPC。2PC 是快而脆，Per-Key Consensus 是慢而稳。

**Q：Saga 的中间态真的能容忍吗？**
看业务。扣款到入账之间的 200ms，用户看不到余额变化——可容忍；库存超卖
——不可容忍（需要配合预留/TCC）。中间态可见性是业务决策，不是技术细节。

**Q：2PC 阻塞有多严重？**
参与者锁定资源等待协调者，理论上是**无限期**——协调者磁盘坏了就是
全线锁死。生产实现（MySQL XA）有启发式恢复（heuristic commit/abort），
本质是运维人工拍板打破阻塞。

**Q：三阶段提交（3PC）解决阻塞了吗？**
引入 PreCommit 阶段缓解，但增加了 RTT 且在网络分区下仍可能不一致——
工程上几乎没人用 3PC，要么 2PC+共识，要么 Saga/TCC。

**Q：本实验和实验 21 的 Quorum 什么关系？**
同一笔写写 3 份用 Quorum 保证"读到最新"；跨 3 份不同数据的事务用 2PC
保证"同时生效"。前者是一份数据的横向一致，后者是多份数据的纵向一致。

## 8. 总结

跨节点事务没有免费午餐：**2PC 用阻塞换原子，Saga 用中间态换可用**。
看清自己业务里"原子性"与"可用性"哪个更贵，协议选择就不再是玄学。

下一篇 [23_dist_kv](../23_dist_kv/README.md)：把前面所有零件装进一台真机——
真 TCP 三节点的分布式 KV，客户端一致性哈希路由。
