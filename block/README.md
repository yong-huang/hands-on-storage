# block：块存储 30 实验系列

从"块设备的原子操作"到"一台会自愈的端到端块存储"——30 个递进实验，
六个阶段，每个都可真实跑通：纯 Python 实现 + 演示脚本 + 交互架构图 +
真机断言。前两阶段打 I/O 与压缩地基，中间两阶段做去重与快照，随后把
空间玩明白，最后六篇上一致性与容错、合体成整机。

是 [docs/block.md](../docs/block.md) 30 项目学习清单的完整落地；姊妹系列
[filesystem](../filesystem/README.md) 在文件系统层延续同一条路，
[mini-store](../mini-store/README.md) 再延伸到分布式对象存储。

## 快速开始

```bash
# 环境检查 + 依赖安装（uv 创建 .venv 并装入 matplotlib/numpy/lz4/zstandard）
bash scripts/load_resources.sh

# 跑单个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_block_device && ./block_device.sh

# 依次体验整条主线
for d in 0*/ 1*/ 2*/ 3*/; do (cd "$d" && ./*.sh); done
```

## 环境要求

- Python ≥ 3.12 + [uv](https://docs.astral.sh/uv/)（macOS/Linux 均可）
- 全部为内存/本地模拟，无 Docker、无 root；依赖仅 matplotlib / numpy /
  lz4 / zstandard，`uv.lock` 锁定版本
- 若干实验有"诚实边界"并在 README 写明：04 的 IOPS 来自解析延迟模型
  而非真盘；05 用标准库 mmap 做真实测量（256MB 稀疏文件）；09 跑真实
  压缩基准（observe 约 1 分钟）；26-28 用逻辑时钟模拟网络与故障，无真
  socket；27 的 EC 为纯 Python 教学实现，性能与 ISA-L 差数量级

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

### 第三阶段：重复数据删除（11-15）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 11 | ✅ [块指纹与哈希索引](11_fingerprint_index/README.md) | 内容身份证：比指纹不比全块 | SHA-256、指纹、碰撞 |
| 12 | ✅ [引用计数管理](12_ref_count/README.md) | 共享块的户口本 | 引用计数、COW 分裂、回收 |
| 13 | ✅ [去重写入路径](13_dedup_write/README.md) | 重复数据只存一份 | 切块、指纹查询、命中率 |
| 14 | ✅ [索引重建与恢复](14_index_rebuild/README.md) | 索引丢了，数据自证 | 扫描重算、一致性校验 |
| 15 | ✅ [去重与压缩协同](15_dedup_compress/README.md) | 先去重，再压缩 | 两级闸门、节省分解 |

### 第四阶段：快照与数据保护（16-20）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 16 | ✅ [写时复制快照](16_cow_snapshot/README.md) | 改共享块前先复制 | COW、快照链、回滚 |
| 17 | ✅ [快照树与级联快照](17_snapshot_tree/README.md) | 快照长成树 | 分叉、依赖保护、独占块 |
| 18 | ✅ [快照克隆与差异比对](18_snapshot_clone/README.md) | 可写克隆 + diff 位图 | 克隆、位图、共享分叉 |
| 19 | ✅ [一致性组快照](19_consistency_group/README.md) | 跨卷同一原子点 | commit point、转账守恒 |
| 20 | ✅ [快照调度与生命周期](20_snapshot_scheduler/README.md) | 到点拍，到期删 | 保留策略、RPO、锯齿曲线 |

### 第五阶段：Thin Provisioning 与空间管理（21-25）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 21 | ✅ [Thin Provisioning](21_thin_provision/README.md) | 卖空的是承诺，兑现的是写入 | 超配、按需分配 |
| 22 | ✅ [空间回收](22_space_reclaim/README.md) | delete 不等于回收 | UNMAP、TRIM、碎片率 |
| 23 | ✅ [容量告警与自动扩展](23_capacity_manager/README.md) | 水位线与自动扩容 | 告警事件、扩容账单 |
| 24 | ✅ [零块检测与去重](24_zero_block/README.md) | 零块不占一寸空间 | any() 短路、未映射 |
| 25 | ✅ [空间预分配与预留](25_preallocate/README.md) | 早占位 vs 零起步 | eager/thin、reservation、QoS |

### 第六阶段：一致性协议与容错（26-30）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 26 | ✅ [同步复制协议](26_sync_replication/README.md) | 三处落笔才算写完 | primary/replica、ack、降级 |
| 27 | ✅ [纠删码 EC](27_erasure_code/README.md) | 半价冗余，扛住两盘 | GF(2^8)、K+M、恢复 |
| 28 | ✅ [故障检测与恢复](28_failure_recovery/README.md) | 心跳判生死，重建还数据 | suspect、恢复读、heal |
| 29 | ✅ [一致性哈希数据分布](29_consistent_hash/README.md) | 增删节点只迁 1/N | 哈希环、vnode、迁移率 |
| 30 | ✅ 🏁 [端到端块存储整机](30_e2e_blockstore/README.md) | 一台会自愈的块存储 | 零块+去重+压缩+快照+复制 |

## 学习路线

1. **I/O 地基（01-05）**：块设备三态机起步，调度、映射、基准、零拷贝
   把"一块数据的来路"走完
2. **压缩全链路（06-10）**：手写 LZ4 → 判断值不值得压 → 打包下盘 →
   实测算法取舍 → 自适应档位
3. **去重（11-15）**：指纹身份证 → 引用账本 → 去重写路径 → 索引自愈 →
   与压缩协同
4. **快照与数据保护（16-20）**：COW → 快照树 → 克隆 diff → 跨卷一致性
   组 → 调度与保留
5. **空间管理（21-25）**：瘦供给 → 回收 → 容量水位 → 零块 → 预分配
   权衡
6. **分布与容错（26-30）**：同步复制 → 纠删码 → 故障自愈 → 一致性哈希
   → 合体成整机

## 与 filesystem 系列的关系

| block 的问题 | filesystem 的工程版 |
|---|---|
| 块分配 FIFO 扫描（01） | 位图 + First/Best/Worst Fit（02） |
| LBA→PBA 映射与 STALE（03） | 磁盘块管理器与碎片量化（02） |
| 基准测试口径（04） | 真盘 I/O 基准（30） |
| 零拷贝数据路径（05） | mmap 内存映射（12） |
| 压缩/打包/索引（06-08） | COW 快照与块共享（05） |
| 同步复制（26）/EC（27） | 副本放置与补齐（15）/ mini-store 副本引擎 |
| 一致性哈希（29） | 分布式命名空间与哈希分片（13/14） |

建议先修完本系列再进 filesystem：块设备是一切文件系统的地基，
去重、快照与容错则是现代存储（ZFS、btrfs、Ceph、mini-store）的标配层。
