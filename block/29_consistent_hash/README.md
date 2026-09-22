# 29 · 一致性哈希数据分布：增删节点只迁 1/N

> 实验 28 的恢复管理器刚把故障节点的数据补齐，新问题立刻顶上来：
> 这些数据该放到哪台节点？用 `hash % N` 取模分布，集群每加减一个
> 节点几乎全体块都要搬家（实测 74.3%）。一致性哈希把 key 和节点放到
> 同一个环：增删节点只让相邻弧段易主，实测迁移率 25.4%，其余不动。

## 1. 为什么需要它

分布式存储的第一道分配题：10000 个块放到 N 台节点，谁存哪块？
取模分布 `hash % N` 最直觉，但**模数 N 写死了 key 的命运**——加一台
节点，约 75% 的块换主，缓存系统里等价于瞬间打穿数据库。

一致性哈希（Consistent Hashing，Karger 1997）的解法是把空间弯成环：
key 与节点各自哈希落环，key 归顺时针遇到的第一个节点，节点增删只
影响环上一小段弧，迁移量从"几乎全部"降到 ~1/N。再加**虚拟节点（vnode）**
把每台节点撒成 100 个落点，哈希倾斜被抹平（实测负载比 1.09x）。
DynamoDB、Memcached 客户端、Ceph placement 都是这套思想。

## 2. 总览：核心机制一图看懂

![一致性哈希数据流](images/hash_ring.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/29_consistent_hash/images/hash_ring.html)
> （或本地打开 [`images/hash_ring.html`](images/hash_ring.html)）。

看图方法：上行主路径跟一个 key 走——`hash(key)` 落环，二分查找顺时针
第一个 vnode，其物理节点即归属；下行小路径是节点增删视角——只有相邻
弧段的 key 换主（~1/N），取模同场景 74.3%。

一句话心智模型：**key 和 vnode 同环排序，顺时针认领；增删节点 = 弧段易主。**

## 3. 快速开始

```bash
./consistent_hash.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./consistent_hash.sh verify       # 只跑断言：确定性 / 覆盖性 / 迁移率 / 删节点语义 / 负载均衡
./consistent_hash.sh observe      # 只出图：哈希环展平视图 + 迁移率对比柱
```

apply 重演演示剧本：10000 个块 key 在 3 节点建环分布 → 加第 4 节点统计迁移
→ 删 node-B 验证语义。加节点一步的真实输出（每次运行确定一致）：

```
--- [2] 加第 4 节点 node-D：谁的 key 需要搬家？ ---
  一致性哈希: 迁移  2537 / 10000 = 25.4%   （理论 ~1/4 = 25%，只有 node-D 的相邻弧段易主）
  hash % N : 迁移  7432 / 10000 = 74.3%   （换模几乎全体重排）
```

apply 输出再节选两行（删节点语义 + 3 节点负载均衡）：

```
--- [3] 从 4 节点环删掉 node-B：其余 key 原地不动 ---
  迁移  2618 / 10000 = 26.2%（应≈node-B 的负载占比）| 残留指向被删节点: 0 个 | 未受影响 key 被误迁: 0 个
  最大/最小负载比: 1.09x（理论 1.00x，vnode 抹平到 1.09x）
```

verify 步骤的真实输出：

```
[PASS] 确定性: 同一 key 恒映射同一节点，重建环后归属完全一致
[PASS] 覆盖性: 归属永远指向存活节点，被删节点零残留
[PASS] 加节点: 一致性哈希迁移 25.4% < 35%（取模同场景 74.3% > 70%），只动相邻弧段
[PASS] 删节点: 迁移 2618/10000 = 26.2%（≈被删节点负载占比），其余节点的 key 一个不动
[PASS] 负载均衡: 3 节点占比 {'node-A': '32.2%', 'node-B': '35.3%', 'node-C': '32.5%'}，最大/最小比 1.09x < 1.6x（vnode=100 抹平哈希倾斜）
5/5 断言通过 —— 增删节点只迁 ~1/N，这就是一致性哈希的全部意义
```

observe 产出 `output/ring_dist.png`（哈希环展平成 0~2³² 区间，key 按归属
着色、迁移高亮）与 `output/migration_compare.png`（迁移率对比柱，附 1/N 理论线）。

## 4. 核心概念

### 哈希环与顺时针归属

```python
h = _hash(key)                        # MD5 截断 32 位，key 与 vnode 同空间
idx = bisect.bisect_right(self._sorted, h)
if idx == len(self._sorted):          # 走到环尾就绕回起点——"环"在此
    idx = 0
return self.ring[self._sorted[idx]]
```

