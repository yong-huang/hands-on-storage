# block：块存储 30 实验系列

> 用 30 个可真实跑通的 Python 实验学块存储：从"块设备的原子操作"一路
> 搭到"一台会自愈的端到端整机"。读完你将掌握块 I/O、压缩、去重、快照、
> 瘦供给与一致性容错六大板块，每块都有断言验收与交互架构图。

## Background

学块存储的难点在于概念链条长：块设备、I/O 调度、FTL、压缩、去重、快照、
复制、纠删码——教材里它们各占一章却从不连线，生产源码里它们纠缠在一起
无法单独理解。

本系列把它们拆成 30 个递进实验：每个实验只引入一层新概念，用几十到
三百行 Python 实现一个完整机制，配演示脚本、真机断言与交互架构图。
全部实验在开发过程中真实运行，README 里的输出均为真机粘贴。

## What

六个阶段、30 个实验，编号即建议顺序：

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 1 | ✅ [块设备模拟器](01_block_device/README.md) | 存储世界的原子操作 | 块、三态、稀疏存储、校验和 |
| 2 | ✅ [BIO 层与 I/O 调度](02_io_scheduler/README.md) | 磁头怎么少走路 | Noop、Deadline、CFQ、电梯算法 |
| 3 | ✅ [块设备映射表](03_block_mapping/README.md) | LBA 与 PBA 解耦 | FTL、out-of-place、STALE |
| 4 | ✅ [FIO 风格基准测试](04_benchmark/README.md) | IOPS 与延迟的衡量口径 | QD、并行度、p99 |
| 5 | ✅ [零拷贝数据路径](05_zero_copy/README.md) | 数据少跑一趟的价值 | read/write、mmap、用户态 CPU |
| 6 | ✅ [LZ4 压缩算法模拟](06_lz4_compression/README.md) | 用"过去"替代"重复" | LZ77、滑动窗口、token |
| 7 | ✅ [压缩决策引擎](07_compress_decision/README.md) | 写盘前判断值不值得压 | Shannon 熵、采样压缩、两级短路 |
| 8 | ✅ [压缩块打包](08_block_packing/README.md) | 碎块归拢进大卷 | extent、索引表、首适配 |
| 9 | ✅ [压缩性能分析](09_compress_compare/README.md) | 压缩率与吞吐的取舍 | Pareto 前沿、ZSTD 档位 |
| 10 | ✅ [自适应压缩策略](10_adaptive_compression/README.md) | 按负载动态选档 | CPU/IO 权衡、迟滞、±1 档 |
| 11 | ✅ [块指纹与哈希索引](11_fingerprint_index/README.md) | 内容身份证：比指纹不比全块 | SHA-256、指纹、碰撞 |
| 12 | ✅ [引用计数管理](12_ref_count/README.md) | 共享块的户口本 | 引用计数、COW 分裂、回收 |
| 13 | ✅ [去重写入路径](13_dedup_write/README.md) | 重复数据只存一份 | 切块、指纹查询、命中率 |
| 14 | ✅ [索引重建与恢复](14_index_rebuild/README.md) | 索引丢了，数据自证 | 扫描重算、一致性校验 |
| 15 | ✅ [去重与压缩协同](15_dedup_compress/README.md) | 先去重，再压缩 | 两级闸门、节省分解 |
| 16 | ✅ [写时复制快照](16_cow_snapshot/README.md) | 改共享块前先复制 | COW、快照链、回滚 |
| 17 | ✅ [快照树与级联快照](17_snapshot_tree/README.md) | 快照长成树 | 分叉、依赖保护、独占块 |
| 18 | ✅ [快照克隆与差异比对](18_snapshot_clone/README.md) | 可写克隆 + diff 位图 | 克隆、位图、共享分叉 |
| 19 | ✅ [一致性组快照](19_consistency_group/README.md) | 跨卷同一原子点 | commit point、转账守恒 |
| 20 | ✅ [快照调度与生命周期](20_snapshot_scheduler/README.md) | 到点拍，到期删 | 保留策略、RPO、锯齿曲线 |
| 21 | ✅ [Thin Provisioning](21_thin_provision/README.md) | 卖空的是承诺，兑现的是写入 | 超配、按需分配 |
| 22 | ✅ [空间回收](22_space_reclaim/README.md) | delete 不等于回收 | UNMAP、TRIM、碎片率 |
| 23 | ✅ [容量告警与自动扩展](23_capacity_manager/README.md) | 水位线与自动扩容 | 告警事件、扩容账单 |
| 24 | ✅ [零块检测与去重](24_zero_block/README.md) | 零块不占一寸空间 | any() 短路、未映射 |
| 25 | ✅ [空间预分配与预留](25_preallocate/README.md) | 早占位 vs 零起步 | eager/thin、reservation、QoS |
| 26 | ✅ [同步复制协议](26_sync_replication/README.md) | 三处落笔才算写完 | primary/replica、ack、降级 |
| 27 | ✅ [纠删码 EC](27_erasure_code/README.md) | 半价冗余，扛住两盘 | GF(2^8)、K+M、恢复 |
| 28 | ✅ [故障检测与恢复](28_failure_recovery/README.md) | 心跳判生死，重建还数据 | suspect、恢复读、heal |
| 29 | ✅ [一致性哈希数据分布](29_consistent_hash/README.md) | 增删节点只迁 1/N | 哈希环、vnode、迁移率 |
| 30 | ✅ 🏁 [端到端块存储整机](30_e2e_blockstore/README.md) | 一台会自愈的块存储 | 零块+去重+压缩+快照+复制 |

