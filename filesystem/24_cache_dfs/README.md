# 24 · 缓存层：命中 0.1ms，回源 10ms

> 数据明明都在 UFS（Underlying File System，底层存储：缓存背后存放全量
> 数据的"真相"来源）里，为什么还要在前面架一层缓存？因为**命中率是幂律
> 杠杆**：命中 0.1ms、回源 10ms，每 1% 的命中率提升都按 100 倍兑换。
> 本实验用约 100 行代码装起 Alluxio（在计算侧与底层存储之间架内存缓存层
> 的代表系统）的三层结构——Master 管元数据、Worker 管缓存、UFS 管真相
> ——并实测：热点访问让同样 30 块的缓存多赚 2.7 倍。

## Background

计算与存储分离后，计算集群直接读远端对象存储（如 Spark（大数据计算
引擎）作业读 S3（Amazon 的对象存储服务）上的表）：数据不再跟着计算走，
每次读取都要走完整的跨网络往返。

痛点随之而来：同一份数据被反复拉取，每次都付一遍 10ms 级的回源（缓存
里没有、去底层存储现取）成本，而反复被读的那部分热点数据，明明可以就
放在计算侧的内存里。

Alluxio 的答案是在计算侧放一层**内存级缓存**：Worker（缓存工作节点）
持有热数据的副本，Master（元数据主节点）只记"哪块在哪个 Worker"，未
命中才去 UFS 搬运并填充。读路径变成三级跳：问 Master 路由 → Worker
命中直接回 → 未命中才去 UFS。

## What

**定义**：缓存层是一种架在计算集群与底层存储之间的内存级缓存服务：
Master 只存"哪个块在哪个 Worker"的位置元数据，Worker 存热数据副本，
数据在客户端、Worker 与 UFS 之间直连，不经 Master 中转。

三个角色各司其职：

| 角色 | 职责 | 一句话类比 |
|---|---|---|
| Master | 只记块位置（元数据） | 电话簿 |
| Worker | 持有热数据副本，执行缓存 | 书桌 |
| UFS | 存放全量数据 | 图书馆 |

可以把这套结构想象成"电话簿 + 书桌 + 图书馆"：查书先翻电话簿，知道在
哪张书桌；书桌有就拿走，没有才跑一趟图书馆，并把书放上书桌。但和图书馆
不同的是，书桌上放的是**副本**——原始书改版后，书桌上的旧版不会自动
更新，这就是缓存一致性难题的来源。

![三层缓存](images/layers.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/24_cache_dfs/images/layers.html)
> （或本地打开 [`images/layers.html`](images/layers.html)）。

看图方法：读请求先到 Master 查块位置（只查元数据，不碰数据）；再到
Worker 查缓存——命中即回（0.1ms）；未命中回源 UFS（10ms）并填充进
LRU（Least Recently Used，最久未使用优先淘汰的缓存策略），把 30 块
容量里最久未用的挤出去。

一句话心智模型：**Master 是电话簿，Worker 是书桌，UFS 是图书馆——
书桌放不下的书要还回图书馆。**

## When to Use

三个真实场景：

- **多个计算作业反复读同一批数据**：BI（商业智能报表）每天扫同一批表、
  机器学习每轮训练读同一份训练集——热点数据的回源成本被缓存吃掉
- **计算与存储分离架构的加速层**：Spark on S3、Presto on 对象存储
  （Presto：交互式查询引擎）这类组合的标配搭档
- **远端存储延迟显著高于内存**：回源与命中差两个数量级时，杠杆最划算

何时不适用：访问完全均匀、没有热点，命中率起不来；数据集小于单机内存，
OS 的 page cache（内核自动把读过的磁盘数据留在内存里）已经够用；写多
读少且强一致——缓存副本永远慢一拍。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| OS page cache | 内核自动管理，单机内 | 单机读写本地盘 |
| Alluxio 式缓存层 | 跨机器内存缓存，集中元数据 | 计算存储分离、多作业共享热点 |
| Redis 等分布式缓存 | 缓存键值记录，不是文件块 | 应用级热点数据 |
| CDN（内容分发网络） | 静态内容缓存在离用户近的边缘节点 | 面向公网的静态分发 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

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

诚实预期：命中率（请求在缓存里直接取到数据的比例）、回源与逐出次数由
随机种子固定，每次运行一致；总耗时一栏随机器性能浮动。输出这样读：同样
30 块容量，均匀访问命中率只有 28.9%，80/20 热点冲到 77.3%——访问呈
幂律分布（少数热点吃掉大多数请求）时缓存最划算，**缓存不做功，热点做功**。

verify 步骤的真实输出：