环不是数据结构，是**排序 + 绕回**：vnode 哈希值排序，key 二分取后继，
末尾绕回首元素。验证方法：同一 key 反复 `get_node` 必须恒定；易错点：
换 `bisect_left` 时绕回条件要跟着对齐。

### 虚拟节点与迁移口径

每物理节点撒 V=100 个 vnode（`f"{node}#vnode-{i}"` 再哈希），物理节点
在环上就有 100 个落点，哈希倾斜被抹平（实测占比 32.2%~35.3%）。
迁移统计 `migration_stats(old, new)` 对全部 key 重算归属、数"归属变化的
key"：口径三原则是**同一哈希函数**（对照取模也用 `_hash`）、**只算归属
不算拷贝耗时**、**分清方向**（加节点理论 ~1/(N+1)，删节点 ~1/N 即被删
节点的负载占比）。

## 5. 关键代码

```python
def add_node(self, node: str) -> None:
    """节点上线：撒 V 个 vnode 上环，只接管相邻弧段。"""
    if node not in self.nodes:
        self.nodes.add(node)
        self._add_vnodes(node)        # ring[hash] = node 后重排序
```

坑清单（改写自踩坑记录）：

- **构造函数收了 nodes 却忘了上环**：第一版 `__init__` 存下列表就返回，
  `get_node` 全部 None——建环入口必须与 `add_node` 同路；
- **演示剧本边跑边改环，viz 拿到的是"删完之后"的环**：4 节点的 vnode
  落点必须在 `remove_node` 之前快照进 `DemoState`，否则画图时 KeyError；
- **对照实验要换映射、不换哈希**：取模组若用内置 `hash()`（对 str 有
  随机化盐），每次进程重启结果都变——两边统一 `_hash` 才公平。

## 6. 文件结构

```
29_consistent_hash/
├── README.md                        # 本文档
├── consistent_hash.sh               # 主演示脚本：apply/observe/verify/clean
├── consistent_hash.py               # 核心：ConsistentHash/vnode 环/迁移统计 + 演示剧本
├── viz.py                           # 独立可视化：哈希环展平视图 + 迁移率对比柱
├── images/
│   ├── hash_ring.dataflow.json      # 图源（Typed JSON IR）
│   ├── hash_ring.html               # 交互版数据流图
│   └── hash_ring.svg                # 双主题矢量版（README 内嵌）
└── output/                          # 运行产物（./consistent_hash.sh 生成）
    ├── ring_dist.png                # 环上 vnode/key 分布 + 迁移高亮
    └── migration_compare.png        # 取模 vs 一致性哈希迁移率对比
```

## 7. 深入要点

**Q：加 1 个节点，为什么理论迁移率是 ~1/(N+1)？**
新节点接管约 1/(N+1) 的环弧长，弧上的 key 全归它：N=3 即 25%（实测
25.4%）。删节点则是被删节点那段弧（~1/N）由后继接管，verify 分别钉住。

**Q：副本怎么放？环上再取顺时针 N-1 个就行吗？**
思想是"顺时针再取 K-1 个**不同物理节点**"——要跳过同一物理节点的
其他 vnode；工程里还要防同机架/同机房，那是 mini-store 系列的主题。

**Q：vnode=100 是怎么定的？**
均匀度 ~1/sqrt(V) 量级改善：V=10 时负载比可能 1.5x，V=100 到 1.1x，
V=1000 边际收益趋零；太多还撑大路由表，100 是常见的工程折中。

**Q：与 Redis Cluster 的 16384 slot、Ceph CRUSH 是什么关系？**
同一问题的不同答卷：slot 是 vnode 的极端形态（桶先切好、节点认领）；
CRUSH 是带拓扑权重的计算式 placement。共同点：**节点集合变化只重映射一小部分 key**。

## 8. 总结

本实验把"数据放哪"从拍脑袋变成可证明的账本：10000 个块 key 落环，
加第 4 节点只迁 25.4%（取模 74.3%），删 node-B 只迁 26.2% 且其余 key
一个不动，负载比压到 1.09x——分布式存储从此从容扩缩容，这也是下一篇
整机集成里复制层 Placement 的地基。

下一篇 [30_e2e_blockstore](../30_e2e_blockstore/README.md)：系列收官，
零块检测、去重、压缩、快照、复制、故障注入全部装进一台 BlockStore，
端到端跑一次真实对账。
