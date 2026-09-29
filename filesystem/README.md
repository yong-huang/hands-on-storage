# filesystem：文件系统 31 实验系列

> 从"名字与数据如何分离"到"一台会自愈的分布式文件系统"——31 个递进
> 实验，每个都可真实跑通：纯 Python 实现 + 演示脚本 + 交互架构图 +
> 真机断言。跑完你将获得一条从 Dentry/Inode（目录项与索引节点，文件
> 系统"名字"与"数据"两大账本）到哈希分片、副本、共识与容错的完整
> 动手路径，外加一张可打勾的 31 格进度清单。

## Background

学文件系统通常走两条路，各有各的墙。读教材：VFS、inode、日志这些
概念背得出定义，却看不到一次改名背后两本账本怎么联动；啃源码：
ext4（Linux 最常用的文件系统）数十万行，入口难寻，细节淹没主干。

痛点是理论落不了地：想动手写一版"自己的文件系统"，却不知道地基要
哪几块砖、砖与砖怎么咬合。分布式时代这个问题更甚——哈希分片、副本
放置、共识协议层层叠加，没有一台能整体跑起来的"小机器"，交互处的
理解无从验收。

本系列把这堵墙拆成 31 个可独立跑通的最小实验：从名字与数据的分离
（VFS，虚拟文件系统）起步，单机十二篇打地基，分布式十九篇起高楼，
终点是一台杀掉主节点也能自愈的分布式 FS。

它是 [docs/filesystem.md](../docs/filesystem.md) 31 项目学习清单的
完整落地——学完的标志不是"看懂了"，而是断言全绿。

## What

系列覆盖六个阶段、31 个实验；编号即建议顺序，每个实验一个独立目录
`NN_xxx/`。表格中 ✅ 表示已完成交付，"关键词"是各实验的术语锚点——
每个术语在对应实验的 README 里首现即解释。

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

## When to Use

谁该读：会 Python 基础语法、想搞懂"文件系统与分布式存储到底怎么
实现"的工程师——读教材觉得虚、读源码怕迷路的，都适合从这里动手。

建议顺序（编号即难度阶梯）：

1. **分离与空间（01-06）**：Dentry/Inode 双层模型起步，MinFS 装出
   第一台整机
2. **单机进阶（07-12）**：遍历、大文件、链接、对账、buffer、mmap
3. **分布入门（13-17）**：命名空间、哈希分片、副本放置、元数据高可用、
   流水线
4. **一致性与事务（18-22）**：Raft（共识算法，让多节点对同一操作序列
   达成一致）、Paxos、租约锁、Quorum、2PC（两阶段提交）与 Saga
   （补偿式事务）
5. **实战与收官（23-31）**：真 TCP KV、缓存、HDFS（Hadoop 生态的
   分布式文件系统）全流程、CRUSH（Ceph 的数据分布算法）、监控、
   FUSE、追踪、基准，最终合体为一台自愈机器

姊妹系列在相邻层走同一条路：[block](../block/README.md) 在更底下的
块设备层（块是文件系统之下、物理介质之上的存储单位）从原子操作讲到
端到端块存储；[mini-store](../mini-store/README.md) 用 Go 和真 TCP
把同样的思想延伸到分布式对象存储。

与 mini-store 的对照关系：

| filesystem 的问题 | mini-store 的工程版 |
|---|---|
| 本地 WAL（03） | Go WAL 追加日志（02） |
| 机架感知副本（15） | 副本引擎与补齐（08/22） |
| 元数据租约 HA（16） | Raft 元数据集群与 failover（12-15） |
| 流水线读写（17/25） | GFS 流水线写 + 智能读路径（17/18） |
| 一致性哈希（14） | 放置层与再平衡（07/23） |
| COW 快照（05） | 快照 COW 与回滚（26） |

建议先修完本系列再进 mini-store：所有分布式概念都是单机概念的加坐标
版本。block 系列则更靠底层——块设备是一切文件系统的地基，三个系列
连读正好从物理介质走到分布式整机。

## Quick Start

前置：Python ≥ 3.12 与 [uv](https://docs.astral.sh/uv/)（极快的
Python 包与虚拟环境管理器，macOS/Linux 均可）；无 Docker、无 root。

```bash
# 环境检查 + 依赖安装（uv 创建 .venv 并装入 matplotlib/numpy/networkx）
bash scripts/load_resources.sh

# 跑单个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_vfs && ./vfs.sh

# 依次体验整条主线
for d in 0*/ 1*/ 2*/ 3*/; do (cd "$d" && ./*.sh); done
```

第一条命令在 filesystem/ 目录执行：uv 按 `uv.lock`（锁定版本的依赖
清单）创建 `.venv` 虚拟环境，装好 matplotlib / numpy / networkx。

单个实验跑通时，verify 会打印 `[PASS]` 行与 `N/N 断言通过`——那就
是该实验的验收线。循环命令依次跑完全部 31 个实验（实验 30 读写真实
磁盘上的文件，数字随机器浮动）。

## How It Works

系列方法论是每篇实验共用的一套目录约定与四段式脚本：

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
    ├── images/             # 架构图三件套（图源 JSON + 交互 HTML + SVG）
    └── output/             # 运行产物（确定性输出，README 直接引用）
```

- **xxx.sh 的四段固定**：`apply`（重演演示剧本）、`observe`（出图）、
  `verify`（断言验收）、`clean`（清理产物）
- **断言验收**：把实验的核心性质写成程序自动检查，输出 `[PASS]` 行
  与 `N/N 断言通过`——理解的对错由断言裁决，不由感觉
- **一图三件套**：每个实验一张架构/数据流图，图源 JSON + 交互 HTML
  + README 内嵌 SVG
- **环境约定**：除实验 30 外全部为内存模拟；12 用标准库 mmap（把
  文件映射进进程地址空间的系统调用）、23 用标准库 socket（网络
  套接字）、28 为 FUSE 调度模拟（真挂载需 macFUSE 或内核 FUSE
  模块，该实验 README 有边界说明）；依赖版本由 `uv.lock` 锁定复现

## Pitfalls & Q&A

环境与运行的常见问题：

- **`uv: command not found`**：原因是没有安装 uv 或不在 PATH；解法是
  按 [uv 官网](https://docs.astral.sh/uv/) 指引安装（如
  `curl -LsSf https://astral.sh/uv/install.sh | sh`），装完重开终端
  再跑 `load_resources.sh`
- **`./vfs.sh: Permission denied`**：原因是脚本没有可执行位；解法是
  `chmod +x */*.sh`，或改用 `bash xxx.sh` 运行
- **`load_resources.sh` 找不到脚本**：原因是执行目录不对——它必须在
  filesystem/ 目录下运行（实验脚本同理，要进入对应实验目录再执行）
- **实验 28 想真挂载**：本系列它是 FUSE 调度模拟，不碰内核；要真挂载
  需安装 macFUSE（macOS）或内核 FUSE 模块（Linux），边界见该实验
  README 的"诚实边界"说明
- **实验 30 的数字与 README 对不上**：正常——它是真盘基准，读会命中
  页缓存（内核用空闲内存缓存文件内容），数字随机器、磁盘与缓存状态
  浮动；对比前先对齐块大小与时长窗口，六格形状不变；想测物理盘裸
  延迟需要 O_DIRECT 一类绕过缓存的手段，见
  [30_io_bench](30_io_bench/README.md) 的"诚实边界"说明
