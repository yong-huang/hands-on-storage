# mini-store：分布式对象存储 30 实验系列

从零构建一个 S3 兼容的分布式对象存储——Raft 元数据、副本/EC 冗余、自愈、
可观测，30 个递进实验合成一个完整系统。

## 快速开始

```bash
# 环境检查
bash scripts/load_resources.sh

# 跑单个实验
cd labs/01_io_bench && ./io_bench.sh

# 全量测试
cd ../ && make test-go

# S3 网关验收
make test
```

## 环境要求

- Go ≥ 1.22（本系列在 1.26 / macOS arm64 上验证）
- 单机多进程模拟多节点，无需多台机器
- 项目 20 起用 `awscli` 做 S3 验收；项目 30 可选 docker-compose

## 目录结构

```
mini-store/
├── README.md              # 本文档
├── Makefile               # make up / test / down / local / bench / test-go
├── labs/                  # 30 个递进实验
│   └── NN_xxx/
│       ├── README.md      # 教程：原理 + 实操 + 真实输出 + 架构图
│       ├── xxx.sh         # 演示脚本：apply → observe → destroy → verify → clean
│       └── images/        # 架构图三件套（JSON + HTML + SVG）
├── mini-store/            # Go 代码库（一条构建线）
│   ├── cmd/               # 入口
│   ├── internal/          # 模块
│   └── go.mod
├── deploy/                # docker-compose + Dockerfile
├── docs/                  # architecture.md + benchmark.md + 30 项目清单
├── scripts/               # 公共脚本
└── test/acceptance/       # 端到端验收套件
```

## 实验列表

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

## 学习路线

1. **单机地基（01–05）**：崩溃一致性 → bitcask → 确认即持久
2. **数据可靠（06–10）**：校验/放置/副本/EC → 3 节点集群
3. **元数据核心（11–15）**：Raft 高可用 → Fencing → 三层架构
4. **读写路径（16–20）**：流水线/智能读/条带上传 → S3 网关
5. **自愈治理（21–25）**：状态机/补齐/再平衡/GC → 演练全绿
6. **质量交付（26–30）**：快照/可观测/混沌/bench → v1.0

## 里程碑

- ✅ **完成项目 1–5** → 崩溃一致性根基 + 单机对象存储 v0
- ✅ **完成项目 6–10** → 数据可靠性能力 + 3 节点集群雏形
- ✅ **完成项目 11–15** → 元数据高可用 + 三层架构成形
- ✅ **完成项目 16–20** → 工业级读写路径 + S3 兼容
- ✅ **完成项目 21–25** → 自愈治理闭环 + 混沌演练全绿
- ✅ **完成项目 26–30** → mini-store v1.0 完整交付
- ✅ **全部完成** → 能讲清 GFS/MinIO/Ceph 每个设计决策的权衡

## 关键真机数字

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

## 与工业系统对照

详见 [docs/architecture.md](docs/architecture.md)——每个设计决策与
GFS / MinIO / Ceph 的一一对照。

## 30/30 已知边界

- 组提交未完整实现（bench 有上限参照）
- 成员视图软状态（多副本一致性未做）
- S3 子集未覆盖版本化 / ACL / 预签名
