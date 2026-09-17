# 17 · 读写流水线：字节只在客户端上行跑一遍

> 三个副本等着一份数据，客户端怎么送？最直觉的"分别发三份"有一个隐藏瓶颈：
> **客户端上行链路把同样字节搬运了三遍**。GFS 的答案是流水线：客户端只发给
> 第一台 DataNode，DataNode 边收边转发——上行链路只跑一遍数据。本实验用
> 带宽模型实测：64MB×3 副本，流水线 9.6s vs 星型 16s，加速 1.67x。

## 1. 为什么需要它

集群里最稀缺的带宽往往不在骨干网，而在**客户端的上行链路**（接入层最细）。
三副本写入若是星型（客户端各自发三份），接入链路立刻成为木桶短板；流水线
把转发职责下放给 DataNode 之间的宽链路，客户端的负担从 3 份降到 1 份。
读路径同理反着来：NameNode 按距离排序副本列表，客户端**就近读**，把跨机架
带宽留给写。

这两个选择（流水线写 + 就近读）是 GFS 论文贡献的工程骨架，HDFS 原样继承，
mini-store 的 17/18 实验在 Go 里重写过一遍。本实验用纯带宽模型把它拆开量。

## 2. 总览：核心机制一图看懂

![流水线写时序](images/pipeline.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/17_rw_pipeline/images/pipeline.html)
> （或本地打开 [`images/pipeline.html`](images/pipeline.html)）。

看图方法：客户端把 64MB 推给 dn-a1（上行 5.33s，**这是字节唯一一次过上行
链路**），a1 边收边转发给 b1（2.13s），b1 再给 c1（2.13s）；ack 沿链逆向
回传，客户端在 9.6s 时收到"三副本全部确认"。

一句话心智模型：**写是接力赛（每棒只跑一次），不是折返跑（每份都回起点）。**

## 3. 快速开始

```bash
./rw_pipeline.sh              # 一条龙：apply(对照实验) -> observe(出图) -> verify(断言) -> clean
./rw_pipeline.sh verify       # 只跑断言：时延构成 / 加速比 / 读局部性
```

apply 的真实输出（64MB × 3 副本，带宽模型）：

```
拓扑: client 上行 12MB/s | dn-a1(54, 同机架) dn-b1(30) dn-c1(30) MB/s

[写] 流水线   client->dn-a1 -> dn-a1->dn-b1 -> dn-b1->dn-c1:  9.60s
[写] 星型串行 (上行跑 3 遍数据):   16.00s
[写] 星型并发 (上行被 3 份均分):   16.00s
[结论] 流水线 vs 星型: 1.67x —— 客户端上行只跑 1 遍数据

[读] 最近副本 dn-a1: 1.19s | 最远 dn-c1: 2.13s （最近副本快 1.8x）
```

注意星型"串行 vs 并发"时间相同——上行链路已饱和时，并发只是把同样的
字节挤在同样的管道里。**瓶颈在链路容量时，并发救不了你；只有换路径
（流水线）才行。**

verify 步骤的真实输出：

```
[PASS] 流水线时延: 上行 1 遍 + 两跳内部链路 = 9.60s
[PASS] 星型对比: 串行 16.00s / 并发 16.00s vs 流水线 9.60s
[PASS] 加速比: 1.67x >= 1.5x
[PASS] 读局部性: dn-a1 64MB/54MB/s=1.19s vs dn-c1 2.13s
4/4 断言通过 —— 写重叠等待，读就近取数
```

observe 产出图（`output/viz_pipeline.png`）：左图是流水线各跳的 Gantt
（62KB 逐段推进），右图是三种写模式的总时长对比。

## 4. 核心概念

### 流水线：转发职责下沉

客户端只对第一跳负责；之后每个 DataNode **边收边发**（GFS 用 64KB chunk
流水，收到一块立刻转出去）。上行链路的占用从 3×64MB 降到 64MB，剩下的
搬运交给 DataNode 之间通常更宽的交换链路。

### 就近读：距离是一等元数据

