# mini-store：30 个实验从零搭一个分布式对象存储

> 这是一个用 Go 从零实现 S3（Amazon 对象存储服务，其 API 已成行业事实
> 标准）兼容分布式对象存储的动手学习系列：30 个递进实验，每个实验只
> 引入一个概念、沉淀一个可测试的模块，最终合成一个带 Raft（共识协议：
> 多个节点就同一份状态达成一致）元数据、多副本冗余、自愈与可观测能力
> 的完整系统。本页是系列总目录——读完你能拿到全景地图、每个实验的
> 产出模块、正确的进入姿势与第一条能跑的命令。

## Background

学分布式存储通常有两条路：读论文（如 GFS——Google 文件系统，分布式
存储的奠基之作、Raft），或读开源代码（Ceph、MinIO）。两条路都缺一个
中间层：论文给了思想没给工程细节，开源代码数百万行让新手迷路，零散
的 demo 又始终拼不成一个完整系统。

痛点落在具体的工程问题上：确认即持久怎么验收？failover 要真机 kill
才能量出 RTO（故障恢复耗时）？副本补齐怎么限速不拖垮前台？没有动手
机会，这些问题永远停在纸面。

mini-store 的答案是拆解：把一个真实可跑的迷你对象存储拆成 30 个递进
实验，按单机地基、数据可靠、元数据共识、读写路径、自愈治理、质量交付
六个阶段逐层叠加；每个实验都带演示脚本、真实输出与可判定的验收指标。

## What

**系列覆盖什么**：从"一次 write() 到底写没写完"到 S3 兼容网关的完整
链路。下表是全部 30 个实验（✅ 已完成；⛓️ 为集成点——把前面几个
实验装回整机的验收点；🏁 为最终交付）。

### 第一阶段：单机地基——把数据可靠写到磁盘

| # | 实验 | 主题 | 产出模块 |
|---|------|------|----------|
| 1 | ✅ [I/O 基石](labs/01_io_bench/README.md) | write vs fsync、页缓存的欺骗 | `cmd/bench-io` |
| 2 | ✅ [WAL 追加日志](labs/02_wal/README.md) | 记录格式、段滚动、kill -9 恢复 | `internal/wal` |
| 3 | ✅ [Bitcask KV 引擎](labs/03_bitcask/README.md) | 内存索引、墓碑、hint file | `internal/bitcask` |
| 4 | ✅ [Merge 与空间回收](labs/04_merge/README.md) | 活记录重写、空间放大 | `internal/bitcask/merge.go` |
| 5 | ✅ ⛓️ [单机对象存储 v0](labs/05_single_store/README.md) | HTTP + 确认即持久 | `cmd/ministored -mode=single` |

### 第二阶段：数据可靠——校验、放置、副本与纠删码

| # | 实验 | 主题 | 产出模块 |
|---|------|------|----------|
| 6 | ✅ [校验和与 Scrub](labs/06_scrub/README.md) | 块级 CRC32C、bit rot、全量巡检 | `internal/checksum` |
| 7 | ✅ [一致性哈希](labs/07_ring/README.md) | 哈希环、虚拟节点、只迁 1/N | `internal/placement` |
| 8 | ✅ [多副本引擎](labs/08_replica/README.md) | 主备同步、单调版本、读修复 | `internal/replica` |
| 9 | ✅ [纠删码](labs/09_ec/README.md) | RS(4,2)、空间减半、重建 | `internal/ec` |
| 10 | ✅ ⛓️ [三节点集群](labs/10_chunk_cluster/README.md) | 单机 3 进程、kill 存活 | `cmd/ministored -mode=chunk` |

### 第三阶段：元数据与一致性核心

| # | 实验 | 主题 | 产出模块 |
|---|------|------|----------|
| 11 | ✅ [元数据模型](labs/11_meta_model/README.md) | 命令日志 + 确定性重放 | `internal/meta` |
| 12 | ✅ [Raft 元数据集群](labs/12_raft_cluster/README.md) | hashicorp/raft 3 节点 | `internal/raftmeta` |
| 13 | ✅ [Failover 演练](labs/13_failover_drill/README.md) | 真机 kill leader、RTO 实测 | `cmd/chaos-kill-meta` |
| 14 | ✅ [租约与 Fencing](labs/14_fencing/README.md) | 单调 epoch、旧写物理拒绝 | `internal/meta/lease.go` |
| 15 | ✅ ⛓️ [元数据接管](labs/15_meta_takeover/README.md) | 放置决策下发、A/B 回归 | 主干升级 |

