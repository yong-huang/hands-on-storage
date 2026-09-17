# 18 · Raft 共识：选举、复制与已提交即永恒

> 实验 16 的主备切换有个软肋：双节点在脑裂时各说各话，没有仲裁者。Raft 用
> **多数派**封死这条路：拿不到多数选票就当不成主，拿不到多数确认就算不
> 提交。本实验在 5 节点离散事件模拟里跑完整生命周期——选主（含一次选票
> 分裂）、日志复制、杀主、再选——并断言已提交前缀在 failover 后逐字节一致。

## 1. 为什么需要它

分布式系统里"谁来当主"和"日志以谁为准"是同一个问题的两半。心跳调得再好
的租约方案，网络分区时也可能出现两个主。Raft 的贡献是把这团乱麻拆成三个
可证明的机制：**任期（term）** 给世界一个单调时钟，**多数派** 给决策一个
合法性来源，**日志匹配** 给复制一个收敛方向。

本实验刻意保留了一次真实的"选票分裂"：种子 42 下首轮选举超时撞车，term 1
无人当选，term 2 才选出——这正是随机选举超时存在的意义。

## 2. 总览：核心机制一图看懂

![Raft 三态](images/raft_states.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/18_raft/images/raft_states.html)
> （或本地打开 [`images/raft_states.html`](images/raft_states.html)）。

看图方法：节点的三种角色构成一个带两条回头路的环——follower 选举超时后
变 candidate 拉票；拿到多数派选票上位 leader；一旦发现更高 term（无论是
candidate 撞见 leader，还是 leader 被逼退），立刻退回 follower。

一句话心智模型：**term 是选票的纪元，多数派是合法性，日志匹配是历史不容
篡改。**

## 3. 快速开始

```bash
./raft.sh              # 一条龙：apply(全流程) -> observe(出图) -> verify(断言) -> clean
./raft.sh verify       # 只跑断言：选主安全 / 任期单调 / 已提交不丢 / 可用性
```

apply 的真实输出（5 节点，种子 42，全确定性）：

```
[选主] 5 节点，多数派 = 3
  tick 11: node-1 当选 (term=2)
[复制] 提交 5 条命令，leader commit_index=4 @tick 13
[failover] leader node-1 宕机 -> tick 26: node-4 接管 (term=4)
[安全] 已提交前缀一致: True
[统计] 各节点经历角色: {1: ['follower', 'candidate', 'leader', 'follower'], ...}
[统计] 全局 term 范围: 0..4
```

verify 步骤的真实输出：

```
[PASS] 选主安全: 任意时刻至多一个 leader
[PASS] 任期单调: 新 leader term=3 >= 旧 leader term=3
[PASS] 已提交不丢: 前 3 条在新旧 leader 上逐字节一致
[PASS] 可用性恢复: 新 leader 继续接受并提交新命令
4/4 断言通过 —— 多数派选举、任期单调、已提交即永恒
```

observe 产出图（`output/viz_roles.png`）：5 个节点的角色甘特图，蓝 = leader、
黄 = candidate、绿 = follower——杀主后的选主讲着完整的故事。

## 4. 核心概念

### 一任期一票：选主安全

`voted_for` 以 term 为纪元：节点在每个 term 只能投一票。所以一个 term
不可能有两个候选者同时拿到多数派（多数派相交，交集里那台不会投两票）。
**易错点**：term 升级时必须清空 `voted_for`——本实验初版就栽在这里，
新任期里所有节点都"投过票了"，failover 后永远选不出新主。

### 随机选举超时：不打架的艺术

所有 follower 用同一个超时值，就会周期性全体参选、全体分裂。随机化
（150-300ms）把参选时间错开，先动手者大概率收齐选票。本实验的分裂-当选
序列正是这个机制的现场展示。

### 日志匹配：已提交即永恒

leader 只 append，从不覆盖已 commit 的条目；follower 发现冲突条目会被
leader 的日志覆盖（未提交区允许回滚）。多数派确认 + 日志匹配性质 ⇒
**已提交的前缀在所有未来任期内保持不变**——verify 第 3 条逐字节断言了它。

