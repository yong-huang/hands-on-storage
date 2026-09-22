# 25 · 空间预分配与预留策略：一次付清还是随写随付

> 实验 24 让写入路径学会了拒绝空气——零块不再占物理空间。但这套
> "要的时候再拿"并不总对：数据库卷要的是**每次写都同样快**，首写才
> 分配的延迟毛刺是它付不起的。同一物理池上，空间策略是一场对赌：
> Eager 建时全占、写路径零开销、利用率天生低；Thin 零起步、利用率
> 拉满、有超配风险。同负载实测：eager 分配 0 次利用率 50%，
> thin 分配 200 次利用率 100%，预留保住关键卷的分配。

## 1. 为什么需要它

分配时机是真实的工程权衡，不是名词辨析：**写路径开销**——thin 每次
首写都要"查池-找块-改账本"，写在热路径上，eager 把这笔开销一次付在
建卷时；**空间利用率**——eager 一个块不写也全占，thin 用多少占多少还
能超配；**QoS 保障**——thin 的世界池会被写穿，预留（reservation）让
关键卷在池紧张时仍分得到空间。本实验在同一物理池上自包含实现两种
策略与预留账本，用同一负载对赌。

## 2. 总览：核心机制一图看懂

![分配策略架构](images/alloc_strategies.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/25_preallocate/images/alloc_strategies.html)
> （或本地打开 [`images/alloc_strategies.html`](images/alloc_strategies.html)）。

看图方法：物理池居中，两种策略各据一侧。Eager 建卷即把 400 块一次
拿走、写路径再不回头；Thin 每个首写才来池里分一块，省下的空间就是
超配的本钱。池下方的预留账本立规矩：空闲块先偿付预留，无预留靠边站。

一句话心智模型：**eager 付现免息，thin 分期有险，预留是关键卷的保单。**

## 3. 快速开始

```bash
./preallocate.sh              # 一条龙：apply(对比实验) -> observe(出图) -> verify(断言) -> clean
./preallocate.sh verify       # 只跑断言：全占/零起步/分配动作/读回一致/预留生效
./preallocate.sh observe      # 只出图：写路径开销柱状 + 池占用曲线
```

apply 用两套 400 块池跑同一负载（写 200 块），对比表节选（真实输出，每次一致）：

```
  指标                     Eager 预分配     Thin 按需
  创建时物理占用                 400 块        0 块
  写路径分配动作                   0 次      200 次
  期末物理占用                    400 块      200 块
  空间利用率(写/占)               50%       100%
```

QoS 预留保障的真实输出（池 Q 跑完仅剩 30 块空闲，全在 critical-thin 的预留保护内）：

```
  [OK ] critical-thin（预留 30 块） 写新块 -> 成功，剩余预留 29 块
  [DENY] plain（无预留） 写新块 -> 拒绝：空闲 29 块中 29 块已被预留保护
```

verify 步骤的真实输出：

```
[PASS] eager 全占: 建卷即占 400 块，池剩 0 块，写 0 块也一样
[PASS] thin 零起步: 初始占用 0 块，池 400 块原封不动
[PASS] 分配动作: thin 200 次首写分配 vs eager 0 次（直接算偏移）
[PASS] 读回一致: 400 个逻辑块逐块比对 0 处不一致，未写块双双全零
[PASS] 预留 QoS: 池剩 29 块全在保护内，critical-thin 分配成功，plain 被拒
[PASS] 利用率: eager 50%（200 写 / 400 占）vs thin 100%（200 写 / 200 占），虚拟容量可超配 2.0x
6/6 断言通过 —— eager 付现免息，thin 分期有险，预留是关键卷的保单
```

observe 产出 `output/latency_compare.png`（写路径开销对比柱：分配动作
0 vs 200）与 `output/utilization.png`（池占用曲线 + eager 浪费区着色）。

## 4. 核心概念

### 分配时机决定写路径形态

Eager 建卷时 `pool.allocate(capacity)` 一次拿全，写路径 `direct_writes`
直接按偏移落位；Thin 每个首写触发一次 `pool.allocate(1)`，`allocs`
计数就是它的写路径税。易错点：`allocs` 必须按"首写"去重，重复写
同一逻辑块不该再分配（verify 第 3 条对账）。

