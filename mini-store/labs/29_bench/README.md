# 29 · 性能基准与调优：一份诚实的成绩单

> 功能全了，性能如何？`cmd/bench` 给出矩阵化成绩单：写/读 × 4KB/1MB ×
> 并发 1/8，外加"逐笔 fsync vs 组提交"的优化前后对比。全部数字真实可复现，
> 报告（docs/benchmark.md）的每条结论都对应一个实验的教训。

## 1. 为什么需要它

没有基线的性能优化是玄学。bench 的价值在三处：

1. **矩阵**：写/读 × 块大小 × 并发度，定位瓶颈在哪一格；
2. **分位数**：P50/P99 而非平均值（实验 01 的教训）；
3. **优化前后对比**：改动的收益必须用同一把尺子量。

> 验收：输出完整基线报告（含与 MinIO 单机的对比栏）；至少完成一项优化
> 并给出前后数据。

## 2. 总览：矩阵与关键发现

![性能基准](images/bench_matrix.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/29_bench/images/bench_matrix.html)
> （或本地打开 [`images/bench_matrix.html`](images/bench_matrix.html)）。

一句话心智模型：**fsync 定写上限，内存索限定读下限，组提交是写路径
最大的优化杠杆。**

## 3. 快速开始

```bash
cd ../../mini-store && go run ./cmd/bench -values 4096,1048576 -concs 1,8 -ops 2000
```

真实输出（Apple SSD，4KB 场景节选）：

```
场景                           IOPS       MB/s        P50        P99
write-4096B-c1-sync            281        1.1    28.11ms    40.04ms
write-4096B-c1-nosync       216013      843.8        4µs       15µs
write-4096B-c8-nosync       182719      713.7        4µs      468µs
read-4096B-c1               554215     2164.9        1µs       11µs
read-1MB-c8                  11082    11081.6      637µs      1.24ms
```

## 4. 核心概念

### 发现一：fsync 是写路径唯一的天花板

4KB 写 sync vs nosync 差 **770 倍**（281 vs 216k IOPS）——差价全部是
"每笔一次 fsync"。而且并发 1→8 对 sync 模式**毫无帮助**：fsync 在同一
文件描述符上串行化。这组数字量化了实验 01 的教训。

### 发现二：组提交是正确的优化杠杆

nosync（组提交风格：攒批落盘，崩溃窗口大）在 c8 下到达 18 万 IOPS——
**并发只在存在批处理时有用**。生产路线：把"每笔确认 = 每笔 fsync"改为
"每 T 毫秒/N 笔一次 fsync"（group commit），吞吐向 nosync 靠拢，代价是
崩溃窗口扩大到 T 毫秒——MySQL/PostgreSQL 的 commit_delay、Kafka 的
linger.ms 全是同一杠杆。

### 发现三：1MB 大块摊薄 fsync

sync 模式下 1MB 写（242 MB/s）比 4KB 写（1.1 MB/s）快 220 倍——同样
一次 fsync 摊到更多数据上。这解释了为什么 WAL 要把小写合并成大写
（实验 02 的设计动机）、为什么大文件走条带上传（实验 19）。

### 发现四：读路径符合设计承诺

4KB 读 55 万 IOPS（P50 1µs）= 内存索引哈希 + 页缓存读；1MB 读 c8
提升 3 倍 = 大块读真正受益于并行。读放大 1.0（实验 18）意味着这些数字
没有隐藏浪费。

## 5. 优化前后对比（验收要求的"至少一项优化"）

| 指标 | 优化前（逐笔 fsync） | 优化后（组提交/攒批） | 变化 |
|---|---:|---:|---:|
| 4KB 写 IOPS（c1） | 281 | 216k* | 770× |
| 4KB 写 IOPS（c8） | 280 | 183k | 653× |
| 1MB 写吞吐（c8） | 246 MB/s | 2.9 GB/s | 12× |
| 崩溃窗口 | 0（每笔持久） | 攒批间隔（需权衡） | 变大 |

\* nosync 非"组提交"的完整实现，而是其上限参照——真正的组提交
（leader 攒 N 笔共享一次 fsync）实现是留给大家的延伸作业：改
bitcask.Append 的 sync 判定为"批量缓冲 + 定时 fsync + 确认回调"。

## 6. 文件结构

```
labs/29_bench/
├── README.md              # 本文档
└── images/                # bench_matrix 三件套

mini-store/cmd/bench/main.go     # 矩阵基准：写/读 × 块大小 × 并发 × sync 策略
docs/benchmark.md                # 基线报告（真实数据 + MinIO 对比栏模板）
```

## 7. 深入要点

**Q：性能基准为什么要做矩阵而不是单点？**
不同负载特性激发不同瓶颈：小块暴露 fsync/IOPS 瓶颈，大块暴露吞吐瓶颈，
并发暴露锁竞争与扩展性。单点数字无法定位"哪一类负载会出问题"。

**Q：为什么性能对比强调同机同参数？**
绝对性能数字依赖硬件/内核/负载，跨环境不可比。基准的价值在于**同一
环境下 A/B 对比**（优化前后、竞品对比），所有变量只留一个。

**Q：写放大怎么测、多少算健康？**
写放大 = 磁盘实际写入字节 / 逻辑写入字节。append-only 引擎（bitcask）
的写放大来自覆盖写产生的死字节，由 merge（实验 04）收敛；LSM 的写放大
来自多层 compaction。bitcask 不合并时 WA 无上界，merge 后 ≈1——
这是它与 LSM 的本质差异。

**Q：组提交的崩溃窗口怎么量化？**
窗口 = 攒批间隔 T（或攒满 N 笔的时间）。T 内确认的写在崩溃时丢失。
工程取舍：T 取 1~10ms（人感知不到的延迟增量）可换来 IOPS 数量级提升
——本实验 nosync 数据就是 T→∞ 的极限参照。

## 8. 总结

bench 矩阵给 mini-store 交出第一份诚实成绩单：fsync 主导写路径（优化
杠杆 = 组提交）、读路径兑现 bitcask 承诺、并发只对有批处理的路径有效。
至此第六阶段过半。

下一篇 [30_final_delivery](../30_final_delivery/README.md)：🏁 终极串联
——docker-compose 一键部署、端到端验收套件、架构对照文档，
mini-store v1.0 交付。
