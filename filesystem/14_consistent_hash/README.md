# 14 · 一致性哈希：节点增删只迁移 1/N

> 数据要摊到 N 个节点上，第一直觉是 `hash(key) % N`。可 N 一变——扩容、
> 缩容、宕机——几乎**所有键**都要搬家。一致性哈希把键和节点摆上同一个环，
> 顺时针找最近：增删节点只影响相邻一段弧。本实验 1000 键实测：取模迁移
> 73.5%，一致性哈希 17.4%，缩容精准只动被删节点的份额。

## 1. 为什么需要它

分布式存储的第一性问题是"这条数据归谁"。取模哈希答得快，但 N 是活的：
加一台机器，`%4` 和 `%3` 的余数大面积错位，缓存全冷、数据全迁——扩容
瞬间变成全量停机。分布式缓存（Memcached 客户端分片）、对象存储的放置层
（mini-store 07）、Cassandra/Dynamo 的数据分布，都需要一种**扰动局部化**
的映射。

一致性哈希的洞察：把"节点列表"也变成哈希的输入，键和节点同住一个环。
键顺时针找到的第一个节点就是归属——节点增删只挪动环上的一段弧，其余
键纹丝不动。

## 2. 总览：核心机制一图看懂

![哈希环](images/hash_ring.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/14_consistent_hash/images/hash_ring.html)
> （或本地打开 [`images/hash_ring.html`](images/hash_ring.html)）。

看图方法：key 和 node 一起被 crc32 散列到 0..2³² 的环坐标上；键顺时针
遇到的第一个 vnode 所在节点就是 owner。每个物理节点放 200 个 vnode
（环坐标），把负载摊平。

一句话心智模型：**环上找邻居——节点多了，邻居只多一段弧；节点少了，
只还一段弧。**

## 3. 快速开始

```bash
./consistent_hash.sh              # 一条龙：apply(对比实验) -> observe(出图) -> verify(断言) -> clean
./consistent_hash.sh verify       # 只跑断言：确定性 / 迁移上限 / 缩容精准 / 均衡
```

apply 的真实输出（1000 键，种子确定）：

```
[对比实验] 1000 个键，3 -> 4 节点
取模哈希:      迁移 73.5%（几乎全部重排）
一致性哈希:    迁移 17.4%（理论值约 1/(3+1)=25%）
              4 节点负载: {'node-0': 304, 'node-1': 238, 'node-2': 284, 'node-3': 174}
删除 node-1:   迁移 23.8%（只有它的弧段要搬家）
1 vnode 负载: {'a': 525, 'b': 2338, 'c': 137}（倾斜可达数倍）
200 vnode 负载: {'a': 965, 'b': 1036, 'c': 999}（样本小时仍有波动，vnode 越多越平）
```

verify 步骤的真实输出：

```
[PASS] 确定性: 同一环上重复寻址结果完全一致
[PASS] 扩容迁移: 3->4 节点迁移 23.4% <= 35%（取模会动约 75%+）
[PASS] 缩容精准: 删除 n1 迁移 23.9% == 它原来的负载份额 23.9%
[PASS] vnode 均衡: {'a': 10325, 'b': 10255, 'c': 9420}，max/min = 1.10 < 1.3
4/4 断言通过 —— 环上找邻居：迁移 1/N，负载摊平
```

observe 产出图（`output/viz_ring.png`）：3 节点与 4 节点两个环并排，灰点
是样本键、彩色线指向各自 owner——加节点后只有一段弧上的线换了颜色。

## 4. 核心概念

### 环与顺时针寻址

键和节点的 vnode 都映射到 [0, 2³²)；`get_node(key)` 用二分查找找第一个
大于键哈希的 vnode，环回绕则取第一个。O(log V) 的寻址，V 是 vnode 总数。

### 虚拟节点：把"物理倾斜"打散成"统计均匀"

物理节点只有 3 个时，3 段弧的长度天然不均——实测 1 vnode 负载比 3.8 倍。
每个物理节点撒 200 个 vnode（200 段弧），大数定律接管：负载比压到 1.10。
**vnode 还是缩容时的迁移单位**：下线一台物理机 = 环上摘 200 个 vnode 的
份额，天然限速。

