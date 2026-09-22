# 19 · 一致性组快照：一个 commit_seq 钉住所有卷

> 实验 18 的克隆再好也只是单卷视角。真实业务是跨卷的：一笔转账 =
> 卷 A 扣 100 + 卷 B 加 100，两卷若各拍各的快照（时刻不同），崩溃后
> 各回各点——100 块钱凭空消失。一致性组用**一个全局单调 commit_seq**
> 钉住同一原子点：组恢复守恒 1100；单卷各回各点总量 1000，钱丢了。

## 1. 为什么需要它

单卷快照保证"这一卷回到过去"，但跨卷不变量（转账前后总量相等）活在
**两卷之间**：A 扣款与 B 入账之间任何时刻截断，两卷各自都对、合起来
却错——这就是崩溃一致性（crash consistency）。跨节点事务、卷组备份
全靠它作答：一次组快照、一个 commit_seq、所有卷同一原子点。

## 2. 总览：核心机制一图看懂

![一致性组快照时序](images/cg_snapshot.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/19_consistency_group/images/cg_snapshot.html)
> （或本地打开 [`images/cg_snapshot.html`](images/cg_snapshot.html)）。

看图方法：应用发起 `snapshot_group("payday")`，组依次冻结卷 A、卷 B
拷页，但只发**一个** commit_seq=3；恢复时两卷一起回滚到同一 seq。
心智模型：**commit_seq 是原子点的身份证——同号同生共死，异号各奔东西。**

## 3. 快速开始

```bash
./consistency_group.sh          # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./consistency_group.sh verify   # 只跑断言：同一 seq / 守恒 / 反例 / 元数据成本
```

apply 演示剧本：转账两卷 → 单卷快照（seq 各异）→ 组快照（同一 seq）
→ 两种恢复对账。关键输出（纯逻辑时钟，每次运行完全一致）：

```
--- [1] 转账开始（逻辑时间 tick1-tick4，两卷各拍各的单卷快照）---
  A 单卷快照 a_solo: commit_seq=1（扣款后 A 总 600）
  B 单卷快照 b_solo: commit_seq=2（入账前 B 总 400）
  两个单卷快照 seq 不同 -> 不是同一原子点（转账被拦腰截断）
--- [3] 恢复对照实验 ---
  (a) restore_group('payday'): 两卷一起回到 seq=3
      A={'alice': 400, 'bob': 200} | B={'carol': 400, 'dave': 100} | 跨卷总量 1100 == 守恒
  (b) 反例: 各卷用各自的单卷快照恢复（seq=1 与 seq=2）
      A={'alice': 400, 'bob': 200} | B={'carol': 300, 'dave': 100} | 跨卷总量 1000 <> 1100，100 块钱凭空消失
```

verify 步骤的真实输出：

```
[PASS] 同一原子点: 组快照 payday 的 commit_seq=3 同时落在 A、B 两卷
[PASS] 全局单调: 全部快照 seq = [1, 2, 3]，严格递增且不重复
[PASS] 组恢复守恒: 脏写 1433 后 restore_group 回到 A=600/B=500，总量 1100
[PASS] 单卷反例: 各回各的 seq 后总量 1000 != 1100，100 块钱凭空消失
[PASS] 成本同阶: 组快照 4 页 = 2 卷 x 2 页/卷，每卷成本与单卷相同
[PASS] 恢复幂等: 快照是页面副本，restore_group 连做两次仍守恒
6/6 断言通过 —— 一个 commit_seq 钉住多卷，钱才不会凭空消失
```

observe 产出 `output/cg_timeline.png`（组快照逻辑时序）与 `output/crash_consistency.png`（组恢复 1100 vs 单卷恢复 1000 对比柱）。

## 4. 核心概念

### commit_seq：全局单调的原子点编号

```python
class CommitClock:
    def next_seq(self) -> int:
        self._seq += 1
        return self._seq        # 全局 +1，绝不重复
```

单卷快照各自取号（seq=1、seq=2）；组快照只取**一个**号发给所有卷。
seq 相同 = 同一原子点；全局严格递增 = 任意两个快照都能比较先后。
易错点：组快照若在循环里"每卷各取一号"，原子点身份证直接作废
（verify 第 2 条断言全部 seq 恰为 [1,2,3]）。

