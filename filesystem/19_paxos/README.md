# 19 · Paxos：两阶段、可竞争、一个值定终身

> Raft 用"选主"简化了世界，Paxos 是没有这层糖的原始形态：任何提案者随时
> 可以提案，靠两阶段 RPC 和单调编号达成一致。本实验在 5 个 acceptor 的
> 离散模拟里跑两个场景——单提案者顺遂当选、双提案者同拍竞争——60 个随机
> 竞争实例全部满足 Safety：**每个实例至多一个值被选定**。

## 1. 为什么需要它

Paxos 是分布式共识的数学基底：Chubby/ZooKeeper 的内核、Spanner 的一致性、
无数系统的" juste 一个数值"都由它仲裁。它比 Raft 更难教，因为它把复杂性
留在了交互时序里而不是角色分工里——**Prepare 的编号就是一切**：编号大的
提案天然压过小的，acceptor 的 Promise 是一条单调防线。

理解 Paxos 后再看 Raft，会发现 Raft = Paxos + 强 leader + 日志连续性约束。
两者 Safety 同源，liveness 策略不同。

## 2. 总览：核心机制一图看懂

![Paxos 两阶段](images/two_phase.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/19_paxos/images/two_phase.html)
> （或本地打开 [`images/two_phase.html`](images/two_phase.html)）。

看图方法：P0 拿着 n=100 走完 Phase1，Phase2 的 Accept 却被拒——因为 P1 的
n=101 已经把 acceptors 的 promised 推高了。编号是唯一的通行证：**承诺 101
之后，100 的任何写入都被物理拒绝**。P1 的 Accept 拿到 3 票，'B' 成为
chosen。

一句话心智模型：**Prepare 占坑，Accept 落子；编号大者通吃，先到者受尊重。**

## 3. 快速开始

```bash
./paxos.sh              # 一条龙：apply(两场景) -> observe(出图) -> verify(断言) -> clean
./paxos.sh verify       # 只跑断言：Safety / 尊重先到值 / 编号单调
```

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

verify 步骤的真实输出：

```
[PASS] 无竞争: 单提案者的值顺利成为 chosen
[PASS] Safety: 60 个竞争实例每个恰有一个 CHOSEN；两值均可能胜出
[PASS] 尊重先到值: P1 的 Phase1 读到了已接受值，选定 'A' 而非自己的 'B'
[PASS] 编号单调: Prepare(3)<5 被拒；Accept(4)<5 被拒；Accept(6) 通过
4/4 断言通过 —— 两阶段 + 单调编号 = 一个值定终身
```

observe 产出图（`output/viz_paxos.png`）：左图是两阶段消息流全景，右图
统计 50 个随机竞争实例的胜者分布——A、B 都会赢，但每个实例只有一个赢家。

## 4. 核心概念

### Phase 1：Prepare 是"占坑 + 侦查"

Proposer 发出编号 n；acceptor 承诺不再接受 < n 的提案，并**交出自己已
接受的值**。这个"交出"是 Safety 的关键：如果某值可能已被选定，后来者
必须提案同一个值——先到值不可被推翻。

### Phase 2：Accept 的单调防线

acceptor 只接受 n ≥ promised 的写入。这保证一旦多数派接受了 (n, v)，
任何编号更小的提案都无法再写入不同的值——**多数派相交 + 单调承诺**，
两道锁锁死 Safety。

### 竞争与活锁

两个提案者交错升级编号、互相顶掉对方的 Phase1，可能永远无法完成——
这是 Paxos 著名的 liveness 缺陷（本实验的错峰启动模拟了"不打架"的
用法）。实践解法就是 Raft 的思路：**选一个 Leader Proposer**，只让它提案。

易错点：提案号必须全局唯一且单调——常见编码是 `round << 8 | node_id`，
round 在重试时递增。撞号的两个提案者会把 acceptor 的承诺搅乱。

## 5. 关键代码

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

# Proposer 侧：Phase1 多数派满足后
if s["max_accepted"]:
    s["value"] = s["max_accepted"][1]    # 尊重先到值——Safety 的心脏
else:
    s["value"] = p.value
```

坑清单：

- 编号必须**跨重启单调**：落盘上次最大编号，或用时间高位 + 节点 ID；
- Promise 后收到的 Prepare(n') 若 n' > n，acceptor 要更新 promised——
  承诺只升不降；
- 多实例（Multi-Paxos）的优化空间在 Phase1 可以整段跳过（leader 稳定时），
  这正是 Raft 日志连续性的理论出处。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── paxos.sh                           # 主演示脚本：apply/observe/verify/clean
├── paxos.py                           # 核心：Acceptor/Proposer/两阶段模拟
├── viz.py                             # 独立可视化：消息流 + 竞争统计
├── images/
│   ├── two_phase.sequence.json        # 图源（Typed JSON IR）
│   ├── two_phase.html                 # 交互版时序图
│   └── two_phase.svg                  # 双主题矢量版（README 内嵌）
└── output/
    └── viz_paxos.png                  # observe：两阶段与竞争统计
```

## 7. 深入要点

**Q：Paxos 和 Raft 到底选哪个？**
自建系统几乎都选 Raft（可理解性 = 可维护性）。Paxos 的价值在于它是
"最小 Safety 核"，从它出发能推导出 Multi-Paxos、Fast Paxos、EPaxos——
学会 Paxos 就有了读一切变体的语法书。

**Q：为什么 Phase1 要"交出已接受值"而不只是"承诺"？**
假设多数派已接受 (5, X)，若新提案者可以随意提案 (7, Y)，多数派再接受
(7, Y) 后两个值都算 chosen——Safety 破碎。"读出并采用"让值的传递成为
单向链：一旦 X 可能已选定，所有未来提案只能提案 X。

**Q：活锁问题有解吗？**
Leader-based Multi-Paxos（就是 Raft 的形态）、随机退避、或者 Fast Paxos
的冲突恢复。liveness 不在 Paxos 的保证范围内——它只承诺 Safety。

**Q：chosen 之后 acceptor 的 accepted 数据还需要吗？**
需要——大多数 acceptor 暂时失联时，活着的少数派里可能藏着唯一一份已
选定值，新 Phase1 要靠它恢复。工程实现（如 Chubby）配合快照减少这份负担。

**Q：分布式事务（实验 22）的 2PC 和 Paxos 什么关系？**
2PC 是"原子提交"不是"共识"——协调者单点且阻塞。把 2PC 的提交决定交给
一个 Paxos 实例，就得到容错的原子提交（这是 Paxos Commit 的思想）。

## 8. 总结

Paxos 把共识压缩成一条单调防线：**编号大者通吃，先到者受尊重**。两阶段
RPC、竞争、活锁——所有复杂度都是这条防线的推论。

下一篇 [20_lease_lock](../20_lease_lock/README.md)：共识之外另一把常用
钥匙——分布式租约锁：锁会过期，令牌会单调，持有者会犯错。
