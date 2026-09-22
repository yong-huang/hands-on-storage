# 26 · 同步复制协议模拟：全部 ack 才返回

> 实验 25 把空间预分配、预留做得妥妥帖帖——写不再中途失败，可这一切
> 只保了一台节点：盘一坏、机器一宕，预分配得再整齐也是整体消失。
> 可靠性必须跨机器：本实验实现 ReplicaGroup（1 primary + 2 replica）
> 同步复制——write() 等全部副本 ack 才返回；故障时 strict 拒写、
> degraded 多数派续写记降级窗口，恢复后 resync 差量补齐。

## 1. 为什么需要它

单机存储的所有精打细算（实验 01-25）都挡不住一个事实：**机器会挂**。
复制到多台是唯一出路，而复制协议的第一道分水岭是"什么时候向客户端说
写成功"：异步复制 primary 落盘就返回——快，但 primary 挂了可能丢已
确认的数据；同步复制等全部副本 ack——慢一点，但只要副本数够就不丢。
本实验把故障注入、降级、resync 补齐真实跑通，逻辑时钟模拟可复现。

## 2. 总览：核心机制一图看懂

![同步复制时序](images/replication_seq.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/26_sync_replication/images/replication_seq.html)
> （或本地打开 [`images/replication_seq.html`](images/replication_seq.html)）。

看图方法：跟着一次 write 走——client 发 `write(lba, data)`，primary
先写本地、再**并行**发给两个 replica，ack 全回到 primary 才向 client
返回；半路任何一条复制箭头断了，就走不到返回箭头。

一句话心智模型：**同步复制 = primary 写本地 + 并行发副本 + 全部 ack
才返回；少数派故障用降级窗口记账，恢复后 resync 还账。**

## 3. 快速开始

```bash
./sync_replication.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./sync_replication.sh verify       # 只跑断言：逐字节一致 / 读回相同 / 降级窗口 / resync / strict
./sync_replication.sh observe      # 只出图：复制时序甘特 + 副本状态时间线
```

apply 重演演示剧本：正常写 10 条 → 杀 replica1 → 降级写 5 条 →
resync → 全员对账（每次运行确定一致，节选）：

```
  write(lba=10) degraded=True，完成于 tick 44（仅 1 个 ack）
  三副本逐字节一致: True
  总写入 15 条 / 最终时钟 tick 65 / 降级窗口 [40, 60)
```

verify 步骤的真实输出：

```
[PASS] 同步复制: 正常写 10 条，primary/replica1/replica2 逐字节一致
[PASS] 读路径: 任一副本读回 lba=7 与 primary 完全相同
[PASS] 降级写: 2/3 多数派继续写 5 条且健康副本一致，降级窗口 [tick 40, ?) 已记录
[PASS] resync: 补齐 5 条差量，三副本重新逐字节一致
[PASS] strict: 副本 2/3 时 write(lba=99) 被拒，primary 不留脏数据
5/5 断言通过 —— 同步复制 = 全部 ack 才返回，降级与补齐都有账可查
```

observe 产出 `output/replica_timeline.png`（写请求分叉到两副本的 ack
时序甘特，红底=降级窗口）与 `output/replica_state.png`（状态条带）。

## 4. 核心概念

### 同步复制的写路径：全部 ack 才返回

```python
self.primary.write(lba, data)     # primary 先落本地
for r in targets:                 # 并行发给所有存活副本
    self._send("write", "primary", r.name, rec.write_id, lba, data)
self._drain_until(lambda r: len(r.acks) == len(targets))
rec.done_at = self.clock          # 全部 ack 到齐才打完成时间戳
```

写延迟 = 复制 2 tick + ack 2 tick = 4 tick/条——**写延迟由最慢的副本
决定**。易错点：本地写与发副本并行，别算成串行前置。

### 副本状态机：alive / syncing / failed

`alive --kill--> failed --revive--> syncing --resync--> alive`。注意
**revive 不直接回 alive**：上线时数据是旧的，补齐差量才配再收写。

### strict vs degraded vs resync

