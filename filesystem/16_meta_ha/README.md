# 16 · 元数据高可用：租约、接管与 Fencing

> 数据有三副本了（实验 15），可"数据在哪"这件事本身存在一个地方——元数据
> 服务。它挂了，整个集群失忆。主备 + 租约 + epoch fencing 是最小可用方案：
> 本实验用真线程 + 真时钟跑一次**杀主演练**——RTO 272ms，旧主复活写被
> 物理拒绝，脑裂没有发生。

## 1. 为什么需要它

元数据（挂载表、块位置、文件树）是集群的单点大脑。主备复制解决了"备份数
据"，但没回答三个致命问题：**主真的死了吗？谁说了算？旧主复活怎么办？**

- 租约（lease）回答第一个：主必须在 TTL 内续约，续不上就默认已死——
  用"沉默"代替"讣告"，避免心跳误报的拉扯；
- epoch 回答第二个：每次接管 epoch+1，**数字最大者为主**，无需投票仲裁；
- fencing 回答第三个：写请求必须携带当前 epoch，旧纪元的写被物理拒绝——
  旧主哪怕还活着，也只能眼睁睁看着自己被拒。

这套三件套是 Chubby/HDFS NameNode/ZooKeeper 时代流传下来的经典，也是
Raft（实验 18）"term + 状态机安全"思想的直系祖先。

## 2. 总览：核心机制一图看懂

![主备切换时序](images/failover.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/16_meta_ha/images/failover.html)
> （或本地打开 [`images/failover.html`](images/failover.html)）。

看图方法：正常期主节点每 80ms 同步状态并续约（TTL 300ms）；心跳消失后
备节点等到**租约自然过期**才接管（epoch 1→2）；客户端改投新主，旧主
带着 epoch=1 复活写——被拒。全程没有一秒出现"双主都接受写"。

一句话心智模型：**租约定生死，epoch 定主次，fencing 定对错。**

## 3. 快速开始

```bash
./meta_ha.sh              # 一条龙：apply(杀主演练) -> observe(出图) -> verify(断言) -> clean
./meta_ha.sh verify       # 只跑断言：接管 / RTO / fencing / 状态延续
```

apply 的真实输出（lease=300ms / heartbeat=80ms / check=30ms）：

```
[正常] 客户端写 ns:/s3 -> True（epoch=1）
[崩溃] 杀掉主节点 -> 备节点接管，RTO=272ms，epoch 1 -> 2
[接管] 新主写 ns:/s3 -> True（epoch=2）
[fencing] 旧主带旧 epoch 复活写 -> 接受=False，状态仍是 'bucket-a-v2'
```

verify 步骤的真实输出：

```
[PASS] 正常写: 持租约的主节点接受当前 epoch 的写
[PASS] 接管: 备节点 epoch 1 -> 2 后上位
[PASS] RTO: 233ms，与租约 TTL(300ms) 同量级
[PASS] fencing: 旧 epoch 写被拒、新 epoch 写生效，状态不回退
[PASS] 状态延续: 同步过的状态在接管者手中可继续服务
5/5 断言通过 —— 租约定生死，epoch 定主次，fencing 定对错
```

observe 产出图（`output/viz_takeover.png`）：绿区 = 主节点健康续约期，
红区 = 崩溃后；蓝色竖线标出接管时刻，RTO 直接标在图上。

## 4. 核心概念

### 租约：用沉默判定死亡

主每 80ms 续约一次（TTL 300ms）；备节点只做一件事——**盯租约是否过期**。
过期即判定死亡并接管。租约的好处是判定权集中在时间上，不需要"各节点
投票谁死了"（那是一致性协议要解决的问题，实验 18 的 Raft 用多数派把它
做严）。

### epoch：单调递增的纪元

接管即 `epoch += 1`。epoch 是全集群的**逻辑时钟**：任何写请求必须携带它，
服务端只认当前值。这把"谁是主"从身份问题降维成数字比较问题。

### Fencing：旧纪元的写物理拒绝

"旧主复活"不是假设——GC 暂停、网络分区都可能让旧主以为自己还活着。
fencing token（这里就是 epoch）保证旧主的每个写请求都被 **服务端** 拒绝，
不依赖旧主自觉。验证方法：verify 第 3 条让"旧主"带旧 epoch 写，断言
被拒且状态不回退。

