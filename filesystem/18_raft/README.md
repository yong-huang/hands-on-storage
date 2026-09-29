# 18 · Raft 共识：选举、复制与已提交即永恒

> 多台机器组成的系统里，"谁来当主、命令日志（按序记录的待执行命令列表）
> 以谁为准"必须有全体节点都认账的答案，否则部分故障下会出现两个主。Raft
> （一种以易于理解为设计目标的共识算法——共识（consensus）：让多节点在
> 部分故障下仍对同一命令序列达成一致）用多数派（quorum：超过半数，如 5 台
> 中的 3 台）封死歧路：拿不到多数选票当不成主，拿不到多数确认不算提交
> （commit：一条日志被多数派确认、从此不可撤销）。
>
> 本实验在 5 节点离散事件模拟（discrete-event simulation：时间按事件逐个
> 推进、不模拟真实时延的模拟方式）里跑完整生命周期——选主（含一次选票
> 分裂：split vote，无人拿到过半选票的选举）、日志复制、杀主、再选——
> 并断言已提交的前缀（从第一条开始连续的一段日志）在 failover（故障转移：
> 主失效后另一节点接管）后逐字节一致。

## Background

没有共识协议时，分布式系统的常见做法是租约主备：一台主节点靠租约（带过期
时间的授权，过期即失效）保住地位，备节点待命。这套做法在两个节点时有个
无解场景：网络分区（网络故障把集群切成互不相通的两半）里，两台可能各自
认为对方已死、同时接受写。

痛点在于，"谁来当主"和"日志以谁为准"是同一个问题的两半：两台机器各自
为政时没有仲裁者，心跳（节点间周期性互发的"我还活着"信号）调得再好也
只是观测，裁决不了归属。数据一旦分叉，就没有"哪边是对的"可言。

Raft 的贡献是把这团乱麻拆成三个可证明的机制：term（任期号，Raft 的逻辑
时钟——不读墙钟、靠递增计数给事件排先后）给世界一个单调时钟，多数派给
决策一个合法性来源，日志匹配（log matching：若两份日志在同一位置的条目相同，则它们更早的所有条目都相同）给复制一个收敛方向。

2014 年论文发表后，Raft 成为 etcd（Kubernetes 使用的分布式键值存储）、
TiKV（分布式数据库 TiDB 的存储层）等系统的心脏，也是自建存储最常选的
共识算法。

## What

**定义**：Raft 是一种把共识拆成"选主、日志复制、安全性"三个子问题的
共识算法：节点先对谁是主达成一致，再由主把命令日志复制给大家，已提交的
部分永不丢失、永不改变。

三个角色一张表看懂：

| 角色 | 在做什么 | 何时进入 |
|:---|:---|:---|
| follower（跟随者） | 被动接收日志与心跳 | 默认起点；发现更高 term 时退回 |
| candidate（候选者） | 发起选举、拉选票 | 选举超时仍没等到心跳 |
| leader（主节点） | 唯一接受写、复制日志 | 拿到多数派选票 |

可以把 Raft 选主想象成班级选班长：每个 term 是一个学期，每人每学期只能
投一票，票数过半才能当选。但和班级选举不同的是，这里没有老师宣布结果
——合法性完全由"票数过半"这个数学事实保证，落选者不可能自称当选。

一句话心智模型：**term 是选票的纪元，多数派是合法性，日志匹配是历史不容
篡改。**

![Raft 三态](images/raft_states.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/18_raft/images/raft_states.html)
> （或本地打开 [`images/raft_states.html`](images/raft_states.html)）。

看图方法：三种角色构成一个带两条回头路的环——follower 选举超时后变
candidate 拉票；拿到多数派选票上位 leader；一旦发现更高 term（无论是
candidate 撞见 leader，还是 leader 被逼退），立刻退回 follower。

## When to Use

三个"在做什么事时"的场景：