### 第四阶段：分布式读写路径

| # | 实验 | 主题 | 产出模块 |
|---|------|------|----------|
| 16 | ✅ [心跳与成员视图](labs/16_heartbeat/README.md) | 注册/心跳/超时/复活 | `internal/cluster` |
| 17 | ✅ [GFS 流水线写](labs/17_pipeline_write/README.md) | 链式转发、加速 4x | `internal/pipeline` |
| 18 | ✅ [智能读路径](labs/18_read_path/README.md) | CRC 换副本、旧 epoch 跳过 | `internal/replica/read.go` |
| 19 | ✅ [大文件与断点续传](labs/19_objstream/README.md) | 4MB 切分、并发条带、秒传 | `internal/objstream` |
| 20 | ✅ ⛓️ [S3 兼容网关](labs/20_s3_gateway/README.md) | SigV4、multipart、Range | `internal/gateway` |

### 第五阶段：自愈治理

| # | 实验 | 主题 | 产出模块 |
|---|------|------|----------|
| 21 | ✅ [故障检测状态机](labs/21_heartbeat_state/README.md) | Up/Suspect/Down/Draining | `internal/cluster` |
| 22 | ✅ [副本补齐](labs/22_healer/README.md) | 差集计划、限速、取消 | `internal/healer` |
| 23 | ✅ [在线扩容再平衡](labs/23_rebalance/README.md) | 归属差集、断点续迁 | `internal/rebalancer` |
| 24 | ✅ [删除与 GC](labs/24_gc/README.md) | 三段式、宽限期、孤儿对账 | `internal/gc` |
| 25 | ✅ ⛓️ [自愈演练日](labs/25_drill/README.md) | RPO=0 / 读 100% / 写 ≥95% | `cmd/drill` |

### 第六阶段：质量与终极交付

| # | 实验 | 主题 | 产出模块 |
|---|------|------|----------|
| 26 | ✅ [快照 COW](labs/26_snapshot/README.md) | 内容寻址、零拷贝、回滚 | `internal/snapshot` |
| 27 | ✅ [可观测性](labs/27_metrics/README.md) | Prometheus 文本、慢追踪 | `internal/metrics` |
| 28 | ✅ [混沌框架](labs/28_chaos/README.md) | TCP 代理、种子复现、0 误报 | `test/chaos` |
| 29 | ✅ [性能基准](labs/29_bench/README.md) | 矩阵基准、fsync 定价 | `cmd/bench` |
| 30 | ✅ 🏁 [终极串联](labs/30_final_delivery/README.md) | 一键部署、六项验收全绿 | `deploy/` + `test/acceptance/` |

系列终点的实测锚点（全部真机实测，出处见对应实验）：

| 指标 | 数值 |
|---|---:|
| 一致性哈希迁移量（3→4） | 22.3% |
| hint 恢复加速 | 7.8× |
| Merge 空间放大收敛 | 1.50→1.00 |
| EC(4,2) 空间效率 | 3 副本的 50% |
| 流水线写加速 | 3.98× |
| Raft failover RTO | 0.7~1.5s |
| 混沌演练 | RPO=0 / 读 100% / 写 100% |
| S3 20MB multipart | 逐字节一致 |
| 4KB 写（sync/nosync） | 281 / 216k IOPS |

每个设计决策与 GFS / MinIO / Ceph 的一一对照，见
[docs/architecture.md](docs/architecture.md)。

## When to Use

谁该读：会 Go 基础语法、想理解分布式对象存储每一层设计的工程师。
不要求分布式经验——每个实验自包含，术语首现即解释。

建议顺序：首次学习按 01→30 编号顺序，每个实验建立在前序实验的产出
之上；⛓️ 集成点实验（05/10/15/20/25）不要跳过，它们是阶段验收；
有经验的读者可按 What 节的阶段表按需跳读。

与姊妹系列的关系：本仓库三个系列构成一条从磁盘到分布式的完整路径。

| 系列 | 抽象层 | 代表主题 |
|---|---|---|
| [block](../block/README.md) | 块设备与单机磁盘层 | 块、三态、稀疏存储 |
| [filesystem](../filesystem/README.md) | 文件系统内部机制 | inode、磁盘块管理 |
| mini-store（本系列） | 分布式对象存储层 | 副本/EC、Raft、S3 网关 |

