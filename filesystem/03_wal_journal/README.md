# 03 · WAL 预写日志：崩溃之后，如何当作什么都没发生过

> WAL（Write-Ahead Logging，预写日志）用一条铁律对付断电：**先写日志，
> 后改数据**。本实验重现完整的崩溃现场——四个事务、一次 crash、三阶段
> 恢复，读完你将能回答"改到一半断电，数据凭什么不乱"、commit 记录为什么
> 是分水岭、以及恢复为什么必须先重放再回滚。

## Background

把一个字节写进磁盘，看起来是一个动作，实际是一串步骤：更新记账信息、
更新索引、写数据块、把缓存刷到介质……每两步之间都可能断电。

直接改数据的做法在断电面前不堪一击：崩溃后的介质停在"半新半旧"的中间
态——这比"全丢"更糟，因为没有任何标记告诉你哪些步骤完成了、哪些没有。
恢复程序面对同一块区域，分不清看到的是新值还是旧值。

数据库和日志式文件系统给出的答案是把"改了什么"先记下来：动数据之前，
先把"哪块、旧值、新值"追加进一份只增不改的日志；改动是否生效，由日志里
的一条提交记录说了算。本实验用内存字典复刻这套机制。

## What

**定义**：WAL 是一种崩溃恢复机制：事务（transaction，一组要么全部生效、
要么全部不算的写操作）的每次修改先追加进日志，commit（提交，宣告事务
生效）记录落盘（写进持久介质）之后事务才算提交；崩溃后靠日志重放出
确定的状态。

可以把日志想象成账房的流水账：每笔改动先上账本，画了押（commit）的账
日后必须兑付，没画押的当作没记过。但和普通账本不同的是：这本账只增不改、
顺序固定，而且兑付的方向是双向的——既可以把新值补上（redo），也可以把
新值抹掉（undo）。

![ARIES 三阶段恢复](images/aries_recovery.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/03_wal_journal/images/aries_recovery.html)
> （或本地打开 [`images/aries_recovery.html`](images/aries_recovery.html)）。

看图方法：崩溃只毁内存，**日志是唯一幸存者**。恢复按 ARIES（数据库领域
经典的"分析-重做-回滚"三阶段恢复算法）的顺序走。

Analysis 扫日志把事务分成两堆——有 commit 记录的交给 Redo 正向重放，
没有的交给 Undo 逆序抹掉。顺序很重要：先 Redo 后 Undo，否则会把已提交
的效果误删。

一句话心智模型：**commit 记录是分水岭——日志里过了线的事务必须活着，
没过线的必须当没发生过。**

## When to Use

什么场景在用它：

- **数据库写入**：PostgreSQL 的 WAL、MySQL InnoDB 的 redo log，先记日志
  再改数据页（page，数据库固定的读写单元），崩溃后重放；
- **日志式文件系统**：ext4 的 journal 区域，让"改元数据（描述数据属性的
  数据，如大小、位置）改到一半"能退回；
- **分布式系统**：把日志复制到多台机器再重放，就是 Raft/Paxos 状态机的
  骨架（见下文问答）。

何时不适用：丢了无所谓、可以整体重算的数据（缓存、中间结果）直接写即可；
单文件替换有更简做法——写临时文件后 rename（改名操作在 Unix 上是原子的，
atomic，即要么整体完成要么整体不发生）。WAL 的成本是每次写多一份日志
开销，换来的是崩溃确定性。

同类机制对比：

