# 04 · FIO 风格基准测试：IOPS 与延迟的衡量口径

> 有了块设备（01）和调度器（02），下一个问题自然时：这台设备到底多快？
> "快"是个没有刻度的词——存储行业的通用尺子是 fio：按 顺序/随机 × 读/写 ×
> 块大小 × 队列深度 组合跑负载，测出 IOPS、吞吐量和延迟分布。
> 本实验用 200 行 Python 复刻这套衡量口径，并看清 QD 背后的并行天花板。

## 1. 为什么需要它

不共识数口径，性能数字就没有对话基础。"我的盘很快"毫无意义，
"4K 随机读 QD=4 时 15K IOPS、p99 0.4ms"才能拿去选型和排障。这套口径
里有三件互相纠缠的事：

- **IOPS**：每秒 I/O 操作数，衡量小 IO 的并发处理能力；
- **吞吐量**：`IOPS × 块大小`，衡量数据传输能力——大块高吞吐、小块高
  IOPS，所以报数必须带块大小；
- **延迟分布**：单次 I/O 的服务时间，看 p50/p99 而不是平均——尾部延迟
  才是用户体感。

本实验用解析延迟模型模拟设备（诚实边界：数字来自模型而非真盘），
重点是让 **QD（队列深度）** 这个最容易被误读的参数现出原形。

## 2. 总览：核心机制一图看懂

![基准测试流程](images/bench_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/04_benchmark/images/bench_flow.html)
> （或本地打开 [`images/bench_flow.html`](images/bench_flow.html)）。

看图方法：从左到右是一条主路径。负载矩阵生成 2000 次采样 → 设备模型给
每次 I/O 算服务时间（基础延迟 + 传输 + 高斯抖动，随机访问 ×3 寻道罚）→
并行重叠环节把在途请求限制在 `min(QD, 设备并行度)` → 折算出 IOPS 与
延迟分位点。

一句话心智模型：**QD 是你给的并发，并行度是设备有的并发——IOPS 涨到
两者相等的那个点就到头了。**

## 3. 快速开始

```bash
./benchmark.sh              # 一条龙：apply(负载矩阵) -> observe(出图) -> verify(断言) -> clean
./benchmark.sh verify       # 只跑断言：随机罚 / 线性区 / 并行天花板 / p99
./benchmark.sh observe      # 只出图：IOPS vs QD 曲线 + 延迟直方图
```

apply 跑满 2 块大小 × 4 模式 × 5 队列深度共 40 格，打印报告。真实输出
（4K 部分，种子固定可复现）：

```
========== 基准测试报告（IOPS，块大小 4K）==========
  队列深度 :        1         2         4         8        16
  seq-read:    10490     21041     42249     41793     41659
  seq-write:     7375     14765     29383     29843     29647
  rand-read:     3897      7831     15688     15691     15611
  rand-write:     2656      5287     10625     10658     10741

========== 延迟（QD=4，4K，单位 ms）==========
  模式               平均      p50      p99
  seq-read      0.095    0.094    0.140
  seq-write     0.136    0.137    0.202
  rand-read     0.255    0.256    0.391
  rand-write    0.376    0.378    0.585
```

三行数字把理论全讲完了：QD 1→4 线性翻倍、QD 4→16 走平（并行天花板）、
随机约为顺序的一半（寻道罚）、p99 ≈ 平均 ×1.5（长尾）。

verify 步骤的真实输出：

```
[PASS] 随机惩罚: rand-read/rand-write 的 IOPS 均低于 seq 同参数（寻道 ×3）
[PASS] 线性区: QD 1->2->4 IOPS 单调上升 (10518 -> 21064 -> 41835)
[PASS] 并行瓶颈: QD 8->16 IOPS 仅 0.99x（远低于线性翻倍）——并行度钉在 4
[PASS] 长尾: rand-write p99 0.581ms > p50 0.375ms
[PASS] 口径换算: IOPS×4KB = 41.69 MiB/s，与报告一致
5/5 断言通过 —— IOPS 的三条铁律：随机罚、线性区、并行天花板
```

observe 产出两张图（`output/`）：`iops_qd.png` 是 4K/64K 两面板的
IOPS vs QD 曲线，灰色虚线标出设备并行度=4 的瓶颈线——四条曲线都在
QD=4 后齐齐走平；`latency_hist.png` 是四种模式的延迟直方图，红虚线
p99、黑点线 p50，右偏的长尾一目了然。

## 4. 核心概念

### 三个核心指标

- **IOPS** = `操作数 ÷ 总耗时`，小 IO 并发能力的刻度；
- **吞吐量** = `IOPS × 块大小`，传输能力的刻度——两者是同一测量的两种
  单位，`benchmark.sh verify` 第 5 条直接断言换算自洽；
- **延迟分位点**：p50 是典型体验，p99 是最差体验的稳定度量。存储 SLA
  几乎都以百分位定义，因为平均数会被长尾绑架。

### 设备延迟模型

```python
base = 0.08ms(read) / 0.12ms(write)     # 顺序访问基础延迟
if random: base *= 3                     # 随机寻道惩罚
latency += (block_size / 4096) * 0.015   # 每 4KB 传输时间
latency += 高斯抖动(base * 0.25)          # 波动，造出延迟分布
```

