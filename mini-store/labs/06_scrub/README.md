# 06 · 校验和与 Scrub：磁盘会撒谎

> 实验 02 给每条 WAL 记录装了 CRC——但那只保护"存储里的记录"。真实磁盘还有一种
> 更阴险的故障：**bit rot（静默损坏）**——磁介质翻转一个位，没有任何报错，数据
> 就那么悄悄地错了。存储层的 CRC 只在读到那一瞬拦它，却不回答"全库还有多少坏
> 的、坏在哪"。本实验给对象装上**随身携带的块校验清单**，再配一个全量巡检的
> Scrub——生产存储的"数据体检"原型。

## 1. 为什么需要它

**为什么有了帧 CRC 还要一层？** 三个理由：

1. **粒度不同**：帧 CRC 答"这条记录读出来对不对"；块 Manifest 答"整个对象
   完不完整、坏在第几块"；
2. **归属不同**：帧 CRC 活在存储层，数据搬到别的节点（副本补齐、EC 重建）就
   留在原地；块 Manifest 跟着对象走——**端到端校验**，怎么搬都有底；
3. **主动性不同**：帧 CRC 被动（读到才报），Scrub 主动巡检，在用户读到坏数据
   **之前**把清单交给修复系统（副本补齐，实验 22）。

> 验收：注入 1 bit 翻转 → 读路径必报损坏；Scrub 离线扫出坏块并列出清单。

## 2. 总览：两层校验各司其职

![校验与巡检](images/scrub_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/06_scrub/images/scrub_flow.html)
> （或本地打开 [`images/scrub_flow.html`](images/scrub_flow.html)）。

一句话心智模型：**帧 CRC 是门卫，块 Manifest 是体检报告，Scrub 是定期查房。**

## 3. 快速开始

```bash
./scrub.sh                # 一条龙：apply(500对象) -> observe(巡检全绿) -> destroy(注1bit) -> verify(拦截+清单) -> clean
./scrub.sh verify         # 单独重玩验证环节
```

真实输出——翻转 1 个 bit 后，两层校验都精确指认：

```
=====> [destroy] bit rot：翻转数据文件中的 1 个 bit（真实磁盘会发生）
FLIPPED: seg-000001.wal 偏移 4556998 的 1 个 bit 已翻转（bit rot 注入完成）

=====> [verify] 读路径：损坏的对象必须报错（绝不返回脏数据）
  坏: obj-00499: checksum: Manifest 读取失败: wal: 记录损坏
VERIFY 500 个对象 / 损坏 1
>>> 断言通过：损坏被读路径拦下

=====> [verify] Scrub：全量巡检，精确列出坏对象清单
SCRUB 500 个对象 / 损坏 1 / 耗时 3ms
  坏: obj-00499: checksum: Manifest 读取失败: wal: 记录损坏
```

注意损坏的**隔离性**：500 个对象只有 1 个中招，其余 499 个照常可读。

## 4. 核心概念

### 块级校验布局（4KiB 分块）

对象按 4KiB 切块（与 GFS chunk、MinIO 分片同量级），每块一个 CRC32C：

```
Manifest{key, size, blockSize, CRCs[N]}
数据块:   [0..4096) [4096..8192) ... [最后一块]
```

**按块（而不是整个对象）算 CRC** 的原因：修复粒度。知道坏在第 2 块，
副本补齐只需要重取那 4KiB，不用重传整个对象。

### Manifest 与数据分家

Manifest 存在 `meta:<key>` 条目里，和对象数据是**两条独立记录**。这不只是
组织方式，是端到端语义的根：数据在节点间搬运时 Manifest 一起走，任何一跳
出了错都会被抓住。代价是两者可能"一个坏一个好"——Scrub 要能分别报告
"数据损坏 / 清单丢失 / 清单损坏"三种状态。

### Scrub：巡检与修复的交接点

`Scrub()` 逐 key 读回 + 块校验，返回 `[]Issue`。它本身只读、可后台跑
（生产系统按天/周调度、限速执行避免影响 IO）；它的产出（坏对象清单）是
实验 22 副本补齐的输入——**检测与修复分离**，是自愈系统的标准切分。

### 为什么 1 bit 也逃不掉

CRC32C 的汉明距离保证：单 bit 翻转必然改变校验值。测试里对 10 块数据的
第 0/5/9 块分别翻 1 个 bit，`Verify` 全部精确指认到块号。这也是为什么
注入工具只翻 1 个 bit——真实世界的静默损坏就是 bit 级的。

## 5. 关键代码

```go
// Put：数据一条、清单一条，两条独立记录
s.db.Put(key, value)
s.db.Put("meta:"+key, encodeManifest(NewManifest(key, value, 4096)))

// Get：读回 + 逐块核对
if bad := m.Verify(value); len(bad) > 0 {
    return value, fmt.Errorf("checksum: %w key=%s 坏块=%v", ErrCorrupted, key, bad)
}

// Scrub：巡检清单（跳过内部 meta 条目）
for _, key := range db.Keys() {
    if strings.HasPrefix(key, "meta:") { continue }
    if _, err := s.Get(key); err != nil { issues = append(issues, ...) }
}
```

坑清单：

- 巡检**必须跳过内部 meta 条目**——初版把 `meta:*` 也当数据扫，500 个对象
  报出 500 条假损坏（清单自己没有清单）；
- "清单丢失"与"清单损坏"是不同的故障，混为一个错误会让修复系统拿错药方；
- Scrub 是只读的，修复不在这里做——检测和修复混在一起，就没法独立演练了。

## 6. 文件结构

```
labs/06_scrub/
├── README.md              # 本文档
├── scrub.sh               # 主演示脚本：apply/observe/destroy/verify/clean
└── images/                # scrub_flow 三件套

mini-store/internal/checksum/checksum.go   # Manifest + ProtectedStore + Scrub
mini-store/cmd/corrupt/main.go             # bit rot 注入（翻 1 bit，可指定偏移）
mini-store/cmd/checksum-demo/main.go       # 实验台：write/scrub/verify
```

## 7. 深入要点

**Q：存储系统为什么需要两层校验（帧 CRC + 块 Manifest）？**
不同层的故障模型不同：帧 CRC 防存储路径上的位错（读写丢错位），块 Manifest
提供对象级的端到端完整性（数据搬运、分层缓存、跨节点传输都覆盖），并给出
修复所需的精确定位（哪一块坏）。

**Q：Scrub 会不会拖垮线上 IO？生产系统怎么调度？**
会，所以要限速与调度：低峰期跑、限制每秒扫块数（项目 22 的补齐限速同一思想）、
按块冷热分级（先扫冷的）。检测是只读的，随时可中断续扫。

**Q：发现坏块之后呢？**
交给修复系统：有副本的走副本补齐（实验 22），EC 的走分片重建（实验 09）。
单副本无冗余的数据——坏就是坏了，这正是不做冗余的代价。

**Q：bit rot 和掉盘（fail-stop）有什么本质区别？**
掉盘是"显式故障"：设备没了，系统立刻知道，按节点故障处理；bit rot 是"静默
故障"：设备还在、读写都"成功"，内容是错的。静默故障只能靠校验 + 巡检发现，
是数据完整性威胁里最难缠的一类。

## 8. 总结

对象从此带着体检报告过日子：帧 CRC 拦在读写路径上，块 Manifest 让损坏可定位、
可搬运、可端到端验证，Scrub 定期把全库巡一遍。检测能力齐了——但"发现坏块"
之后怎么办？得先有别的副本可抄。下一篇 [07_ring](../07_ring/README.md)：
数据该往哪些节点放，才能让"另一个副本"真的在另一台机器上。
