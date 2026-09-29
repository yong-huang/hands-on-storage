# 25 · HDFS 读写全流程：名字一次登记，副本三处安家

> HDFS（Hadoop Distributed File System，Hadoop 生态的分布式文件系统）
> 是大厂集群每天数十亿次读写的底座。一次 350B 的 `write("job1.log", data)`
> 在里面走完全部动作：Client 向 NameNode（元数据主节点：登记每个文件由
> 哪些块组成、每块副本在哪台机器）申请块位置、逐块流水线写 3 副本、按
> 距离就近读、节点宕机后靠剩余副本继续读。本实验把它装成一台可断言的
> 微缩模型——350B 走完 PB 级集群的全部语义。

## Background

单机文件系统（如 ext4，Linux 最常用的文件系统）管好一块盘就够了：文件
表和盘上块都在同一台机器里，谁存什么一查便知。数据涨到 PB 级、机器几百
台之后，这条路走不通：单机装不下，单机坏不起。

痛点随之而来：数据摊到几百台机器后，"文件由哪些块组成、每块副本在哪、
一台机器挂了怎么办"——每一步都要跨机器回答。没有统一的登记与协议，
应用根本无从下手读写。

GFS（Google File System，Google 2003 年发表的分布式文件系统）论文与
开源实现 HDFS 给出了骨架：中心元数据服务只登记名字与位置，块数据本身
在存储节点之间直连流转。本实验照这个骨架装一台微缩模型，用断言盯住
写、读、容错三个环节。

## What

**定义**：HDFS 是一种把大文件切成大块、每块带多副本分散存放、由中心
元数据服务统一登记位置的分布式文件系统：元数据只存在于 NameNode，
块数据在客户端与 DataNode 之间直连。

三个角色各司其职：

| 角色 | 职责 |
|---|---|
| NameNode | 登记文件 → 块 → 副本位置，是块位置的唯一真相 |
| DataNode | 存放块副本，彼此之间流水线转发数据 |
| Client | 申请位置、驱动写入、按距离就近读取 |

可以把 HDFS 想象成一家连锁仓库集团：总部台账记着"每件货放在哪些分店"，
货箱直接在分店之间流转，从不经过总部。但和连锁仓库不同的是，总部台账是
唯一真相——台账不可用，没有任何分店能独立回答"货在哪"。

![HDFS 写流程](images/hdfs.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/25_hdfs_flow/images/hdfs.html)
> （或本地打开 [`images/hdfs.html`](images/hdfs.html)）。

看图方法：写一块分两步——Client 问 NameNode 要位置（控制面一次），
数据沿 dn-a1 → dn-b1 → dn-c1 流水线推进（pipeline：链式转发，每一跳
边收边发、不经中心节点），ack（确认回执）沿链回传后进入下一块。读路径
只有一句话：**按距离排序的副本列表，逐块就近拼装**。

一句话心智模型：**名字一次登记，副本三处安家，读取就近拼装。**

## When to Use

三个真实场景：

- **一次写入、多次读取的大文件批量分析**：日志仓库、数据湖（集中存放
  原始数据、供计算层反复分析的平台）底表——吞吐优先，单条延迟不敏感
- **TB 到 PB 级、几十到几千台机器**：3 副本扛住单机与单机架故障
- **与计算框架配套**：MapReduce（映射-归并两阶段的集群编程模型）/
  Spark（通用集群计算引擎）把计算搬到数据旁边，依赖 HDFS 提供统一的
  数据位置视图

何时不适用：海量小文件——每个文件和每块都要占 NameNode 内存，小文件潮
会压垮元数据服务；低延迟随机读改写——选 KV 或对象存储；数据单机装得下
——本地文件系统更简单。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 本地文件系统（ext4） | 单机单盘，无副本协调 | 数据量单机可容纳 |
| HDFS | 中心元数据 + 块副本 + 流水线 | 大文件批量分析、吞吐优先 |
| 对象存储（S3） | 无目录树，HTTP 访问 | 海量非结构化数据、云上计算 |
| Ceph 的 CRUSH 分布 | 无元数据中心，位置纯计算 | 要消除中心单点，见 [26_crush](../26_crush/README.md) |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./hdfs_flow.sh              # 一条龙：apply(全流程) -> observe(出图) -> verify(断言) -> clean
./hdfs_flow.sh verify       # 只跑断言：分块 / 副本 / 就近 / 读回 / 容错
```

apply 的真实输出：

```
[写] 350B 分成 4 块，每块 3 副本：
  job1.log_blk0: ['dn-a1', 'dn-b1', 'dn-c1']
  job1.log_blk1: ['dn-a1', 'dn-b1', 'dn-c1']
  ...
