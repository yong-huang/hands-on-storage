# 03 · Bitcask KV 引擎：内存索引 + 追加日志 = O(1) 读写

> 实验 02 的 WAL 只会记流水账：想知道"key-42 在哪"，只能从头重放。查一次读一次
> 全量日志显然不行。Bitcask（Riak 的存储引擎）只加了一样东西：**全量内存索引**——
> 每个 key 记住它在哪个段、哪个偏移。写还是顺序追加，读变成"查内存 + 一次定点读"。
> 代价是索引必须装进内存，所以它适合"key 多但不太大"的对象存储场景——这正是
> mini-store 的 ChunkServer 本地引擎。

## 1. 为什么需要它

把 WAL 变成 KV 引擎，直觉方案是"日志 + 定期整理的 B+ 树"，但那引入了随机写，
实验 01 的账单立刻翻倍。Bitcask 的洞察是：**如果内存装得下全部 key，磁盘就永远
不需要随机写**——索引全在内存（key → 位置），磁盘只是个追加日志。

> 写 = 追加一条记录 + 改一个内存指针，O(1)；
> 读 = 查内存索引 + 一次顺序读盘验 CRC，O(1)；
> 删 = 追加一条墓碑，旧记录变死字节，空间留给实验 04 的 Merge 回收。

没有随机写、没有读放大、写完即落盘——用内存换掉了磁盘的所有坏脾气。

## 2. 总览：三条路径一图看懂

![bitcask 引擎布局](images/bitcask_layout.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/03_bitcask/images/bitcask_layout.html)
> （或本地打开 [`images/bitcask_layout.html`](images/bitcask_layout.html)）。

看图方法：写路径（左）追加 WAL 段并更新内存索引；读路径（右）先查索引拿到
(段, 偏移, 帧长) 再定点读数据；恢复路径（下）优先吃 hint 文件跳过数据扫描。
两条读盘路径互不相交——hint 读的是位置清单，不是数据。

一句话心智模型：**内存知道一切位置，磁盘只管追加；hint 让重启不用重新翻账本。**

## 3. 快速开始

```bash
./bitcask.sh               # 一条龙：apply(10万条) -> observe(布局+hint快慢对比) -> destroy(bit rot) -> verify -> clean
./bitcask.sh observe       # 单独看 hint 带来的恢复加速
go test -race ./internal/bitcask/    # 单测（mini-store/ 下）
```

observe 步骤的真实输出——同一个 10 万 key / 27MB 的库，恢复路径差 7.8 倍：

```
=====> [observe] 带 hint 重开（快速恢复路径）：记下这个耗时
REOPEN 100000 keys / 耗时 9.722ms / 5 段

=====> [observe] 删光 hint 再重开（全量扫描慢路径）：对比上面的快速路径
REOPEN 100000 keys / 耗时 76.028ms / 5 段
```

## 4. 核心概念

### 内存索引：key → (段, 偏移, 帧长, 值长)

```go
db.idx["key-00099999"] = indexEntry{
    pos:     wal.Position{Segment: 4, Offset: 3233140},
    frameSz: 285,   // 整帧大小：一次 ReadAt 拿全
    valLen:  256,   // 值长：从帧尾直接切，不用再解析
}
```

Get 的路径就是 `ReadRecord(pos, frameSz)` + CRC 验证 + 切出值——**没有目录树、
没有页查找、没有随机写**。索引条目很小（几十字节/key），1 亿 key ≈ 几 GB 内存，
这是 bitcask 的适用边界。

### 墓碑删除：删除也是一次追加

不能原地抹掉旧记录（那是随机写，而且破坏"追加不可变"的根基）。Delete 追加一条
valueLen=0xFFFFFFFF 的墓碑帧，内存索引删掉该 key。旧记录还在盘上，但索引已经
指向墓碑之后的世界——**旧副本从此是死字节**，等 Merge 清算。墓碑必须持久化：
没有它，重启重放时旧副本会"复活"。

### hint 文件：重启不用翻 27MB 账本

恢复 = 重建内存索引。朴素做法全量扫数据（重放每条记录），hint 文件把"每个活 key
的位置"单独存成不含 value 的迷你清单（约数据的 1/13）。hint 只为**定稿段**写
（追加中的段随时在长），段:hint 一一配对；hint 本身损坏就整体放弃、退回全扫该段
——宁可慢，不可错。

