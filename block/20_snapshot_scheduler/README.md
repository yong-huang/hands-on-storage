# 20 · 快照调度与生命周期管理：让快照自己生、自己死

> 实验 19 的一致性组解决了"跨卷同一时刻"的快照——但快照只生不死：
> 每小时一拍，一周 168 个，每个都咬着一口独占空间，手动清理繁琐易漏。
> 本实验实现 SnapshotScheduler：策略表 hourly 保留 24 / daily 7 /
> weekly 4，逻辑时钟逐小时 tick——到点创建、超额过期、回收自动化。
> 72 小时仿真：创建 76、清理 48、回收 429.5MB，保留数全程不越上限。

## 1. 为什么需要它

没有调度器，快照有两个经典事故：**忘了拍**（该每小时一次的快照拖了
6 小时，RPO 从 1h 劣化到 6h）和**忘了删**（快照堆积把池子吃穿）。
生产系统（ZFS 定期快照、云厂商自动快照策略）都把"何时拍、留几个"
写成**策略表**，交给调度器循环执行。调度器还要回答容量问题：答案是
"独占增量"——每个快照只背自己独有的数据变化，过期删除正好回收这一
块。本实验用 72 小时仿真把创建、过期、回收的账目完整演一遍，并引入
RPO 度量"最多丢多少数据"。

## 2. 总览：核心机制一图看懂

![快照生命周期](images/snapshot_lifecycle.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/20_snapshot_scheduler/images/snapshot_lifecycle.html)
> （或本地打开 [`images/snapshot_lifecycle.html`](images/snapshot_lifecycle.html)）。

看图方法：沿主路径走一个快照的一生。到点创建时归属某条策略
（hourly/daily/weekly 各自独立计数）；保留窗口内它是可用恢复点、
参与 RPO 计算；同策略总数超过 keep 时最旧的被挤出（FIFO），
独占增量随删除归还空间池。

一句话心智模型：**策略表决定快照的生（到点）与死（超额），RPO 由最粗的保留档决定。**

## 3. 快速开始

```bash
./snapshot_scheduler.sh              # 一条龙：apply(仿真) -> observe(出图) -> verify(断言) -> clean
./snapshot_scheduler.sh verify       # 只跑断言：保留上限 / 过期清理 / RPO / 空间对账
```

apply 重演 72 小时逐小时 tick（churn 昼夜模型，种子固定，每次输出
一致）。节选（第 1 小时全量首拍、第 25 小时全量过期、收尾）：

```
    t  创建                     过期                        保留H/D/W     占用MB
    1  hourly+96.0MB,weekly+4.7MB -                        1/0/ 1    100.7
   25  hourly+2.2MB           hourly-96.0MB           24/1/ 1    187.3  <- 全量快照过期：一次性回收 96MB
   72  hourly+4.3MB,daily+4.3MB hourly-3.9MB           24/3/ 1    200.4

  创建 76 个 / 过期清理 48 个（回收独占空间 429.5MB）
```

verify 步骤的真实输出：

```
[PASS] 保留上限: 72 个 tick 全程 hourly<=24 / daily<=7 / weekly<=4
[PASS] 过期清理: 结束保留 hourly 24 / daily 3 / weekly 1 个，创建 76 = 存活 + 已清 48
[PASS] RPO: hourly 档 1h <= 1h；整体 24h（daily 粒度决定旧数据恢复点）
[PASS] 空间对账: 清理回收 429.5MB = Σ过期增量；结束占用 200.4MB = Σ保留增量
[PASS] 生命周期: 全量快照 t=1 创建 -> t=25 超出保留数 -> 一次性回收 96MB
5/5 断言通过 —— 快照的生命周期由策略表决定：到点创建、超额过期、回收空间
```

observe 产出 `output/snapshot_timeline.png`（三策略分行时间线，●=创建、
×=过期，线段长度即保留窗口）与 `output/space_sawtooth.png`（空间锯齿：
每 tick 先涨——新快照落盘，再清——过期回收）。

## 4. 核心概念

### 策略表：生与死的规则都在一张表里

每条策略三参数：周期 every_hours、相位 phase（对齐触发时刻）、
保留条数 keep。phase 不对齐时 t=0 三策略齐发，首个全量快照的归属
不确定——本实验 hourly phase=1，全量落在 hourly 档上。72h 仿真里
weekly 只拍 1 个：它的过期窗口是 4×168h，想看到 weekly 过期得跑
672 小时以上。

### 独占增量：空间账目的最小单元

