# 26 · CRUSH：没有元数据中心的数据分布

> HDFS 的块位置存在 NameNode 的账本里——查询 O(1)，但 NameNode 是单点、
> 是瓶颈、是每次扩容都要伺候的对象。Ceph 的 CRUSH 换了流派：**位置不记
> 账，纯算**。对象 → PG → OSD 全部由哈希推导，任何节点、任何客户端都能
> 独立算出同一份答案。本实验实现简化版 CRUSH，验证确定性、跨主机副本、
> 均匀性与宕机后的局部重映射。

## 1. 为什么需要它

集群到几千节点时，集中式元数据开始吃力：NameNode 的内存装不下几十亿个
块的记录，主备切换也越来越重。CRUSH（Controlled Replication Under
Scalable Hashing）的回答是釜底抽薪：**对象到 OSD 的映射是集群拓扑 +
哈希的纯函数**。拓扑（谁在哪台主机、权重多少）变化很慢，可以人手一份；
于是"数据在哪"不再需要查询，一次哈希 + 一次抽签即可——没有单点，
没有查询，扩容零登记。

代价是必须接受**统计意义上的均匀**（而非精确记账的绝对均匀），以及
重映射时的计算开销。本实验用 12 OSD × 256 PG 的微缩模型量化这一切。

## 2. 总览：核心机制一图看懂

![CRUSH 流程](images/crush_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/26_crush/images/crush_flow.html)
> （或本地打开 [`images/crush_flow.html`](images/crush_flow.html)）。

看图方法：对象名哈希后取模落进某个 PG（256 个哈希桶，PG 是"放置的
单位"）；每个 PG 按 CRUSH 规则选出 3 个 OSD——逐副本 straw 抽签
（每候选 OSD 独立哈希取最大），已选主机的候选直接出局（跨主机约束）。

一句话心智模型：**PG 是对象的哈希宿舍楼，CRUSH 规则是分房间抽签——
规则人人会背，所以答案人人一致。**

## 3. 快速开始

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

注意宕机那行：**70% 的 PG 受影响不是 bug**——3 副本分散在 4 主机中的 3 台，
host-0 上有副本的概率是 3/4。CRUSH 保证的是"其余 1/4 完全不动"+"受影响的
重映射结果只落在存活 OSD"。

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

## 4. 核心概念

### PG：放置的中间层

对象不直接映射 OSD，而是先映射到 PG（Placement Group）。这样做把
"亿级对象 → OSD"的问题降维成"几百 PG → OSD"：PG 数固定后，扩容一个
OSD 只影响落在它身上的 PG 的重映射，**对象的移动以 PG 为批次**。
Ceph 经验值：每 OSD 约 100 个 PG。

### Straw 抽签：逐候选独立哈希

简化版 CRUSH 对每个候选 OSD 独立计算 `hash(pg:osd)`，取签最大者。
这保证：候选集变化（宕机剔除）时，未受影响的 OSD 的"签"完全不变——
**局部重映射的数学基础**。对比朴素的 `hash % N`：N 一变全部错位
（实验 14 的老朋友）。

### 跨主机约束：故障域进规则

选择第 2、3 副本时把已选主机的候选剔除——故障域约束被编码在算法里，
而不是靠运维盯配置。Host → Rack → Row 的层级同样层层剔除。

易错点：OSD 名字里解析主机名时，分隔符的选择就是 bug 温床——本实验
用 `host-N~osdM` 的显式分隔，避免 `-` 与主机名冲突。

## 5. 关键代码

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

def distribute(self, objects, n_pg):
    for obj in objects:
        pg = self.pg_count(n_pg)[h(obj) % n_pg]   # 对象 -> PG
        placement.setdefault(pg, self.select(pg)) # PG -> OSD（缓存结果）
```

坑清单：

- PG 数是集群级参数：太少 → 均匀性差（本实验 64 PG 时 max/min 1.6+）；
  太多 → 每个 OSD 的元数据开销大——"每 OSD ~100 PG"是官方甜点区；
- 简化版没做权重（异构 OSD）——真实 CRUSH 的 straw 按权重^w 抽签，
  大盘 OSD 中签率高；
- 重映射后的数据要真的搬：CRUSH 只回答"应该在哪"，搬运是 recovery
  线程的活（限速、优先级，对照实验 15 的 heal）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── crush.sh                           # 主演示脚本：apply/observe/verify/clean
├── crush.py                           # 核心：CrushMap + straw 选择 + 分布
├── viz.py                             # 独立可视化：负载分布 + 宕机重映射
├── images/
│   ├── crush_flow.workflow.json       # 图源（Typed JSON IR）
│   ├── crush_flow.html                # 交互版流程图
│   └── crush_flow.svg                 # 双主题矢量版（README 内嵌）
└── output/
    └── viz_crush.png                  # observe：负载与重映射图
```

## 7. 深入要点

**Q：CRUSH 和一致性哈希（实验 14）什么关系？**
同属"哈希分布"流派，但 CRUSH 多了两件武器：**故障域层级**（跨主机/
跨机架约束可编程）与**中间层 PG**（重映射以 PG 为批，迁移量可控）。
一致性哈希的 vnode 是一维的，CRUSH 的集群拓扑是树。

**Q：CRUSH 需要集群拓扑一致，谁来保证？**
OSD Map（含拓扑与 epoch）由 Monitor 集群（Paxos，实验 19）维护并广播。
拓扑变化是罕见事件，版本号（epoch）递增传播——"缓慢变化的共享输入"
正是计算式分布的前提。

**Q：数据迁移怎么限速？**
CRUSH 算出新位置后，recovery 按 PG 逐个搬，带宽配额可调（Ceph 的
`osd_recovery_max_active` 等）。迁移期间旧副本继续服务读——**先复制后
删除**，不丢可用性。

**Q：为什么 Ceph 不像 Dynamo 那样客户端也算 CRUSH？**
可以也算——librados 客户端本地就有 OSD Map，直接算出主 OSD 直连。
这正是"计算式分布"的红利：客户端和集群共用同一份纯函数。

**Q：PG 数能改吗？**
能，但改 PG 数会让**所有对象**重新按新 PG 数取模——全集群重平衡。
生产要规划好 PG 数（或用 Ceph 的自动 PG 分裂）。这是"计算式"的代价：
改变函数参数，全部输出重算。

## 8. 总结

CRUSH 用一份人人可算的纯函数替代了元数据中心：**对象 → PG → OSD**，
哈希给位置，规则给约束，straw 给均匀。流派之争没有赢家——HDFS 的集中
元数据换来了精确控制，CRUSH 的计算分布换来了无限横向扩展。

下一篇 [27_dashboard](../27_dashboard/README.md)：系统跑起来了，怎么看它
健不健康？监控仪表板：节点状态、容量、QPS、延迟四联屏。
