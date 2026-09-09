# 26 · 快照与 COW：给数据加"时间机器"

> "把表恢复到昨天下午三点"——备份与回滚是存储的经典需求。朴素方案全量
> 复制，10GB 数据拍 10 个快照 = 100GB。**写时复制（COW）+ 内容寻址
> （CAS）**给出优雅解：数据按内容哈希存成不可变块，快照只是冻结一份索引
> 清单——创建零拷贝，覆盖写只新增被改的块，回滚是重放索引。

## 1. 为什么需要它

快照的本质是**同一份数据的多个时间视图共存**。朴素复制的三个死穴：
空间 O(快照数 × 数据量)、创建耗时 O(数据量)、一致性（复制期间数据在变）。
COW 的答案：

> chunk 按内容哈希（SHA-256）寻址存储（全局去重）；写 = 新 chunk + 索引
> 指向新哈希；快照 = 冻结索引清单。旧 chunk 被快照引用着，覆盖写自然
> 不影响它——**写时复制不是显式动作，是内容寻址的天然结果**。

> 验收：快照后覆盖/删除原对象，快照读仍是旧数据；回滚后对象恢复；
> 快照只占"被改动部分"的空间。

## 2. 总览：COW 的写入与读取

![快照与 COW](images/snapshot_cow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/26_snapshot/images/snapshot_cow.html)
> （或本地打开 [`images/snapshot_cow.html`](images/snapshot_cow.html)）。

一句话心智模型：**数据不可变按内容寻址，索引可变指向"现在"，快照是
"过去"的索引副本。**

## 3. 快速开始

```bash
cd ../../mini-store && go test -race ./internal/snapshot/ -v
```

真实输出（主线测试）：

```
    snapshot_test.go:60: chunks: 10 → 12（快照引用 1 个旧 chunk 不占新空间）
--- PASS: TestSnapshotCOW
--- PASS: TestRollback
--- PASS: TestContentAddressing
--- PASS: TestDeadChunks
ok  	mini-store/internal/snapshot
```

10 个对象拍快照 → 覆盖 1 个 + 删除 1 个 + 新增 1 个 → 物理 chunk 只增加
2 个（覆盖的新块 + 新对象），快照引用的 10 个旧块零复制零回收——
**这就是"快照只占被改动部分"的精确含义**。

## 4. 核心概念

### 内容寻址存储（CAS）

chunk 的名字就是它内容的 SHA-256。三个直接后果：天然去重（相同内容
只存一份，跨桶/跨快照全局去重——测试实测 3 份同内容 = 1 个 chunk）；
天然不可变（改内容 = 改名字 = 写新块）；天然可验证（读回重算哈希即
校验）。Docker 镜像层、Git 对象库、IPFS 全是这个模型。

### 快照 = 索引清单的冻结副本

Snapshot(name) 把当前全部 `(bucket/key → sha)` 映射写进一份清单。
O(对象数) 的元数据写入，零数据复制。清单本身就是可持久化的独立实体——
快照可以跨集群导出（只要带上被引用的 chunk）。

### 回滚 = 索引重放

Rollback 把清单逐条写回当前索引。被覆盖的对象恢复旧值（旧 chunk 一直
在）；快照之后新增的对象保留（对象级回滚语义）。回滚不影响快照本身——
可以反复回滚到同一时点（测试验证了两次回滚一致性）。

### 引用计数与死块：GC 的接力棒

覆盖/删除后，无引用的 chunk（死块）等待回收。Store.Stats() 暴露
Chunks/IndexRefs/ManifestRefs/DeadChunks——DeadChunks 就是实验 24
GC 的输入。**引用计数不维护运行时计数器，而是通过对账即时计算**：
零状态、零不一致，代价是 O(对象数) 的遍历（后台 GC 频率下可接受）。

## 5. 关键代码

```go
// Put：COW 的全部——内容不存在才写，索引指向新 sha
sum := sha256.Sum256(value)
sha := hex.EncodeToString(sum[:])
if _, err := s.db.Get(chunkKey(sha)); err != nil {   // 去重
    s.db.Put(chunkKey(sha), value)                    // 不可变新块
}
s.db.Put(indexKey(bucket, key), []byte(sha))          // 索引翻转（写时复制点）

// Snapshot：冻结索引清单（零数据复制）
for _, k := range allIndexKeys() { lines = append(lines, k+"="+sha(k)) }
s.db.Put(manKey(name), join(lines))

// Rollback：清单重放进索引
for _, e := range manifest { s.db.Put(indexKeyOf(e.K), []byte(e.SHA)) }
```

坑清单：

- 快照重名必须报错（覆盖快照清单 = 时间机器的"过去"被改写）；
- 索引与 chunk 是两条记录：Put 时**先写 chunk 再翻索引**——崩溃最多
  留下一个无引用 chunk（GC 清），绝不会出现"索引指向不存在的数据"；
- Stats 的死块判定要同时扫索引与全部快照清单——漏扫快照引用会误判
  活块为死块（那是数据丢失）。

## 6. 文件结构

```
labs/26_snapshot/
├── README.md              # 本文档
└── images/                # snapshot_cow 三件套

mini-store/internal/snapshot/snapshot.go       # Store：Put/Get/Snapshot/Read/Rollback/Stats
mini-store/internal/snapshot/snapshot_test.go  # COW/回滚/去重/死块
```

## 7. 深入要点

**Q：COW 快照为什么创建是 O(1) 数据量？**
快照只复制索引清单（元数据），不复制数据。数据块按内容寻址不可变，
新旧视图共享未变的块。空间增长与"被改动的数据量"成正比，与快照个数
无关（未变数据的块被所有快照共享）。

**Q：内容寻址（CAS）与"位置寻址"的本质区别？**
名字即内容哈希 → 不可变、可去重、可自验；位置寻址（路径/偏移）→ 可变、
可重名、需额外校验。CAS 的代价是每次写都要算哈希且无法原地更新——
适合不可变数据（对象存储/镜像/备份），不适合可变记录（那是 B+ 树的地盘）。

**Q：死 chunk 什么时候能物理删除？怎么删才安全？**
引用计数（索引 + 全部快照清单的对账）归零后。删除要两阶段：先标记
（防止"清单扫描"与"删除"竞态时新引用恰好建立），宽限期后物理删除——
与实验 24 的墓碑机制同构。误删活块的后果是数据丢失，安全边界必须
保守。

**Q：快照和备份的区别？**
快照是同一存储系统内的时间点视图（COW，秒级，依赖原存储可用）；备份
是独立副本（脱离原存储）。快照防逻辑错误（误删/误写），不防硬件灾难
——生产两者都要，快照通常是备份的数据源。

## 8. 总结

内容寻址 + 索引冻结，用 30 行核心代码实现了"时间机器"：快照零拷贝、
回滚 O(对象数)、空间只随改动增长。数据有了时间维度。

下一篇 [27_metrics](../27_metrics/README.md)：系统跑起来了，但你看不见
它——可观测性：指标、直方图、慢请求追踪与 dashboard。
