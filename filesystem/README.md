# filesystem：文件系统 31 实验系列

从"名字与数据如何分离"到"一台会自愈的分布式文件系统"——31 个递进
实验，每个都可真实跑通：纯 Python 实现 + 演示脚本 + 交互架构图 + 真机
断言。单机十二篇打地基，分布式十九篇起高楼。

是 [docs/filesystem.md](../docs/filesystem.md) 31 项目学习清单的完整落地；
姊妹系列 [mini-store](../mini-store/README.md) 把同样的思想延伸到
分布式对象存储。

## 快速开始

```bash
# 环境检查 + 依赖安装（uv 创建 .venv 并装入 matplotlib/numpy/networkx）
bash scripts/load_resources.sh

# 跑单个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_vfs && ./vfs.sh

# 依次体验整条主线
for d in 0*/ 1*/ 2*/ 3*/; do (cd "$d" && ./*.sh); done
```

## 环境要求

- Python ≥ 3.12 + [uv](https://docs.astral.sh/uv/)（macOS/Linux 均可）
- 除实验 30（真盘基准）外全部为内存模拟，无 Docker、无 root、无额外
  系统依赖；依赖仅 matplotlib / numpy / networkx，`uv.lock` 锁定版本
- 实验 12 用标准库 mmap、23 用标准库 socket、28 为 FUSE 调度模拟
  （真挂载需 macFUSE/内核模块，README 有诚实边界说明）

## 目录结构

```
filesystem/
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

### 第一阶段：文件系统基础概念（1-5）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 1 | ✅ [VFS 虚拟文件系统](01_vfs/README.md) | 名字与数据如何分离 | Dentry、Inode、硬链接、挂载 |
| 2 | ✅ [磁盘块管理器](02_disk_block_manager/README.md) | 空间从哪来，碎片怎么量化 | 位图、First/Best/Worst Fit |
| 3 | ✅ [WAL 预写日志](03_wal_journal/README.md) | 崩溃之后如何当作没发生过 | Write-Ahead、ARIES 三阶段 |
| 4 | ✅ [文件权限](04_permission/README.md) | 谁有权读写，一个与运算定生死 | rwx、UGO 判定链、chmod |
| 5 | ✅ [COW 写时复制](05_cowfs/README.md) | 快照为什么几乎免费 | 引用计数、快照、写时复制 |

### 第二阶段：单机文件系统实现（6-12）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 6 | ✅ ⛓️ [MinFS 极简文件系统](06_minfs/README.md) | 零件初装：16KB 上的一台整机 | superblock、inode 表、跨块写 |
| 7 | ✅ [目录树遍历](07_bfs_dfs/README.md) | 队列给层序，栈给深度 | BFS、DFS、遍历局部性 |
| 8 | ✅ [大文件支持](08_indirect_blocks/README.md) | 固定 inode 装任意大文件 | 直接/间接块、多级索引 |
| 9 | ✅ [符号链接与硬链接](09_links/README.md) | 卸名、悬空与两大禁手 | nlink、dangling、ELOOP |
| 10 | ✅ [一致性检查 fsck](10_fsck/README.md) | 让三张账本重新互相对得上 | nlink 对账、孤儿、lost+found |
| 11 | ✅ [Buffered I/O](11_read4/README.md) | partial read 是常态 | read4、跨调用 buffer、peek |
| 12 | ✅ [mmap 内存映射](12_mmap/README.md) | 文件出现在地址空间里 | page cache、缺页、零拷贝 |

### 第三阶段：分布式文件系统基础（13-17）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 13 | ✅ [分布式命名空间](13_global_namespace/README.md) | 一棵树，多个后端 | 挂载表、最长前缀路由 |
| 14 | ✅ [一致性哈希](14_consistent_hash/README.md) | 节点增删只迁移 1/N | 哈希环、vnode、迁移率 |
| 15 | ✅ [副本放置](15_replica_placement/README.md) | 机架感知的三副本与补齐 | 故障域、跨机架、heal |
| 16 | ✅ [元数据高可用](16_meta_ha/README.md) | 租约定生死，fencing 定对错 | 主备、epoch、RTO 272ms |
| 17 | ✅ [读写流水线](17_rw_pipeline/README.md) | 上行链路只跑一遍数据 | GFS 流水线、就近读 |

### 第四阶段：分布式一致性协议（18-22）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 18 | ✅ [Raft 共识](18_raft/README.md) | 多数派选举与已提交即永恒 | term、日志复制、failover |
| 19 | ✅ [Paxos](19_paxos/README.md) | 两阶段 + 单调编号定终身 | Prepare/Promise、duel |
| 20 | ✅ [租约锁](20_lease_lock/README.md) | 锁会过期，令牌单调 | TTL、fencing token |
| 21 | ✅ [Quorum 读写](21_quorum/README.md) | W+R>N 买来的新鲜度 | 读写集合、版本仲裁 |
| 22 | ✅ [分布式事务](22_distributed_txn/README.md) | 2PC 的阻塞与 Saga 的补偿 | 原子性、IN-DOUBT、补偿 |

### 第五阶段：分布式存储实战（23-27）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 23 | ✅ [真 TCP 分布式 KV](23_dist_kv/README.md) | 哈希决定归属，TCP 送达 | 三节点、行协议、真分片 |
| 24 | ✅ [缓存层](24_cache_dfs/README.md) | 命中 0.1ms vs 回源 10ms | Alluxio、LRU、命中率 |
| 25 | ✅ [HDFS 读写流程](25_hdfs_flow/README.md) | 名字一次登记，副本三处安家 | 分块、流水线、就近拼装 |
| 26 | ✅ [CRUSH 数据分布](26_crush/README.md) | 无元数据中心的人人可算 | PG、straw、局部重映射 |
| 27 | ✅ [监控仪表板](27_dashboard/README.md) | 四联屏回答四个运维问题 | 状态、容量、QPS、P99 |

### 第六阶段：调试与可视化 + 终极串联（28-31）

| # | 实验 | 一句话目标 | 关键词 |
|---|------|-----------|--------|
| 28 | ✅ [FUSE 骨架](28_fuse/README.md) | 内核问，你答，内核当真 | 回调集、/dev/fuse、KernelShim |
| 29 | ✅ [I/O 追踪](29_io_trace/README.md) | 让文件操作现出原形 | audit hook、操作矩阵 |
| 30 | ✅ [磁盘 I/O 基准](30_io_bench/README.md) | IOPS 与吞吐的汇率 | 顺序/随机、块大小、P99 |
| 31 | ✅ 🏁 [终极串联](31_dfs_sim/README.md) | 一台会自愈的分布式 FS | 选主+路由+副本+容错 |

## 学习路线

1. **分离与空间（01-06）**：Dentry/Inode 双层模型起步，MinFS 装出第一台整机
2. **单机进阶（07-12）**：遍历、大文件、链接、对账、buffer、mmap
3. **分布入门（13-17）**：命名空间、哈希分片、副本放置、元数据 HA、流水线
4. **一致性与事务（18-22）**：Raft、Paxos、租约锁、Quorum、2PC/Saga
5. **实战与收官（23-31）**：真 TCP KV、缓存、HDFS 全流程、CRUSH、监控、
   FUSE、追踪、基准，最终合体为一台自愈机器

## 与 mini-store 系列的关系

| filesystem 的问题 | mini-store 的工程版 |
|---|---|
| 本地 WAL（03） | Go WAL 追加日志（02） |
| 机架感知副本（15） | 副本引擎与补齐（08/22） |
| 元数据租约 HA（16） | Raft 元数据集群与 failover（12-15） |
| 流水线读写（17/25） | GFS 流水线写 + 智能读路径（17/18） |
| 一致性哈希（14） | 放置层与再平衡（07/23） |
| COW 快照（05） | 快照 COW 与回滚（26） |

建议先修完本系列再进 mini-store：所有分布式概念都是单机概念的加坐标版本。