### 扰动局部化：迁移量的数学

加 1 个节点，环上只有"新节点弧段"上的键换 owner——期望迁移量 1/(N+1)。
缩容更干净：被删节点承载多少，就只迁移多少（verify 第 3 条实测
23.9% == 23.9%）。

易错点：哈希函数要**分布均匀且稳定**——`hash()` 在 Python 里每次进程
重启都变（PYTHONHASHSEED），生产必须用 crc32/xxhash/murmur 这类确定性哈希。

## 5. 关键代码

```python
def get_node(self, key: str) -> str:
    h = _hash(key)
    i = bisect.bisect_right(self.sorted_keys, h) % len(self.ring)
    return self.ring[i][1]              # 顺时针第一个 vnode 的物理节点

def add_node(self, node: str) -> None:
    for i in range(self.vnodes):
        self.ring.append((_hash(f"{node}#vn{i}"), node))
    self.ring.sort()                    # vnode 后缀打散环坐标
    self.sorted_keys = [h for h, _ in self.ring]
```

坑清单：

- vnode 数太少（<50）在节点少时仍会倾斜；太多则环表膨胀——200 是常见的
  经验值（Cassandra 默认 8~256 之间按代演进）；
- 哈希函数要**分布均匀且稳定**——`hash()` 在 Python 里每次进程
  重启都变（PYTHONHASHSEED），生产必须用 crc32/xxhash/murmur 这类确定性哈希；
- "顺时针第一个"在实现里是 `bisect_right % len`，边界是键哈希恰好等于
  vnode 哈希——`bisect_right` 保证稳定归属，`bisect_left` 会在等值处翻转。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                            # 本文档
├── consistent_hash.sh                   # 主演示脚本：apply/observe/verify/clean
├── consistent_hash.py                   # 核心：HashRing + 迁移率测量
├── viz.py                               # 独立可视化：环与节点扩容
├── images/
│   ├── hash_ring.dataflow.json          # 图源（Typed JSON IR）
│   ├── hash_ring.html                   # 交互版数据流图
│   └── hash_ring.svg                    # 双主题矢量版（README 内嵌）
└── output/
    └── viz_ring.png                     # observe：环对比图
```

## 7. 深入要点

**Q：一致性哈希能保证"不丢数据"吗？**
不能。它只保证"谁该搬、谁不用搬"的**放置决策**。旧节点上的数据要在它
离开前迁走——这是放置层与复制层（实验 15）、再平衡器（mini-store 23）
协同的活，环本身不管搬运。

**Q：为什么 Cassandra 后来引入"token 分配器"而不纯靠 vnode 随机？**
随机 vnode 在小集群仍有长尾；确定性分配（每个节点拿等距 token）让负载
更平、修复更快。思想没变：**环坐标是虚位以待的资源划分**。

**Q：带权节点怎么支持？**
vnode 数量正比于权重——大机器 400 个 vnode、小机器 100 个，弧段占比即
性能占比。一致性哈希天然兼容异构集群。

**Q：Range 查询怎么办？**
哈希打散了顺序——`key-a*` 的键散落在所有节点上，范围扫描变成全节点扇出。
要保序得用"有序分片"（Bigtable/HBase 的连续 tablet），
那是另一种放置哲学：一致性哈希管吞吐，连续分片管扫描。

**Q：对象存储（S3 风格）为什么常不用一致性哈希？**
对象存储有元数据服务（mapping 层），放置可以做成纯策略（EC、机架感知），
不需要客户端一致性哈希。一致性哈希的主场是**无元数据的去中心化系统**
（Dynamo、Memcached 客户端分片、CDN）。

## 8. 总结

一致性哈希用"键和节点同环"把扩缩容的爆炸半径从"全量"压到"1/N"，
再用 vnode 把统计噪声抹平。**扰动局部化 + 大数定律**，是放置层的两大
护法。

下一篇 [15_replica_placement](../15_replica_placement/README.md)：一个键
归一个节点不够——数据还要复制三份、跨机架放置。HDFS 副本放置策略的最小模型。