副本 3 → 2 时：**strict** 拒绝写（`rejected=True`，primary 不落脏数据），
CAP 里选一致性；**degraded** 判定 2/3 仍是多数派、继续写，但把降级窗口
`[start, end)` 记进账本——窗口内若再挂一台，已确认的写就可能丢。
恢复后的 **resync** 逐条对账 SHA-256 校验和、不一致就整块重抄（实验 28
的重建是同一思路）。

## 5. 关键代码

```python
def write(self, lba: int, data: bytes) -> WriteRecord:
    rec = WriteRecord(self._next_id, lba, issued_at=self.clock)
    targets = [r for r in self.replicas if r.state == ReplicaState.ALIVE]
    if len(targets) < len(self.replicas):
        if self.policy == "strict":
            rec.rejected = True          # 副本不全：拒绝写，保强一致
            return rec
        rec.degraded = True              # 多数派继续写，记降级窗口
    self.primary.write(lba, data)        # primary 先落本地
    for r in targets:                    # 并行发给所有存活副本
        self._send("write", "primary", r.name, rec.write_id, lba, data)
    self._drain_until(lambda r: len(r.acks) == len(targets))
    rec.done_at = self.clock
    return rec
```

坑清单（开发中真实踩到）：

- **heapq 推 dataclass 报 `'<' not supported`**：同 tick 消息无法比较
  ——堆里改推 `(deliver_at, seq, msg)`，seq 兜底同刻次序；
- **revive 直接设 ALIVE 是错的**：复活节点数据是旧的，必须走
  FAILED → SYNCING → resync → ALIVE，状态机上不能抄近路；
- **strict 拒写必须一事无成**：先写本地再判副本数，strict 就留了脏数据；
- **降级窗口 end=None 表示"未恢复"**：revive 时回填，否则对账变成
  `[40, None)`——verify 第 3 条专门卡这个。

## 6. 文件结构

```
26_sync_replication/
├── README.md                          # 本文档
├── sync_replication.sh                # 主演示脚本：apply/observe/verify/clean
├── sync_replication.py                # 核心：Replica/ReplicaGroup/消息队列 + 演示剧本
├── viz.py                             # 独立可视化：复制时序甘特 + 副本状态时间线
├── images/
│   ├── replication_seq.sequence.json  # 图源（Typed JSON IR）
│   ├── replication_seq.html           # 交互版时序图
│   └── replication_seq.svg            # 双主题矢量版（README 内嵌）
└── output/                            # 运行产物（脚本生成）
    └── replica_timeline.png / replica_state.png   # 时序甘特 + 状态条带
```

## 7. 深入要点

**Q：3 副本 200% 冗余，到底买了什么？**
容忍 2 台同时故障（2/3 是多数派下界）+ 读可分摊 3 份，代价是每字节落
3 份。下一篇 EC(4,2) 用 50% 冗余同样容忍 2 片丢失。

**Q：degraded 写会破坏一致性吗？**
不会立刻——健康副本间仍同步一致；风险是**持久性**：窗口内再挂一台，
已确认的写就凑不齐多数派，所以窗口记录与 resync 收敛缺一不可。

**Q：resync 期间能服务读吗？**
可以读其他副本（或读旧值并标注），本节点在补齐前不参与写。实验 28
会把"恢复读 + 重建"做成完整机制。

**Q：写延迟为什么是 4 tick？**
链路单程 2 tick × 复制/ack 两跳；本地写与发副本并行、不在关键路径，
若串行就是 5 tick——并行是同步复制唯一的延迟补偿。

## 8. 总结

本实验跨进分布式：**同步复制把"写成功"从"我落盘了"升级成"大家都
落盘了"**——15 条写、1 个降级窗口、5 条差量全部可对账。

下一篇 [27_erasure_code](../27_erasure_code/README.md)：3 副本 200%
冗余太奢侈——EC(4,2) 用 50% 冗余容忍同样的 2 片丢失，看 GF(2^8) 上
的矩阵乘法怎么把"抄三份"变成"算出来"。
