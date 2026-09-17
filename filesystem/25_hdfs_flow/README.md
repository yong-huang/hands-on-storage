# 25 · HDFS 读写全流程：名字一次登记，副本三处安家

> 单机十二篇 + 分布式十一篇的零件，在这一篇装成一台完整的 HDFS 微缩模型：
> Client 向 NameNode 申请块位置、逐块流水线写 3 副本、按距离就近读、
> 节点宕机后靠剩余副本继续读。350B 的一次写入，走完大厂集群每天数十亿次的
> 全部动作。

## 1. 为什么需要它

单独看副本放置（15）、流水线（17）、元数据（16）都清楚了，但"一次
`write("job1.log", data)` 到底发生了什么"仍是一团雾——因为**完整路径是
三者的编排**：NameNode 分配块位置（控制面），Client 逐块驱动流水线
（数据面），副本列表的距离排序决定读路径。把 350B 拆成 4 块、3 副本、
跨 2 机架、宕机后照读不误——每个环节都有断言盯着，雾就散了。

## 2. 总览：核心机制一图看懂

![HDFS 写流程](images/hdfs.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/25_hdfs_flow/images/hdfs.html)
> （或本地打开 [`images/hdfs.html`](images/hdfs.html)）。

看图方法：写一块的三次握手——Client 问 NameNode 要位置（控制面一次），
数据沿 dn-a1 → dn-b1 → dn-c1 流水线推进（数据面直连），ack 沿链回传后
回报 NameNode 进入下一块。读路径只有一句话：**按距离排序的副本列表，
逐块就近拼装**。

一句话心智模型：**名字一次登记，副本三处安家，读取就近拼装。**

## 3. 快速开始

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

verify 步骤的真实输出：

```
[PASS] 分块: 349B -> 4 块（ceil(349/100)），尾块 49B
[PASS] 副本: 每块 3 副本、跨 >=2 机架
[PASS] 就近读: 每块的位置列表首元素都在写方机架
[PASS] 读回一致: 逐块就近拼装后与原文一致
[PASS] 容错: dn-b1 宕机后，靠剩余 2 副本读回一致
5/5 断言通过 —— 名字一次登记，副本三处安家，读取就近拼装
```

observe 产出图（`output/viz_hdfs.png`）：左图写路径时序（allocate→写→
转发→ack），右图块×节点的副本分布矩阵——每行恰好 3 个 R。

## 4. 核心概念

### 分块：文件是块列表

349B 被切成 ceil(349/100)=4 块，尾块 49B。块是副本、容错、流水线的
**统一工作单位**——HDFS 128MB 的巨型块就是为了让"每块一次寻址"的
开销摊到足够多的字节上（对照实验 08 的间接块与实验 17 的 RTT 讨论）。

### 控制面与数据面分离

NameNode 只出现在 allocate 与 complete 两个时刻（控制面）；块数据从
Client 直达 DataNode、DataNode 间流水线转发（数据面）。**元数据服务和
数据流走两条路**，NameNode 因此不会成为带宽瓶颈——它只做"名字簿"。

### 读路径的距离排序

每块的位置列表按距离排序（同机架在前），客户端从第一个开始试，失败
跳下一个。排序由 NameNode 在返回时完成——客户端不需要懂拓扑。

### 宕机时的降级读

副本 3 份挂 1 份，读路径跳过死节点用剩余 2 份——**降级读是副本冗余的
直接红利**；随后 NameNode 会指令补齐（实验 15 的 heal），把安全垫恢复
到 3 副本。

## 5. 关键代码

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

def read(self, file):
    out = []
    for blk in self.written[file]:
        for dn in self.nn.get_block_locations(blk):    # 距离已排序
            data = self.nn.dns[dn].blocks.get(blk)
            if data is not None:
                out.append(data); break                # 就近命中即停
    return "".join(out)
```

坑清单：

- 尾块不足 BLOCK_SIZE 时要按实际长度读回——本实验读路径拼装后与原文
  逐字节比对（长度与内容双断言）；
- NameNode 的 placement 表是唯一的块位置真相，DataNode 本地并不知道
  "我为谁存块"——两者靠心跳对账（mini-store 16 的 heartbeat 主题）；
- 演练宕机用"从 placement 表摘除"模拟，真实系统还有数据清理（孤儿块
  回收，实验 10 的 fsck 思想）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                         # 本文档
├── hdfs_flow.sh                      # 主演示脚本：apply/observe/verify/clean
├── hdfs_flow.py                      # 核心：NameNode/DataNode/Client 全流程
├── viz.py                            # 独立可视化：写时序 + 副本矩阵
├── images/
│   ├── hdfs.sequence.json            # 图源（Typed JSON IR）
│   ├── hdfs.html                     # 交互版时序图
│   └── hdfs.svg                      # 双主题矢量版（README 内嵌）
└── output/
    └── viz_hdfs.png                  # observe：时序与分布图
```

## 7. 深入要点

**Q：写流程里 Client 为什么不把数据先发给 NameNode？**
控制面/数据面分离是 HDFS 的第一设计决策——NameNode 若转发数据，它自身
的网卡立刻成为全集群写吞吐的上限。GFS 论文称其为"让元数据服务保持小巧"。

**Q：块写完才算成功，那 NameNode 何时记录？**
本实验在 allocate 时即登记（教学简化）。真实 HDFS 在块写满后由
DataNode 向 NameNode 汇报，NameNode 才把副本数记入持久元数据——
"已分配"与"已持久"是两个状态（对照实验 01 的两阶段语义）。

**Q：读的"距离"从哪来？**
NameNode 维护机架拓扑（实验 15），返回副本列表时已按拓扑权重排序。
客户端只管按序尝试——拓扑知识集中在服务端，客户端保持无知即简单。

**Q：块挂了副本但 NameNode 没及时知道，会读到坏数据吗？**
HDFS 块带校验和（CRC32C），DataNode 读时校验，坏副本直接弃用换下一个
——校验和让"就近"不会变成"将错就错"（mini-store 06 的 scrub 主题）。

**Q：与本系列 mini-store 的对应？**
本实验 = mini-store 17（流水线写）+ 18（智能读路径）的 Python 教学
合订本；mini-store 加上了真实 TCP、fencing 与基准数字。

## 8. 总结

HDFS 的读写流程没有单点魔法，只有三个零件的精密编排：**NameNode 登记名字、
流水线安放副本、距离排序指引读取**。350B 的写入走完了 PB 级集群的全部
语义，这就是"微缩模型"的意义。

下一篇 [26_crush](../26_crush/README.md)：换一个流派——不用 NameNode 记
位置，让每个节点自己算：Ceph 的 CRUSH 数据分布。