### snapshot_group / restore_group

组快照 = 顺序冻结各卷拷页、共用一个 seq；组恢复 = 各卷整页回写到该
seq 的拷贝。快照页是副本不是游标，所以 restore 可重复（幂等）——
verify 第 6 条连做两次组恢复，总量始终 1100。

### 元数据成本与单卷同阶

组快照不是"更贵的新机制"，只是把单卷快照做 N 次：本例 2 卷 × 每卷
2 页 = 4 页（O(页数)），N 卷线性增长、无额外放大。

### 反例：单卷快照如何弄丢 100 块钱

a_solo 在"A 扣款后"（seq=1），b_solo 在"B 入账前"（seq=2）——两个
时刻之间正是转账的中间态。各回各点后 A=600、B=400，总量 1000：B 的
入账凭空蒸发。verify 第 5 条**断言这个坏行为真实发生**，不是嘴上说说。

## 5. 关键代码

```python
def snapshot_group(self, name: str) -> int:
    seq = self.clock.next_seq()          # 只取一次号
    for vol in self.vols:
        vol.snapshot(name, seq)          # 所有卷共用同一 seq
    self.snap_seqs[name] = seq
    return seq
```

坑清单（开发中真实踩到）：

- **演示剧本余额记错**：把"扣款后 A=600"手滑写成 700，反例丢失金额
  对不上——转账叙事里每个 tick 的余额都要手算一遍再进代码；
- **verify 的 PASS 计数与分母不一致**：前置 setup 的 assert 不计数，
  末行却写 /7，打印 6/7 还 exit 0——分母必须等于实际计数次数；
- **时序图可读区约束**：message y 须在 160~437、高度卡 480~520，先压 y 再卡高度；
- **时序图质心天然偏高**：下半部只有细 lifeline，标准居中 -14.3%
  不达标，按管线用 --optical 重跑校正到 -1.6%。

## 6. 文件结构

```
19_consistency_group/
├── README.md                             # 本文档
├── consistency_group.sh                  # 主演示脚本：apply/observe/verify/clean
├── consistency_group.py                  # 核心：CommitClock/Volume/SnapMeta/ConsistencyGroup + 演示
├── viz.py                                # 独立可视化：组快照时序 + 崩溃一致性总量对比
├── images/
│   ├── cg_snapshot.sequence.json         # 图源（Typed JSON IR）
│   ├── cg_snapshot.html                  # 交互版时序图
│   └── cg_snapshot.svg                   # 双主题矢量版（README 内嵌）
└── output/
    ├── cg_timeline.png                   # 两卷操作到达 commit point 的时序
    └── crash_consistency.png             # 组恢复 vs 单卷恢复总量对比柱
```

## 7. 深入要点

**Q：一致性组和"挨个打快照"差在哪？**
差在原子性不在动作：挨个打 = N 个不同 seq（各自原子点），组打 = 同一
seq（共享原子点）。跨卷不变量只在前者被破坏——100 块钱就是证据。

**Q：组快照那一刻转账正在半路怎么办？**
组快照保证"崩溃一致"而非"业务正确"：原子点若落在扣款与入账之间，
恢复后总量少 100，但两卷彼此自洽，应用层靠 WAL/重做补完在途转账。
本例原子点选在转账完成后，守恒直接成立。

**Q：commit_seq 和 Raft term/epoch 什么关系？**
同构的单调编号思想：term/epoch 给换届定序，commit_seq 给快照定原子点
——单调编号是分布式系统区分先后的通用语言。

**Q：为什么 restore 必须可重复（幂等）？**
恢复常常要重试（恢复进程可能再崩）。快照页是独立副本、restore 只做
整体回写，不消费也不改动快照——连做 N 次结果一致，verify 第 6 条钉死。

## 8. 总结

本实验把快照从单卷视角升到跨卷视角：全局 CommitClock 发号、
snapshot_group 让所有卷共享同一 commit_seq、restore_group 整组回滚
——转账守恒 1100 被保住，单卷各回各点当场丢 100。一致性拼图补齐。

下一篇 [20_snapshot_scheduler](../20_snapshot_scheduler/README.md)：
快照会越攒越多，谁来定时拍、到期删、按策略归档？快照调度与生命周期
管理，给这个家族请一位管家。
