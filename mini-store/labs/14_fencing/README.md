# 14 · 租约与 Fencing：旧 leader 的写，物理上无效

> Failover 演练（13）有个隐藏假设：死掉的 leader 真的死了。现实更阴险——
> leader 只是**卡了一下**（GC 停顿 10 秒 / 网络分区 / 虚拟机挂起）：集群选出
> 新 leader，而旧 leader 恢复后**自以为**还在任，继续发写。两个 leader 并存，
> 这就是脑裂。解法是分布式系统最优雅的机制之一：**单调递增的 epoch
> （fencing token）**——写必须携带当前 epoch，状态机拒绝一切过期 token。

## 1. 为什么需要它

Raft 本身已经保护了日志一致性，但系统里不只有日志：旧 leader 还可能向
**数据面**（ChunkServer）发写——它手里的放置决策、它缓存的租约，都是
"过期权威"的产物。防线必须延伸到每一个执行写的人：

> 租约由元数据统一发放，每次发放 epoch +1；所有写命令携带 epoch；
> 状态机拒绝 epoch < 已见最大值的命令。

于是旧 leader 的写**不是被"发现后回滚"，而是物理上无法生效**——
执行方在收到的那一刻就把它扔了。

> 验收：构造分区——旧 leader 自以为在任，其写入被按 epoch 拒绝。

## 2. 总览：脑裂剧本与 epoch 防线

![租约与 Fencing](images/fencing_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/14_fencing/images/fencing_flow.html)
> （或本地打开 [`images/fencing_flow.html`](images/fencing_flow.html)）。

一句话心智模型：**租约管"谁在任"，epoch 管"命令的新旧"；拒绝在状态机里
发生，判定规则随命令日志复制到每个节点。**

## 3. 快速开始

```bash
./fencing.sh              # 租约生命周期 / 脑裂剧本 / 判定规则跨节点一致
```

脑裂剧本（TestFencingRejectsStaleEpoch）的三幕：

```
第一幕  A 拿到 epoch1，租约内写 from-a → 成功
第二幕  A 停顿（注入时钟前进）→ 租约过期 → B 拿到 epoch2 → 写 from-b → 成功
第三幕  A 恢复，携 epoch1 写 stale-write → ErrStaleEpoch，且模型里没有这条
```

第四组测试（TestEpochMonotonicViaRaft）再进一步：把同一命令日志重放到
两个独立模型，四条命令的成功/拒绝结论**逐条一致**——fencing 判定规则本身
是确定性的、可复制的，这正是它能随 Raft 日志部署到全集群的原因。

## 4. 核心概念

### 租约：带过期时间的任命令牌

Grant（有效期内的他人申请被拒）、Renew（持有者续期，epoch 不变）、过期
（不续即失效）。租约解决"**谁有权说自己是 leader**"：GC 停顿中的 A 无法
续租 → 它的在任状态自动失效 → 集群可以放心把租约发给 B。

### epoch：只增不减的全局计数

每次 Grant 产生更大的 epoch。写命令携带自己获得的 epoch；接收方（元数据
状态机、未来的 ChunkServer）维护"已见最大 epoch"，**更小的直接拒绝**。
妙处在于不对称：新 epoch 一出现，旧 epoch 立刻全局失效——不需要"通知
A 退位"，A 的下一笔写自己会撞墙。

### 判定规则随日志复制

epoch 校验写进了 `Model.ApplyCommand`（命令日志的一部分）。于是：
Raft 三节点重放同一日志 → epoch 状态一致 → fencing 判定全局一致。
**防线即数据，数据即复制**——不存在"某个节点忘了拒绝"的角落。

### Chubby/租约的通用性

这个模式无处不在：Chubby/ZooKeeper 会话租约、HDFS NameNode 的 generation
token、GFS chunk 版本号、Kafka controller epoch、Raft/Paxos 自己的 term——
全是"单调 token + 接收方拒绝旧 token"的变体。区别只在 token 的发放者与
粒度。

## 5. 关键代码

```go
// Model.ApplyCommand：fencing 检查在最前面（节选）
if c.Epoch > 0 {
    if c.Epoch < m.epoch {
        return Result{}, ErrStaleEpoch     // 旧 leader 的写在这里撞墙
    }
    m.epoch = c.Epoch                      // 采纳更大的 epoch
}

// Grant：每次发放 epoch 单调 +1（并发发放也不重复，见 TestLeaseConcurrentGrant）
l.next++
l.cur = Lease{Holder: holder, Epoch: l.next, Expires: l.now().Add(ttl)}
```

坑清单：

- epoch 检查必须**在状态机内**（随日志复制），不能只在发放方——发放方正是
  故障中的那个角色，它自己靠不住；
- "租约过期"依赖时钟，但 fencing 的**拒绝**不依赖：接收方只比较单调计数，
  时钟只影响续租的及时性。这是两套机制的分工；
- epoch 校验跳过 Epoch==0 的命令（旧命令/内部命令的兼容通道）——上线新
  协议时的灰度兼容手段，教学集群直接全体携带。

## 6. 文件结构

```
labs/14_fencing/
├── README.md              # 本文档
├── fencing.sh             # 主演示脚本：租约/脑裂剧本/跨节点判定一致
└── images/                # fencing_flow 三件套

mini-store/internal/meta/lease.go       # LeaseManager：Grant/Renew/Check
mini-store/internal/meta/model.go       # ApplyCommand 的 epoch fencing 检查
mini-store/internal/meta/fencing_test.go # 脑裂剧本 + 判定规则可复制性
```

## 7. 深入要点

**Q：Raft 已经选主了，为什么还需要租约和 fencing？**
选主解决"谁是新 leader"，fencing 解决"旧 leader 的在途写怎么办"。leader
更替有窗口（选举超时、网络延迟），窗口内旧 leader 的写若被数据面接受就是
脑裂。fencing token 把"多数派裁决"前移到每一个写请求上。

**Q：fencing token 为什么必须单调？**
token 的全部语义就是"比较大小定新旧"。允许回退（如重置的计数器）等于
给旧 leader 发新 token，防线自破。单调性通常由权威存储的原子自增保证
（meta.ApplyCommand 内部计数器 / etcd 的 revision / HDFS 的 generation stamp）。

**Q：时钟在租约机制里扮演什么角色？危险在哪？**
发放方用时钟计算过期（Grant 的 TTL），接收方**不用时钟**（只比 epoch）。
危险在于发放方的时钟跳变：TTL 算短了导致频繁换主，算长了延长故障窗口——
所以权威发放方的时钟要 NTP 级看护，而正确性绝不押在时钟上。

**Q：如果一个写同时带旧 epoch 和新数据呢？**
照样拒绝。fencing 不检查内容只检查凭证——旧凭证下的数据无论对错都不被
接受，因为"凭证过期"意味着发送者的视角已经落后于集群共识，它的"对"
无法被验证。

## 8. 总结

租约定义"谁在任"，epoch 给每条写盖上任期戳，状态机的单调检查让旧 leader
的写物理失效——脑裂从"灾难"降级为"几条被拒绝的请求"。至此元数据的三大件
齐了：模型（11）、共识（12）、failover 与防脑裂（13/14）。

下一篇 [15_meta_takeover](../15_meta_takeover/README.md)：⛓️ 集成点③——
让元数据真正接管主干：放置决策从客户端哈希环改为元数据下发，三层架构成形。