- **需要强一致（任何读都能看到最新已提交写）的组件时**：元数据服务、
  配置中心、分布式锁的底层几乎都是共识算法
- **自建存储需要选主和复制日志时**：Raft 论文的目标就是"比 Paxos（Raft
  之前的经典共识算法族，以难懂著称）易懂到能直接照着实现"
- **评审"脑裂（split-brain：网络分区后两半各自选出主、同时接受写）了会怎样"时**：多数派把答案写进协议，而不是留给运维

何时不适用：能引入现成组件（ZooKeeper/etcd——etcd 即上文提到的分布式
键值存储，内置 Raft）时不必手写协议；键值场景只需"读己之写"时，Quorum
（多数派读写仲裁，见 [21_quorum](../21_quorum/README.md)）更轻；单机
数据、可容忍丢失的缓存数据，不需要共识。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|:---|:---|:---|
| 租约主备 | 两节点即可，无仲裁，靠 fencing（用单调递增令牌拒绝过期主节点的写，见 [16_meta_ha](../16_meta_ha/README.md)）兜底 | 小规模、容忍秒级切换 |
| Raft | 多数派选举加日志复制，性质可断言 | 生产元数据/配置/日志的默认选择 |
| Paxos 家族 | 同为共识算法，安全性目标相同，交互形态更原始 | 想理解 Raft 的理论基底（见 [19_paxos](../19_paxos/README.md)） |

## Quick Start

前置：Python ≥ 3.12；依赖在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好；以下命令均在
filesystem/18_raft/ 目录下执行。

```bash
./raft.sh              # 一条龙：apply(全流程) -> observe(出图) -> verify(断言) -> clean
./raft.sh verify       # 只跑断言：选主安全 / 任期单调 / 已提交不丢 / 可用性
```

脚本四个阶段：

| 阶段 | 在做什么 |
|:---|:---|
| apply | 选主（含选票分裂）→ 复制 5 条命令 → 杀主 → 再选 |
| observe | 出 5 节点角色甘特图（甘特图：横条表示各时段所处角色） |
| verify | 断言（用程序自动检查性质是否成立）选主安全等四条性质 |
| clean | 清理运行产物 |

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

诚实预期：tick 是模拟时钟的一步，不含真实网络时延与磁盘耗时，数字不代表
毫秒；种子 42 固定了全部随机性，每次运行输出完全一致。注意 term 1 无人
当选（首轮选举超时撞车，term 2 才选出）——这是刻意保留的真实分裂现场。

verify 步骤的真实输出：

```
[PASS] 选主安全: 任意时刻至多一个 leader
[PASS] 任期单调: 新 leader term=3 >= 旧 leader term=3
[PASS] 已提交不丢: 前 3 条在新旧 leader 上逐字节一致
[PASS] 可用性恢复: 新 leader 继续接受并提交新命令
4/4 断言通过 —— 多数派选举、任期单调、已提交即永恒
```

observe 产出图（`output/viz_roles.png`）：5 个节点的角色甘特图，蓝 =
leader、黄 = candidate、绿 = follower——杀主后的选主讲着完整的故事。

## How It Works

跟随 apply 的生命周期：选举 → 复制与提交 → 杀主 → 再选，每步对应一段
机制。

### 选举：一任期一票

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
```

为什么这样写：`voted_for`（本任期投给谁的记录）以 term 为纪元，term 升级
必须清空——一个 term 内每人只能投一票，所以一个 term 不可能有两个候选者
同时拿到多数派（两个多数派必有交集，交集里那台不会投两票）。

你在输出里看到的 `tick 11: node-1 当选 (term=2)` 正是分裂后的第二任期：
term 1 全体撞车无人过半，term 2 错峰参选才当选。随机选举超时（150-300ms
内的随机值）把各节点的参选时间错开，这是避免撞车的全部机制。

### 复制与提交：多数派确认即不可撤销

leader 只追加（append）日志，从不覆盖已提交条目；follower 收到的
AppendEntries（Raft 中 leader 向 follower 推送日志的消息类型；RPC，远程
调用，即跨节点收发消息）带上次匹配位置，双方据此对齐。提交的判定在
leader 侧：

```python
def on_append_ok(self, frm, to, msg):
    n = self.nodes[to]
    n.next_index = max(n.next_index, msg["match"] + 1)
    replicated = sum(... for o in nodes)  # 数出已复制到的节点
    if replicated >= MAJORITY and n.log:
        n.commit_index = len(n.log) - 1   # 多数派确认 -> 提交
