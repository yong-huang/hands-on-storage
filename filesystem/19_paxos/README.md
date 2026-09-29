# 19 · Paxos：两阶段、可竞争、一个值定终身

> 一群节点要对"唯一的一个值"达成一致，且部分节点宕机、消息乱序迟到时也
> 不能选错——这是共识（consensus：多节点对一个值达成不可反悔的一致）问题
> 最纯粹的形态。Paxos（一种在部分节点故障下仍能对单个值达成一致的共识
> 算法）是它的原始解法：任何提案者（Proposer：发起提案的节点）随时可以
> 提案，靠两阶段消息和单调（只增不减）递增的提案编号保证不出错。本实验在
> 5 个 acceptor（表决并记录提案的节点）的离散模拟（时间按事件逐个推进、
> 不模拟真实时延）里跑两个场景——单提案者顺遂当选、双提案者同拍竞争
> ——60 个随机竞争实例全部满足 Safety（安全性：每个实例至多一个值被
> 选定）。

## Background

没有共识算法时，让多台机器对同一个值拍板靠两类直觉做法：要么单主说了算
（主节点挂了就没人拍板），要么少数服从多数举手（消息乱序时，各机器收到
的举手顺序不同，可能记下不同的值）。

痛点在消息不可靠的世界里爆发：网络可以丢包、乱序、延迟，节点可以随时
宕机。此时"多数"本身不再可靠——两台机器各自和不同的多数派通信后，可能
各自认为"大家都同意了"，而两个多数派里存的值并不相同。

Paxos 由 Leslie Lamport 提出、1998 年正式发表，此后成为绝大多数共识系统
的数学基底：Chubby（Google 的分布式锁与配置服务）、ZooKeeper（开源的
分布式协调服务）的内核、Spanner（Google 的全球分布式数据库）的一致性，
都由它仲裁。

## What

**定义**：Paxos 是一种只对"单个值"达成共识的算法：提案者用两阶段消息
说服多数 acceptor 接受同一个值；值一旦被多数派接受（称为被选定，chosen），
任何后续提案都无法再把它改成别的值。

两阶段一张表看懂：

| 阶段 | 提案者做什么 | acceptor 做什么 |
|:---|:---|:---|
| Phase 1：Prepare | 发编号 n 询问（编号是全局唯一、只增不减的整数） | 承诺不再接受编号小于 n 的提案并交出已接受的值（回 Promise 消息） |
| Phase 2：Accept | 带着编号 n 正式提议一个值 | 编号不小于自己的承诺才接受（回 Accepted） |

可以把提案编号想象成银行叫号：号码大的顾客优先办理，柜员承诺"叫过
101 号后就不再回头办理 100 号"。但和叫号不同的是，后来者拿到大号后还要
先打听前面是否已有人办成业务——若已办成，必须替同一个人再办一次（尊重
先到值）。

一句话心智模型：**Prepare 占坑，Accept 落子；编号大者通吃，先到者受
尊重。**

![Paxos 两阶段](images/two_phase.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/19_paxos/images/two_phase.html)
> （或本地打开 [`images/two_phase.html`](images/two_phase.html)）。

看图方法：P0 拿着 n=100 走完 Phase 1，Phase 2 的 Accept 却被拒——因为
P1 的 n=101 已经把 acceptor 的承诺推高了。编号是唯一的通行证：承诺 101
之后，100 的任何写入都被物理拒绝。P1 的 Accept 拿到 3 票，'B' 成为
chosen。

## When to Use

三个"在做什么事时"的场景：

- **实现需要容错的"单值裁决"时**：选主结果、配置开关、提交与否，本质都
  是让多节点对一个值达成不可反悔的一致
- **读 Chubby/ZooKeeper/Spanner 的论文或源码时**：它们的协议描述都以
  Paxos 术语为语法书
- **评审自研协议的安全性时**：Paxos 是"至少要保证什么"的最小参照

何时不适用：需要连续对一串值（日志）达成一致时，直接用 Raft（Paxos 的
工程化后代）更直白；单机或单主加持久化就够的小系统不需要共识。

两者分别见 [18_raft](../18_raft/README.md) 与 Quorum（多数派读写仲裁，
见 [21_quorum](../21_quorum/README.md)）。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|:---|:---|:---|
| Paxos | 单值共识，安全性最小核 | 理解理论、推导一切变体 |
| Raft | 强 leader 加日志连续性约束 | 工程落地首选（见 [18_raft](../18_raft/README.md)） |
| Multi-Paxos | leader 稳定时跳过 Phase 1 | Paxos 的多实例工程化形态 |
| 2PC | 原子提交，但协调者单点阻塞 | 短事务且协调者可靠（见深入问答） |

## Quick Start

前置：Python ≥ 3.12，依赖在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好。

```bash
./paxos.sh              # 一条龙：apply(两场景) -> observe(出图) -> verify(断言) -> clean
./paxos.sh verify       # 只跑断言：Safety / 尊重先到值 / 编号单调
```

脚本四个阶段：

| 阶段 | 在做什么 |
|:---|:---|
| apply | 场景一：单提案者顺遂选定；场景二：双提案者同拍竞争 |
| observe | 出两阶段消息流全景与竞争实例胜者分布 |
| verify | 断言（用程序自动检查性质是否成立）Safety、先到值、编号单调 |
| clean | 清理运行产物 |

apply 的真实输出（5 acceptor，多数派 3）：

```
[场景二] 两个 Proposer 同拍竞争（值 'A' vs 'B'）
  t00 P0 Prepare(n=100) / P1 Prepare(n=101)
  t01   A0 Promise(n=100) ... A4 Promise(n=101)   （每台先后承诺两个编号）
  t01 P0 Accept(100,'A')
  t01   A0 RejectAccept(n=100)          ← promised=101，物理拒绝
  t01 P1 Accept(101,'B')
  t01   A0 Accepted('B') ... Accepted('B')
  t01 ★ CHOSEN 'B' (by P1)
  => chosen = 'B'
```

