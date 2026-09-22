# 10 · 压缩感知自适应策略：看负载换压缩档

> 实验 09 在 Pareto 前沿上找到了甜点档 ZSTD-1——但那是**固定工作点**。
> 真实负载在变：CPU 尖峰时连甜点档都是负担，IO 瓶颈时 LZ4 又浪费字节。
> 固定一档，总在某个时段吃亏。本实验实现 AdaptiveCompressor：每周期
> 采样 (CPU 利用率, IO 压力)，在 none / LZ4 / ZSTD-1 / ZSTD-19 四档间
> 动态换挡，±1 档迟滞防抖。60 周期 6 段负载仿真，写盘量节省 66.5%。

## 1. 为什么需要它

压缩是 CPU 换 IO 的买卖，而系统的瓶颈本身随时间漂移：白天应用高峰
CPU 紧张，夜里备份窗口 IO 打满。实验 09 的前沿回答"有哪些值得选的
档位"，没回答"什么时候选哪个"——静态选型在动态负载下必然次优。

自适应策略把选型搬进运行时：**CPU 是硬约束**（打满时先保吞吐，
主动降档甚至不压），**IO 压力是换挡信号**（越堵越值得用 CPU 换
字节），再加一条迟滞规则把毛刺变成平滑阶梯。这套"阈值判据 + 平滑"
的组合，与 ZFS 的压缩探测、JVM 自适应 GC 是同一套控制论思路。

## 2. 总览：核心机制一图看懂

![自适应压缩档位机](images/level_machine.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/10_adaptive_compression/images/level_machine.html)
> （或本地打开 [`images/level_machine.html`](images/level_machine.html)）。

看图方法：下方决策输入每周期采样 (CPU, IO) 算出**目标档位**
（CPU>0.8 压到 L0 保命、IO≥0.7 直指 L3 深压），但实际档位沿上方
档位带**每周期最多挪 1 档**——相邻档位双向互转，升档省字节、降档保
CPU，阈值边界不抖毛刺。每个档位标注了实测参数 (压缩率, CPU 开销)。

一句话心智模型：**自适应 = CPU 硬约束 + IO 压力换挡 + 迟滞限步长。**

## 3. 快速开始

```bash
./adaptive_compression.sh              # 一条龙：apply(仿真) -> observe(出图) -> verify(断言) -> clean
./adaptive_compression.sh verify       # 只跑断言：决策规则 / 迟滞 / 平滑 / 节省量 / 分段
./adaptive_compression.sh observe      # 只出图：档位状态机 + 指标时序曲线
```

apply 重演 60 周期仿真（每周期 64MB 原始数据，负载含 6 段场景）。
逐周期表节选（IO 瓶颈来临时档位 3 个周期爬满，每次确定一致）：

```
  23    0.92  0.31         none      <- CPU 尖峰段：主动不压保吞吐
  24    0.94  0.28         none
  25    0.34  0.85          LZ4      <- IO 瓶颈来临，开始爬档
  26    0.31  0.88       ZSTD-1
  27    0.26  0.85      ZSTD-19      <- 3 个周期爬满到 L3
```

统计汇总（真实输出）：

```
  平均 CPU 开销(含压缩)：0.57
  写盘总量：1286MB（66.5% 节省）
  档位分布：
    none       10 周期
    LZ4        30 周期
    ZSTD-1     12 周期
    ZSTD-19     8 周期
```

verify 步骤的真实输出：

```
[PASS] 决策规则: cpu>0.8→L0 / io≥0.7→L3 / io≥0.4→L2 / 平稳→L1
[PASS] 迟滞: L1 -> L3 必须经过 L2，2 个周期爬满，禁止跳档
[PASS] 平滑性: 60 周期 59 次相邻转移全部 ≤ 1 档
[PASS] 节省量: 写盘 1285MB / 基线 3840MB，节省 66.5%（平均 CPU 开销 0.57）
[PASS] 分段合理: CPU 尖峰段均档 0.0 < IO 瓶颈段均档 2.7（缺 CPU 降档、缺 IO 爬档）
5/5 断言通过 —— 自适应 = CPU 硬约束 + IO 压力换档 + 迟滞防抖
```

observe 产出 `output/state_machine.png`（四档位状态机与转移条件）与
`output/adaptive_curve.png`（负载/档位阶梯/写盘字节三条时序曲线，
写盘柱高随档位伸缩，对比 64MB 基线虚线）。

## 4. 核心概念

### 档位参数：来自实验 09 的测量

| 档位 | 压缩率 | CPU 开销 | 语义 |
|:---:|:---:|:---:|:---|
| L0 none | 1.0x | 0% | 保 CPU |
| L1 LZ4 | 4.03x | 5% | 平稳快档 |
| L2 ZSTD-1 | 6.65x | 12% | 适度压缩 |
| L3 ZSTD-19 | 9.55x | 45% | 深度压缩 |

策略不是拍脑袋：ratio/cpu 直接引用实验 09 对 JSON 日志的实测——
**模型参数决定策略质量**，没有测量就没有自适应。

验证方法：对照 `09_compress_compare` 的 apply 输出表；易错点：参数
要按"JSON 日志"这类真实负载取，别拿文本数据集的千倍压缩率建模。

### 决策规则：CPU 优先，IO 越堵压越狠

```python
def choose_target(cpu, io):
    if cpu > CPU_HIGH: return 0   # 0.80：CPU 顶不住，先不压
    if io >= IO_HIGH:  return 3   # 0.70：IO 瓶颈，ZSTD-19 拼命省
    if io >= IO_MED:   return 2   # 0.40：IO 中等，ZSTD-1
    return 1                      # 平稳：LZ4 快档
```