每个实验目录自包含五件：六段式 README、主脚本 `xxx.sh`（apply →
observe → verify → clean）、核心实现、`images/` 交互架构图三件套、
`output/` 运行产物。

## When to Use

- **从零学块存储**：按编号顺序读，前五篇打 I/O 地基，06-10 压缩全链路，
  11-15 去重，16-20 快照，21-25 空间管理，26-30 容错与整机
- **查具体机制**：每篇 When to Use 节与上表可直接定位；一致性哈希、
  纠删码等主题与 filesystem 系列互为原理/工程版
- **姊妹系列衔接**：本系列是地基，[filesystem](../filesystem/README.md)
  在文件系统层延续同一条路，[mini-store](../mini-store/README.md) 延伸
  到分布式对象存储；对应关系见各系列首页的对照表

何时不适用：找生产级可部署代码——本系列是教学实现，凡数字来自延迟
模型、逻辑时钟仿真的地方都在各篇 README 写明诚实边界。

## Quick Start

前置：Python ≥ 3.12 + [uv](https://docs.astral.sh/uv/)；依赖仅
matplotlib / numpy / lz4 / zstandard，`uv.lock` 锁定版本。

```bash
# 环境检查 + 依赖安装（创建 .venv）
bash scripts/load_resources.sh

# 跑单个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_block_device && ./block_device.sh

# 依次体验整条主线
for d in 0*/ 1*/ 2*/ 3*/; do (cd "$d" && ./*.sh); done
```

verify 步骤打印断言结果（每篇 4~6 条），全部 `[PASS]` 即通过；产物图
写入各实验的 `output/`。macOS/Linux 均可，无 Docker、无 root。

## How It Works

四个阶段闭环（与全仓库方法一致）：

- **apply**：运行演示剧本，重演机制的关键行为，打印带数字的中文报告
- **observe**：独立可视化脚本（`viz.py`）把内部状态画成图
- **verify**：断言验收——用不变量（守恒、逐字一致、单调性）裁决机制
  是否真的按声明工作
- **clean**：清理缓存，`output/` 保留供 README 引用

README 统一六段式（Background / What / When to Use / Quick Start /
How It Works / Pitfalls & Q&A），架构图为"图源 JSON + 交互 HTML +
双主题 SVG"三件套，每张图配在线/本地两个交互入口。诚实边界的例子：
04 的 IOPS 来自解析延迟模型而非真盘；05 用标准库 mmap 做真实测量；
09 跑真实压缩基准（observe 约 1 分钟）；26-28 用逻辑时钟模拟网络与
故障，无真 socket；27 的 EC 为纯 Python 教学实现，性能与 ISA-L 差
数量级。

## Pitfalls & Q&A

- **`uv: command not found`**：uv 通常装在 `~/.local/bin`，不在 PATH 时
  用 `~/.local/bin/uv`，或先安装：
  `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **脚本要在系列根装依赖、实验目录里跑**：`bash scripts/load_resources.sh`
  在 block/ 下执行；`./xxx.sh` 在各实验目录下执行
- **性能数字每次不同**：05/09 等涉及真实测量的实验，吞吐数字随机器浮动，
  README 标注了哪些结论稳定；verify 断言只用确定性不变量，永远可复现
- **交互图打不开**：在线版依赖 GitHub Pages（master/root）；离线用每张
  图下方标注的本地相对路径直接打开 `images/*.html`
