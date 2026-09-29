# 23 · 真 TCP 分布式 KV：哈希决定归属，TCP 负责送达

> 把键值对（KV：像字典一样按键存取的数据）摊到多台机器上，马上出现两个
> 问题：每个键归哪台节点管，请求怎么送到那台节点。本实验在真实 TCP
> （传输控制协议：机器之间建立可靠字节流连接的网络协议）端口上跑三个
> KV 节点，客户端用一致性哈希（consistent hashing：把机器与键都哈希到
> 同一个环上、键顺时针找最近机器的分布方法）算出归属后**直连持有该键的
> 节点**完成 SET/GET。9 个键 6/3/0 的分片分布、其余节点 GET 全部 MISS
> （未命中）——分片不是概念，是能连上去摸到的现实。

> **诚实边界**：清单原文是 gRPC（Google 开源的远程调用框架）+ protobuf
> （配套的二进制序列化格式）。为保持系列零额外依赖，本实验用标准库
> `socket`（Python 的套接字模块，操作系统网络收发接口的封装）+ 行协议
> 实现（教学目标：路由与分片语义——完全一致）；gRPC 只是换了编解码与
> 传输层，路由逻辑一行不变。

## Background

单机时代，一台内存充足的服务器装一个字典（或一个 Redis 实例）就能服务
所有键值读写。数据量涨过单机内存与网卡的上限，就必须把数据拆到多台
机器——这一步叫分片（sharding：按规则把数据拆到多台机器存储）。

拆完立刻撞上两个问题：**这个键在哪台机器**（归属），请求**怎么送达**
那台机器（通信）。朴素做法是 `hash(key) % N`（N 为机器数）——哈希
（把任意输入映射成固定长度数字、同输入必得同输出的函数）值对机器数
取模：N 一变，几乎所有键都要搬家，扩容即停服。

主流解法是一致性哈希：机器与键放进同一个哈希环，键顺时针找最近的机器，
扩缩容只搬动相邻一小段（机制细节见
[14_consistent_hash](../14_consistent_hash/README.md)）。

本实验跨出下一步：把这套纸面规则放到真实 TCP 网络栈上，验证"归属"与
"送达"在真网络里依然成立。

## What

**定义**：分布式 KV 是一种按键存取、数据分散在多台机器上的存储服务：
写键时按路由规则找到 owner（环上持有该键的节点）写入，读键时同样直连
它取回，不同键互不干扰地散在各节点上。

路由规则本实验用一致性哈希：每台节点在 0~2⁶⁴ 的哈希环上挂 100 个
vnode（virtual node，虚拟节点：一台物理节点在环上放的多个分身）；键
哈希后顺时针遇到的第一个分身就是归属。分身越多，负载越接近均匀。

可以把一致性哈希想象成一圈顺时针排列的报亭：每个键按地址顺时针走到
最近的报亭取报。但和报亭不同的是，新报亭开张只接管身后一小段地址的
键，其余键纹丝不动——这正是取模方案做不到的。

![客户端路由](images/routing.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/23_dist_kv/images/routing.html)
> （或本地打开 [`images/routing.html`](images/routing.html)）。

看图方法：客户端持有环（3 节点 × 100 vnode），`hash(key)` 二分查找得到
owner，TCP 直连该节点的端口发送行协议（一行一条文本命令、以换行符定界）
命令。**请求只发给 owner 一台**——没有广播，没有中间层。

一句话心智模型：**哈希决定归属，TCP 负责送达——客户端就是路由器。**

## When to Use

三个真实场景：

- **会话/购物车这类海量小对象**：按键点查、单键不大，分片 KV 是标准
  归宿
- **缓存集群**：memcached 集群靠客户端一致性哈希分片，是本实验结构的
  鼻祖；Codis/Twemproxy（Redis 的代理分片中间件）则是代理路由代表
- **写入量要水平扩容**：加机器即扩容，键的迁移范围与环上分身数量成正比

何时不适用：数据单机装得下，直接单实例部署，省掉网络往返与故障面；
要按键以外的查询或范围扫描，KV 模型帮不上忙（它只有按键点查），选
关系数据库或搜索引擎。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 单机 KV | 无分片、无网络往返 | 数据单机装得下 |
| 客户端路由（Dynamo 风格：Amazon 去中心化 KV） | 客户端算 owner 直连，少一跳；客户端逻辑重 | 客户端可控、追求低延迟 |
| 代理路由（Codis/Twemproxy 风格） | 客户端简单；代理层是流量单点 | 多语言客户端、要集中管控 |
| 服务端分片（Redis Cluster） | 节点自治，哈希槽（slot：服务端分配的数据桶）管理 | 用官方生态、要自动故障转移 |

## Quick Start

前置：Python ≥ 3.12，本实验只用标准库、无第三方依赖。apply 会在本机
监听 3 个真实 TCP 端口（见输出中的 7301~7303），端口被占用时需先释放。

```bash
./dist_kv.sh              # 一条龙：apply(演示) -> observe(出图) -> verify(断言) -> clean
./dist_kv.sh verify       # 只跑断言：路由确定性 / 数据落点 / 读回一致
```

apply 的真实输出：

```
三节点 KV 已就绪: {'node-0': 7301, 'node-1': 7302, 'node-2': 7303}
[路由验证] 9 个 key 的归属：
  user:0     -> node-0      user:1     -> node-2      user:2     -> node-0
[分片分布] {'node-0': 6, 'node-2': 3, 'node-1': 0}
[读回一致] 9 读 0 失配（0 = 全部命中正确节点）
[STATS] NODE node-0 KEYS 6 WRITES 6
[STATS] NODE node-1 KEYS 0 WRITES 0
```