[读] 逐块就近拼装: 350B，内容一致: True
[容错] dn-a1 宕机（带走 4 个块副本）-> 读回一致: True
```

诚实预期：块大小 100B、文件 350B 都是教学数值——真实 HDFS 的块是
128MB，动机见 How It Works；宕机演练是"从登记表摘除节点"的模拟，
与真实宕机的差异见 Pitfalls。每次运行输出一致。

verify 步骤的真实输出：

```
[PASS] 分块: 349B -> 4 块（ceil(349/100)），尾块 49B
[PASS] 副本: 每块 3 副本、跨 >=2 机架
[PASS] 就近读: 每块的位置列表首元素都在写方机架
[PASS] 读回一致: 逐块就近拼装后与原文一致
[PASS] 容错: dn-b1 宕机后，靠剩余 2 副本读回一致
5/5 断言通过 —— 名字一次登记，副本三处安家，读取就近拼装
```

observe 产出图（`output/viz_hdfs.png`）：左图写路径时序（allocate →
写 → 转发 → ack），右图块 × 节点的副本分布矩阵——每行恰好 3 个 R。

## How It Works

### 写：分块、登记、流水线

写路径把三件事串成一条线（`hdfs_flow.py`）：

```python
def write(self, file, data):
    blocks = [data[i:i+BLOCK_SIZE] for i in range(0, len(data), BLOCK_SIZE)]
    for i, chunk in enumerate(blocks):
        blk = f"{file}_blk{i}"
        pipeline = self.nn.allocate(blk, self.rack)   # 控制面：拿位置
        for dn in pipeline:                            # 数据面：流水线写
            self.nn.dns[dn].store(blk, chunk)
        self.written[file].append(blk)
    return len(blocks)
```

为什么这样写：切片表达式 `data[i:i+BLOCK_SIZE]` 顺手处理了尾块（349B
切成 4 块，尾块 49B）；`allocate` 是唯一的控制面往返，拿到副本位置后
数据走数据面直连——NameNode 自始至终不碰块数据。

你在 apply 输出里看到的 `[写] 350B 分成 4 块` 来自 `len(blocks)`，
每块后面的副本列表就是 `nn.allocate` 返回的 `pipeline`。

教学简化要心中有数：本实验在 allocate 时即登记块；真实 HDFS 是块写满
后由 DataNode 向 NameNode 汇报、才写入持久元数据——**"已分配"与
"已持久"是两个状态**。

### 读：距离排序，命中即停

```python
def read(self, file):
    out = []
    for blk in self.written[file]:
        for dn in self.nn.get_block_locations(blk):    # 距离已排序
            data = self.nn.dns[dn].blocks.get(blk)
            if data is not None:
                out.append(data); break                # 就近命中即停
    return "".join(out)
```

为什么这样写：`get_block_locations` 返回的位置列表已按距离排序（同
机架在前——机架是同一机柜内的一组服务器；排序由 NameNode 在返回时
完成）；客户端从第一个开始试，命中即停。

拓扑知识集中在服务端，客户端保持无知——这是简单性的来源。verify 第 3
条断言"位置列表首元素都在写方机架"，盯的正是这份排序。

### 容错：降级读是副本的直接红利

副本 3 份挂 1 份，读路径跳过死节点、用剩余 2 份拼装。apply 输出的
`[容错] dn-a1 宕机 … 读回一致: True` 就是这条路径。随后 NameNode
指令补齐、恢复安全垫，机制见
[15_replica_placement](../15_replica_placement/README.md)。

### 分块：为什么块是统一工作单位

块是副本、容错、流水线共同的工作单位。真实 HDFS 用 128MB 的巨型块，
动机是把"每块一次寻址"的网络开销摊到足够多的字节上——块太小，元数据
与往返成本就会淹没有效负载。

交叉阅读：间接块见
[08_indirect_blocks](../08_indirect_blocks/README.md)；流水线与 RTT
（网络往返耗时）见
[17_rw_pipeline](../17_rw_pipeline/README.md)。

## Pitfalls & Q&A

踩坑清单：

- **尾块要按实际长度读回**：尾块不足 BLOCK_SIZE，读路径拼装后必须与
  原文做长度与内容双重比对，只用长度或只用内容都会漏判
- **placement 表（块 → 副本位置的登记表）是唯一位置真相**：DataNode
  本地并不知道"我为谁存块"，两者靠心跳（DataNode 周期上报存活与块
  清单）对账，机制见
  [mini-store 16](../../mini-store/labs/16_heartbeat/README.md)。
- **演练宕机是简化模型**：本实验"宕机 = 从登记表摘除节点"；真实系统
  还要清理孤儿块（盘上有数据、登记已消失），思路同
  [10_fsck](../10_fsck/README.md)

深入问答：

**Q：Client 为什么不把数据先发给 NameNode？**
控制面/数据面分离是 HDFS 的第一设计决策——NameNode 若转发数据，它自己
的网卡立刻成为全集群写吞吐的上限。GFS 论文的表述是"让元数据服务保持
小巧"。

**Q：副本没坏，但 NameNode 还没知道节点挂了，会读到坏数据吗？**
HDFS 的块带校验和（CRC32C：一种循环冗余校验算法，能发现传输或存储中的
位错误），DataNode 读时校验，坏副本直接弃用、换下一个——校验和让
"就近"不会变成"将错就错"。

后台巡检（定期扫描全部数据、校验健康度）的完整工程版见
[mini-store 06](../../mini-store/labs/06_scrub/README.md)。

**Q：这个模型和 mini-store 是什么关系？**
本实验相当于 mini-store 17（流水线写）与 18（智能读路径）的教学合订本。
mini-store 版加上了真实 TCP、fencing（防过期主节点继续发号的机制）与
基准数字。

流水线写见
[mini-store 17](../../mini-store/labs/17_pipeline_write/README.md)，
智能读路径见
[mini-store 18](../../mini-store/labs/18_read_path/README.md)。