随机惩罚 ×3 是 HDD 寻道的缩影；高斯抖动让延迟有了"分布"而不只是一个
数——p99 与 p50 的差就来自它。

### 队列深度与并行度（Little's law）

QD 是**你**允许的在途 I/O 数；`parallel_units` 是**设备**真正能并行
服务的路数（对应真实 SSD 的 channel/chip）。

```
可重叠操作数 = min(QD, parallel_units)
总耗时 = Σ 延迟 / 可重叠数
```

QD < 并行度：加 QD 白捡吞吐；QD > 并行度：多出的请求只是排队，
IOPS 不涨、延迟反涨。verify 第 2、3 条分别断言这两个区域的行为。

### 为什么看 p99 不看平均

延迟分布右偏（大量快请求 + 少量慢请求）：平均被典型值绑架，p99 才
反映"最差的那 1% 请求有多惨"。Web/API 场景的 P99 SLO 与此同源。

## 5. 关键代码

```python
def run(self, mode, rw, block_size, qd, num_ops=NUM_OPS):
    latencies = [self.device.service(rw, mode == "rand", block_size)
                 for _ in range(num_ops)]
    parallel = min(qd, self.device.parallel_units)   # 并行天花板
    total_s = sum(latencies) / parallel / 1000.0     # 重叠后的总耗时
    iops = num_ops / total_s
    lat_sorted = sorted(latencies)
    return {"iops": iops,
            "throughput_mib": iops * block_size / (1024 * 1024),
            "lat_p50": lat_sorted[len(lat_sorted) // 2],
            "lat_p99": lat_sorted[int(len(lat_sorted) * 0.99)], ...}
```

坑清单：

- **报告行序别排序**：`sorted(rows, key=iops)` 会把 QD 顺序打乱成数值
  序——直接用追加顺序（QD 升序），曲线才画得出来；
- **高斯采样会出负延迟**：`random.gauss` 在小均值下可能给出负数，用
  `max(0.01, lat)` 截断，否则直方图出现幽灵负轴；
- **对数轴刻度会显示成 2^n 浮点**：`set_xscale('log', base=2)` 后要
  用 `ScalarFormatter` 把 QD 刻度还原成整数；
- **百分位下标别用四舍五入**：`int(n * 0.99)` 直接截断，n=2000 时取
  第 1980 个，四舍五入会越界。

## 6. 文件结构

```
04_benchmark/
├── README.md                  # 本文档
├── benchmark.sh               # 主演示脚本：apply/observe/verify/clean
├── benchmark.py               # 核心：BenchDevice/Benchmark/run_all + 报告
├── viz.py                     # 独立可视化：IOPS vs QD + 延迟直方图
├── images/
│   ├── bench_flow.workflow.json  # 图源（Typed JSON IR）
│   ├── bench_flow.html           # 交互版流程图
│   └── bench_flow.svg            # 双主题矢量版（README 内嵌）
└── output/                    # 运行产物（./benchmark.sh 生成）
    ├── iops_qd.png            # IOPS vs 队列深度（4K/64K + 瓶颈线）
    └── latency_hist.png       # 四模式延迟直方图（p50/p99 分位点）
```

## 7. 深入要点

**Q：为什么 QD 太大反而有害？**
IOPS 不涨（并行度已满），但每个请求的排队时间变长——延迟随 QD 线性
上涨。这就是"用延迟换吞吐"的边界：数据库场景通常把 QD 压在设备并行度
附近，SSD 4~32，NVMe 可以更高。

**Q：IOPS 和吞吐量哪个重要？**
它们是同一测量的两种单位，重要的永远是"你的负载是什么块大小"。
4K 随机（数据库 redo、虚拟机系统盘）看 IOPS；1M 顺序（备份、视频流）
看吞吐。混淆两者是容量规划事故的头号来源。

**Q：随机访问为什么慢，SSD 也慢吗？**
HDD 慢在机械寻道（毫秒级）；SSD 没有磁头但随机写仍要付 FTL 映射更新、
擦除块对齐的代价（见实验 03）。NVMe 靠多 channel 并行把随机罚摊薄——
这正对应模型里的 `parallel_units` 调大。

**Q：本模拟器的 IOPS 能当真吗？**
不能，也不打算。0.08ms 的基础延迟是"数量级教具"，不是任何真实硬件。
真盘基准要看 filesystem 系列 30_io_bench 的 fio/dd 实测。本实验的
价值是让你看懂那张 fio 报告的结构。

**Q：fio 里 `--iodepth` 和 `--numjobs` 什么区别？**
QD 是单线程的深浅（一个队列排多长），numjobs 是几个队列并发。模型的
`min(QD, parallel)` 只刻画前者；后者相当于把 parallel_units 再乘上
job 数——真实压测通常两个一起调。

## 8. 总结

本实验把"快"变成了可对话的数字：**负载矩阵 × 延迟模型 × 并行重叠 =
带口径的 IOPS/p99**。记住三条铁律——随机罚、线性区、并行天花板，
读任何一份 fio 报告都不会迷路。

下一篇 [05_zero_copy](../05_zero_copy/README.md)：测完吞吐该问下一层
的问题了——数据在路径上被拷了几次？零拷贝把用户态 CPU 打到 0.1%。
