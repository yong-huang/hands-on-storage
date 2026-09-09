# 30 · 🏁 终极串联：mini-store v1.0 交付

> 项目 1-29 的所有零件，在最终交付日组装成完整系统：
> **docker-compose 一键部署**（3 Meta + 3 Chunk + Dashboard）、
> **端到端验收套件**（六项指标全绿才算过）、
> **架构对照文档**（每个设计决策与 GFS/MinIO/Ceph 的一一对照）。
> 这不是新功能实验——这是把 30 个实验锤炼成一个可交付、可验收、可讲述的
> 完整存储系统。

## 1. 交付物清单

```
deploy/
├── docker-compose.yml     # 3 Meta（Raft）+ 3 Chunk（数据面）+ Dashboard
└── Dockerfile             # 多阶段构建（golang 构建 + alpine 运行时）

test/acceptance/
└── main.go                # 端到端验收套件（六项，任一失败退出码非 0）

docs/
├── architecture.md        # mini-store vs GFS/MinIO/Ceph 对照
└── benchmark.md           # 性能基线报告（项目 29 真实数据）

Makefile                   # make up / test / down / local / bench
```

## 2. 总览：v1.0 完整架构

![mini-store v1.0](images/v1_architecture.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/30_final_delivery/images/v1_architecture.html)
> （或本地打开 [`images/v1_architecture.html`](images/v1_architecture.html)）。

一句话心智模型：**Raft 管权威，Chunk 管数据，网关管语言（S3），
演练与验收管信任。**

## 3. 快速开始

```bash
make up        # docker-compose 起 3 Meta + 3 Chunk + Dashboard
make test      # 端到端验收（六项）
make down      # 清理

# 无 docker 的本地方式：
make local     # 单机 3 进程集群（labs/10 的启动脚本）
make bench     # 性能基准
go test ./...  # 全量测试
```

真机验收输出（单机 3 进程集群 + acceptance 套件）：

```
========== mini-store v1.0 端到端验收 ==========
✅ 1. 基本读写删（100 对象） 写失败 0 读失败 0
✅ 2. 大文件 20MB（分片对象） GET 20971520 字节
✅ 3. 删除语义（204 后 404） GET=404
✅ 4. 可观测性（/metrics 全节点）
✅ 5. 混沌序列可复现 指纹 12e1f38be00b
✅ 6. 集群自绿（healthz 全节点）
==================================
>>> 验收全绿：mini-store v1.0
```

外加实验 25 的 45s 混沌演练：kill -9 节点下 **RPO=0、读 100%、
写 ≥95%、自愈全绿**。

## 4. 六阶段学习地图（30 个实验的骨架）

| 阶段 | 实验 | 里程碑 |
|---|---|---|
| 一：单机地基 | 01-05 | 崩溃一致性根基 + 单机对象存储 v0 |
| 二：数据可靠 | 06-10 | 校验/放置/副本/EC + 3 节点集群雏形 |
| 三：元数据核心 | 11-15 | Raft 高可用 + Fencing + 三层架构成形 |
| 四：读写路径 | 16-20 | 心跳/流水线写/智能读/条带上传 + S3 网关 |
| 五：自愈治理 | 21-25 | 状态机/补齐/再平衡/GC + 混沌演练全绿 |
| 六：质量交付 | 26-30 | 快照 COW/可观测/混沌框架/bench + v1.0 交付 |

## 5. 关键数字汇总（真机实测）

| 指标 | 数值 | 出处 |
|---|---:|---|
| 一致性哈希迁移量（3→4） | 22.3%（理论 25%） | 实验 07 |
| hint 恢复加速 | 7.8×（76ms → 9.7ms） | 实验 03 |
| Merge 空间放大 | 1.50x → 1.00x | 实验 04 |
| EC(4,2) 空间效率 | 3 副本的 50% | 实验 09 |
| 流水线写加速 | 3.98× | 实验 17 |
| Raft failover RTO | 0.7~1.5s | 实验 12/13 |
| 混沌演练 | RPO=0 / 读 100% / 写 100% | 实验 25 |
| S3 网关 20MB multipart | 逐字节一致 | 实验 20 |
| 4KB 写（fsync/组提交） | 281 / 216k IOPS | 实验 29 |
| hint 恢复（100k key） | 9.7ms vs 76ms | 实验 03 |

## 6. 已知边界与延伸方向

诚实清单（详见 docs/architecture.md）：

- 组提交未完整实现（bench 已给出上限参照与实现指引）；
- 成员视图为元数据进程内软状态（多副本视图一致性未做）；
- S3 子集未覆盖版本化/ACL/预签名；
- docker-compose 在单机 Docker 环境编写验证，多机部署需调整网络与
  成员地址。

延伸方向（按价值排序）：组提交 → 独立 Gateway 进程 → WORM/合规 →
多区域复制 → Erasure Set 化的放置组。

## 7. 面试总纲：把 30 个实验讲成一个故事

**开场**：我要理解分布式存储的每一层设计，所以从零写了一个 mini-store：
30 个递进实验，最终交付一个 S3 兼容、Raft 元数据、副本/EC 冗余、可自愈、
可观测的迷你对象存储。

**单机层**：一切从崩溃一致性开始——WAL 的顺序追加 + CRC + 重放截断，
上面盖一个内存索引成 bitcask，再加 merge 回收空间，用 kill -9 验收
"确认即持久"。

**可靠层**：数据会坏（bit rot→Scrub）也会随节点死（副本/EC 冗余），
放置用一致性哈希（增减节点只迁 1/N），覆盖写产生的死字节由 merge/GC
回收。

**共识层**：元数据是权威，用 Raft 复制三份；failover RTO 实测 1s 级；
旧 leader 的写被 epoch fencing 物理拒绝；最终元数据接管放置决策，
三层架构成形。

**路径层**：写走 GFS 式流水线（4×加速），读带 CRC 自动换副本（客户端
无感），大文件 4MB 条带并发上传（串行的 16%），对外暴露 S3 兼容 API
（SigV4 过 AWS 官方向量，aws cli 全链路验证）。

**自愈层**：心跳状态机（Suspect 缓冲误判）、副本补齐（Down 事件驱动）、
在线再平衡（断点续迁）、三段式删除（宽限期反悔 + 孤儿对账）。45 秒
混沌演练：RPO=0、读 100%、写 ≥95%。

**交付层**：快照 COW（内容寻址零拷贝）、Prometheus 指标 + dashboard、
种子化混沌框架、bench 矩阵（fsync 主导写上限的量化）。

**收束**：mini-store v1.0——一键部署、验收全绿、每个设计决策都能
对照 GFS/MinIO/Ceph 讲出"为什么"。

## 8. 总结

30 个实验、一个代码库、一条完整的学习线：从"一次 write() 到底写没写完"
到"S3 兼容的分布式对象存储"。mini-store v1.0 交付——但真正的产出是
那条**可复现、可验收、可讲述**的学习路径本身。
