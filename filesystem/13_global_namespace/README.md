# 13 · 分布式命名空间：一棵树，多个后端

> 数据一旦分散在多种存储上（本地盘、S3、另一个集群），第一个问题不是
> 数据放哪，而是**名字放哪**：用户面对的应该是一棵唯一的 `/` 目录树，
> 背后才是各色存储。统一命名空间（把多个存储后端接进同一棵路径树的
> 机制）的核心是一套朴素组合：**挂载表 + 最长前缀路由**。Alluxio 的
> 统一命名空间、HDFS 的联邦（把名字空间横向切片管理的部署方式）、
> rclone（支持云存储同步与挂载的命令行工具）的远程挂载，都是这套
> 机制。约 50 行代码讲清楚。

## Background

单机文件系统的世界里，一棵目录树配一块盘，名字和数据天然在一起。
数据涨上来，这条路先撞容量墙：换更大的盘、再换更大的机器，总有装不
下的一天。

即便容量够，异构共存也会把名字体系撕碎：报表在本地盘、归档在 S3
（对象存储服务）、明细在 HDFS（Hadoop 分布式文件系统），三种客户端、
三套路径规则，应用代码和工具链全部割裂；想把某类数据挪个地方，所有
引用它的路径都得改。

工程答案出奇地朴素——**树还是那棵树，只是某些子树的"地皮"换了**：
`/warehouse` 下的路径由 HDFS 后端承接，`/s3/data` 归 S3 后端，其余
回落根挂载的本地盘，用户完全不感知后端差异。这就是统一命名空间，
Alluxio（带缓存层的统一命名空间系统）把它做成了产品。

## What

**定义**：统一命名空间是一种"一张挂载表 + 一个路由函数"的机制——
挂载（mount）表记录"哪个路径前缀归哪个后端"，每个请求按**最长前缀**
派给对应后端（backend：真正存数据的存储系统），整棵树对外保持唯一。

可以把挂载表想象成写字楼的前台指示牌：进楼（访问 `/`）后按指引去
3 层找 A 公司、5 层找 B 公司。但和指示牌不同的是：指引按"匹配段数最
多"优先（`/s3/private` 的指引压过 `/s3`），而且一旦把某块牌子摘下
（卸载），那一段路径就从楼里消失，而不是变成空楼层。

![统一命名空间](images/unified_ns.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/13_global_namespace/images/unified_ns.html)
> （或本地打开 [`images/unified_ns.html`](images/unified_ns.html)）。

看图方法：所有请求先到路由器；路由器拿着路径在挂载表里**从最长前缀
开始匹配**——`/s3/...` 交给 bucket-a，`/warehouse/...` 交给 warehouse，
其余回落根挂载 local-ssd。深挂载只遮蔽自己的子树。

一句话心智模型：**挂载表是"路径前缀 → 后端"的字典，路由就是查这个
字典，最长前缀赢。**

## When to Use

三个"在做什么事时会用到"的场景：

- **给慢存储加速**：把缓存层挡在任何子树前——Alluxio 挂 UFS
  （underlying file system，Alluxio 术语：被缓存的对象存储/文件系统）
  就是"同一个前缀，读写走缓存、源头是远端"
- **数据迁移不改应用**：把 `/warehouse` 的后端从旧集群换成新集群，
  只动一笔挂载，所有引用路径原样可用
- **横向扩名字空间**：单棵树装不下了，像 HDFS 联邦那样按前缀切成
  几片，各自独立扩容

何时不该用：单机单后端时，本地文件系统自带的名字空间已经够用，多加
一层路由是纯开销；负载里大量**跨后端改名**（rename）时也不适合——
两个后端没有共同事务，改名做不到原子（见 Pitfalls 后的问答）。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 挂载表 + 最长前缀 | 动态挂卸、深挂载遮蔽浅挂载 | 需要灵活组合异构存储的统一入口 |
| HDFS 联邦 | 按前缀静态切片，每片一个 NameNode（HDFS 元数据主节点） | 大集群要简单无单点，接受跨片 rename 不可用 |
| 对象存储前缀约定 | 无目录，`a/b/c` 只是一个键名 | 海量对象、HTTP 访问，接受目录语义缩水 |
| 符号链接 | 单个名字级的转发（见 [09_links](../09_links/README.md)） | 零星别名，不成子树 |

## Quick Start

前置：Python ≥ 3.12（在 filesystem/ 目录执行 `bash scripts/load_resources.sh`
一次性建好虚拟环境）。

```bash
./global_namespace.sh              # 一条龙：apply(挂载+路由) -> observe(出图) -> verify(断言) -> clean
./global_namespace.sh verify       # 只跑断言：路由唯一 / 冲突 / 卸载 / 边界
```

apply 的真实输出：

```
挂载表: / -> local-ssd, /s3 -> bucket-a, /warehouse -> warehouse
ls /           -> ['s3', 'warehouse']
ls /s3/data/2026/09 -> ['x.parquet', 'y.parquet']
最长前缀路由: /s3/private/cold/file.txt -> glacier
短前缀回退:   /s3/data/... -> bucket-a
```

诚实预期：第一行的挂载表是演示开始时的三笔挂载；`/s3/private ->
glacier` 是演示中途新挂的冷存储层，所以后面的最长前缀路由才能命中
glacier——先挂载、后生效，顺序不能反。

verify 步骤的真实输出：