### 损坏的影响范围：精确到单条

脚本的 bit rot 实验翻转数据最后一个字节，结果：

```
GET key-00099999 -> 错误: wal: 记录损坏      ← 被 CRC 拦下，绝不返回脏数据
GET key-00000001 -> 256 字节 ok              ← 相邻数据毫发无伤
```

追加日志 + 逐帧校验的额外红利：**损坏不会扩散**。对比就地更新的 B+ 树——一个坏页
可能让整棵树不可导航。静默损坏的系统级解法（scrub + 副本修复）在实验 06/08 展开。

## 5. 关键代码

```go
// Put：追加即写，索引即查。
payload := encodeEntry(key, value, false)
pos, err := db.log.Append(payload)             // 复用实验 02 的 WAL
db.mu.Lock()
db.idx[key] = indexEntry{pos: pos, frameSz: wal.FrameSize(len(payload)),
                         valLen: int32(len(value))}
db.mu.Unlock()
```

```go
// Get：两次加锁互不重叠——读盘（慢）不持锁，Merge 换索引（04）才不互卡。
db.mu.RLock()
e, ok := db.idx[key]
db.mu.RUnlock()
payload, err := db.log.ReadRecord(e.pos, e.frameSz)   // 定点读 + CRC
return payload[len(payload)-int(e.valLen):], nil
```

坑清单：

- key 都要过内存索引，**大 value 没问题，海量 key 才是天花板**——选型时先算
  key 数 × 条目大小；
- Get 读盘不持锁的前提是"索引条目不可变"：旧位置在 Merge 后依然要能读（POSIX
  unlink 后 fd 仍可读，04 的并发安全依赖这一点）；
- hint 是**加速**不是**依赖**：任何 hint 缺失/损坏都必须能全量重建，否则就是
  把正确性抵押给了优化。

## 6. 文件结构

```
labs/03_bitcask/
├── README.md              # 本文档
├── bitcask.sh             # 主演示脚本：apply/observe/destroy/verify/clean
└── images/                # bitcask_layout 三件套

mini-store/internal/bitcask/
├── bitcask.go             # DB：Put/Get/Delete/Stats + rebuild 恢复 + 条目编解码
└── hint.go                # hint 文件读写：writeHints/loadHint（损坏即回退全扫）
mini-store/cmd/bitcask-demo/
└── main.go                # 实验台：fill/overwrite/verify/reopen/get/stats/merge
```

## 7. 深入要点

**Q：Bitcask 为什么读也快？不是 append-only 吗？**
写 append-only，但读靠内存索引直达：一次哈希查址 + 一次顺序 ReadAt。没有索引
层的树高开销，也没有读放大。快的前提是索引全在内存——这是它和 LSM/B+ 树的
根本取舍（内存换确定性延迟）。

**Q：删除的 key 的旧记录什么时候真正消失？**
永远不会自己消失——append-only 不改写历史。死字节由 Merge（实验 04）统一清算：
把活记录重写到新段、删旧段。这正是"空间放大"问题的由来。

**Q：重启时索引怎么恢复？冷启动慢怎么办？**
默认全量重放数据段重建（后写覆盖先写、墓碑删除）；hint 文件存"活 key 位置清单"，
恢复只读 hint 跳过数据扫描。本机实测 10 万 key 从 76ms 降到 9.7ms；生产规模
（百 GB 数据）下差距是分钟级 vs 秒级。

**Q：Bitcask 适合什么场景，不适合什么？**
适合：写密集、key 规模可控（内存装得下索引）、value 较大、要求低延迟写——
对象存储 ChunkServer（本系列）、消息存储（Bitcask 本行）。不适合：key 海量到
索引装不下、需要范围查询（内存索引是哈希表，无序）——那是 LSM 系的地盘。

## 8. 总结

Bitcask 用一张全内存索引把 WAL 升级成完整 KV 引擎：写保持 O(1) 顺序追加，读变成
一次定点读，删除追加墓碑。索引在内存、数据在追加日志、加速靠 hint——三件套各就
各位。但死字节问题只是被"记账"了，没有解决：下一篇
[04_merge](../04_merge/README.md) 让引擎学会自己清账——在不打断读写的前提下
回收空间。