## Quick Start

环境要求：Go ≥ 1.22（本系列在 1.26 / macOS arm64 上验证）；单机多
进程模拟多节点，无需多台机器；实验 20 起用 awscli 做 S3 验收；实验
30 可选 docker-compose。

先环境检查，再跑第一个实验（在 mini-store/ 目录执行）：

```bash
# 环境检查
bash scripts/load_resources.sh

# 第一个实验：I/O 基石（write vs fsync）
cd labs/01_io_bench && ./io_bench.sh
```

诚实预期：`io_bench.sh` 会现场编译并打印真实测试数据，首次运行需等待
编译。全量 Go 测试与 S3 网关验收分别由 `make test-go` 与 `make test`
承担。

`make test` 需要一套运行中的集群，起集群方式见
[labs/30_final_delivery](labs/30_final_delivery/README.md) 的 Quick
Start。

Makefile 目标速览：

| 目标 | 作用 |
|---|---|
| `make up` / `make down` | docker-compose 起 / 停整套集群 |
| `make test` | 端到端验收（六项指标） |
| `make local` | 无 Docker，单机 3 进程起一套集群 |
| `make bench` | 跑性能基准矩阵 |
| `make test-go` | 全量 Go 测试 |

## How It Works

### 方法论：每个实验三件套

教程 README（原理 + 实操 + 真实输出 + 架构图）、演示脚本（固定五步：
apply → observe → destroy → verify → clean）、验收指标（不达标即
退出码非 0）。所有结论来自真机真实输出，关键实验用种子化随机保证
可复现——同一颗种子重放出同一次故障序列。

### 递进逻辑：六阶段六个里程碑

1. **单机地基（01–05）**：崩溃一致性 → bitcask → 确认即持久
2. **数据可靠（06–10）**：校验/放置/副本/EC → 3 节点集群
3. **元数据核心（11–15）**：Raft 高可用 → Fencing → 三层架构
4. **读写路径（16–20）**：流水线/智能读/条带上传 → S3 网关
5. **自愈治理（21–25）**：状态机/补齐/再平衡/GC → 演练全绿
6. **质量交付（26–30）**：快照/可观测/混沌/bench → v1.0

每完成一个阶段即是一个可验收的里程碑；全部完成后，你能对照
GFS/MinIO/Ceph 讲清每个设计决策的权衡。

### 代码结构

labs 目录以 `NN_xxx` 编号，编号即学习顺序；Go 代码集中在单一构建线，
每个实验沉淀一个可独立测试的模块：

```
mini-store/
├── labs/                  # 30 个递进实验（README + 脚本 + 架构图）
├── mini-store/            # Go 代码库：cmd/ 入口 + internal/ 模块
├── deploy/                # docker-compose + Dockerfile
├── docs/                  # architecture.md + benchmark.md + 项目清单
├── scripts/               # 公共脚本
└── test/acceptance/       # 端到端验收套件
```

Makefile 与本页 README 位于 mini-store/ 根目录。

## Pitfalls & Q&A

环境常见问题：

- **Go 版本低于 1.22**：代码库编译直接失败，先升级 Go 再进入实验
- **端口冲突**：多套集群同时运行会争抢默认端口段（本地集群
  19201-03、演练 19601-03、dashboard 19800）；结束后执行实验脚本的
  clean（如 `./drill.sh clean`）或 `make down` 释放
- **数据目录残留**：演练脚本默认在 /tmp 下建临时数据目录，`clean`
  会一并清理；docker 路线用 `make down -v` 连卷清理
- **awscli 缺失**：实验 20 起的 S3 验收依赖 awscli，缺失时验收报错，
  安装后重跑即可

30/30 完成时的已知边界（诚实清单）：组提交未完整实现（bench 给出
上限参照）；成员视图为软状态（多副本一致性未做）；S3 子集未覆盖
版本化 / ACL / 预签名。

**Q：和直接读 MinIO/Ceph 源码相比，这条路径的优势是什么？**

源码阅读的每一步都缺少验收：你无法确定"读懂了"。本系列把同一批
设计决策拆成 30 个可动手、可验收的实验，最后还合成一个能跑的完整
系统——理解有了机器可验证的证据。