首个快照没有更早基线，只能全量（96MB）；之后每个快照只背"距上一
快照的变化量"（churn），过期回收的正是这个增量。verify 第 4 条对账：
回收 429.5MB = Σ过期增量、结束占用 200.4MB = Σ保留增量。易错点：
churn 是剥掉共享后的独占部分，别当成"快照比原卷大"。

### RPO：由最粗的一档决定

`rpo()` 算相邻保留快照的最大间隔。分档看：hourly 档内恒为 1h；
整体看，结束时的恢复点是 {1, 24, 48, 49..72}——hourly 25..47 已
过期，24 到 48 之间只有 daily 顶着，最大间隔 24h。想恢复 24h 前
的数据，粒度就是 daily 的 24h，这就是"RPO 由策略决定"。

## 5. 关键代码

```python
def tick(self, t: int, churn_mb: float):
    for p in sorted(self.policies.values(), key=lambda p: p.every_hours):
        if (t - p.phase) % p.every_hours != 0:
            continue
        delta = BASE_MB if self._last_snap_hour is None else churn_mb
        self._create(p, t, delta)       # 全量只在第一个快照出现
    for p in self.policies.values():    # 创建完再清理
        while len(snaps := self.live[p.name]) > p.keep:
            dead = snaps.pop(0)         # FIFO：最旧的先过期
            self.reclaimed_mb += dead.delta_mb
```

坑清单（开发中真实踩到）：

- **过期滞后恰好等于周期时锯齿互相抵消**：第一版 churn 独立随机，
  过期与新建差 24h、同一昼夜相位，空间曲线成了随机游走——把
  "全量 96MB"落到 hourly 首拍后，t=25 的一次性回收才带来大跳水；
- **tick 内先创建后清理**：反过来写，第 24 小时会先清 t=0 再建新的，
  全量快照的归属和过期时刻全变——顺序是语义的一部分；
- **整体 RPO ≠ hourly RPO**：只想报"RPO=1h"会被 verify 打脸——
  24 到 48 的空洞是 daily 档粒度，分层保留让越旧的数据粒度越粗；
  生命周期图初版也是左重右轻、质心 -5.6% 越界，删边标签+右节点
  加 tag 才压回 -4.6%。

## 6. 文件结构

```
20_snapshot_scheduler/
├── README.md                               # 本文档
├── snapshot_scheduler.sh                   # 主演示脚本：apply/observe/verify/clean
├── snapshot_scheduler.py                   # 核心：Policy/Snapshot/SnapshotScheduler/run_demo
├── viz.py                                  # 独立可视化：快照时间线 + 空间锯齿曲线
├── images/
│   ├── snapshot_lifecycle.lifecycle.json   # 图源（Typed JSON IR）
│   ├── snapshot_lifecycle.html             # 交互版生命周期图
│   └── snapshot_lifecycle.svg              # 双主题矢量版（README 内嵌）
└── output/                                 # 运行产物（./snapshot_scheduler.sh 生成）
    ├── snapshot_timeline.png               # 三策略分行时间线：创建/过期标记
    └── space_sawtooth.png                  # 空间占用锯齿曲线：涨-清-涨
```

## 7. 深入要点

**Q：保留 N 个和保留 N 小时，哪种保留语义更好？**
按个数（本实验）实现最简、空间上界确定；按时长更符合直觉，但拍
快照的频率一变个数就失控（改 5 分钟一拍，24h 就是 288 个）。生产
系统常并存（ZFS `keep`/`lifetime`），取更先触发的那个。

**Q：为什么第 25 小时空间跳水 96MB，而不是逐小时平滑下降？**
全量快照是第一个 hourly 快照，独占增量=整个基底，过期时一次性
回收 96MB。真实系统里"全量过期"同样是空间回收的大事件。

**Q：RPO=1h 意味着崩溃后最多丢 1 小时数据吗？**
只对最近 24 小时内的数据成立。恢复点分层：近 24h 粒度 1h，
24~72h 粒度 24h。想全时间线 1h，hourly 档得保留更多（空间翻倍）——
RPO、保留窗口、空间是不可能三角。

## 8. 总结

本实验把快照从"手动拍、手动删"变成"策略表驱动的自动化生命周期"：
76 个快照生、48 个死、429.5MB 独占空间如约回收，全程保留数不越
24/7/4，RPO 分档记账（hourly 1h、整体 24h）。快照的账本干净了，
但底下的卷还是"创建即占满"的粗放模式——下一篇把空间变成按需供给。

下一篇 [21_thin_provision](../21_thin_provision/README.md)：
卷号称 160 块、池里只有 64 块——Thin Provisioning 的超配魔术，
卖空的是承诺，兑现的是写入。
