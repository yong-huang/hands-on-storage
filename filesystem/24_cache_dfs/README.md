# 24 · 缓存层：命中 0.1ms，回源 10ms

> 数据都在 UFS（底层存储）里，为什么还要在前面架一层缓存？因为**命中率是
> 幂律杠杆**：命中 0.1ms、回源 10ms，每 1% 的命中率提升都按 100 倍兑换。
> Alluxio 的三层结构——Master 管元数据、Worker 管缓存、UFS 管真相——用
> 100 行代码就能装起来。本实验实测：热点访问让同样的缓存容量多赚 2.7 倍。

## 1. 为什么需要它

计算与存储分离后（Spark 查询 S3 上的表），同一份数据被反复拉取——跨网络
的回源成本成为瓶颈。Alluxio 的答案是在计算侧放一层**内存级缓存**：
Worker 持有热数据的副本，Master 只记"哪块在哪个 Worker"。读路径变成
三级跳：问 Master 路由 → Worker 命中直接回 → 未命中才去 UFS 搬运并填充。

缓存的价值完全由访问模式决定：均匀分布读 100 份随机数据，30 块的缓存
命中率只有 29%；访问呈 80/20 热点时，同样的容量命中率冲到 77%。
**缓存不做功，热点做功。**

## 2. 总览：核心机制一图看懂

![三层缓存](images/layers.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/24_cache_dfs/images/layers.html)
> （或本地打开 [`images/layers.html`](images/layers.html)）。

看图方法：读请求先到 Master 查块位置（只查元数据，不碰数据）；再到
Worker 查缓存——命中即回（0.1ms）；未命中回源 UFS（10ms）并**填充进
LRU**，把 30 块容量里最久未用的挤出去。

一句话心智模型：**Master 是电话簿，Worker 是书桌，UFS 是图书馆——
书桌放不下的书要还回图书馆。**

## 3. 快速开始

```bash
./cache_dfs.sh              # 一条龙：apply(对照实验) -> observe(出图) -> verify(断言) -> clean
./cache_dfs.sh verify       # 只跑断言：回源 / LRU / 容量 / 热点
```

apply 的真实输出（容量 30 / UFS 100 / 2000 读，种子 42）：

```
均匀分布读: 命中率 28.9% | 回源 1421 次 | 逐出 1391 | 总耗时 14268ms
热点分布读: 命中率 77.3% | 回源 454 次 | 逐出 424 | 总耗时 4695ms
[对比] 热点让同样 30 块的缓存价值放大 2.7 倍——缓存爱热点
[成本] 命中 0.1ms/次 vs 回源 10ms/次（100 倍）——命中率的幂律杠杆
```

verify 步骤的真实输出：

```
[PASS] 回源填充: 首读 miss+UFS 加载，再读命中且值一致
[PASS] LRU 逐出: 最久未访问的 blk-1 被逐出，blk-0 幸存
[PASS] 容量约束: 500 次随机读后缓存恰好 5 块（不多不少）
[PASS] 缓存爱热点: 热点命中率 77% > 均匀 29%
[PASS] Master 路由: 块位置查询单独计数
5/5 断言通过 —— 命中省 100 倍成本，容量与淘汰决定命运
```

observe 产出图（`output/viz_cache.png`）：左图两种访问模式的命中率随时间
演化曲线（热点模式迅速爬升并稳定在高位），右图三层读路径全景。

## 4. 核心概念

### LRU：OrderedDict 的一个方法

`move_to_end` 标记使用，`popitem(last=False)` 逐出队首——LRU 的全部实现。
验证方法：容量 2 时先读 0、1，再读 0，最后读 2——被逐出的必须是 1
（最久未用）而非 0。

### Master 与数据面分离

Master 只回答"这块在哪个 Worker"，数据流永远 Client↔Worker↔UFS 直连。
**控制面与数据面分离**是 GFS 以来所有 DFS 的骨架（实验 17 的 NameNode
同样如此），Master 因此可以很小、很快、很高可用（实验 16/18）。

