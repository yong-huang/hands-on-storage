# 15 · ⛓️ 集成点③——元数据接管主干：三层架构成形

> 集成点②（实验 10）的集群里，每个 ChunkServer 各自持有一份哈希环视图——
> 放置决策是"客户端自己算"的，成员变更靠重启下发。本实验让元数据接管：
> **对象放哪，由 Raft 元数据说了算**；ChunkServer 启动时向元数据注册；
> 哈希环退化为元数据侧的放置算法。mini-store 的 Gateway/Meta/Chunk 三层
> 架构自此成形。

## 1. 为什么需要它

直连模式（实验 10）的放置有一个结构性缺陷：**决策者太多**。三个节点各自
为政地算哈希环，成员列表写死在启动参数里——加一个节点要重启全部、改放置
策略要升级全部客户端。把"决策"收敛到元数据、数据面只执行，才能获得：

- **单一权威**：放置映射经 Raft 复制，全体一致；
- **成员动态化**：ChunkServer 注册即入环（不用重启）；
- **策略集中**：副本数、机架感知、EC 参数都是元数据侧的一个配置。

代价：每次写多一跳元数据 RPC——用一次 RTT 买回全局一致性，值得。

> 验收：端到端回归——直连/接管双模式各写读删 1000 对象全对；
> kill 元数据：读仍可用、新写被拒。

## 2. 总览：直连 vs 接管（A/B）

![元数据接管](images/meta_takeover.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/15_meta_takeover/images/meta_takeover.html)
> （或本地打开 [`images/meta_takeover.html`](images/meta_takeover.html)）。

一句话心智模型：**直连模式自己看地图，接管模式问导航——地图人手一份会
过期，导航只有一个权威。**

## 3. 快速开始

```bash
./takeover.sh             # A/B 双模式回归（各 1000 对象）+ 元数据 kill 验收
./takeover.sh verify      # 集成测试（真实 Raft + 3 ChunkServer 端到端）
```

真实输出：

```
=====> [apply] A 组：直连模式（本地哈希环放置），写读删 1000 对象
>>> A 组（直连）通过：1000 对象 0 失败

=====> [destroy] B 组：写读删 1000 对象（放置决策由元数据经 Raft 下发）
>>> B 组（元数据接管）通过：1000 对象 0 失败

=====> [destroy] kill 元数据：读仍可用（数据面独立），新写被拒（放置无权威）
>>> 元数据已死，读仍成功（放置缓存兜底）
>>> 新写被拒（正确：放置决策必须有权威）
```

## 4. 核心概念

### 注册：哈希环退化为注册依据

ChunkServer 启动时向元数据 `register_node`（一条 Raft 命令），元数据的
Model 维护节点视图；放置时在其上构建哈希环取 rf 个不同节点。对比直连模式：
环视图从"各节点本地静态配置"变成"元数据里的动态注册表"——加节点 =
一条注册命令，A/B 回归里双模式用同一份 1000 对象工作负载，放置结果都
通过防同点校验（`Chunks[0] != Chunks[1]`）。

### 控制面与数据面解耦：元数据挂了会怎样

接管模式有个必须想清楚的问题：元数据不可用时系统退化成什么样？本实现的
答案分两半：

- **读不受影响**：协调器把元数据下发的放置结果缓存（`placements`），
  元数据挂掉后读走缓存——已有对象的数据面完全独立；
- **新写被拒**：新对象的放置没有权威可问，宁可拒绝也不本地拍脑袋——
  否则就是退回直连模式的分裂状态（这正是要教的设计纪律）。

（元数据自身的高可用由实验 12/13 的 Raft failover 保证——单点元数据挂掉
的窗口在真集群里是 RTO 秒级，而非永久。）

### A/B 回归：集成点的验收方式

直连与接管两种模式跑**同一份工作负载**（1000 对象写读删全量对账），这是
"接线不破坏既有功能"的证据。清单原文的要求正是如此："保留项目 10 的
直连模式做 A/B 回归"。任何一次重构若让 A 组变红，就是接线的回归。

### kill 元数据的真机验收

脚本杀掉元数据进程后：经入口节点的读（走缓存）1000 个对象全好；新写
明确报错。对应实验 13 的数据：真集群里这个"元数据不可用"窗口 = failover
RTO ≈ 1s，窗口内写靠客户端重试恢复。

