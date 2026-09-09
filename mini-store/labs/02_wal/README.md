# 02 · WAL 追加日志：崩溃一致性的根

> 实验 01 量出了持久化的单价：每次确认一次 fsync。如果每笔写都要"找位置、改结构、
> 再落盘"，这个价格没人付得起。WAL（Write-Ahead Log）的答案朴素到令人发指：
> **所有写入都变成文件末尾的顺序追加**，把磁盘最擅长的事变成唯一的写路径。
> 它是 InnoDB redo log、etcd raftlog、Kafka partition 的共同祖先。

## 1. 为什么需要它

假设没有日志，直接原地更新一课 B+ 树：改一个 key 可能要动"叶子节点 + 中间节点 +
空闲页链表"三处，写到第二处时进程死了——这棵树从此就是坏的，没有任何办法知道
"本来想改什么"。

> WAL 把"修改状态"变成"追加一条不可变记录"：先写日志（顺序 + 带校验），
> 再谈状态。崩溃后重放日志，就能把状态重建到最后一个**完整**记录为止——
> 坏掉的最多是"正在写的那半条"，而 CRC 会把它认出来。

这就是**崩溃一致性**：任意时刻断电，重启后要么是旧状态、要么是新状态，绝不
是中间态。本实验的 WAL 是后面一切的地基：03 的 bitcask 数据文件就是 WAL 段，
12 的 Raft 日志是同一思想的共识版。

## 2. 总览：从追加到恢复

![WAL 生命周期](images/wal_recovery.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/02_wal/images/wal_recovery.html)
> （或本地打开 [`images/wal_recovery.html`](images/wal_recovery.html)）。

看图方法：上半是正常生命周期（追加 → 写满滚动新段），下半是崩溃恢复（kill -9 →
重放扫描 → 坏尾截断 → 告警）。整条恢复路径只有一个决策点：**第一个 CRC 不过的
帧在哪里**——从那里截断，之前的记录全部完好。

一句话心智模型：**日志只追加、记录带校验、恢复即重放、坏尾即截断。**

## 3. 快速开始

```bash
./wal.sh                   # 一条龙：apply(后台写入) -> observe -> destroy(kill -9/写一半/翻字节) -> verify -> clean
./wal.sh destroy           # 单独重玩"破坏"环节
go test -race ./internal/wal/    # 单测：kill -9 不丢、坏尾截断、中段损坏报错（mini-store/ 下）
```

`destroy + verify` 的真实输出——先 kill -9 写入器，再制造两种坏尾：

```
=====> [destroy] kill -9 写入器（模拟进程崩溃；已 fsync 的记录必须活下来）
已 kill -9: 69777
崩溃前最后一条确认进度: WROTE 16000

=====> [destroy] 制造"写一半"：最后一条记录只落一半就断电
TORN: seg-000003.wal 从 176256 截到 176188（最后一条只剩 68/136 字节）

=====> [destroy] 翻转最后一个字节（模拟 bit rot / 写坏）
CORRUPTED: seg-000003.wal 末字节已翻转

=====> [verify] 重放恢复：坏尾逐个截断并告警，已确认记录一条不少
REPLAYED 16715 条记录 / 2273240 字节 / 3 段 / 耗时 13.204ms
>>> 断言通过：重放 16715 条 ≥ 崩溃前已确认 16000 条（RPO=0）
```

## 4. 核心概念

### 记录格式：len + payload + CRC32C

```
+--------------+-----------------+--------------+
| len  uint32  | payload []byte  | crc  uint32  |
+--------------+-----------------+--------------+
 crc = CRC32C(len 的 4 字节 || payload)
```

三个设计点：**变长**（len 字段让你读到帧头就知道这条多长）；**自描述的边界**
（重放不需要任何外部索引就能切帧）；**len 也参与 CRC**（长度字段被翻转一个位，
CRC 立刻报警，而不是把后面的数据错位读成"合法"记录）。CRC32C 有 SSE4.2 硬件
指令，吞吐 GB/s 级，校验几乎免费。

### 段滚动（Segment）

日志不写成一个无限大文件，而是切成 `seg-000001.wal`、`seg-000002.wal`…单段
写满（本包默认 64MB）就滚动新段。好处：旧段变**定稿**（不再追加，可以被 hint、
merge、压缩安全处理）；按段号排序就是全序，重放逻辑不需要任何元数据。

### 坏尾截断 vs 中段损坏：两种坏，两种处理

重放时发现第一个坏帧，看它**在哪**：

- 在最后一个段 → 这是"写一半"的断电残迹，**正常**：截断到最后一个完整帧 +
  告警（`OnCorrupt` 回调），恢复完成；