```

`commit_index`（已提交到第几条的游标）前移的条件是 replicated ≥ 多数派。
多数派确认加日志匹配性质，共同保证：**已提交的前缀（从第一条开始连续的
一段日志）在所有未来任期保持不变**。输出里 `已提交前缀一致: True` 与
verify 第 3 条断言的就是它。

leader 的心跳是不带条目的 AppendEntries：既宣示主权（term 检查），又推动
follower 的提交进度——一次消息，两份工作。

### 杀主与再选：term 4 接棒

leader 宕机后，follower 等不到心跳、选举超时，新一轮选举在更高的 term
（输出里是 term 4）进行。新 leader 上任第一件事是把未提交的冲突尾部用
自己日志覆盖——本实验简化为直接覆盖，生产的细节见深入问答。

## Pitfalls & Q&A

踩坑清单：

- **每条确认都触发全网重播**：现象是消息量指数爆炸（本实验初版实测内存
  飙到 8GB）；原因是重播无节制；解法是只在心跳 tick 与新写入时重播，工程
  系统用 in-flight 窗口（已发出未确认请求的数量上限）限流
- **term 升级忘了清空 `voted_for`**：现象是新任期里所有节点"都投过票了"，
  failover 后永远选不出新主（本实验初版就栽在这里）；解法是投票记录以
  (term, vote) 二元组为语义，term 变化必须重置
- **省略选举限制**：现象是日志落后的节点也可能当选，已提交条目可能丢；
  原因是缺了 Election Restriction（选举限制：投票前比较日志新旧，日志
  太落后者拿不到票）；教学实现省略了它，生产实现必带

深入问答：

**Q：为什么是"随机超时"而不是固定超时加优先级？**
固定超时必然周期性撞车；随机化用概率换取无协调的去重。rand 区间要够宽
（至少是网络往返时延的数倍），否则随机性不足以打散节点。

**Q：5 节点为什么能容 2 台故障？**
多数派 = 3。任意两个多数派集合必相交，交集节点保证新 leader 看得到旧任期
已提交的日志——这是"已提交不丢"的全部数学。7 节点容 3、2n+1 容 n，
本质都是多数派相交定理。

**Q：脑裂时小分区会怎样？**
小分区选不出主（拿不到多数派），拒绝写；大分区正常服务。分区愈合后，小
分区的节点被更高 term 的心跳拉回 follower 并追平日志。可用性与一致性的
裁决被写进了协议，而不是留给运维。

**Q：日志里有未提交的脏条目怎么办？**
新 leader 上任后写入一条本任期的"空提交"（no-op：不执行任何操作的占位
条目），借它把前面所有任期的条目间接提交，再统一覆盖 follower 的冲突
尾部。本实验简化了这一步。

**Q：Raft 慢在哪？**
每次写要一跳 leader 加一轮多数派确认。工程优化：批量提交、流水线复制、
ReadIndex/LeaseRead（把只读请求移出写路径的两种优化）。

流水线复制像接力赛一样不等全队到位就起跑；但接力只有一棒在传，流水线
允许多条日志同时在途——见
[17_rw_pipeline](../17_rw_pipeline/README.md)。

mini-store 的对应实现：

- 5 节点 Raft 集群 [12_raft_cluster](../../mini-store/labs/12_raft_cluster/README.md)
- fencing read（LeaseRead 的应用）[14_fencing](../../mini-store/labs/14_fencing/README.md)
