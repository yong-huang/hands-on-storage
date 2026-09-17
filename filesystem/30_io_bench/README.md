# 30 · 磁盘 I/O 基准：顺序/随机 x 块大小矩阵

> mini-store 系列 01 用 Go 测过一次 write/fsync 的差价；本篇用 Python 把
> 矩阵补全：**顺序/随机 × 4KB/64KB/1MB**，六组配置全实测。两条规律现场
> 显形——顺序 1MB 的吞吐是随机 4KB 的 8.7 倍；4KB 的 IOPS 是 1MB 的
> 44 倍但吞吐只有 1/5。基准测的是机器，断言保的是基准本身。

## 1. 为什么需要它

IOPS 与吞吐是存储选型的两把尺子，混用就会买错货：数据库日志要 IOPS
（小块高频写），分析扫描要吞吐（大块顺序读）。而"我这台机器到底多快"
的答案**只能实测**——厂商标称的 500K IOPS 是 QD32 顺序 4KB 的实验室
数字，你的随机读负载可能在 8K 就见底。

本实验的基准矩阵不追求复刻 fio（专业基准工具），而是用 60 行代码把
测量方法论讲清：定时窗口、逐笔计时、分位数聚合，以及最重要的——
**性能数字永远不进断言**。

## 2. 总览：核心机制一图看懂

![基准矩阵](images/bench_matrix.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/30_io_bench/images/bench_matrix.html)
> （或本地打开 [`images/bench_matrix.html`](images/bench_matrix.html)）。

看图方法：六组配置（模式 × 块大小）依次驱动 seek+read 循环，每笔 I/O
独立计时；窗口结束后聚合出 IOPS（次数/秒）、吞吐（字节/秒）、avg 与
P99（延迟分位）。

一句话心智模型：**IOPS 管"每秒能做几次事"，吞吐管"每秒能搬多少货"——
块大小是两者之间的汇率。**

## 3. 快速开始

```bash
./io_bench.sh              # 一条龙：apply(全矩阵) -> observe(出图) -> verify(断言) -> clean
./io_bench.sh verify       # 只跑断言：矩阵完备 / 指标自洽 / 数据正确
```

apply 的真实输出（64MB 文件 / Apple SSD / **页缓存参与**）：

```
模式          块      IOPS    吞吐MB/s    avg ms    p99 ms
----------------------------------------------------------
sequential    4KB   1131584    4420.2     0.00     0.00
sequential   64KB    317495   19843.4     0.00     0.00
sequential  1024KB     24894   24894.0     0.04     0.07
random        4KB    734318    2868.4     0.00     0.00
random       64KB    286933   17933.3     0.00     0.00
random      1024KB     25770   25769.5     0.04     0.05

[规律1] 顺序 1MB vs 随机 4KB 吞吐: 24894 vs 2868 MB/s（8.7x）
[规律2] 顺序读: 4KB 的 IOPS 是 1MB 的 44 倍，但吞吐只有 0.2 倍
```

avg/P99 显示 0.00 是页缓存的"胜利"——读根本没到物理盘。**对比的是访存
模式而非物理介质**，这正是"诚实边界"：想在物理盘层面测，需要 O_DIRECT
与 pread（Linux 友好，macOS 受限）。

verify 步骤的真实输出：

```
[PASS] 矩阵完备: 6 组配置全部产出 IOPS/吞吐/avg/P99
[PASS] 指标自洽: P99(0.00ms) >= avg(0.00ms)
[PASS] 读取正确: 三个偏移的读回与文件内容逐字节一致
[PASS] 带宽单调: 顺序 1MB 吞吐 25061 >= 4KB 吞吐 4375
4/4 断言通过 —— 基准测的是机器，断言保的是基准本身
```

observe 产出图（`output/viz_iobench.png`）：左图 IOPS 对比（对数轴——
小块的 IOPS 高出数量级），右图吞吐对比（大块胜出）。

## 4. 核心概念

### IOPS 与吞吐：块大小是汇率

`吞吐 ≈ IOPS × 块大小`。随机 4KB 是 IOPS 型负载（寻址次数是瓶颈）；
顺序 1MB 是吞吐型负载（带宽是瓶颈）。选盘先问负载形状：数据库 redo log
看 IOPS，数据仓库扫描看 MB/s。

