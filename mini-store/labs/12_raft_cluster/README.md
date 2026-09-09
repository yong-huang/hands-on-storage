# 12 · Raft 元数据集群：三本账，永远一致

> 实验 11 的账本是单机的：它挂了，全系统就没了权威。解法是把命令日志复制给
> 三个节点——用 Raft 保证"多数派确认才算写、任何节点重启不丢已确认账目、
> leader 挂了自动换人"。本实验用 hashicorp/raft 把项目 11 的模型嵌入真集群：
> **模型与命令语义一行不改，只换日志载体**——这是上一实验"为共识而设计"的兑现。

## 1. 为什么需要它

单点元数据的故障域 = 全系统。Raft 给出三条硬保证：

1. **写安全**：命令被复制到多数派（2/3）才提交返回——任何单节点死亡不丢
   已确认的变更；
2. **状态一致**：三个 FSM 按相同顺序应用相同命令，模型永远一致；
3. **自动 failover**：leader 挂，剩余节点秒级选出新 leader，无需人工。

> 验收：3 节点元数据集群——写经 leader 复制 majority 后返回；任一节点
> 重启数据不丢；kill leader 后新 leader 服写（RTO 实测）。

## 2. 总览：命令如何经 Raft 落进三个模型

![Raft 元数据集群](images/raft_cluster.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/12_raft_cluster/images/raft_cluster.html)
> （或本地打开 [`images/raft_cluster.html`](images/raft_cluster.html)）。

一句话心智模型：**Raft 日志 = 复制版的命令 WAL；FSM = 项目 11 的 Model；
提交 = 多数派落盘；读 = 查本地 FSM（不参与共识）。**

## 3. 快速开始

```bash
./raft.sh                 # 三组验收（真 TCP 三节点，进程内驱动）
./raft.sh verify          # 单独跑 failover 与 RTO
```

> 注：本实验测试不带 `-race`——raft-boltdb 依赖的 unsafe 指针与 race
> detector 的 checkptr 不兼容（依赖已知问题）。

真实输出（failover 组）：

```
=====> [verify] leader failover：kill leader → 新 leader 服写（RTO 实测）→ 旧数据不丢
    raftmeta_test.go:216: RTO = 702ms（新 leader: node1）
--- PASS: TestLeaderFailover
```

## 4. 核心概念

### FSM：把 Model 挂进 Raft

Raft 的 FSM 契约是三个方法：`Apply(log)`（按序执行命令）、`Snapshot()`
（全量导出）、`Restore(data)`（全量导入）。项目 11 的 Model 恰好就是这个
形状——`ApplyCommand` 即 Apply 的实现，Snapshot/Restore 就是模型的 JSON
序列化。**没有为 Raft 写第二套元数据逻辑。**

### 提交 ≠ 全员已应用

Apply 在**多数派持久化并提交**后返回，follower 的 FSM 应用是提交后的异步
通知——所以"leader 返回了"不等于"所有节点已看到"。测试用收敛轮询而非立即
断言，这正是工程里最常被误解的一点（读 follower 有毫秒级陈旧窗口）。

### 重启恢复：日志 + 快照

节点重启 = 重放本地 Raft 日志（bolt 持久化的）；日志太长时用快照截断
（FileSnapshotStore）。follower 重启后可能缺最后几条——leader 的
AppendEntries 会自动补齐（最终收敛）。多数派提交保证的是"已确认的条目
在多数派节点上持久存在"，而不是"每个节点实时全量"。

### 选举与 RTO

leader 挂 → 剩余节点在 ElectionTimeout 后发起投票 → 多数派同意 → 新 leader
服写。RTO ≈ 选举超时 + 少量往返。本集群把选举超时调到 500ms，实测 RTO
700ms~1.5s（生产默认配置约 2~4s——可用性与误选举率之间的权衡）。

## 5. 关键代码

```go
// FSM：Raft 日志 → 元数据命令 → 唯一转移函数
func (f *fsm) Apply(l *raft.Log) interface{} {
    var c meta.Command
    json.Unmarshal(l.Data, &c)
    res, err := f.model.ApplyCommand(c)   // 项目 11 的函数，一行未改
    if err != nil { return err }          // 命令级失败进提交历史
    return res
}

// 写：非 leader 明确拒绝，客户端重试到新 leader（实验 13 演练）
if n.raft.State() != raft.Leader {
    return meta.Result{}, fmt.Errorf("raftmeta: not leader")
}
f := n.raft.Apply(payload, timeout)       // 多数派确认后返回
```

坑清单：

- **确定性**：Model 里不能用随机数/时钟分配 id（三节点重放会分叉）——版本
  与 chunk id 全部从内部 seq 计数器派生；
- BootstrapCluster 只该在集群初始化时做；重启节点 bootstrap=false，从本地
  日志/快照恢复；
- 单成员集群（测试/演练）是合法的 Raft：多数派 = 它自己——别用它测"防脑裂"。

## 6. 文件结构

```
labs/12_raft_cluster/
├── README.md              # 本文档
├── raft.sh                # 主演示脚本：复制一致性 / 重启不丢 / failover
└── images/                # raft_cluster 三件套

mini-store/internal/raftmeta/raftmeta.go      # OpenNode/Apply/FSM/HTTP 面
mini-store/internal/raftmeta/raftmeta_test.go # 三节点真 TCP 集群测试
mini-store/cmd/raftmeta-node/main.go          # 单节点进程（实验 13 演练用）
```

## 7. 深入要点

**Q：Raft 提交后所有节点都应用了吗？读 follower 会不会读到旧的？**
提交=多数派持久化+leader 应用；follower 的应用是异步的，存在毫秒级窗口。
要么读容忍陈旧（元数据场景几乎总是可以），要么读前确认 follower 已追上
（ReadIndex/租约读）。

**Q：为什么元数据写要过 Raft，而对象数据不过？**
元数据小而每次变更都需要强一致（拓扑错乱=数据丢失）；对象数据大而天然
分片+冗余（副本/EC 各自解决一致与可靠）。这是 metadata/data plane 分离的
根本原因，GFS/Ceph/MinIO 皆然。

**Q：Raft 的 leader 挂了，写会怎样？**
不可用窗口 = 选举超时 + 提交往返（本实验实测 ~1s）。窗口内的写被拒绝或
超时——客户端带重试即可（下一实验专门演练并测量）。数据不丢：未复制的
命令不会被确认。

**Q：Snapshot/Restore 为什么要实现？**
Raft 日志无限增长会拖慢重启与复制；快照把"已压缩的前缀日志"替换为状态
全量。新成员/落后成员通过安装快照快速追平，而不是从头重放。

## 8. 总结

三个节点、一本账：命令经 Raft 复制、多数派确认、确定性应用，元数据从此
有了自己的高可用。leader 死了会自动换人——但换人要多久？窗口里客户端经历
什么？下一篇 [13_failover_drill](../13_failover_drill/README.md)：真机
kill -9 循环演练，把 RTO 变成一份实测报告。