键的归属由哈希决定，每次运行一致。6/3/0 的分布是**小样本噪声**——
9 个键太少；verify 用 50 键、observe 用 300 键，分布立即趋向均匀
（见 output 图）。

键少时的倾斜正是 vnode 存在的理由，展开见
[14_consistent_hash](../14_consistent_hash/README.md)。

verify 步骤的真实输出：

```
[PASS] 路由确定性: fixed-key 稳定归属 kv-1
[PASS] 数据落点: kv-0 有值，其余节点全部 MISS——真分片
[PASS] 读回一致: 50 键经 TCP 写入后逐键读回一致
[PASS] 行协议: 非法命令返回 ERR 而非崩溃
4/4 断言通过 —— 哈希决定归属，TCP 负责送达
```

observe 产出图（`output/viz_distkv.png`）：左图 300 键在 3 节点的分片
柱状图（红虚线 = 理想值），右图客户端路由示意。

## How It Works

### 客户端就是路由器

路由逻辑全部在客户端（`dist_kv.py`）：

```python
class Client:
    def owner(self, key: str) -> str:
        h = _hash(key)
        i = bisect.bisect_right(self.keys, h) % len(self.ring)
        return self.ring[i][1]           # 与一致性哈希环实现逐行相同

    def call(self, node: str, line: str) -> str:
        with socket.create_connection((HOST, self.nodes[node]),
                                      timeout=2) as s:
            s.sendall((line + "\n").encode())
            return s.recv(1024).decode().strip()

    def set(self, key, value):
        return self.call(self.owner(key), f"SET {key} {value}")
```

为什么这样写：`bisect_right`（标准库二分查找）在有序分身哈希列表里找到
第一个大于键哈希的位置，`% len` 处理回绕——这正是"顺时针第一个分身"
的数组实现，单次查找 O(log n)。

你在 apply 输出里看到的 `[路由验证]`、`[分片分布]` 就来自 `owner()` 的
纯计算；`[读回一致]` 则是每条 `set()`/`get()` 都真实走了一遍
`call()` 的 TCP 往返后的对账结果。

### 行协议：最小可用的 RPC

`SET k v\n` 进、`OK\n` 出——一行一个命令，`\n` 定界。Redis 的 RESP
协议、memcached 的文本协议本质相同：**协议越简单，排错越容易**（telnet
就能调试）。gRPC/protobuf 换来类型安全与多路复用（一条连接上并行跑多个
请求），代价是离开调试器就没法手写报文。

### 数据落点可验证

GET 打到非 owner 节点必须 MISS——这是"真分片"的试金石。verify 第 2 条
正是这么断言的：同一个键，owner 有值、其余全空。若某天有人把路由改成
广播，这条断言第一个报警。

### 一次往返的生命周期

`socket.create_connection` 完成 TCP 握手（建立连接的三步确认），
`sendall` 把命令写入字节流，`recv` 读回响应，`with` 退出时关闭连接。
verify 的"50 键经 TCP 写入"就是 50 次这样的完整往返。

## Pitfalls & Q&A

踩坑清单：

- **单帧 `recv(1024)` 假设"一次收到完整响应"**——生产实现要循环读到
  定界符：TCP 是字节流不是消息流，粘包（多条响应粘在一次读取里）与
  半包（响应只到一半）是常态
- **`SO_REUSEADDR` 只为快速重启**（允许绑定刚关闭的端口）；真实服务要
  处理 TIME_WAIT（连接关闭后端口进入的等待回收状态）堆积
- **节点线程是 daemon**（随主进程退出被强杀的后台线程），且**没有持久化**
  ：重启后数据清零。持久化功课见 mini-store 的 WAL（预写日志：先记日志
  再改数据）实验
  [02_wal](../../mini-store/labs/02_wal/README.md)；此处刻意留白。

深入问答：

**Q：为什么不真的用 gRPC？**
教学聚焦路由与分片语义。gRPC（Google 开源的 RPC 框架：像调本地函数一样
调远程服务）要 protoc 编译、stub（按接口定义自动生成的客户端调用代码）
与环境依赖，把看点淹没在工程噪音里。

课后作业：把行协议换成 proto 文件——`owner()` 一行不用改。

**Q：一个节点挂了，客户端会怎样？**
`owner()` 照旧路由到它，TCP 连接超时——本实验没有故障转移。加一条
"环上顺时针找下一节点接管"，就是 Dynamo 的 sloppy quorum（故障时允许
相邻节点暂代接收的降级仲裁）入门款。

带 Raft（多数节点投票达成一致的共识算法）的完整版，见
[mini-store 13](../../mini-store/labs/13_failover_drill/README.md)。

**Q：怎么扩到第 4 个节点？**
客户端环里加一组 vnode 即可——一致性哈希实测只迁约 25% 的键（见
[14_consistent_hash](../14_consistent_hash/README.md)）。

但已存数据要真的搬家，谁来搬？这是再平衡器（rebalancer：把数据迁到
新归属节点的组件）的活，见
[mini-store 23](../../mini-store/labs/23_rebalance/README.md)。

**Q：GET 直连 owner，那"读多写少"的热点 key 呢？**
owner 成为热点。分片摊平写入，不解决读取热点。

对策：副本 + 就近读（见
[15_replica_placement](../15_replica_placement/README.md)）、或客户端
缓存（见 [24_cache_dfs](../24_cache_dfs/README.md)）。

**Q：为什么节点要响应 STATS 命令？**
可观测性（系统自报运行状态的能力）从第一天生：节点能自报键数与写入数，
verify 才能断言"数据真的只落在 owner"——可验证性是分布式系统的呼吸。
