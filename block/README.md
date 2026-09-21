# block：块存储 10 实验系列

从"块设备的原子操作"到"会看负载选压缩档的自适应策略"——10 个递进
实验，每个都可真实跑通：纯 Python 实现 + 演示脚本 + 交互架构图 + 真机
断言。前五篇打 I/O 地基，后五篇把压缩这件事从头做到尾。

是 [docs/block.md](../docs/block.md) 30 项目学习清单的**前两阶段落地**
（块设备与 I/O 基础 + 压缩与压缩感知）；姊妹系列
[filesystem](../filesystem/README.md) 在文件系统层延续同一条路，
[mini-store](../mini-store/README.md) 再延伸到分布式对象存储。

## 快速开始

```bash
# 环境检查 + 依赖安装（uv 创建 .venv 并装入 matplotlib/numpy/lz4/zstandard）
bash scripts/load_resources.sh

# 跑单个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_block_device && ./block_device.sh

# 依次体验整条主线
for d in 0*/ 10*/; do (cd "$d" && ./*.sh); done
```

## 环境要求

- Python ≥ 3.12 + [uv](https://docs.astral.sh/uv/)（macOS/Linux 均可）
- 全部为内存/本地模拟，无 Docker、无 root；依赖仅 matplotlib / numpy /
  lz4 / zstandard，`uv.lock` 锁定版本
- 实验 05 用标准库 mmap + getrusage 做真实测量（256MB 稀疏文件，约几秒）；
  实验 09 跑真实压缩基准（4MB × 6 算法 × best-of-3，observe 需约 1 分钟）；
  实验 04 的 IOPS 来自解析延迟模型而非真盘——README 有诚实边界说明

## 目录结构

```
block/
├── README.md               # 本文档
├── pyproject.toml          # 依赖声明（uv 项目）
├── uv.lock                 # 锁定版本，保证复现
├── scripts/
│   └── load_resources.sh   # 公共脚本：环境检查 + 依赖安装
└── NN_xxx/                 # 递进实验（编号即建议顺序）
    ├── README.md           # 教程：原理 + 实操 + 真实输出 + 架构图
    ├── xxx.sh              # 主演示脚本：apply -> observe -> verify -> clean
    ├── xxx.py              # 核心实现（真实代码）
    ├── viz.py              # 独立可视化脚本
    ├── images/             # 架构图三件套（JSON 图源 + 交互 HTML + SVG）
    └── output/             # 运行产物（确定性输出，README 直接引用）
```

## 实验列表

### 第一阶段：块设备与 I/O 基础（1-5）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 1 | ✅ [块设备模拟器](01_block_device/README.md) | 存储世界的原子操作 | 块、三态、稀疏存储、校验和 |
| 2 | ✅ [BIO 层与 I/O 调度](02_io_scheduler/README.md) | 磁头怎么少走路 | Noop、Deadline、CFQ、电梯算法 |
| 3 | ✅ [块设备映射表](03_block_mapping/README.md) | LBA 与 PBA 解耦 | FTL、out-of-place、STALE |
| 4 | ✅ [FIO 风格基准测试](04_benchmark/README.md) | IOPS 与延迟的衡量口径 | QD、并行度、p99 |
| 5 | ✅ [零拷贝数据路径](05_zero_copy/README.md) | 数据少跑一趟的价值 | read/write、mmap、用户态 CPU |

### 第二阶段：压缩与压缩感知（6-10）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 6 | ✅ [LZ4 压缩算法模拟](06_lz4_compression/README.md) | 用"过去"替代"重复" | LZ77、滑动窗口、token |
| 7 | ✅ [压缩决策引擎](07_compress_decision/README.md) | 写盘前判断值不值得压 | Shannon 熵、采样压缩、两级短路 |
| 8 | ✅ [压缩块打包](08_block_packing/README.md) | 碎块归拢进大卷 | extent、索引表、首适配 |
| 9 | ✅ [压缩性能分析](09_compress_compare/README.md) | 压缩率与吞吐的取舍 | Pareto 前沿、ZSTD 档位 |
| 10 | ✅ [自适应压缩策略](10_adaptive_compression/README.md) | 按负载动态选档 | CPU/IO 权衡、迟滞、±1 档 |

> docs/block.md 的第三~六阶段（去重、快照、Thin Provisioning、一致性
> 协议，项目 11-30）尚未落地，落地时按同一结构追加。

## 学习路线

1. **I/O 地基（01-05）**：块设备三态机起步，调度、映射、基准、零拷贝
   把"一块数据的来路"走完
2. **压缩全链路（06-10）**：手写 LZ4 → 判断值不值得压 → 打包下盘 →
   实测算法取舍 → 自适应档位，一条 CPU 换空间的完整买卖

## 与 filesystem 系列的关系

| block 的问题 | filesystem 的工程版 |
|---|---|
| 块分配 FIFO 扫描（01） | 位图 + First/Best/Worst Fit（02） |
| LBA→PBA 映射与 STALE（03） | 磁盘块管理器与碎片量化（02） |
| 基准测试口径（04） | 真盘 I/O 基准（30） |
| 零拷贝数据路径（05） | mmap 内存映射（12） |
| 压缩/打包/索引（06-08） | COW 快照与块共享（05） |

建议先修完本系列再进 filesystem：块设备是一切文件系统的地基，
压缩与去重则是现代存储（ZFS、btrfs、mini-store）的标配中间层。
