# 03 · WAL 预写日志：崩溃之后，如何当作什么都没发生过

> 上一篇的位图有个尴尬：改到一半断电，账本半黑半白，磁盘直接"失忆"。
> 数据库和日志式文件系统的答案是同一句话——**先写日志，后改数据**。
> 本实验重现完整的崩溃现场：四个事务、一次 crash、三阶段恢复，让"改一半"
> 永远能退回去。

## 1. 为什么需要它

一个写操作在真实存储里根本不是原子的：改位图、改 inode、写数据块、刷缓存……
每一步之间都可能断电。崩溃后的磁盘处在"半新半旧"的中间态——比"全丢"更糟，
因为你分不清哪些改成了。

WAL（Write-Ahead Logging）用一条铁律把随机性变成确定性：**动数据之前，先把
(block, 旧值, 新值) 追加进日志；commit 记录落盘，事务才算提交**。此后崩溃
只是重放一道熟悉的题：日志在，历史就在——有 commit 的重放到底，没有的恢复
原样。本实验的 `Journal` 类用内存字典模拟这套机制，ARIES 三阶段一步不少。

## 2. 总览：核心机制一图看懂

![ARIES 三阶段恢复](images/aries_recovery.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/03_wal_journal/images/aries_recovery.html)
> （或本地打开 [`images/aries_recovery.html`](images/aries_recovery.html)）。

看图方法：崩溃只毁内存，**日志是唯一幸存者**。Analysis 扫日志把事务分成
两堆——有 commit 记录的（T1/T2/T4）交给 Redo 正向重放，没有的（T3）交给
Undo 逆序抹掉。恢复的顺序很重要：先 Redo 后 Undo，否则会把已提交的效果误删。

一句话心智模型：**commit 记录是分水岭——日志里过了线的事务必须活着，
没过线的必须当没发生过。**

## 3. 快速开始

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

observe 步骤产出图（`output/`）：`viz_before_crash.png`（崩溃前四事务时间线，
T3 橙色"活跃"标签）、`viz_recovery.png`（三阶段流程）、`viz_consistency.png`
（恢复后每个数据块的最终状态：绿=已提交存活，橙=已回滚，灰=从未写入）。

## 4. 核心概念

### 先写日志，后写数据

`write()` 的顺序是刚性的：先把 `(txn, block, old_data, new_data)` 追加进
日志，再改数据块。**顺序反了整个机制就失效**——日志里的 old 值是 Undo 的
弹药，new 值是 Redo 的弹药，必须在数据变化前落袋。

验证方法：verify 的第 4 条断言逐条检查"数据变更前日志已就位"。

### Analysis：把日志变成两张名单

扫描全部日志记录，出现 `commit` 记录的事务进 committed 集合，只有 `write`
的进 active 集合。崩溃时正在飞行的事务，命运完全由这张名单决定。

### Redo：把确定的写重放到底

对 committed 事务的每条 write 重新套用 `new_data`。为什么不检查"数据是不是
已经是新值"？——因为文件系统**无法可靠地区分新旧**（这正是崩溃的麻烦所在），
重放是幂等的，多写几遍无害。

### Undo：逆序把不确定的写抹掉

对 active 事务**逆序**恢复 `old_data`。逆序是刚需：同一事务可能对同一块写了
多次（B5: A→B→C），只有从最后一条往前恢复才能退回最初的旧值。`rollback()`
用的也是同一套逆序逻辑，只是不等崩溃、当场执行。

## 5. 关键代码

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

坑清单：

- Redo 与 Undo 的顺序**不可交换**：先 Undo 后 Redo 会把已提交事务在崩溃前的
  脏写误判为"未提交"而抹掉（本实现靠名单隔离，但仍按标准顺序执行）；
- `old_data is None` 表示"这块原本不存在"，Undo 是删除而非写回 None；
- 教学实现省略了 checkpoint：真实 WAL 会定期把脏页落盘并截断日志，否则日志
  无限增长、恢复越来越慢。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                            # 本文档
├── wal_journal.sh                       # 主演示脚本：apply/observe/verify/clean
├── wal_journal.py                       # 核心：Journal 类（事务/崩溃/ARIES 恢复）
├── viz.py                               # 独立可视化：事务时间线/恢复流程/块一致性
├── images/
│   ├── aries_recovery.workflow.json     # 图源（Typed JSON IR）
│   ├── aries_recovery.html              # 交互版流程图
│   └── aries_recovery.svg               # 双主题矢量版（README 内嵌）
└── output/                              # 运行产物（./wal_journal.sh 生成）
    ├── journal_before_crash.png         # apply：崩溃前日志序列
    ├── journal_after_recovery.png       # apply：恢复后日志序列
    ├── viz_before_crash.png             # observe：事务时间线（活跃事务标橙）
    ├── viz_recovery.png                 # observe：三阶段恢复流程
    └── viz_consistency.png              # observe：恢复后数据块一致性
```

## 7. 深入要点

**Q：WAL 为什么敢说"提交了就不会丢"？**
commit 记录落盘（fsync）先行——从这一刻起，数据的新值已经有两份存底（日志+
数据页，或至少日志一份）。之后任何崩溃都能从日志重放出完整效果。"顺序 fsync
便宜"是它成立的经济前提（见 mini-store 系列 01/02 实验）。

**Q：Undo 为什么要逆序，Redo 却无所谓顺序？**
Undo 恢复的是"old 值"，同一块的多次写会互相覆盖，只有逆序能一路退回最初；
Redo 写的都是同一个 `new_data`（终值），任意顺序结果一致——幂等。

**Q：回滚（rollback）和崩溃恢复里的 Undo 是什么关系？**
同一套逻辑的两种触发方式：rollback 是事务自己认错当场逆序撤销；崩溃恢复是
替"来不及表态"的 active 事务补一次撤销。日志里的 old 值让两者都不需要询问
任何人。

**Q：日志会不会无限增长？**
会——所以需要 checkpoint：定期把脏页刷盘、把"恢复再也不需要"的日志段截断。
恢复时长也因此有上界：只需扫 checkpoint 之后的部分。PostgreSQL 的 WAL、
InnoDB 的 redo log 都靠它控制恢复时间。

**Q：这个机制在分布式存储里变成了什么？**
把"单个日志"换成"多数派复制的日志"就得到了 Raft/Paxos 状态机：日志仍是唯一
真相，只是"提交"的定义从"落盘"变成"多数派落盘"。mini-store 系列的 11~15
实验是这条路的工程版。

## 8. 总结

本实验把"崩溃"从灾难降级成一道确定性程序题：先写日志留下历史，ARIES 三阶段
按名单办事——提交的重放，未提交的抹除。WAL 是数据库、文件系统、消息队列、
分布式共识共同的精神底座。

下一篇 [04_permission](../04_permission/README.md)：数据安全了，还有一道门——
谁有权读写？rwx 权限位与 UGO 判定链，一个 O(1) 的位运算世界。