纯规则不问当前档位，只给目标。CPU 判据放在最前——它是硬约束：
CPU 打满时继续压缩只会让系统更慢，降档才是正确反应。

### 迟滞（Hysteresis）：每周期最多 ±1 档

```python
target = choose_target(cpu, io)
if target > self.level:  self.level = min(target, self.level + 1)
elif target < self.level: self.level = max(target, self.level - 1)
```

没有迟滞时，负载在阈值边界附近抖动（io 0.38↔0.42）会让档位在 LZ4/
ZSTD-1 间来回跳——反复换压缩参数伤吞吐。±1 限制相当于低通滤波，
把毛刺变成平滑阶梯：verify 用"L1 爬到 L3 必须经过 L2"钉死这条语义。

## 5. 关键代码

```python
def step(self, cpu, io):
    target = choose_target(cpu, io)
    # 迟滞：每周期最多移动 1 档，避免来回抖动
    if target > self.level:
        self.level = min(target, self.level + 1)
    elif target < self.level:
        self.level = max(target, self.level - 1)
    self.history.append((cpu, io, self.level))
    return self.level
```

坑清单（改写自踩坑记录）：

- **档位参数别直接当 CPU 扣减**：ZSTD-19 的 cpu 0.45 叠加基线负载会
  顶破 1.0 的上限——均值口径按周期平均（`基线 + LEVELS[lv].cpu` 再
  取均值），避免单周期超限的假数据；
- **无迟滞的规则会自抖**：仿真第一版在 io=0.4 附近档位来回横跳，
  正是这个问题催生了 ±1 限制——阈值判据永远要配平滑；
- **负载噪声必须 clip**：叠加 ±0.04 随机扰动后 clip 到 [0.02, 0.99]，
  否则 CPU 尖峰段偶发读到 1.02，阈值逻辑被脏数据误判；
- 场景要**分段设计**（平稳/尖峰/瓶颈/恢复/轻度压力）：只测平稳段
  根本不会触发换挡，策略等于没验证。

## 6. 文件结构

```
10_adaptive_compression/
├── README.md                             # 本文档
├── adaptive_compression.sh               # 主演示脚本：apply/observe/verify/clean
├── adaptive_compression.py               # 核心：LEVELS/choose_target/AdaptiveCompressor/simulate
├── viz.py                                # 独立可视化：档位状态机 + 时序曲线
├── images/
│   ├── level_machine.lifecycle.json      # 图源（Typed JSON IR）
│   ├── level_machine.html                # 交互版状态机
│   └── level_machine.svg                 # 双主题矢量版（README 内嵌）
└── output/                               # 运行产物（./adaptive_compression.sh 生成）
    ├── state_machine.png                 # 四档位状态机 + 迟滞转移
    └── adaptive_curve.png                # 负载/档位/写盘三条时序曲线
```

## 7. 深入要点

**Q：为什么 CPU 是硬约束而 IO 只是"信号"？**
CPU 打满时系统整体变慢，压缩省下的 IO 时间抵不过多烧的 CPU——负收益；
而 IO 瓶颈时 CPU 有空闲，压缩是"用闲置资源换稀缺资源"。所以规则把
CPU 判据放最前（一票否决），IO 只决定"换多狠"。

**Q：迟滞为什么用 ±1 步长，而不是双阈值或最短停留时间？**
±1 步长实现最简单、且天然保证档位轨迹连续（verify 第 3 条机器验证）；
双阈值要调两组参数，最短停留要维护计时器。控制论上这都是低通滤波，
选最简单的那个够用的。

**Q：从 L1 到 L3 为什么要 2 个周期、L0 到 L3 要 3 个？**
迟滞的代价就是响应延迟：每周期最多爬 1 档，距离越远爬得越久。仿真里
IO 瓶颈来临后 3 个周期爬满——相比换挡收益（每周期省几十 MB 写盘），
这点延迟几乎总是值；换来的是永不在边界抖动。

**Q：66.5% 的节省是怎么算的？**
每周期按当前档位的压缩率折算写盘字节（64MB / ratio），60 周期累计
1286MB，对照无压缩基线 3840MB。CPU 最紧张的 10 个周期主动不压——
策略牺牲了那段的节省机会换吞吐，这是权衡而非失误。

**Q：这套策略离生产还差什么？**
差真实测量与执行器：采样要用真 CPU 利用率/队列深度（而非剧本），
参数要按本机硬件重测（实验 09 的方法），换档要考虑 in-flight 数据的
块级元数据一致性。但骨架——采样、决策、迟滞——就是 ZFS/btrfs 自适应
压缩的同款。

## 8. 总结

本系列从实验 01 的"把字节写到编号的块上"出发，一路走到这里：
块设备（01-02）、地址映射（03）、基准与零拷贝（04-05）打了 I/O 地基，
压缩六连（06-10）把"存得省"做成完整管线——判可压性（07）、打包碎块
（08）、选对算法（09）、按负载换挡（10）。66.5% 的写盘节省背后，
是测量、权衡与控制三件事的闭环。

压缩到自适应档位收官，但省空间还有最后一座金矿：**块与块之间的重复**。
下一篇 [11_fingerprint_index](../11_fingerprint_index/README.md) 进入
去重阶段——给数据块发"内容身份证"，比对指纹代替比对全块。
