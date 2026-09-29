# 03 · Bitcask KV 引擎：内存索引 + 追加日志 = O(1) 读写

> Bitcask（Riak——一款分布式 KV 数据库——的存储引擎设计）往 WAL
> （Write-Ahead Log，预写日志：只追加、每条带校验，见
> [02_wal](../02_wal/README.md)）上加了一张全量内存索引，日志就升级成了能
> 随机读写的 KV（key-value，按 key 存取 value）引擎。读完你将掌握写、读、删
> 三条路径如何都做到 O(1)（常数时间：耗时与数据量无关），以及重启时如何用
> hint 文件（每个 key 的位置清单，不含数据本身）把索引恢复加速约 8 倍。

## Background

把日志变成 KV 引擎的直觉方案是"日志 + B+ 树"（B+ 树：把 key 有序组织在树形
节点里、按 key 查找的磁盘索引结构）：读走树查找，写同时改日志和树。

痛点在于树的更新是随机写：新写的页（固定大小的磁盘存储单元）可能落在磁盘
任何位置，fsync（强制把内核缓存的数据刷到磁盘的系统调用）的账单立刻翻倍
（单价本身见 [01_io_bench](../01_io_bench/README.md)）；读树还要从根到叶多次
落盘，一次逻辑读变成多次物理读。

Riak 团队 2011 年公开的 Bitcask 设计换了个方向：**如果全部 key 的索引装得进
内存，磁盘就永远不需要随机写**——key → 位置放内存，磁盘只是一个追加日志。

## What

**定义**：bitcask 是一种 KV 存储引擎：内存里放全量 key 的位置索引，磁盘上是
一个只追加的日志（数据文件本身就是 WAL 段）。

三条路径各自是：写 = 追加一条记录 + 改一个内存指针；读 = 查内存索引 + 一次
定点读盘 + CRC 校验（循环冗余校验：由数据内容算出的短指纹，读回时重算比对，
可发现数据悄悄变化）；删 = 追加一条墓碑（tombstone：标记"此 key 已删除"的
特殊记录）。

可以把 bitcask 想象成一间只进新档案的档案室：新档案永远钉在最后一页纸上，
管理员手里有一张全馆目录卡（内存索引），记着每份档案在哪页哪行。

但和普通档案室不同的是：销毁档案不能撕纸（会破坏前面的内容），只能补一张
"作废条"，旧纸占的空位要等定期誊抄（merge，见
[04_merge](../04_merge/README.md)）回收。

![bitcask 引擎布局](images/bitcask_layout.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/03_bitcask/images/bitcask_layout.html)
> （或本地打开 [`images/bitcask_layout.html`](images/bitcask_layout.html)）。

看图方法：写路径（左）追加 WAL 段并更新内存索引；读路径（右）先查索引拿到
(段, 偏移, 帧长)——即"哪个文件、文件内第几字节、这条记录多长"，再定点读
数据；恢复路径（下）优先吃 hint 文件跳过数据扫描。两条读盘路径互不相交。

hint 文件是每个活 key 的位置清单（不含 value，专供重启时快速重建索引）。

一句话心智模型：**内存知道一切位置，磁盘只管追加；hint 让重启不用重新翻
账本。**

## When to Use

在做什么事的时候适合 bitcask：

- **给对象存储写单盘引擎**（本系列 mini-store 的用法）：文件块当 key，value
  大而数量可控，写密集且要求低延迟确认。
- **做消息/日志类存储**：Bitcask 的本行——Riak 对象存储的后端引擎。
- **写多读少的业务 KV**：写永远是一次追加 + 一次内存更新，延迟可预期。

何时不用的更简替代：key 海量到索引装不下内存（索引条目几十字节/key，1 亿
key 约几 GB 内存，选型先算这笔账）。

需要范围查询或按序遍历也不合适——内存索引是无序哈希表，那是 LSM 系
（Log-Structured Merge-Tree：写入同样只追加、靠后台合并回收空间的引擎家族，
如 LevelDB/RocksDB）的地盘。

数据量小时，直接一个文件加定期重写更简单。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| bitcask | 全内存哈希索引 + 只追加日志 | key 可全内存、写密集、低延迟写 |
| B+ 树（如 MySQL 的 InnoDB 引擎） | 有序树、支持范围查询；更新是随机写 | 需要范围查询与事务 |
| LSM（如 RocksDB） | 追加 + 分层合并；key 不受内存限制 | key 海量、写吞吐优先 |
| 一文件一对象 | 依赖文件系统目录树定位 | 对象数少、无崩溃一致性要求 |

## Quick Start

前置：装有 Go 工具链的机器；脚本在 `mini-store/labs/03_bitcask/` 目录下执行，
单测在 `mini-store/` 目录下。

```bash
./bitcask.sh               # 一条龙：apply(10万条) -> observe(布局+hint快慢对比) -> destroy(bit rot) -> verify -> clean
./bitcask.sh observe       # 单独看 hint 带来的恢复加速
go test -race ./internal/bitcask/    # 单测（mini-store/ 下）
```

（`-race` 是 Go 的数据竞争检测器：并发访问冲突会在运行时直接报告。）

observe 步骤的真实输出——同一个 10 万 key / 27MB 的库，恢复路径差 7.8 倍：

```
=====> [observe] 带 hint 重开（快速恢复路径）：记下这个耗时
REOPEN 100000 keys / 耗时 9.722ms / 5 段

=====> [observe] 删光 hint 再重开（全量扫描慢路径）：对比上面的快速路径
REOPEN 100000 keys / 耗时 76.028ms / 5 段
```

