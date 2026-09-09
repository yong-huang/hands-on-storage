# 16 · 心跳与成员视图：谁还活着

> 实验 15 的节点注册是一次性的：注册了就永远"在环上"。真实集群里节点会死、
> 会重启、会网络分区——成员视图必须是**活**的。机制是分布式系统最古老的心跳：
> 节点周期性说"我还在"，元数据超时没听到就把它摘掉。关键不在机制本身，而在
> **容忍度**：一次心跳失败只是抖动，连续超时才是死亡。

## 1. 为什么需要它

放置决策的前提是"知道哪些节点可用"。错误地把活节点当死（误判）会造成数据
无谓迁移；把死节点当活（漏判）会让写请求持续打到黑洞上。心跳机制的全部
艺术在于区分这两种错误——而判定规则要简单到可以测试：

> 注册（State=Up）→ 周期心跳续命 → 超过 HeartbeatTimeout 没心跳 → Down。
> Down 的节点重新注册即复活（重启场景）。

> 验收：3 个 ChunkServer 注册后元数据可见；kill 一个后 10s 内视图标记 Down。

## 2. 总览：心跳、软状态与复活

![心跳与成员视图](images/heartbeat_view.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/16_heartbeat/images/heartbeat_view.html)
> （或本地打开 [`images/heartbeat_view.html`](images/heartbeat_view.html)）。

一句话心智模型：**成员表是软状态，心跳是续命，超时是死亡，重注册是复活。**

## 3. 快速开始

```bash
./heartbeat.sh            # 三组验收：超时摘除 / 重启复活 / 真实 HTTP 心跳循环
```

真实输出（HTTP 心跳循环组）：Agent 以 300ms 间隔经真实 HTTP 上报，停跳后
3.5s 内被标记 Down：

```
=====> [verify] 真实 HTTP 心跳循环：Agent 周期上报 → 停跳 → 摘除
--- PASS: TestAgentHeartbeatOverHTTP
```

## 4. 核心概念

### 成员表是软状态

注册表**不进 Raft 日志、不持久化**：节点重启后重新注册即重建。这与实验 11
的对象映射（必须 Raft 持久）形成鲜明对比——"心跳消失 = 暂时失联"是一个
随时会被推翻的判断，为它付出共识的成本不值。GFS master 同样把 chunkserver
表放在内存，靠重启后的重新注册恢复。

### 心跳携带的不只是"我活着"

每次心跳附带磁盘用量与条目数（bitcask 的 Stats）——元数据顺手攒下全集群
的容量视图，实验 23 的再平衡和实验 27 的 dashboard 都吃这份数据。心跳是
免费的传播通道，别浪费。

### 抖动容忍：一次失败不是死亡

判定规则是"**连续**超时"而不是"一次超时"：网络瞬断、GC 停顿（10ms~几秒）
都会丢一两个心跳。测试里注入停跳后，节点在 timeout 边界才被摘除，期间的
 Members() 调用显示的仍是 Up。生产系统还会加 Suspect 中间态（实验 21），
进一步降低误判率。

### 身份校验：没注册过的心跳是非法的

未注册节点的心跳直接报错——否则任何一个能连上元数据的进程都能冒名污染
成员视图。心跳的凭证 = 注册时分配的身份。

## 5. 关键代码

```go
// Sweep：超时摘除（元数据周期调用）
for _, n := range r.nodes {
    if n.State == StateUp && now.Sub(n.LastSeen) > r.timeout {
        n.State, n.DownAt = StateDown, now
        downed = append(downed, n.ID)
    }
}

// Agent：失败不中断，下一轮重试（一次丢心跳 ≠ 死亡）
for {
    entries, bytes := cfg.Stat()
    post("/heartbeat", HeartbeatRequest{ID: cfg.ID, Entries: entries, Bytes: bytes})
    select {
    case <-t.C:
    case <-a.stop:
        return
    }
}
```

坑清单：

- 心跳间隔与超时的比例决定误判率：本实验 300ms 心跳 / 3s 超时（10 次容错）；
  生产通常 1s / 10s；
- Sweep 在读路径惰性触发 + 周期主动触发双保险，避免"没人问就永不摘除"；
- 并发安全：注册/心跳/视图三个入口都要加锁（-race 下测过）。

## 6. 文件结构

```
labs/16_heartbeat/
├── README.md              # 本文档
├── heartbeat.sh           # 主演示脚本：三组验收
└── images/                # heartbeat_view 三件套

mini-store/internal/cluster/cluster.go   # Registry：Register/Heartbeat/Sweep/Members
mini-store/internal/cluster/agent.go     # Agent 心跳代理 + HTTP 面
```

## 7. 深入要点

**Q：心跳间隔和超时怎么定？**
超时 = k × 间隔（k 通常 5~10），k 越大越容忍抖动但死亡检测越慢。RTO 预算
倒推：故障检测占恢复时间的大头，想要秒级恢复就得秒级检测，同时接受更高的
误判概率需要 Suspect 态缓冲。

**Q：为什么成员表不用 Raft 持久化，而对象映射要？**
成员状态是"随时可被推翻的观测"（节点重新注册就推翻它），持久化它毫无意义
还拖慢心跳路径；对象映射是不可逆的事实（丢了=数据丢失）。用持久性要求给
状态分类，是存储系统设计的基本功。

**Q：网络分区时两侧各看到什么？**
多数派侧：少数派节点心跳超时 → Down → 触发副本补齐；少数派侧：连不上
元数据 → 自己应该**主动降级**（停止服务写，租约过期，实验 14 的 fencing
兜住它的写）。两侧视图不一致没关系，写路径的多数派仲裁保证安全。

## 8. 总结

成员视图从静态配置变成活状态：注册、心跳、超时摘除、重注册复活。集群终于
能自己感知"谁在谁不在"——这是自愈系统（实验 22 补齐、23 再平衡）的输入源。
下一篇 [17_pipeline_write](../17_pipeline_write/README.md)：知道了放哪，
再看怎么写得快——GFS 式流水线写。