| 机制 | 差异 | 什么时候选它 |
|---|---|---|
| WAL | 先记日志再改数据，重放/回滚 | 需要崩溃恢复的随机写存储 |
| 影子分页 | 整棵页树复制一份，原子切换根指针 | 页粒度小、树不大的场景 |
| 临时文件 + rename | 整文件级原子替换 | 单文件的简单写入 |
| 全量快照 | 整卷复制，恢复整卷 | 备份，不抗"写一半时崩溃" |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 `filesystem/` 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./wal_journal.sh              # 一条龙：apply(四事务+崩溃+恢复) -> observe(出图) -> verify(断言) -> clean
./wal_journal.sh verify       # 只跑断言：提交的存活 / 未提交的蒸发 / 回滚即时生效
```

apply 重现"三提交一活跃"的崩溃现场（T3 写了 B5/B6 还没 commit 就崩了）：

```
[CRASH] 模拟崩溃：内存数据全部丢失，仅保留 WAL 日志
[RECOVERY] Phase 1 Analysis: committed={T1,T2,T4}, active={T3}
[RECOVERY] Phase 2 Redo:     重放已提交事务写入
[RECOVERY] Phase 3 Undo:     逆序回滚未提交事务
```

verify 步骤的真实输出：

```
[PASS] 已提交事务存活: 崩溃+恢复后 B1='Hello'、B2='World' 原样保留
[PASS] 未提交事务蒸发: T3 写入的 B5 已被 Undo，数据块不存在
[PASS] 回滚即时生效: rollback 后 B4 恢复旧值（逆序逐条恢复）
[PASS] 先写日志后动数据: 每条写入在 data_store 变更前已有日志记录
4/4 断言通过 —— WAL 的承诺兑现：提交的活下来，没提交的像没发生过
```

observe 步骤产出图（`output/`）：`viz_before_crash.png` 崩溃前四事务
时间线（T3 橙色"活跃"标签）、`viz_recovery.png` 三阶段流程、
`viz_consistency.png` 恢复后每个数据块的最终状态（绿=已提交存活，
橙=已回滚，灰=从未写入）。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `begin()` / `commit(txn)` | 开事务 / 写 commit 记录，宣告生效 |
| `write(txn, block, data)` | 先追加 `(txn, block, old, new)` 日志，再改数据 |
| `rollback(txn)` | 逆序撤销某事务的全部写入，当场执行 |
| `simulate_crash()` / `recover()` | 清空内存数据 / 执行 ARIES 三阶段恢复 |

## How It Works

**铁律：先写日志，后写数据。** `write()` 的顺序是刚性的：先把
`(txn, block, old_data, new_data)` 追加进日志，再改数据块（block，固定
大小的存储单元）。

顺序反了整个机制就失效——日志里的 old 值是 Undo 的弹药，new 值是 Redo
的弹药，必须在数据变化前落袋。verify 第 4 条断言逐条检查这一点。

**Phase 1 Analysis：把日志变成两张名单。** 扫描全部日志记录，出现
commit 记录的事务进 committed 集合，只有 write 的进 active 集合。崩溃
输出里 `committed={T1,T2,T4}, active={T3}` 就是这一步的产物。

**Phase 2 Redo：把确定的写重放到底。** 对 committed 事务的每条 write
重新套用 new_data。为什么不先检查"数据是不是已经是新值"？——因为崩溃后
无法可靠区分新旧（这正是崩溃的麻烦所在）；重放是幂等的（idempotent，
重复执行结果不变），多写几遍无害。

**Phase 3 Undo：逆序把不确定的写抹掉。** 对 active 事务**逆序**恢复
old_data。逆序是刚需：同一事务可能对同一块写了多次（B5: A→B→C），只有
从最后一条往前恢复，才能退回最初的旧值。`rollback()` 用的是同一套逆序
逻辑，只是不等崩溃、当场执行。

```python
def recover(self):
    # Phase 1: Analysis —— 扫日志分名单
    for log in self.logs:
        if log.operation == 'commit':
            committed_txns.add(log.transaction_id)
        elif log.operation == 'write':
            active_txns.add(log.transaction_id)
    # Phase 2: Redo —— 已提交的重放（顺序不敏感，幂等）
    for log in self.logs:
        if log.operation == 'write' and log.transaction_id in committed_txns:
            self.data_store[log.block_id] = log.new_data
    # Phase 3: Undo —— 未提交的逆序抹除（顺序敏感！）
    for txn in active_txns:
        for w in reversed(self.transactions[txn]):
            if w.old_data is None:
                self.data_store.pop(w.block_id, None)   # 原本没有这块：删
            else:
                self.data_store[w.block_id] = w.old_data
```

为什么这样写：Redo 按**日志正序**、Undo 按**每事务逆序**，两个方向都不
能随手改。你在 verify 输出看到的第 1、2 条断言（B1/B2 存活、B5 蒸发），
分别对应 Redo 循环和 Undo 循环的效果。

## Pitfalls & Q&A

踩坑清单：

- **Redo 与 Undo 的顺序不可交换**：先 Undo 后 Redo 会把已提交事务崩溃前
  的写误判为"未提交"而抹掉（本实现靠名单隔离，但仍按标准顺序执行）；
- **`old_data is None` 表示"这块原本不存在"**：Undo 此时应删除该块，
  而不是写回一个 None 值；
- **教学实现省略了 checkpoint**（检查点：定期把脏数据——已修改但尚未
  落盘的数据——写进介质并截断日志）：本实验日志无限增长，真实系统靠它
  控制恢复时长。

深入问答：

**Q：WAL 为什么敢说"提交了就不会丢"？**
commit 记录落盘先行（配合 fsync——强制把数据从内存缓存写到磁盘的调用），
从这一刻起新值在日志里已有存底，任何崩溃都能重放出完整效果。

"顺序追加日志便宜"是它成立的经济前提，见 mini-store 系列的
[02_wal 实验](../../mini-store/labs/02_wal/README.md)。

**Q：Undo 为什么要逆序，Redo 却无所谓顺序？**
Undo 恢复的是 old 值，同一块的多次写会互相覆盖，只有逆序能一路退回最初；
Redo 写的都是同一个 new 值（终值），任意顺序结果一致——幂等。

**Q：rollback 和崩溃恢复里的 Undo 是什么关系？**
同一套逻辑的两种触发方式：rollback 是事务自己认错、当场逆序撤销；崩溃
恢复是替"来不及表态"的 active 事务补一次撤销。日志里的 old 值让两者都
不需要询问任何人。

**Q：日志会不会无限增长？**
会——所以需要 checkpoint：定期把脏数据刷盘、把"恢复再也不需要"的日志段
截断，恢复只需扫 checkpoint 之后的部分。PostgreSQL 的 WAL、InnoDB 的
redo log 都靠它控制恢复时间。

**Q：这套机制在分布式存储里变成了什么？**
把"单个日志"换成"多数派复制的日志"（副本超过半数落盘才算提交）就得到
Raft/Paxos 状态机（state machine，按日志顺序逐条执行、得到确定状态的
结构）：日志仍是唯一真相，只是"提交"的定义从"落盘"变成"多数派落盘"。

本实验只管"改一半怎么办"；"谁有权改"是另一道门，见
[04_permission](../04_permission/README.md)。