诚实预期：重点是"带 hint 比全量扫描快约 8 倍"这个比例，绝对耗时随机器浮动。
hint 只存不含 value 的位置清单（约为数据量的 1/13），全量扫描路径则要重放
每一条记录；生产规模（百 GB 数据）下，两条路径的差距是分钟级与秒级。

接口速览：

| 接口 | 作用 |
|---|---|
| `Put(key, value)` | 追加记录 + 更新内存索引；SyncEach（每笔写立即 fsync）下返回即已落盘 |
| `Get(key)` | 查索引 → 定点读 + CRC 验证 → 切出 value |
| `Delete(key)` | 追加墓碑 + 删除索引条目 |
| `Stats()` | key 数、活/死字节（死 = 被新版本取代、待回收的旧记录）、段数、放大系数（磁盘占用 / 活数据） |
| `writeHints` / `loadHint` | 定稿段（不再追加的旧段）的 hint 读写，损坏即回退全量扫描 |

## How It Works

### 写路径：追加即写，索引即查

```go
// Put：追加即写，索引即查。
payload := encodeEntry(key, value, false)
pos, err := db.log.Append(payload)             // 复用实验 02 的 WAL
db.mu.Lock()
db.idx[key] = indexEntry{pos: pos, frameSz: wal.FrameSize(len(payload)),
                         valLen: int32(len(value))}
db.mu.Unlock()
```

一条记录的索引条目只存四个字段，几十字节一个 key：

```go
db.idx["key-00099999"] = indexEntry{
    pos:     wal.Position{Segment: 4, Offset: 3233140},
    frameSz: 285,   // 整帧大小：一次 ReadAt 拿全
    valLen:  256,   // 值长：从帧尾直接切，不用再解析
}
```

没有目录树、没有页查找、没有随机写——这是"写也 O(1)、读也 O(1)"的由来。

### 读路径：读盘不持锁

```go
// Get：两次加锁互不重叠——读盘（慢）不持锁，Merge 换索引（04）才不互卡。
db.mu.RLock()
e, ok := db.idx[key]
db.mu.RUnlock()
payload, err := db.log.ReadRecord(e.pos, e.frameSz)   // 定点读 + CRC
return payload[len(payload)-int(e.valLen):], nil
```

为什么这样写：`RLock`（Go 读写锁的读锁，多个读可并发持有）只护住查索引这一
瞬，读盘全程不持锁。前提是索引条目不可变——merge 之后旧位置依然要能读到
数据：POSIX 语义下 unlink 删除文件后，已打开的 fd（文件描述符，进程持有文件
连接的句柄）仍可读到文件末尾。

[04_merge](../04_merge/README.md) 的并发安全正建立在这上面。

### 删除：墓碑也是一次追加

不能原地抹掉旧记录——那是随机写，还破坏"追加不可变"的根基。Delete 追加一条
valueLen=0xFFFFFFFF 的墓碑帧，同时删掉内存索引条目。

旧记录还在盘上，但索引已指向墓碑之后的世界——**旧副本从此是死字节**（被新
版本取代、仍占磁盘空间的旧记录），等 merge 清算。墓碑必须持久化：没有它，
重启重放时旧副本会"复活"。

### 恢复：全量重放与 hint 快路径

恢复 = 重建内存索引。默认做法是全量重放数据段：后写覆盖先写、遇墓碑删除。
hint 文件则把"每个活 key 的位置"存成不含 value 的迷你清单，读它即可跳过数据
扫描。

hint 只为定稿段（不再追加的旧段）写——追加中的段随时在长，位置清单会立刻
过期；段与 hint 一一配对，hint 本身损坏就整体放弃、退回全量扫描该段——宁可
慢，不可错。Quick Start 输出里的 9.7ms 与 76ms 就分别来自这两条路径。

### 损坏的影响范围：精确到单条

脚本翻转数据最后一个字节（模拟 bit rot：介质无报错地返回错误字节的静默损坏）
后：

```
GET key-00099999 -> 错误: wal: 记录损坏      ← 被 CRC 拦下，绝不返回脏数据
GET key-00000001 -> 256 字节 ok              ← 相邻数据毫发无伤
```

追加日志 + 逐帧校验的额外红利：**损坏不会扩散**。对比就地更新的 B+ 树——
一个坏页可能让整棵树不可导航。静默损坏的系统级解法（巡检 + 副本修复）见
[06_scrub](../06_scrub/README.md) 与 [08_replica](../08_replica/README.md)。

## Pitfalls & Q&A

踩坑清单：

- **大 value 没问题，海量 key 才是天花板**：每个 key 都要过内存索引，选型时
  先算 key 数 × 条目大小（几十字节）。
- **读盘不持锁的前提是"索引条目不可变"**：merge 后旧位置依然要能读（unlink
  后 fd 仍可读，见 How It Works）；破坏这个前提，并发读就会出现脏数据。
- **hint 是加速不是依赖**：任何 hint 缺失/损坏都必须能退回全量重建，否则就是
  把正确性抵押给了优化。

深入问答：

**Q：Bitcask 为什么读也快？不是 append-only（只追加）吗？**

写 append-only，但读靠内存索引直达：一次哈希查址 + 一次顺序 ReadAt（在指定
偏移读取的系统调用）。没有索引层的树高开销，也没有读放大（一次逻辑读引发
的多次物理读）。

快的前提是索引全在内存——这是它与 LSM/B+ 树的根本取舍：用内存换确定性延迟。

**Q：删除的 key 的旧记录什么时候真正消失？**

永远不会自己消失——append-only 不改写历史。死字节由 merge 统一清算：把活
记录重写到新段、删掉旧段。"磁盘占用远超活数据"的空间放大问题由此而来，见
[04_merge](../04_merge/README.md)。