NameNode 返回的副本列表带机架/交换机距离信息，客户端排序后从最近的副本
读。同机架读（54MB/s 链路）比跨机架（30MB/s）快 1.8 倍——机架感知放置
（实验 15）保证"最近的那份"总是存在。

### ack 沿链回传

只有整条链都确认，写才算成功——这保证了"确认即持久"（实验 01 的语义）
在多副本下依然成立：ack 回到客户端时，3 副本都已落盘。

易错点：流水线里任何一跳失败，整条链要重建（GFS 会从副本集合里剔除坏
节点重试）——流水线优化的是带宽，不是容错；容错靠副本与重试。

## 5. 关键代码

```python
def pipeline_write(nodes, data_mb):
    t = transfer_mb_time(data_mb, CLIENT_UPLINK)  # 上行只此一遍
    prev = nodes[0].name
    for n in nodes[1:]:                            # 之后走内部宽链路
        t += transfer_mb_time(data_mb, n.link)
    return {"time": t}

def star_serial(nodes, data_mb):
    return {"time": 3 * transfer_mb_time(data_mb, CLIENT_UPLINK)}
```

坑清单：

- 时延模型要区分**链路带宽**（MB/s）与**传输时延**（ms 级 RTT）——本实验
  按带宽建模；小文件场景 RTT 主导，流水线的收益会缩水；
- "边收边转发"要求磁盘写与网络转发并行（GFS 用前台Replication+后台落盘），
  若先落盘再转发，每跳都要等一次磁盘；
- 逆序 ack 链让最后一台先确认、第一台最后确认——日志序与确认序一致，
  调试时别把 ack 时间戳当成写完成时间。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                           # 本文档
├── rw_pipeline.sh                      # 主演示脚本：apply/observe/verify/clean
├── rw_pipeline.py                      # 核心：三种写模式 + 读路径模型
├── viz.py                              # 独立可视化：Gantt + 模式对比
├── images/
│   ├── pipeline.sequence.json          # 图源（Typed JSON IR）
│   ├── pipeline.html                   # 交互版时序图
│   └── pipeline.svg                    # 双主题矢量版（README 内嵌）
└── output/
    └── viz_pipeline.png                # observe：Gantt 与对比图
```

## 7. 深入要点

**Q：为什么 GFS 用链式流水线而不是客户端并行三发？**
客户端上行是接入链路（最细）。并行三发把 3 份字节都压进这条链；流水线
只在它上面放 1 份，其余字节走数据中心内部链路。带宽是守恒的，但**消耗
哪条链路**是可以设计的。

**Q：流水线和 Raft 日志复制什么关系？**
Raft 的 leader→follower 日志复制就是流水线思想：leader 把 AppendEntries
批量推给 followers，不等单台确认再推下一条。mini-store 17 用 Go 实现了
同样的链，加速 3.98x——模型越大加速越明显。

**Q：就近读的"距离"怎么算？**
HDFS 维护拓扑权重：同进程 0、同机架 2、跨机架 4、跨数据中心 6。读时对
副本列表按权重排序。Kubernetes 的 topology spread labels 是同一思想在
容器编排的化身。

**Q：小文件多时流水线还有效吗？**
RTT 主导时收益骤降（每跳都要一次握手）。生产系统的对策是**打包**
（combine 小写成大块）+ 长连接——这也是 HDFS 要 block（128MB）而不是
按文件存的原因之一。

**Q：ack 链上最慢的节点会拖累整体吗？**
会——木桶效应。GFS 的对策是"成功写不需要全部副本"（宽松一致性），
HDFS/mini-store 则严格等全部 ack 但配合快速剔除坏节点。严格与宽松，
是一致性光谱上的两个锚点。

## 8. 总结

本实验把"三副本怎么写"拆成一条接力链：**客户端上行只跑一遍，内部宽链路
完成剩余搬运，ack 沿链回传**。读路径按距离排序就近取数。写与读的流量
从此各走各的最优路径。

下一篇 [18_raft](../18_raft/README.md)：副本多了、主备有了，但"谁来当主、
日志谁说了算"还需要一个真正的共识协议——Raft 选举与复制。