### 定时窗口与逐笔计时

基准的骨架是三件事：**固定时长窗口**（而非固定次数，避免跑多久不可控）、
**逐笔 perf_counter 计时**（分位数的数据来源）、**窗口结束即停**（防止
页缓存 warming 拖长测试）。fio 的 `-time_based` 参数就是这个语义。

### P99：延迟的唯一诚实表达

平均延迟会被海量快读稀释——本实验 P99 常显示 0.00ms，恰是页缓存的
直接证据。慢查询的真相藏在直方图右尾（对照实验 27 的延迟面板）。

易错点：测试文件与被测数据同盘会互相污染；临时目录常在内存盘上
（Linux 的 /dev/shm）——报告里必须写清路径与介质。

## 5. 关键代码

```python
def bench_read(path, block, random_io, seconds=2.0):
    size = os.path.getsize(path)
    count, latencies = 0, []
    with open(path, "rb", buffering=0) as f:      # 绕过 Python 缓冲
        deadline = time.perf_counter() + seconds  # 定时窗口
        while time.perf_counter() < deadline:
            off = random.randrange(0, size - block) if random_io \
                else (count * block) % (size - block)
            t0 = time.perf_counter()
            f.seek(off); data = f.read(block)
            latencies.append(time.perf_counter() - t0)  # 逐笔计时
            count += 1
    lats = sorted(latencies)
    return {"iops": count / seconds,
            "mbps": count * block / seconds / 2**20,
            "p99_ms": lats[int(len(lats) * 0.99)] * 1000}
```

坑清单：

- `buffering=0` 必须加——Python 默认缓冲会让"每笔读"变成内存拷贝，
  测的是库不是盘；
- 随机偏移用 `random.randrange(0, size-block)` 避免读越界；顺序模式
  用取模回绕保证持续负载；
- 对比两台机器的数字前先对齐：块大小、窗口时长、队列深度、缓存状态——
  任何一个不同，数字都不可比。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                           # 本文档
├── io_bench.sh                         # 主演示脚本：apply/observe/verify/clean
├── io_bench.py                         # 核心：矩阵基准（定时窗口+逐笔计时）
├── viz.py                              # 独立可视化：IOPS/吞吐矩阵
├── images/
│   ├── bench_matrix.dataflow.json      # 图源（Typed JSON IR）
│   ├── bench_matrix.html               # 交互版数据流图
│   └── bench_matrix.svg                # 双主题矢量版（README 内嵌）
└── output/
    └── viz_iobench.png                 # observe：矩阵对比图
```

## 7. 深入要点

**Q：为什么本实验不测写？**
测写就是测 fsync（mini-store 01 已用 Go 精确测过：none 7824 vs fsync
258 MB/s，30 倍差价）。写基准的关键在持久化语义而非搬运速度——两篇
对照着读正好补全。

**Q：fio 为什么是行业标准？**
队列深度（QD）、ioengine、块对齐、直接 I/O——这些参数 fio 全部可调，
而本实验只有"同步单队列"一档。理解本实验后，fio 的每个参数都有了
坐标系。

**Q：为什么 SSD 上顺序仍然快于随机？**
闪存按页（4~16KB）读写、按块擦除，随机写引发垃圾回收（写放大）；
接口层（NVMe 队列）也偏爱大块。顺序的优势从 HDD 的"免寻道"变成 SSD
的"免写放大"——物理机制变了，规律没变。

**Q：怎么测"应用感受到的延迟"？**
在客户端测（含网络与排队），而不是服务端盘上测——实验 27 的延迟面板
就是客户端视角。盘上 P99 很低而客户端 P99 很高 = 排队问题，不是盘的问题。

**Q：这和容量规划怎么接？**
实测单盘能力 → 乘以副本/EC 开销（实验 15/09）→ 除以目标利用率（留
30% 余量）→ 得到节点数。基准数字是容量规划的第一块积木。

## 8. 总结

基准的方法论比数字重要：**固定窗口、逐笔计时、分位聚合、性能不进断言**。
六格矩阵跑完，"我的盘有多快"变成了"我的负载在这台盘上是什么形状"。

下一篇 [31_dfs_sim](../31_dfs_sim/README.md)：终极串联——把 31 个实验的
零件装成一台完整的分布式文件系统模拟器。
