# 20 · 快照调度与生命周期管理：让快照自己生、自己死

> 快照（snapshot，过去某时刻的只读副本）只生不死：每小时一拍，一周
> 就是 168 个，每个都咬着一口独占空间（只在这份快照里存在的数据）。
> 本实验实现 SnapshotScheduler：把"何时拍、留几个"写成策略表
> （period/keep 之类的规则配置），用逻辑时钟（用递增计数模拟时间）
> 逐小时 tick（推进一个时间步），到点创建、超额过期、回收自动化。
> 72 小时仿真：创建 76、清理 48、回收 429.5MB，保留数全程不越上限。
> 读完你将掌握"策略表三参数、独占增量、RPO"三个核心概念。

## Background

没有调度器时，快照靠管理员手工拍、手工删：写个定时脚本算进步，但
保留几份、空间怎么回收仍要人盯。

痛点是两类经典事故：**忘了拍**——该每小时一次的快照拖了 6 小时，
出事后能丢的数据窗口从 1 小时劣化到 6 小时；**忘了删**——快照堆积
把存储池吃穿，业务写入当场报错。几十上百个卷靠人盯不可持续。

生产系统（ZFS——内置快照功能的主流文件系统——的定期快照、云厂商
的自动快照策略）把"何时拍、留几个"写成策略表，交给调度器循环
执行；空间问题用"每个快照只背自己独有的变化"作答。本实验用 72
小时仿真把生、死、回收的账目完整演一遍。

## What

**定义**：快照调度器是一种按策略表自动管理快照生死的组件。每条
策略三个参数：周期 every_hours（多久拍一次）、相位 phase（对齐
触发时刻的偏移）、保留条数 keep（最多留几个）。

到点创建；同策略超额时最旧的按 FIFO（First In First Out，先进先出）
过期，过期即回收它背着的独占增量。

可以把策略表想象成图书馆的流通规则：新书按班次进馆（到点创建），
书架只留 N 本（keep），最旧的自动下架（FIFO 过期）。

但和图书馆不同的是，多份快照共用的底层块在下架时并不消失，只是
引用减一——空间归还只发生在下架者独占的部分上。

![快照生命周期](images/snapshot_lifecycle.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/20_snapshot_scheduler/images/snapshot_lifecycle.html)
> （或本地打开 [`images/snapshot_lifecycle.html`](images/snapshot_lifecycle.html)）。

看图方法：沿主路径走一个快照的一生。到点创建时归属某条策略
（hourly/daily/weekly 各自独立计数）；保留窗口内它是可用恢复点
（能回退到的时间点副本），参与 RPO 计算。

RPO（Recovery Point Objective，恢复点目标：最多丢多久的数据）之外，
另一半是空间：同策略总数超过 keep 时最旧的被挤出，独占增量随删除
归还空间池。

一句话心智模型：**策略表决定快照的生（到点）与死（超额），RPO 由
最粗的保留档决定。**

## When to Use

三个真实场景：

- **数据库分档备份链**：hourly/daily/weekly 三档并存，近的粒度细、
  远的粒度粗，空间上界由 keep 钉死
- **开发环境定期还原点**：每小时自动留档，改坏了回到几分钟前
- **合规分档留存**：法规要"最近 24 小时 + 每天 + 每周"多档时，
  一张策略表直接表达

何时不适用：只要一两个一次性恢复点，手拍快照更直接（见
[16_cow_snapshot](../16_cow_snapshot/README.md)）；拍快照的时机依赖
外部事件、无法用周期表达时，调度器也不适用。

要跨卷同一时刻的恢复点，归一致性组管（见
[19_consistency_group](../19_consistency_group/README.md)）。

