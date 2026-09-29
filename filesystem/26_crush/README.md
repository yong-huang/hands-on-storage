# 26 · CRUSH：没有元数据中心的数据分布

> HDFS 把块位置记在 NameNode 的账本里——查询 O(1)，但账本是单点、是
> 瓶颈、是每次扩容都要伺候的对象。Ceph（开源统一分布式存储系统）的
> CRUSH（Controlled Replication Under Scalable Hashing：无中心数据
> 分布算法，任何节点都能独立算出数据放哪）换了流派：**位置不记账，
> 纯算**。对象 → PG（Placement Group，放置组：承载对象放置的中间
> 分片单位）→ OSD（Object Storage Device，对象存储设备：实际存数据的
> 一块盘/一个存储进程）全部由哈希推导。本实验实现简化版 CRUSH，验证
> 确定性、跨主机副本、均匀性与宕机后的局部重映射。

## Background

集中式元数据（一个中心服务记录每块数据的位置）在几百节点规模很好用：
一次查询，全局精确，HDFS 的 NameNode 就是这个思路的代表作。

痛点随之而来：集群到几千节点时，中心开始吃力——内存装不下几十亿条块
记录，主备切换越来越重，每次扩容都要向中心登记。中心既是性能瓶颈，
也是可用性命门。

CRUSH 的回答是釜底抽薪：把"数据在哪"变成**纯函数**（同样输入必得同样
输出、不依赖外部状态的函数）——输入只有对象名与集群拓扑（谁在哪台主机、
权重多少；拓扑变化很慢，可以人手一份）。数据放哪不再需要查询：一次
哈希 + 一次抽签即可——没有单点、没有查询、扩容零登记。

代价是接受统计意义上的均匀（而非精确记账），以及重映射的计算开销。
本实验用 12 OSD × 256 PG 的微缩模型量化这一切。

## What

**定义**：CRUSH 是一种无中心的数据分布算法：输入对象名与集群拓扑，
输出副本位置；同一输入，任何节点、任何客户端都算出同一份答案——
因此不需要记录位置的元数据中心。

定位分两跳：对象名哈希（把任意输入映射成固定长度数字的函数，同输入必
得同输出）取模落入某个 PG；每个 PG 再由 CRUSH 规则选出 3 个 OSD。
PG 是固定数量的哈希桶，把"亿级对象 → OSD"降维成"几百 PG → OSD"。

可以把 PG 想象成对象的哈希宿舍楼：对象按名字分配宿舍（PG），CRUSH
规则给每个宿舍分房间（OSD）。但和抽签不同的是，签是算出来的——同一
宿舍每次算出的房间完全相同（确定性），规则人人会背，所以答案人人一致。

![CRUSH 流程](images/crush_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/26_crush/images/crush_flow.html)
> （或本地打开 [`images/crush_flow.html`](images/crush_flow.html)）。

看图方法：对象名哈希后取模落进某个 PG（256 个哈希桶，PG 是"放置的
单位"）；每个 PG 按 CRUSH 规则选出 3 个 OSD——逐副本 straw 抽签
（每个候选 OSD 独立哈希、取签最大者），已选主机的候选直接出局
（跨主机约束）。

一句话心智模型：**PG 是对象的哈希宿舍楼，CRUSH 规则是分房间抽签——
规则人人会背，所以答案人人一致。**

## When to Use

三个真实场景：

- **上千 OSD 规模、中心元数据开始吃力**：Ceph 的块设备接口 RBD（RADOS
  Block Device，Ceph 的块存储门面）与对象网关都直接架在 CRUSH 上
- **客户端想直连存储节点**：Ceph 的客户端库 librados 在本地持有集群
  拓扑，算出主 OSD（每 PG 3 副本中的主负责副本）直连，跳过一切中心查询
- **频繁扩缩容**：新 OSD 只接管落在它身上的 PG，迁移范围可控

何时不适用：小集群（几十节点）——集中元数据更简单、能精确控制每块盘
的放置；要求逐字节精确均衡时，CRUSH 的"统计均匀"不达标。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 集中元数据（HDFS NameNode） | 精确可控；中心是单点 | 中小规模、要精确放置 |
| 取模 `hash % N` | 最简单；N 一变全部错位 | 节点数固定的玩具场景 |
| 一致性哈希（机器与键同环，键顺时针找最近机器） | 一维环，扩缩容迁移少 | 无中心 KV 分片，见 [14_consistent_hash](../14_consistent_hash/README.md) |
| CRUSH | 树形拓扑 + PG 批次重映射 | 大规模、副本必须跨故障域 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./crush.sh              # 一条龙：apply(分布实验) -> observe(出图) -> verify(断言) -> clean
./crush.sh verify       # 只跑断言：确定性 / 跨主机 / 均匀性 / 局部重映射
```

apply 的真实输出（4 主机 × 3 OSD / 256 PG / 8000 对象）：

```
[均匀性] 每对象 3 副本，OSD 负载 min=1695 max=2515 均值=2000（max/min=1.48）
[跨主机] 256/256 个 PG 的 3 副本分布在 3 台主机
[宕机] host-0 全下线: 189/256 个 PG 受影响
        （3 副本下大概率有一份在它身上；只有 67 个 PG 完全避开它）