```
[PASS] 回源填充: 首读 miss+UFS 加载，再读命中且值一致
[PASS] LRU 逐出: 最久未访问的 blk-1 被逐出，blk-0 幸存
[PASS] 容量约束: 500 次随机读后缓存恰好 5 块（不多不少）
[PASS] 缓存爱热点: 热点命中率 77% > 均匀 29%
[PASS] Master 路由: 块位置查询单独计数
5/5 断言通过 —— 命中省 100 倍成本，容量与淘汰决定命运
```

observe 产出图（`output/viz_cache.png`）：左图两种访问模式的命中率随
时间演化曲线（热点模式迅速爬升并稳定在高位），右图三层读路径全景。

## How It Works

### 读路径与 LRU 的两行实现

缓存的核心逻辑只有一个方法（`cache_dfs.py`）：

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

为什么这样写：LRU 的全部实现就是这两行——`move_to_end` 把刚访问的键
排到队尾，`popitem(last=False)` 弹出队首即最久未用的键。`OrderedDict`
（能记住插入顺序的字典）维护访问顺序，省掉了手写链表。

你可以在 Quick Start 的输出里对上号：命中率、回源次数、逐出次数三个
数字，就来自这段代码里的 `hits`、`misses`、`evictions` 计数。

LRU 对不对可以手工验证：容量 2 时先读 0、1，再读 0，最后读 2——被
逐出的必须是 1（最久未用）而非 0，verify 第 2 条断言正是这么做的。

### 控制面与数据面分离

Master 只回答"这块在哪个 Worker"，数据流永远在客户端、Worker 与 UFS
之间直连。**控制面**（决定"去哪拿"的元数据查询）与**数据面**（真正搬
数据的通路）分离——两条路互不抢道，Master 不在数据通路上。

这是 GFS（Google File System，Google 的分布式文件系统，其论文确立了
这套骨架）以来所有 DFS（分布式文件系统）的通用设计：NameNode（HDFS 的
元数据服务）同样如此，见
[17_rw_pipeline](../17_rw_pipeline/README.md)。

Master 只做元数据，因此可以很小、很快、很高可用——元数据高可用的完整
展开见 [16_meta_ha](../16_meta_ha/README.md)。

### 缓存与 UFS 的一致性

本实验的 UFS 只读，刻意避开了缓存一致性难题。真实 Alluxio 提供三种写
模式：write-through（写穿：同时写缓存与 UFS）、write-back（写回：先写
缓存、稍后刷入 UFS）、none（不缓存写）。

write-back 意味着 UFS 上的数据暂时落后，崩溃窗口内丢数据——与 fsync
（强制把数据真正落盘的系统调用）的持久化语义对照，见
[01_vfs](../01_vfs/README.md)。

## Pitfalls & Q&A

踩坑清单：

- **先算账再上架**：命中/回源成本比（本实验 100 倍）不到 10 倍时，
  缓存可能得不偿失——收益覆盖不了容量与一致性成本
- **逐出策略要匹配访问模式**：循环扫描（大顺序读）会把 LRU 全部冲刷
  掉，此时 LRU-K（按最近 K 次访问判断热度）或随机逐出反而更稳——
  数据库 buffer pool（缓冲池：数据库自管理的内存缓存）折腾了几十年
- **统计口径要分离**：hits/misses 与 cost_ms 分开报——只报平均延迟，
  会掩盖"回源是长尾的来源"。P99（延迟排序后第 99% 位置的值）视角见
  [04_benchmark](../../block/04_benchmark/README.md)

深入问答：

**Q：缓存容量多大才够？**
看工作集（一段时间内被反复访问的数据集合）：热点 20 块时容量 30 足够；
均匀访问 100 块时，要到同样命中率就得全量缓存——那是钱的问题。**先测
访问分布，再定容量**，顺序不能反。

**Q：为什么位置元数据单独放 Master？**
Worker 会故障、会扩缩容，块位置随之漂移；把易变的位置信息集中到
Master，Worker 就能无状态地加入退出。

对照 [16_meta_ha](../16_meta_ha/README.md)（元数据高可用）与
[13_global_namespace](../13_global_namespace/README.md)（全局挂载表）。

**Q：并发读同一个未命中块会怎样？**
本实验单线程无此问题。真实系统要做 single-flight：同一块的并发 miss
（未命中）只放一个请求去 UFS，其余等待结果——否则冷启动的雪崩式回源
会打爆 UFS。

**Q：和内核的 page cache 什么关系？**
同构。Worker.cache 是用户态的 page cache，UFS 扮演"磁盘"，LRU 对应
内核的页替换策略——Alluxio 本质是在用户态重造了一遍 OS 的缓存栈，
并把缓存挪到离计算更近的地方。

内核侧的对应实验见 [06_minfs](../06_minfs/README.md)。