- 在中间的定稿段 → 这是 bit rot（静默损坏），**异常**：截断它等于连带丢掉后面
  所有段的数据，必须报错。真解法是 scrub 扫描 + 多副本/EC 修复（实验 06/08/09）。

### kill -9 丢不了页缓存——但断电会

脚本输出里重放条数（16715）**大于**崩溃前最后确认水位（16000）：多出的 715 条
是崩溃瞬间还在页缓存里的写入。进程死，内核还在，缓存不丢；断电，这部分全没。
所以 WAL 的承诺是精确的：**fsync 返回过的记录，任何崩溃都不丢（RPO=0）**；
没返回过的，不做任何承诺——但 thanks to 原子帧，它们绝不会"回来半个"。

## 5. 关键代码

```go
// Append：追加一条记录。SyncEach 开启时返回即已落盘。
frame := EncodeRecord(payload)
if l.activeSize+int64(len(frame)) > l.opts.MaxSegmentSize {
    l.Roll()                       // 写满滚动新段
}
pos := Position{Segment: l.activeID, Offset: l.activeSize}
l.activeFile.Write(frame)          // 顺序追加：磁盘最爱的负载
l.activeSize += int64(len(frame))
if l.opts.SyncEach {
    l.activeFile.Sync()            // 01 的账单在这里支付
}
return pos, nil
```

```go
// Open 的恢复逻辑：只体检最后一个段，坏尾截到最后一个完整帧。
goodEnd, _, serr := scanSegmentFile(l.segPath(last), last, nil)
if torn := (*tornTail)(nil); errors.As(serr, &torn) {
    opts.OnCorrupt(fmt.Sprintf("seg-%06d 偏移 %d 发现坏尾（%s），截断到 %d", ...))
    os.Truncate(l.segPath(last), goodEnd)
}
```

坑清单：

- **不要**在恢复时把中间段的坏帧也"截断"了事——那是一次静默的数据丢失事故；
- `O_APPEND` 保证追加原子地落在文件末尾，多进程同写一个日志是另一回事（本系列
  单写者，多写者要靠 Raft 这类共识协议，见实验 12）；
- 每条记录一个 write 系统调用在小记录场景 syscall 开销显著，生产实现会缓冲 +
  组提交（实验 29 的优化点）。

## 6. 文件结构

```
labs/02_wal/
├── README.md              # 本文档
├── wal.sh                 # 主演示脚本：apply/observe/destroy/verify/clean
└── images/                # wal_recovery 三件套

mini-store/internal/wal/
├── wal.go                 # Log：Append/Sync/Roll/Scan/ReadRecord + Open 恢复
└── merge.go               # ReserveMerge/MergeWriter：为实验 04 的合并预留的
                           #   段号序"旧段 < 合并段 < 合并期间追加"（重放正确性的根）
mini-store/cmd/wal-demo/
└── main.go                # 实验台：write/replay/torn/corrupt 四个子命令
```

## 7. 深入要点

**Q：WAL 为什么能同时做到"不丢"和"快"？**
不丢靠语义：确认 = 日志记录已 fsync；快靠形态：顺序追加是磁盘最优负载，且日志
记录不可变、无需就地更新。两者合起来，"每笔确认付一次顺序 fsync"成为可接受的
价格。

**Q：重放时发现 CRC 错误，为什么不能"跳过这条继续"？**
日志是全序的，第 N 条损坏意味着从 N 开始的字节流都不可信（长度字段错位会让后面
全部解析错）；而且"跳过"等于静默丢数据。正确做法：末段坏尾截断（断电残迹），
中段损坏报错等修复（bit rot）。

**Q：kill -9 和拔电源对 WAL 的影响有什么区别？**
kill -9：进程没了，内核还在——页缓存里的数据不丢，重放可能比确认水位还多；
断电：页缓存蒸发，只有 fsync 过的记录幸存。两种模型下 WAL 都不破坏一致性，
差别只在 RPO（丢失量）。

**Q：Segment 为什么要滚动，一个文件写到底不行吗？**
定稿段是后续一切优化的前提：hint 文件按段生成（03）、merge 按段回收（04）、
scrub 按段扫描（06）、Raft 快照截断日志（12）。没有段边界，这些都要自己发明
边界。

## 8. 总结

WAL 用"顺序追加 + CRC 帧 + 重放截断"把实验 01 的 fsync 账单变成了一份可承受的
合同：**确认过的绝不丢，崩溃后总能恢复到最后一个完整记录**。它本身只会记流水账，
不会查账——下一篇 [03_bitcask](../03_bitcask/README.md) 在它之上加上内存索引，
变成一个能随机读写的 KV 引擎。