诚实预期：本实验用错峰启动（两个提案者错开启动时刻）避开活锁（livelock：
双方互相顶掉对方的提案、永远无法完成的循环，见深入问答）；模拟不含真实
网络时延，t00/t01 是模拟时刻；60 个竞争实例里 A、B 都可能胜出，但每个
实例至多一个赢家。

verify 步骤的真实输出：

```
[PASS] 无竞争: 单提案者的值顺利成为 chosen
[PASS] Safety: 60 个竞争实例每个恰有一个 CHOSEN；两值均可能胜出
[PASS] 尊重先到值: P1 的 Phase1 读到了已接受值，选定 'A' 而非自己的 'B'
[PASS] 编号单调: Prepare(3)<5 被拒；Accept(4)<5 被拒；Accept(6) 通过
4/4 断言通过 —— 两阶段 + 单调编号 = 一个值定终身
```

observe 产出图（`output/viz_paxos.png`）：左图是两阶段消息流全景，右图
统计 50 个随机竞争实例的胜者分布——A、B 都会赢，但每个实例只有一个
赢家。

## How It Works

跟随一次完整的两阶段交互：Prepare 占坑 → Accept 落子 → 竞争时编号裁决。

### acceptor 的两条防线

```python
class Acceptor:
    def prepare(self, n):
        if n > self.promised:
            self.promised = n
            return True, self.accepted   # 承诺并交出已接受值
        return False, None               # 已承诺更大的：拒绝

    def accept(self, n, v):
        if n >= self.promised:           # 承诺未被推翻才接受
            self.accepted = (n, v)
            return True
        return False
```

为什么这样写：`prepare` 用严格大于（`n > promised`），承诺只升不降；
`accept` 用大于等于（`n >= promised`）——发出承诺的同一编号仍可完成
Accept。`promised`（已承诺的最大编号）与 `accepted`（已接受的
(编号, 值) 记录）两个字段撑起全部安全性。

你在输出里看到的 `A0 RejectAccept(n=100)` 就来自 `accept` 的拒绝分支：
A0 已承诺 101，编号 100 连门都进不去。

### 尊重先到值：Safety 的心脏

```python
# Proposer 侧：Phase1 多数派满足后
if s["max_accepted"]:
    s["value"] = s["max_accepted"][1]    # 尊重先到值——Safety 的心脏
else:
    s["value"] = p.value
```

Phase 1 不只是占坑，还是侦查：如果某个值可能已被选定，后来者必须提案
同一个值。verify 第 3 条演示了它——P1 读到已接受的 'A' 后，放弃自己的
'B'，选定 'A'。多数派相交（两个多数派必有公共节点）加单调承诺，两道锁
锁死"一个值定终身"。

### 竞争与活锁

两个提案者交错升级编号、互相顶掉对方的 Phase 1，可能永远无法完成——
这是 Paxos 著名的活性缺陷（liveness：好事终会发生，但 Paxos 不承诺它）。
本实验的错峰启动模拟了"不打架"的用法；实践解法是选一个 leader Proposer
只让它提案——正是 Raft 的形态。

## Pitfalls & Q&A

踩坑清单：

- **提案号跨重启不单调**：现象是重启后的提案者拿旧小编号，被全体拒绝；
  解法是落盘上次最大编号，或用时间高位加节点 ID 编码
- **承诺被悄悄推翻**：现象是两个值同时被接受，Safety 破碎；原因是
  `prepare` 里用了大于等于，让小编号也能更新承诺；解法是承诺只升不降
- **撞号的两个提案者**：现象是 acceptor 的承诺被搅乱；原因是编号不全局
  唯一；常见编码是 `round << 8 | node_id`（高位是重试轮次、低位是节点号，
  重试时轮次加一）

深入问答：

**Q：Paxos 和 Raft 到底选哪个？**
自建系统几乎都选 Raft（可理解性约等于可维护性）。Paxos 的价值在于它是
"最小安全性内核"：从它出发能推导出 Multi-Paxos、Fast Paxos、EPaxos 等
全部变体——学会 Paxos 就有了读一切变体的语法书。

**Q：为什么 Phase 1 要"交出已接受值"，只承诺不够吗？**
假设多数派已接受 (5, X)，若新提案者可以随意提案 (7, Y)，多数派再接受
(7, Y) 后两个值都算 chosen——安全性破碎。"读出并采用"让值的传递成为
单向链：一旦 X 可能已选定，所有未来提案只能提案 X。

**Q：活锁问题有解吗？**
Leader-based Multi-Paxos（即 Raft 的形态）、随机退避（重试前随机等待，
错开冲突）、Fast Paxos 的冲突恢复。活性不在 Paxos 的保证范围内——它只
承诺 Safety。

**Q：chosen 之后，acceptor 的 accepted 记录还需要吗？**
需要——大多数 acceptor 暂时失联时，活着的少数派里可能藏着唯一一份已
选定值，新提案者的 Phase 1 要靠它恢复。工程实现（如 Chubby）配合快照
减少这份负担。

**Q：分布式事务（跨多节点、要么全成要么全败的操作）的 2PC 和 Paxos 什么
关系？**
2PC（Two-Phase Commit，两阶段提交：协调者先询问所有参与者、再统一提交）
是"原子提交"不是"共识"——协调者单点且阻塞。

把 2PC 的提交决定交给一个 Paxos 实例，就得到容错的原子提交（Paxos
Commit 的思想）。

完整展开见 [22_distributed_txn](../22_distributed_txn/README.md)。
