# 23 · 真 TCP 分布式 KV：哈希决定归属，TCP 负责送达

> 实验 14 的一致性哈希一直是"纸面运算"——本实验给它插上真网络：三个 KV
> 节点监听真实 TCP 端口，客户端哈希寻址后**直连 owner 节点**完成 SET/GET。
> 9 个键 6/3/0 的分片分布、其余节点 GET 全部 MISS——分片不是概念，是
> `netstat` 能看见的现实。

> **诚实边界**：清单原文是 gRPC + protobuf。为保持系列零额外依赖，本实验
> 用标准库 `socket` + 行协议实现（教学目标：路由与分片语义——完全一致）；
> gRPC 只是换了编解码与传输层，路由逻辑一行不变。

## 1. 为什么需要它

前面所有分布式实验都在单进程里"模拟多节点"。本实验第一次把节点放到
**真实的 TCP 栈**上：三次握手、粘包边界、端口生命周期全部真实。跨过这一步，
"分布式"才从数据结构题变成网络程序——你会发现模拟器和真网络之间只差
一个 `socket`，而全部难点（路由、分片、协议）早已在前面练过。

## 2. 总览：核心机制一图看懂

![客户端路由](images/routing.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/23_dist_kv/images/routing.html)
> （或本地打开 [`images/routing.html`](images/routing.html)）。

看图方法：客户端持有环（3 节点 × 100 vnode），`hash(key)` 二分查找得到
owner，TCP 直连该节点的端口发送行协议命令。**请求只发给 owner 一台**——
没有广播，没有中间层。

一句话心智模型：**哈希决定归属，TCP 负责送达——客户端就是路由器。**

## 3. 快速开始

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

9 键的 6/3/0 分布是**小样本噪声**——verify 用 50 键、observe 用 300 键，
分布立即趋向均匀（见 output 图）。键少时的倾斜正是 vnode 存在的理由
（实验 14）。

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

## 4. 核心概念

### 行协议：最小可用的 RPC

`SET k v\n` 进、`OK\n` 出——一行一个命令，`\n` 定界。真实系统的 Redis
RESP、memcached 文本协议本质相同：**协议越简单，排错越容易**（telnet
就能调试）。gRPC/protobuf 换来的是类型安全与多路复用，代价是离开
调试器就没法手写报文。

### 数据落点可验证

`GET` 打到非 owner 节点必须 MISS——这是"真分片"的试金石。verify 第 2 条
正是这么断言的：同一个键，owner 有值、其余全空。若某天有人把路由改成
广播，这条断言第一个报警。

### 客户端路由 vs 代理路由

本实验路由在客户端（Dynamo 风格）；另一种是代理层路由（Codis/Twemproxy
风格）。前者少一跳、客户端复杂；后者客户端简单、代理是流量单点——
mini-store 的 S3 网关（实验 20）就是代理式。

## 5. 关键代码

```python
class Client:
    def owner(self, key: str) -> str:
        h = _hash(key)
        i = bisect.bisect_right(self.keys, h) % len(self.ring)
        return self.ring[i][1]           # 与实验 14 逐行相同

    def call(self, node: str, line: str) -> str:
        with socket.create_connection((HOST, self.nodes[node]),
                                      timeout=2) as s:
            s.sendall((line + "\n").encode())
            return s.recv(1024).decode().strip()

    def set(self, key, value):
        return self.call(self.owner(key), f"SET {key} {value}")
```

坑清单：

- 单帧 `recv(1024)` 假设"一次收到完整响应"——生产实现要循环读到定界符
  （TCP 是字节流不是消息流，粘包/半包是常态）；
- 演示节点的 `SO_REUSEADDR` 只为快速重启；真实服务要处理 TIME_WAIT 池；
- 节点线程是 daemon——进程退出即全灭，且**没有持久化**：重启后数据清零
  （持久化是 mini-store 01~04 的功课，这里刻意留白保持单点聚焦）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── dist_kv.sh                         # 主演示脚本：apply/observe/verify/clean
├── dist_kv.py                         # 核心：KVStore/serve/Client（真 TCP）
├── viz.py                             # 独立可视化：分片分布 + 路由示意
├── images/
│   ├── routing.architecture.json      # 图源（Typed JSON IR）
│   ├── routing.html                   # 交互版架构图
│   └── routing.svg                    # 双主题矢量版（README 内嵌）
└── output/
    └── viz_distkv.png                 # observe：分片与路由图
```

## 7. 深入要点

**Q：为什么不真的用 gRPC？**
教学聚焦路由与分片语义；gRPC 会引入 protoc 编译、stub 生成与环境依赖，
把"看点"淹没在工程噪音里。想练 gRPC，把这个实验的行协议换成 proto
文件是绝佳的课后作业——客户端的 `owner()` 一行都不用改。

**Q：一个节点挂了，客户端会怎样？**
`owner()` 照旧路由到它，TCP 连接超时——本实验没有故障转移。加一条
"环上顺时针找下一节点接管"就是 Dynamo 的 sloppy quorum 入门款
（mini-store 13 的 failover drill 是带 Raft 的完整版）。

**Q：怎么扩到第 4 个节点？**
客户端环里加一组 vnode 即可（实验 14 实测只迁 ~25% 的键）——但已存
数据要真的搬家，谁来搬？这就是再平衡器（mini-store 23）的活。

**Q：GET 直连 owner，那"读多写少"的热点 key 呢？**
owner 成为热点。对策：副本 + 就近读（实验 15/17）、或客户端缓存
（实验 24 的 Alluxio 模型）。分片解决写入摊平，不解决读取热点。

**Q：为什么响应里带 STATS 命令？**
可观测性从第一天生。节点能自报键数与写入数，verify 才能断言"数据真的
只落在 owner"——可验证性是分布式系统的呼吸。

## 8. 总结

本实验把模拟器换成真网络：**一致性哈希给地址，TCP 给腿，行协议给嘴**。
所有概念不变，但每条断言都跑过了真实的网络栈。

下一篇 [24_cache_dfs](../24_cache_dfs/README.md)：读取太慢？在数据源前面
加一层缓存——Alluxio 风格的 Master/Worker 缓存层。