```
[PASS] 路由唯一: 三个挂载点的路径各自落到正确后端
[PASS] 最长前缀: /s3/private 命中深层挂载，/s3/data 不受影响
[PASS] 写入落点: put 落在 warehouse 后端，其他后端零污染
[PASS] 冲突/卸载: 重复挂载点被拒；卸载后该子树从全局视图消失
[PASS] 边界清晰: 无根挂载时，未挂载路径抛 KeyError
5/5 断言通过 —— 一棵树、多个后端、最长前缀说了算
```

observe 产出图（`output/viz_namespace.png`）：全局树到三个后端的虚线
路由，橙色线是挂载路由，绿色线是根挂载的兜底。

核心接口速览（`global_namespace.py`）：

| 接口 | 作用 |
|---|---|
| `mount(prefix, backend)` | 挂载：宣布该前缀子树归此后端；重复前缀被拒 |
| `umount(prefix)` | 卸载：该子树从全局视图消失 |
| `ls(path)` / `exists(path)` | 先路由到后端，再在后端内执行 |
| `put(path)` | 写路径同样路由，读写共用一张挂载表 |

## How It Works

全部机制浓缩在一个路由函数和一个挂载函数里（`global_namespace.py`）：

```python
def _route(self, path):
    for prefix, backend in self.mounts:          # 已按前缀长度降序
        if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
            rel = path[len(prefix):].lstrip("/")
            return backend, rel                  # 后端 + 相对路径
    raise KeyError(f"path not under any mount: {path}")

def mount(self, prefix, backend):
    if any(p == prefix for p, _ in self.mounts):
        raise ValueError(f"mount conflict at {prefix}")
    self.mounts.append((prefix, backend))
    self.mounts.sort(key=lambda m: -len(m[0]))   # 长前缀优先
```

为什么这样写：前缀匹配必须按**路径段**对齐——用
`startswith(prefix + "/")` 而不是裸 `startswith(prefix)`，否则
`/s3data` 会误命中 `/s3` 的挂载。

`mount` 里按前缀长度降序排序，保证匹配时"最长前缀先试"：深挂载天然
遮蔽浅挂载，卸掉深挂载后子树自动"露回"浅挂载——遮盖与恢复对称，和
mount/unmount 的直觉一致。

对照 Quick Start 的现象：verify 第 2 条在 `/s3` 之下再挂 `/s3/private`，
断言两边各自命中——这就是排序在起作用；verify 第 3 条 `put` 落在
warehouse 后端，证明**写路径也走同一个路由函数**，读写共用一张挂载
表，命名空间才不会读写分裂。

三个边界行为各有明确语义：

- **重复前缀即冲突**：两笔挂载抢同一个前缀，路由结果就不唯一，`mount`
  直接拒绝（verify 第 4 条）
- **无根挂载时未挂载路径无家可归**：`/` 兜住一切——只有**没有根挂载**
  的命名空间里才存在"未挂载路径"，此时抛 KeyError（verify 第 5 条
  为此专门建了一个无根命名空间）
- **不能把文件写到挂载点上**：挂载点是子树的"门牌"，不是数据，`put`
  一个挂载点路径会被拒绝

## Pitfalls & Q&A

踩坑清单（现象 + 原因 + 解法）：

- **前缀误命中**：现象是 `/s3data/...` 被路由到 `/s3` 的后端；原因是
  裸 `startswith` 不按路径段对齐。解法：匹配时补上 `"/"` 边界
- **把"目录"当真**：现象是 `ls` 结果和预期差一条斜杠；原因是 S3 没有
  目录，`data/2026/09/x.parquet` 只是一个键名，目录边界靠 `/` 约定。
  解法：展示层负责拼装"目录"，存储层只认前缀
- **以为卸载会删数据**：现象是卸载后"文件不见了"；原因是卸载只是摘掉
  指示牌，数据还在原后端里。解法：重新挂载即可完整找回

深入问答：

**Q：挂载表谁来管？单点怎么办？**
它是一份小而关键的元数据（管理数据的数据，比如"哪个前缀归哪个后端"），
恰好是元数据高可用（见 [16_meta_ha](../16_meta_ha/README.md)）的
用武之地。

Alluxio 把挂载表放进 Master 的 Raft 日志（Raft：多节点对同一份日志
达成多数派一致的共识协议，见 [18_raft](../18_raft/README.md)），所有
节点看到同一个挂载视图。

**Q：跨后端改名（mv /s3/a /warehouse/b）怎么办？**
没有原子方案——两个后端没有共同事务。工程做法是"拷贝 + 删源"的最终
一致，或约定"rename 只在同挂载子树内合法"。Alluxio 的跨 UFS rename
也有同样限制。

**Q：为什么 HDFS 联邦不用最长前缀？**
联邦把命名空间**横向切片**（每个 NameNode 管一部分，各自持有独立的
块池——block pool，本片专属的一组块与寻址空间），路由在客户端配置里
静态完成。

换来的是无状态、无路由热点的简单，代价是跨子树 rename 不可用。与最长
前缀是"动态灵活 vs 静态简单"的取舍。

**Q：这和对象存储的"prefix 即目录"什么关系？**
S3 没有目录，`data/2026/09/x.parquet` 只是一个键名。统一命名空间把
"前缀约定"翻译回"目录树"，让 POSIX 生态（遵循 Unix 接口标准的程序）
能直接吃对象存储。

代价是语义缩水：原子 rename、目录修改时间这些目录树语义，在对象存储
上没有对应物。