### 缓存与 UFS 的一致性

本实验的 UFS 只读，避开了缓存一致性难题。真实 Alluxio 有 write-through/
write-back/none 三种写模式——write-back 意味着 UFS 上的数据可能暂时落后，
崩溃窗口内丢数据（对照实验 01 的 fsync 语义）。

## 5. 关键代码

```python
class Worker:
    def read(self, blk):
        if blk in self.cache:
            self.cache.move_to_end(blk)      # 命中：标记为最新
            self.hits += 1
            return self.cache[blk]
        self.misses += 1
        val = self.ufs.load(blk)             # 回源：贵的 10ms
        while len(self.cache) >= self.capacity:
            self.cache.popitem(last=False)   # 逐出最久未用
            self.evictions += 1
        self.cache[blk] = val                # 填充
        return val
```

坑清单：

- 命中/回源成本比（这里是 100 倍）决定缓存的盈亏平衡点——比例不到 10 倍
  时，缓存可能得不偿失；
- 缓存逐出策略要匹配访问模式：循环扫描（大顺序读）会把 LRU 全部冲刷掉，
  此时 LRU-K 或随机逐出反而更稳（数据库的 buffer pool 折腾了几十年）；
- 统计口径要分离 hits/misses 与 cost_ms——只报平均延迟会掩盖"回源是
  长尾的来源"（对照实验 01 的 P99 教训）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── cache_dfs.sh                       # 主演示脚本：apply/observe/verify/clean
├── cache_dfs.py                       # 核心：UFS/Worker(LRU)/Master + 负载
├── viz.py                             # 独立可视化：命中率曲线 + 三层路径
├── images/
│   ├── layers.architecture.json       # 图源（Typed JSON IR）
│   ├── layers.html                    # 交互版架构图
│   └── layers.svg                     # 双主题矢量版（README 内嵌）
└── output/
    └── viz_cache.png                  # observe：命中率与路径图
```

## 7. 深入要点

**Q：缓存容量多大才够？**
看工作集：热点 20 块时容量 30 足够；均匀访问 100 块时容量要多大才能到
同样命中率？容量 100 = 全量缓存（钱的问题了）。**先测访问分布，再定
容量**——顺序不能反。

**Q：为什么 Alluxio 要把"位置元数据"单独放 Master？**
Worker 会故障、会扩缩容，块位置随之漂移；把易变的位置信息集中到 Master，
Worker 可以无状态地加入退出（对照实验 16 的元数据 HA 与实验 13 的挂载表）。

**Q：缓存如何处理并发读同一个未命中块？**
本实验单线程无此问题。真实系统要做 "single-flight"：同一块的并发 miss
只放一个请求去 UFS，其余等待——否则冷启动的雪崩式回源会打爆 UFS。

**Q：与实验 06 的 page cache 什么关系？**
同构！Worker.cache 是用户态的 page cache，UFS 是"磁盘"，LRU 是内核的
页替换策略。Alluxio 本质上是在用户态重造了一遍 OS 的缓存栈，并把缓存
层挪到离计算更近的地方。

**Q：什么时候不该上缓存层？**
访问完全均匀（无热点）、或数据集小于单机内存（UFS 客户端本地缓存即可）、
或一致性要求强到 write-through 都不能满足时——缓存是杠杆，不是信仰。

## 8. 总结

本实验量化了缓存的三个命题：**命中的价值 = 成本比 × 命中率；容量由
工作集决定；LRU 用一个 OrderedDict 就能讲清**。热点让 30 块的缓存多赚
2.7 倍——先看清访问模式，再谈缓存。

下一篇 [25_hdfs_flow](../25_hdfs_flow/README.md)：把元数据、副本、流水线
拼回一起——HDFS 读写全流程的收官模拟。