### 心跳即空日志

leader 的心跳就是不带条目的 AppendEntries：既宣示主权（term 检查），
又推动 follower 的 commit_index 前进。一次 RPC，两份工作。

## 5. 关键代码

```python
def on_request_vote(self, frm, to, msg):
    n = self.nodes[to]
    if msg["term"] > n.term:            # 更高任期：清空本任期投票
        n.term = msg["term"]
        n.voted_for = None
        if n.role == "leader":
            self.leader = None
        n.role = "follower"
    if msg["term"] == n.term and n.voted_for is None:
        n.voted_for = frm               # 一任期一票
        self.send(frm, to, {"type": "vote_granted"})

def on_append_ok(self, frm, to, msg):
    n = self.nodes[to]
    n.next_index = max(n.next_index, msg["match"] + 1)
    replicated = sum(... for o in nodes)  # 数出已复制到的节点
    if replicated >= MAJORITY and n.log:
        n.commit_index = len(n.log) - 1   # 多数派确认 -> 提交
```

坑清单：

- **每条 ack 都触发全网重播会让消息量指数爆炸**——本实验初版实测内存
  飙到 8GB。重播只发生在心跳 tick 与新写入（工程系统用 in-flight 窗口
  限流）；
- `voted_for` 是 (term, vote) 二元组的语义，term 变化时必须重置；
- 教学实现省略了 Election Restriction（投票前比较日志新旧）——没有它，
  日志落后的节点也可能当选，已提交条目就可能丢。生产实现必带。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── raft.sh                            # 主演示脚本：apply/observe/verify/clean
├── raft.py                            # 核心：离散事件 Raft（选主/复制/提交）
├── viz.py                             # 独立可视化：角色时间线
├── images/
│   ├── raft_states.lifecycle.json     # 图源（Typed JSON IR）
│   ├── raft_states.html               # 交互版状态机
│   └── raft_states.svg                # 双主题矢量版（README 内嵌）
└── output/
    └── viz_roles.png                  # observe：角色甘特图
```

## 7. 深入要点

**Q：为什么是"随机超时"而不是固定超时 + 优先级？**
固定超时必然周期性撞车；随机化用概率换取无协调的去重。工程上 rand
区间要够宽（≥ RTT 的数倍），否则随机性不足以打散节点。

**Q：5 节点为什么能容 2 台故障？**
多数派 = 3。任意两个多数派集合必相交，交集节点保证新 leader 看得到旧
任期已提交的日志——这是"已提交不丢"的全部数学。7 节点容 3、2n+1 容 n，
本质是多数派相交定理。

**Q：脑裂时小分区会怎样？**
小分区选不出主（拿不到多数派），拒绝写；大分区正常服务。分区愈合后，
小分区的节点被更高 term 的心跳拉回 follower 并追平日志。**可用性与一致性
的裁决被写进了协议，而不是留给运维。**

**Q：日志里有未提交的脏条目怎么办？**
新 leader 上任后会把本任期的一条"空提交"（no-op）写入日志——借它把
前面所有任期的条目间接提交，然后统一覆盖 follower 的冲突尾部。本实验
简化了这一步，直接覆盖未提交区。

**Q：Raft 慢在哪？**
每次写要一跳 leader + 一轮多数派 RPC。工程优化：批量提交、pipeline
复制（不等单台 ack 就推下一条）、ReadIndex/LeaseRead 把读移出写路径
（mini-store 14 的 fencing read 就是 LeaseRead）。

## 8. 总结

本实验把 Raft 拆成三个可断言的性质：**每 term 至多一主、已提交即永恒、
failover 后可用性恢复**。离散事件模拟让这些性质在 500 tick 内被穷举式
验证——共识协议第一次变得可测试。

下一篇 [19_paxos](../19_paxos/README.md)：Raft 的前辈 Paxos——同样解决
共识，却是另一副面孔：两阶段、可并发、能 duel。