### 预留（reservation）：空闲块的偿付顺序

无预留分配的准入条件是 `free - 未消费预留 >= n`——空闲块要先偿付预留
欠账。池剩 30 块、预留保护 30 块时：无预留请求被 `PoolExhausted` 拒绝，
带预留的卷照常分配并扣减额度。这是存储阵列 QoS 的最小实现。

### 读语义必须与策略无关

verify 第 4 条逐块比对两策略全部 400 个逻辑块（含从未写的），0 处不一致——分配策略是空间账本的事，读路径只有一份真相。

## 5. 关键代码

```python
def allocate(self, n: int = 1, backed_by: str | None = None) -> list[int]:
    if backed_by is not None:                    # 预留通道：扣额度
        quota = self.reservations.get(backed_by, 0)
        if n > quota or self.free < n:
            raise PoolExhausted(...)             # 额度不够或池完全写满
        self.reservations[backed_by] = quota - n
    elif self.free - self.unused_reservation < n:  # 无预留：给预留让路
        raise PoolExhausted(f"空闲 {self.free} 块中 "
                            f"{self.unused_reservation} 块已被预留保护")
    ...
```

坑清单（改写自踩坑记录）：

- **"创建时占用"打印成了期末值**：对比表在写负载后才渲染，
  `thin.occupied` 已是 200——时点快照必须在时点上取；
- **预留的保护范围比直觉大**：第一版 QoS 场景里预留一登记 filler 立刻
  被拒——不是 bug，是"空闲先偿付预留"的严格语义，重新调配比才符合预期；
- **报告里手写死数字**：结论行的"池剩 5 块"是调参前的旧值，改从活
  状态取值后这类漂移才根除；
- 架构图首版两个告警：卡片标题比框宽、边标签压在池节点上——标题砍到
  4 个字，标签用诊断给的 `labelAt` 挪出节点。

## 6. 文件结构

```
25_preallocate/
├── README.md                              # 本文档
├── preallocate.sh                         # 主演示脚本：apply/observe/verify/clean
├── preallocate.py                         # 核心：PhysicalPool/EagerVolume/ThinVolume + 对比实验
├── viz.py                                 # 独立可视化：写路径开销柱状 + 占用曲线
├── images/
│   ├── alloc_strategies.architecture.json # 图源（Typed JSON IR）
│   ├── alloc_strategies.html              # 交互版架构图
│   └── alloc_strategies.svg               # 双主题矢量版（README 内嵌）
└── output/                                # 运行产物（./preallocate.sh 生成）
    ├── latency_compare.png                # 写路径开销对比（分配动作 0 vs 200）
    └── utilization.png                    # 池占用随写入量曲线 + 浪费区着色
```

## 7. 深入要点

**Q：eager 写 0 块也占 400 块，图什么？**
图确定性：写路径没有分配分支，偏移建卷时定死——延迟可预测、无首写
毛刺、容量不被邻居挤占。"写延迟抖动就是事故"的负载买的就是这个。

**Q：thin 的超配率能开到多少？**
上限由"最坏情况同时写入量"决定。本实验 2.0x 是保守盘；多租户敢开
10x，靠租户错峰 + 实验 23 的水位线兜底 + 预留给关键卷保命。

**Q：预留和预分配什么关系？**
预分配是"现在就把块给我"，预留是"将来必须留给我"。eager = 预留全额 + 立即兑现；thin + reservation = 承诺额度、按需兑现。

**Q：真实系统里对应什么？**
`fallocate()` 与 NVMe 预留语义、Ceph RBD 的 `--size` vs 实际分配、
VMware Storage I/O Control。本实验的 allocate/预留账本是它们的最小模型。

## 8. 总结

本实验把空间分配做成明码标价的买卖：**eager 一次付清换写路径零开销
（利用率 50% 的代价），thin 随写随付换利用率 100%（分配动作与写穿
风险的代价），reservation 给关键卷留一张保单**——策略没有优劣，只有
和负载的匹配与否。

下一篇 [26_sync_replication](../26_sync_replication/README.md)：单池的账
算清楚了，接下来把数据同时写到两台机器上——同步复制协议，看副本之间
怎么商量"这条写算不算数"。