[恢复] 受影响 PG 全部重映射到存活 OSD: 189/189 完成
[OK] 无元数据中心：每个节点都能算出同一份 placement
```

诚实预期：注意宕机那行，**70% 的 PG 受影响不是 bug**——3 副本分散在
4 主机中的 3 台，host-0 上有副本的概率是 3/4。CRUSH 保证的是"其余
1/4 完全不动"+"受影响的 PG 只重映射到存活 OSD"。

verify 步骤的真实输出：

```
[PASS] 确定性: pg-1 稳定映射到 ['host-0~osd1', 'host-1~osd1', 'host-2~osd2']
[PASS] 跨主机: 256 个 PG 的 3 副本全部分布在 3 台不同主机
[PASS] 均匀性: OSD 负载 min=1764 max=2375，max/min=1.35 < 1.6
[PASS] 局部重映射: 189 个 PG 重映射，67 个 PG 映射结果一字不变
4/4 断言通过 —— 人人可算的分布：CRUSH 用哈希代替元数据中心
```

observe 产出图（`output/viz_crush.png`）：左图 12 个 OSD 的负载柱状图
（四色对应四台主机，红虚线为理想值），右图宕机后 untouched/remapped
的 PG 数量对比。

## How It Works

### 定位：对象 → PG → OSD 的两跳

```python
def distribute(self, objects, n_pg):
    for obj in objects:
        pg = self.pg_count(n_pg)[h(obj) % n_pg]   # 对象 -> PG
        placement.setdefault(pg, self.select(pg)) # PG -> OSD（缓存结果）
```

为什么这样写：`h(obj) % n_pg` 让对象均匀落入固定数量的 PG 桶；PG 到
OSD 的映射只算一次并缓存（`setdefault`），后续对象直接复用——重映射
也以 PG 为单位批量发生，而不是逐对象计算。

### Straw 抽签：局部重映射的数学基础

```python
def select(self, pg, size=3):
    picks = []
    for _ in range(size):
        candidates = [o for o in self.all_osds()
                      if self.osd_host(o) not in
                     {self.osd_host(p) for p in picks}]  # 跨主机约束
        if not candidates:
            break
        winner = max(candidates, key=lambda o: h(f"{pg}:{o}"))  # straw
        picks.append(winner)
    return picks
```

为什么这样写：每个候选 OSD 的"签"是 `hash(pg:osd)` 的独立计算——
候选集变化（宕机剔除）时，未受影响 OSD 的签完全不变。于是只有住着
故障 OSD 的 PG 需要重抽，其余纹丝不动。

对比 `hash % N`：N 一变全部错位——一致性哈希解决的正是同一问题，见
[14_consistent_hash](../14_consistent_hash/README.md)。

verify 输出逐行对上：第 1 条"pg-1 稳定映射"来自哈希的确定性；第 4
条"67 个 PG 映射结果一字不变"是独立哈希的直接后果；`[跨主机]
256/256` 来自循环里的剔除条件。

### 跨主机约束：故障域写进规则

选第 2、3 副本时把已选主机的候选剔除——故障域（故障发生时受影响的最大
范围，如一台主机、一个机架）约束被编码在算法里，而不是靠运维盯配置。
Host → Rack → Row 的层级同理，层层剔除，副本自然散开在递增的故障半径上。

### PG 数：不能拍脑袋的集群级参数

PG 太少，均匀性差（本实验 64 PG 时 max/min 超过 1.6）；太多，每个
OSD 的元数据开销大。Ceph 的经验值是每 OSD 约 100 个 PG。PG 数固定后，
扩容一个 OSD 只影响落在它身上的 PG——对象的移动以 PG 为批次。

## Pitfalls & Q&A

踩坑清单：

- **PG 数定了就别轻易改**：改 PG 数 = 所有对象按新数重新取模 = 全集群
  重平衡（见下方问答）
- **简化版没做权重**：异构 OSD（容量不同）会被一视同仁；真实 CRUSH 的
  straw 按权重加签，大盘 OSD 中签率高
- **OSD 名字解析主机名是 bug 温床**：本实验用 `host-N~osdM` 显式分隔，
  避免 `-` 与主机名中的 `-` 冲突
- **CRUSH 只回答"应该在哪"，搬运是另一回事**：重映射后的数据由
  recovery（数据恢复）线程按 PG 逐个搬、限速执行；迁移期间旧副本继续
  服务读——先复制后删除，不丢可用性。

  对照 [15_replica_placement](../15_replica_placement/README.md) 的
  heal（副本补齐：把降级的副本数恢复到健康值的动作），工程版见
  [mini-store 22](../../mini-store/labs/22_healer/README.md)。

深入问答：

**Q：CRUSH 和一致性哈希什么关系？**
同属"哈希分布"流派，但 CRUSH 多两件武器：**故障域层级**（跨主机/跨
机架约束可编程）与**中间层 PG**（重映射以 PG 为批，迁移量可控）。

一致性哈希的 vnode（一台物理节点在环上放的多个分身）是一维的，CRUSH
的集群拓扑是树。

**Q：CRUSH 依赖集群拓扑，谁来保证人人拿到同一份？**
OSD Map（集群拓扑地图，带 epoch 版本号）由 Monitor 集群维护并广播。
Monitor 自身用 Paxos（多数节点就同一值达成一致的共识协议）保证一致，
见 [19_paxos](../19_paxos/README.md)。

拓扑变化是罕见事件，epoch 递增传播——"缓慢变化的共享输入"正是计算式
分布的前提。

**Q：数据迁移怎么限速？**
CRUSH 算出新位置后，recovery 按 PG 逐个搬，带宽配额可调（Ceph 的
`osd_recovery_max_active` 等参数）。迁移期间旧副本继续服务读——
**先复制后删除**，不丢可用性。

**Q：PG 数能改吗？**
能，但所有对象会按新 PG 数重新取模——全集群重平衡。生产要么提前规划
PG 数，要么用 Ceph 的自动 PG 分裂。这是"计算式"的代价：改函数参数，
全部输出重算。
