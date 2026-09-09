# 11 · 元数据模型：bucket → object → chunk

> 从这篇起进入第三阶段：元数据。前两个阶段的数据面已经能扛住磁盘坏、节点挂，
> 但"哪个对象由哪些分片组成、放在哪"这件事，还散落在各 ChunkServer 的本地环视图
> 里。元数据是分布式存储的权威账本——它必须先做到自己**重启不丢**，才配回答
> 别人"数据在哪"。

## 1. 为什么需要它

对象存储的写从来不是"一个字节落一个位置"，而是一条流水线：对象切成分片 →
分片落到不同节点 → 全部落稳 → 元数据记下"对象 X = 分片 [a, b, c]" → 对象
可见。这个"记一笔"就是元数据的职责，它决定了：

- **对象可见性**：分片写完 99% 也不可见——元数据没提交就是没写完；
- **崩溃语义**：写分片成功但元数据没记 → 孤儿分片（ORPHAN，等 GC）；
- **权威性**：将来谁来解决"两个节点对拓扑意见不一"？必须有一个经共识复制
  的账本（实验 12 起）。

> 验收：建桶/放对象/查映射/删对象全流程；元数据重启后模型完整恢复。

## 2. 总览：命令、模型与状态机

![元数据模型](images/meta_model.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/11_meta_model/images/meta_model.html)
> （或本地打开 [`images/meta_model.html`](images/meta_model.html)）。

一句话心智模型：**所有变更是一条命令，ApplyCommand 是唯一状态转移函数；
命令日志存哪里（WAL 或 Raft），模型一概不关心。**

## 3. 快速开始

```bash
./meta.sh                 # 三组验收：CRUD+状态机 / 重启恢复 / 坏日志拒启
```

真实输出（三组全 PASS）：

```
=====> [verify] 重启恢复：100 个对象 + 墓碑 + 版本计数器，重启后逐一比对
--- PASS: TestRestartRecovery

=====> [verify] 带病日志拒启：帧完好但 op 非法时，宁可拒绝启动
    meta_test.go:124: 带病日志被拦下: meta: 命令解析失败: invalid character ...
--- PASS: TestCorruptLogFails
```

## 4. 核心概念

### 命令日志 = 唯一事实，模型 = 重放的产物

所有变更表达为 `Command`（create_bucket / put_object / delete_object /
commit_chunk），`Model.ApplyCommand` 是**唯一**的状态转移函数。持久化 = 把
命令追加进日志；恢复 = 重放全部命令。这个设计直接为 Raft 铺路：实验 12 只把
"日志载体"从本地 WAL 换成 Raft 日志，模型与命令语义一行不改——这就是
"为共识而设计"的形状。

### chunk 状态机

```
WRITING ──commit_chunk──→ COMMITTED
   │                         │
   └──中断/超时──→ ORPHAN ←──对象删除──┘
```

- WRITING：分片在途，对象不可见——客户端看到的一定是完整对象；
- COMMITTED：对象元数据已引用，正式生效；
- ORPHAN：没有对象引用的分片。两个来源：写一半的崩溃残留、删除后的旧版本
  ——它们是实验 24 GC 的清扫对象。

### 版本号与墓碑

对象版本 = 每对象计数器 +1（覆盖写单调递增）；删除 = 墓碑（Deleted 标记 +
新版本），分片转 ORPHAN。与实验 03/08 一脉相承：**删除是一个必须持久化、
必须参与复制的事件**，不是"把条目抹掉"。

### 带病日志宁可拒启

帧层（WAL CRC）好的、命令语义坏的日志（比如手工篡改），重放会失败——
此时 Store 拒绝启动而不是跳过坏命令。元数据是权威：**带病启动 = 全系统
在错误的拓扑上继续写**，比拒绝服务危险得多。

## 5. 关键代码

```go
// 唯一状态转移函数（节选）：put_object 分配 chunk id 与版本
case "put_object":
    uk := objKey(c.Bucket, c.Key)
    version := m.objVer[uk] + 1              // 版本 = 计数器+1（确定性！）
    for _, cs := range c.ChunkSizes {
        m.seq++
        id := fmt.Sprintf("chunk-%08d", m.seq)
        m.chunks[id] = &Chunk{ID: id, State: StateWriting, ...}
    }
    m.objects[uk] = &Object{..., Chunks: refs}

// Store：先落日志，成功才改内存——顺序不能反
payload, _ := json.Marshal(c)
s.wal.Append(payload); s.wal.Sync()
return s.model.ApplyCommand(c)
```

坑清单：

- **确定性是 Raft 的入场券**：版本号、chunk id 都从模型内部的计数器派生，
  不用随机数、不用时钟——三节点重放同一命令序列必须得到同一模型（实验 12）；
- 重放失败的命令不能"跳过"：跳过 = 模型偏离日志，之后每条写都在加深裂缝；
- ChunkSizes 切分是元数据决定的（当前按 8MB 演示），数据面照单执行——
  "谁决定切分"是元数据权威性的一部分。

## 6. 文件结构

```
labs/11_meta_model/
├── README.md              # 本文档
├── meta.sh                # 主演示脚本：三组验收
└── images/                # meta_model 三件套

mini-store/internal/meta/model.go   # Model：ApplyCommand 唯一转移函数 + 状态机
mini-store/internal/meta/store.go   # Store：Model + WAL 命令日志（项目 11 持久化）
```

## 7. 深入要点

**Q：为什么元数据要"命令日志 + 确定性重放"，而不是直接持久化表结构？**
命令日志天然适配复制（Raft 的日志就是命令日志）、崩溃恢复（重放）与审计
（每笔变更有据可查）。直接存表需要额外的 WAL 来保证表自身的一致性——
绕一圈还是日志，且失去了"日志即 Raft 输入"的复用。

**Q：ORPHAN 分片怎么产生的，怎么处理？**
两个来源：put_object 已记日志但部分分片没落盘的崩溃残留；对象删除后引用
解除的旧分片。处理：GC 周期比对"元数据引用的分片"与"节点实际存储的分片"，
差集即孤儿，宽限期后物理删除（实验 24）。

**Q：元数据挂了会怎样？**
单机版（本实验）：不可用，但**已有对象的读不受影响**——数据面拿着自己的
副本继续服务。这就是控制面/数据面分离的意义。元数据自身的高可用在实验 12
用 Raft 解决。

**Q：为什么不把对象数据也放进元数据？**
规模与更新频率差几个数量级：元数据是小而热的状态（适合共识复制），对象
数据是大而冷的字节流（走数据面直传）。GFS/MinIO/Ceph 全部是这个二分。

## 8. 总结

权威账本立起来了：命令进、状态出、日志保平安，chunk 状态机把"写一半"清晰
地表达成 WRITING/ORPHAN。但它还是单机的——账本自己挂了就全停。下一篇
[12_raft_cluster](../12_raft_cluster/README.md)：把命令日志搬上 Raft，
让三个元数据节点对每一笔账达成一致。