### RTO 与租约时长的绑定

RTO ≈ TTL（过期等待）+ 检查周期。TTL 短 → 切换快，但误报多（GC 停顿
200ms 就会被误杀）；TTL 长 → 稳，但故障感知慢。**300ms 是教学值**，
生产在秒级并配 Raft 多数派仲裁。

## 5. 关键代码

```python
def _backup_loop(self):
    while not self.stop_flag:
        with self.cluster.lock:
            if time.monotonic() > self.cluster.lease_until:   # 租约过期
                self.cluster.epoch += 1        # 新纪元
                self.role = "primary"          # 我上位
                return
        time.sleep(CHECK)

def client_write(self, key, value, epoch):
    with self.cluster.lock:
        if epoch != self.cluster.epoch:        # fencing：旧纪元一律拒绝
            self.rejected_stale += 1
            return False
        self.state[key] = value
        return True
```

坑清单：

- 备节点的接管条件只看**租约过期**，不要再看"主节点活着吗"的标志位——
  标志位本身会失真（本实验初版就踩了：接管条件里多了 `primary_alive`，
  导致永远不会接管）；
- 状态同步必须在接管前完成，否则接管者带着旧数据上位——真实系统用
  Raft 日志（实验 18）保证"只有数据最新的人能当选"；
- `time.monotonic()` 而不是 `time.time()`——墙钟会被 NTP 调整，租约会
  平白过期或永不过期。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                        # 本文档
├── meta_ha.sh                       # 主演示脚本：apply/observe/verify/clean
├── meta_ha.py                       # 核心：Cluster/MetaNode（真线程 + 租约）
├── viz.py                           # 独立可视化：接管时间线
├── images/
│   ├── failover.sequence.json       # 图源（Typed JSON IR）
│   ├── failover.html                # 交互版时序图
│   └── failover.svg                 # 双主题矢量版（README 内嵌）
└── output/
    └── viz_takeover.png             # observe：接管时间线
```

## 7. 深入要点

**Q：为什么备节点不能在"心跳消失"时就接管，非要等租约过期？**
心跳可能因 GC 停顿、网络抖动暂时消失，主节点其实活着。租约是**主节点
自己承诺的服务期**——在期内备不接管（主可以安心服务），过期后备才上位。
这就是租约比"心跳超时"更精确的原因：它是授予与到期的契约，不是观测。

**Q：脑裂到底防的是什么？**
旧主与新主同时接受写 → 同一个 key 两个值 → 数据损坏且不可逆。fencing
把裁决放在**每一次写**上：接受谁的写由当前 epoch 决定，与谁的"自我认知"
无关。

**Q：这套三件套和 Raft 什么关系？**
Raft 把"谁是主、状态是什么"两件事合成一个**多数派日志**：选举即接管
（term 就是 epoch），日志复制即状态同步，commit index 即租约的安全版。
本实验的方案在"双节点"上有天然的分裂风险（网络分区时各说各话），
Raft 用多数派封死了这条路——下一实验见。

**Q：客户端怎么知道该找谁？**
注册中心/配置中心推送当前主（epoch 变更即广播）。客户端写携带 epoch，
遇到拒绝就回去刷新路由——fencing 天然兼容客户端缓存陈旧。

**Q：RTO 272ms 在生产够吗？**
元数据切换 300ms 很好，但状态恢复（加载全量元数据）可能要秒级到分钟级。
HDFS NameNode 的 HA 靠共享 JournalNode 集合 + 状态机热备，把"数据恢复"
压缩到"重放最后几条日志"。

## 8. 总结

本实验把元数据 HA 拆成三个正交机制：**租约判定死亡、epoch 标定纪元、
fencing 拒绝过去**。真机演练里 RTO 272ms、旧主写被拒——脑裂从"传说中的
灾难"变成"断言覆盖的用例"。

下一篇 [17_rw_pipeline](../17_rw_pipeline/README.md)：元数据说"这三个节点
存这份块"——数据怎么真正写过去？GFS 式流水线写与最近副本读。
