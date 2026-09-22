# 23 · 容量告警与自动扩展：给池装一支水位计

> 实验 22 的 UNMAP 把浪费的空间还给了池——但回收只能"还"，不能"守"。
> Thin Provisioning 的池是所有卷共享的：任何一条突发写入都可能把池悄悄
> 推满，等应用报 `no space left` 才知道，为时已晚。池需要一支水位计：
> 每周期采样使用率，越 WARN 线记账预警，越 CRITICAL 线自动扩容并记账。
> 本实验 12 周期实测：3 次越线告警、2 次自动扩容（500→600→720 块）。

## 1. 为什么需要它

空间回收（22）解决"空间被谁浪费"，容量管理解决"空间还剩多少、什么时候
补"——按需分配省下的空间，本质是把"容量耗尽"的风险推迟到了运行中的
某一刻，必须有机制在风险兑现**之前**发现它。生产阵列的做法就是水位线：
越过 70%（WARN）通知运维，越过 85%（CRITICAL）自动扩容或拒绝分配。
本实验把这套机制做成可验证的 Python，6 条断言钉住"不漏报、不误报、
扩必回落"。

## 2. 总览：核心机制一图看懂

![容量水位线工作流](images/capacity_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/23_capacity_manager/images/capacity_flow.html)
> （或本地打开 [`images/capacity_flow.html`](images/capacity_flow.html)）。

看图方法：沿主循环从左到右——每周期采样使用率 → 与两条水位线比较：
70%~85% 走告警旁路只记账，≥85% 触发自动扩容 +20% → 容量稀释使使用率
回落到线下 → 回到采样，循环往复。

一句话心智模型：**水位线是池的神经——边沿触发保证不误报，CRITICAL
扩容保证不瘫痪，扩容账单保证不装傻。**

## 3. 快速开始

```bash
./capacity_manager.sh              # 一条龙：apply(剧本) -> observe(出图) -> verify(断言) -> clean
./capacity_manager.sh verify       # 只跑断言：不漏报/不误报/扩容回落/事件有序/账实一致
./capacity_manager.sh observe      # 只出图：使用率趋势 + 告警时间线
```

apply 跑 12 周期剧本（每周期写 50 块，初始池 500 块），节选（每次运行
确定一致）：

```
  周期   写入   已用  容量   使用率  事件
     7    50   350   500    70.0%  <WARN>
     9    50   450   600    90.0%  <CRITICAL> -> 扩容 +100 块, 期末 75.0%
    11    50   550   720    91.7%  <CRITICAL> -> 扩容 +120 块, 期末 76.4%

  合计扩容 2 次 / 新增 220 块 / 累计成本 22.0 单位
```

verify 步骤的真实输出：

```
[PASS] 不漏报: 独立重算越线 3 次 [(7, 'WARN'), (9, 'CRITICAL'), (11, 'CRITICAL')] 与事件时间线完全一致
[PASS] 不误报: 其余 9 个周期使用率未越线，零告警
[PASS] 扩容回落: 90.0% -> 75.0%，91.7% -> 76.4%，均在 85% 线下
[PASS] 事件有序: 周期序列 [7, 9, 11] 严格递增，WARN 领先 CRITICAL
[PASS] 账实一致: 2 次 CRITICAL = 2 条扩容记录，容量 500 -> 720，成本累计 22.0 单位
[PASS] 现场保真: 事件记录越线时刻快照（容量 500->600->720 演进可追溯）
6/6 断言通过 —— 水位线是池的神经，越线必警、扩容必账
```

observe 产出 `output/usage_trend.png`（使用率曲线 + 两条水位线 + 绿色扩容箭头）
与 `output/alert_timeline.png`（WARN/CRITICAL/GROW 三泳道时间线）。

## 4. 核心概念

### 两级水位线与边沿触发

只有"上周期在线下、本周期到线上"才算越过（edge-triggered）——使用率
持续在 70% 以上不会逐周期重复报 WARN，告警的价值在"状态变化"。
易错点：`350/500` 恰好等于 0.7 的浮点表示，判线必须带 EPS 容差，
否则"正好压线"的周期会漏报或重复报（verify 第 1/2 条独立重算对账）。

### 自动扩容与稀释数学

CRITICAL 后容量 +20%：`usage_after = usage / 1.2`——90% 扩完 75%，
91.7% 扩完 76.4%。**步长决定回落深度**：+20% 只能把告警值拉回 75%
一线，负载线性增长时约 2 个周期后再次触顶（p9 与 p11 正是如此）。