## 5. 关键代码

```go
// 协调器（chunk.Cluster）的接管路径：放置决策问元数据
func (c *Cluster) resolvePutTargets(obj string, value []byte) ([]Peer, error) {
    if c.metaHTTP == "" {
        return c.targets(obj), nil               // 直连：本地哈希环
    }
    ids, err := c.metaAlloc(obj, int64(len(value)))  // 接管：元数据下发
    ...
    for _, id := range ids {                     // 节点 id → 数据面地址
        if p, ok := c.peerByID(id); ok { out = append(out, p) }
    }
    ...
}

// 元数据侧：注册节点上的哈希环做放置（在 Raft 状态机内执行，全体一致）
case "alloc_object":
    ring := placement.NewRing(ringNodes, 160)    // 注册节点构建环
    ids := ring.GetN(objKey(c.Bucket, c.Key), c.RF)
```

坑清单：

- 元数据下发的节点 **id** 要翻译成本地数据面地址（`peerByID`）——控制面
  与数据面的地址空间不同，翻译层放协调器；
- 放置缓存的失效：删除对象要清缓存（本实验由 DELETE 直接覆盖墓碑实现）；
  缓存与元数据不一致的窗口靠"读副本的版本比对"兜底；
- `kill -9 ${VAR:-0}` 是 shell 陷阱——pid 0 表示整个进程组，脚本会把
  自己连同工具一起杀掉（真实踩坑，见清单）。

## 6. 文件结构

```
labs/15_meta_takeover/
├── README.md              # 本文档
├── takeover.sh            # 主演示脚本：A/B 双模式回归 + kill 元数据验收
└── images/                # meta_takeover 三件套

mini-store/internal/chunk/chunk.go        # SetMetaHTTP/metaAlloc/metaLookup + 放置缓存
mini-store/internal/meta/model.go         # register_node / alloc_object 命令
mini-store/internal/raftmeta/raftmeta.go  # AttachHTTP（元数据 HTTP 面）
mini-store/internal/chunk/meta_takeover_test.go  # 端到端集成测试
mini-store/cmd/ministored/main.go         # -meta 接管开关
```

## 7. 深入要点

**Q：元数据接管后，相比直连模式多了什么、少了什么？**
多了：放置单一权威、成员动态注册、策略集中配置、放置映射可审计。少了：
本地决策的 autonomy（元数据不可用时新写被拒）。本质是用一次元数据 RPC +
一个新依赖，换全局一致与可运维性。

**Q：元数据故障时读为什么还能工作？什么情况下不行？**
协调器缓存了放置结果，且数据面副本独立服务读——控制面故障不传染给已有
对象。不行的场景：缓存未命中的对象（协调器重启后/从未经它写入的）——
生产系统靠元数据集群的高可用（Raft）把窗口压到 RTO 秒级。

**Q：注册式成员管理怎么防止"僵尸节点"注册？**
注册命令带 LastSeen 时间戳，元数据周期性检查心跳超时后打 Down 标记
（实验 16 的成员视图与心跳），过期的成员从放置环中摘除——注册的另一半
是注销。

**Q：这个三层架构与 GFS/MinIO 的对照？**
Gateway（任意 ChunkServer 兼任协调器）≈ GFS client；Raft 元数据 ≈ GFS
master 的高可用版 / MinIO 的集群目录；ChunkServer ≈ GFS chunkserver。
差异点：GFS master 是单点+检查点，mini-store 用 Raft 复制元数据——这是
2003 年的 GFS 与现代系统的代差。

## 8. 总结

第三阶段收官：元数据模型（11）上了 Raft（12），failover 与防脑裂被演练成
数字与断言（13/14），最终元数据接管主干（15）——放置决策、成员注册、
映射权威全部收进 Raft 状态机，直连模式保留为 A/B 回归的对照组。三层架构
成形：客户端 → 元数据（Raft×3）→ ChunkServer（×N，副本/EC 可配）。

下一篇进入第四阶段 [16_heartbeat](../16_heartbeat/README.md)：ChunkServer
的身份与心跳——让注册表活起来，节点死活不再是静态配置说了算。