同类快照保留方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 手动拍删 | 人工全权，易漏易堆积 | 快照极少、一次性 |
| cron 脚本 | 定时有了，保留与回收仍手写 | 已有脚本资产要复用 |
| 策略表调度器（本实验） | 生死+回收全自动，空间上界确定 | 快照多、要分档保留 |
| 云厂商自动快照策略 | 同思路的托管版 | 数据放在云盘上 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./snapshot_scheduler.sh              # 一条龙：apply(仿真) -> observe(出图) -> verify(断言) -> clean
./snapshot_scheduler.sh verify       # 只跑断言：保留上限 / 过期清理 / RPO / 空间对账
```

apply 重演 72 小时逐小时 tick（churn——两次快照之间的数据变化量
——用昼夜模型生成，种子固定，每次输出一致）。节选（第 1 小时全量
首拍、第 25 小时全量过期、收尾）：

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

诚实预期：churn 由固定种子的昼夜模型生成，输出每次运行逐字一致；
72 小时里 weekly 只拍 1 个——它的过期窗口是 4×168h，想看到 weekly
过期得跑 672 小时以上；时间按小时 tick（时间步）推进，不是真实
墙上时钟。

observe 产出 `output/snapshot_timeline.png`（三策略分行时间线，
●=创建、×=过期，线段长度即保留窗口——从创建到过期之间可用的时间
段）与 `output/space_sawtooth.png`（空间锯齿：每 tick 先涨——新快照
落盘，再清——过期回收）。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `Policy(every_hours, phase, keep)` | 一条策略的三个参数 |
| `tick(t, churn_mb)` | 推进 1 小时：先创建到点的，再清理超额的 |
| `rpo()` | 相邻保留快照的最大间隔，可分档看 |
| `reclaimed_mb` | 累计回收的独占空间 |

## How It Works

调度器的主循环是"先创建、后清理"（`snapshot_scheduler.py`）：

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

为什么先创建后清理：顺序是语义的一部分。反过来写，第 24 小时会先
清掉 t=0 的快照再建新的，全量快照的归属和过期时刻全变。

首个快照没有更早的基线（作为对比基准的上一份快照），只能全量——
把 96MB 基底整个背下来（本实验 BASE_MB=96）；之后每个快照只背
churn。所以第 25 小时全量快照过期时一次性回收 96MB。

你在 apply 输出第 2 行看到的"hourly-96.0MB"就是它，也是空间曲线
大跳水的来源。

对账只有两条等式：**回收 429.5MB = Σ过期快照的独占增量**，**结束
占用 200.4MB = Σ保留快照的独占增量**。churn 是剥掉共享后的独占
部分，别当成"快照比原卷还大"。

RPO 由 `rpo()` 取相邻保留快照的最大间隔。结束时的恢复点集合是
{1, 24, 48, 49..72}：hourly 25..47 已过期，24 到 48 之间只有 daily
（24h 粒度）顶着，最大间隔 24h。

这就是 verify 第 3 条"hourly 档 1h、整体 24h"的分档口径：分层保留
让越旧的数据粒度越粗。

## Pitfalls & Q&A

踩坑清单（开发中真实踩到）：

- **过期滞后恰好等于周期时锯齿互相抵消**：第一版 churn 独立随机，
  过期与新建差 24h、同一昼夜相位，空间曲线成了随机游走——把"全量
  96MB"落到 hourly 首拍后，t=25 的一次性回收才带来大跳水
- **tick 内先创建后清理**：反过来写，第 24 小时会先清 t=0 再建新的，
  全量快照的归属和过期时刻全变
- **整体 RPO ≠ hourly RPO**：只想报"RPO=1h"会被 verify 第 3 条的
  断言拦下——24 到 48 的空洞是 daily 档粒度。生命周期图初版左重
  右轻、质心 -5.6% 越界，删边标签+右节点加 tag 压回 -4.6%

深入问答：

**Q：保留 N 个和保留 N 小时，哪种保留语义更好？**
按个数（本实验）实现最简、空间上界确定；按时长更符合直觉，但拍
快照的频率一变个数就失控（改 5 分钟一拍，24h 就是 288 个）。

生产系统常并存：ZFS 自动快照的 `keep`/`lifetime`（保留个数/保留
时长）两个参数，取更先触发的那个。

**Q：RPO=1h 意味着崩溃后最多丢 1 小时数据吗？**
只对最近 24 小时内的数据成立。恢复点分层：近 24h 粒度 1h，
24~72h 粒度 24h。想全时间线 1h，hourly 档得保留更多（空间翻倍）
——RPO、保留窗口、空间是不可能三角。

快照的账本干净了，卷本身还可以更进一步："创建即占满"改成按需
供给，见
[21_thin_provision](../21_thin_provision/README.md)；多卷钉同一
时刻，见 [19_consistency_group](../19_consistency_group/README.md)。