### 事件与账本分离

`AlertEvent` 记越线时刻的现场快照（周期、水位、当时容量），`GrowRecord`
记扩容账目（前后容量、成本）。verify 对账：CRITICAL 次数 == 扩容记录数，
成本累计 == 各笔之和。

## 5. 关键代码

```python
def on_period(self, period: int, written_blocks: int) -> list[AlertEvent]:
    self.used += written_blocks          # 负载写入
    usage = self.used / self.capacity    # 采样
    fired = []
    for level, threshold in (("WARN", self.warn), ("CRITICAL", self.critical)):
        if self.prev_usage < threshold - EPS and usage >= threshold - EPS:
            fired.append(AlertEvent(period, level, usage, self.capacity, ...))
    if any(e.level == "CRITICAL" for e in fired):
        self._grow(period)               # 只有 CRITICAL 触发扩容
    self.prev_usage = self.usage         # 扩容后观测，供下周期判边沿
```

坑清单（改写自踩坑记录）：

- **交互图首版边线交叉**：compare→crit 与 warn→next 两条边正交相交，
  validate 报 `proper-crossing`。WARN 挪进旁路泳道、删掉回边后归零；
- **usage_after 是回填的**：采样快照先落账、扩容后回填期末使用率，
  否则趋势图上 p9 是 90% 而报告说 75%，两个口径打架；
- **prev_usage 必须取扩容后的观测**：扩容改了分母，边沿触发基准要跟着变，
  否则下周期判线基于过期现场；
- 浮点判线必须带 EPS：`>= 0.7` 裸比较在"恰好压线"场景靠运气。

## 6. 文件结构

```
23_capacity_manager/
├── README.md                          # 本文档
├── capacity_manager.sh                # 主演示脚本：apply/observe/verify/clean
├── capacity_manager.py                # 核心：AlertEvent/GrowRecord/CapacityManager + 演示剧本
├── viz.py                             # 独立可视化：使用率趋势 + 告警事件时间线
├── images/
│   ├── capacity_flow.workflow.json    # 图源（Typed JSON IR，schema v2）
│   ├── capacity_flow.html             # 交互版工作流
│   └── capacity_flow.svg              # 双主题矢量版（README 内嵌）
└── output/                            # 运行产物（./capacity_manager.sh 生成）
    ├── usage_trend.png                # 使用率趋势：水位线 + 告警/扩容标记
    └── alert_timeline.png             # 事件时间线：WARN/CRITICAL/GROW 分色
```

## 7. 深入要点

**Q：为什么边沿触发，而不是越线的每个周期都报？**
那是告警轰炸：使用率在 WARN 线上方的每个周期都报，10 条同样的告警和
1 条没有区别，只会让人麻木。边沿触发把告警变成"状态变化通知"。

**Q：为什么只有 CRITICAL 扩容，WARN 不动？**
扩容要花钱（0.1 单位/块，两次 22.0 单位）。WARN 是"人可以介入"，
CRITICAL 是"再不动就出事"——动作绑高级别、知情留低级别。

**Q：70%/85% 这两个数怎么来的？**
行业惯例（EBS、Ceph 都在附近）：下限太低频繁扩容花冤枉钱，上限太高
来不及——85% 时 +20% 扩容只拉回 76%。水位线由"反应时间 × 增长速率"算出。

**Q：扩容步长为什么 +20% 而不是翻倍？**
步长决定回落深度与成本：+20% 把 90% 拉回 75%（1.2 倍稀释）但很快再触顶；
翻倍回落深、闲置浪费大。真实系统按"预期增长率 × 采购提前期"定。

**Q：这套离生产还差什么？**
差真实指标源（这里是剧本负载）、通知通道、预测式扩容（按增长斜率提前
扩）。但"采样-判线-动作-记账"骨架与 Prometheus 告警规则 + 伸缩组同源。

## 8. 总结

本实验给池装上了水位计：**两级水位线、边沿触发、CRITICAL 自动扩容、账单
可追溯**。12 周期 3 次越线零漏报零误报，两次扩容后使用率都精确回落到 85%
线下——容量管理的纪律就是"越线必警、扩容必账"八个字。

下一篇 [24_zero_block](../24_zero_block/README.md)：池的账本清楚了，再省
一步——写入路径上的全零块根本不值得落盘：零块检测与未映射优化。
