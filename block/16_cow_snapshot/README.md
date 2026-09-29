# 16 · 写时复制（COW）快照：ref>1 才分裂，ref=0 即回收

> 快照（snapshot，数据在某一时刻的只读视图）最直接的实现是全量拷贝，
> 本实验实现的是不拷贝的版本——写时复制（COW，Copy-on-Write）：共享
> 块不被覆盖，新数据写进新块，旧块原样留给快照。读完你将掌握"引用
> 计数（ref_count，简称 refs：记录一块数据被多少个使用者共享的数字）、
> COW 分裂、快照三操作"三个核心概念，并跑通快照链全流程实测：写入
> → snap1 → COW → snap2 → 回滚（rollback，把卷恢复到拍快照时刻的
> 状态）→ 删除回收。

## Background

在快照普及之前，保护"某一时刻的数据"靠全量拷贝：备份脚本把整个卷
原样复制一份；更早的做法是停机再拷，业务先停下来等副本落盘。

痛点在数据量与时间：拷 1TB 卷要占 1TB 新空间、等几个小时；拷贝期间
业务还在写入，拷到的可能是一份前后不一致的混合体。一天拍 24 个恢复
点，就是 24 份全量——空间和停机窗口都付不起。（每个可回退的时间点
副本，下文称恢复点。）

存储系统的解法来自一个观察：绝大多数块在快照之后根本不会被改，为
它们提前复制毫无道理。等某个块真的要被改写时，再把旧块原样让给
快照即可。ZFS、btrfs（两个内置快照功能的主流文件系统）都把这条路
走成了标准能力，本实验实现它的最小版本。

## What

**定义**：写时复制快照是一种"拍快照不拷贝数据"的快照实现。它冻结
lba→块号 映射（LBA，Logical Block Address，逻辑块地址：上层使用的
块编号；映射表记录每个 LBA 的数据存放在哪个物理块），并把引用到的
块 refs+1。

之后写入发现 refs>1（有快照钉着）就分配新块接新数据，旧块原封不动
留给快照。由此得到三个性质：快照创建零拷贝、写入按需付费（只有被
改写的块才分裂）、回滚只需整体切换映射。

可以把 COW 想象成合租公寓的公共家具：搬走的人不搬家具，只在租约上
记"共有"；谁想改造一件，就自己买件新的，旧家具留给其他租客。

但和合租不同的是：这里的账精确到每一块数据，改造者还会把门牌
（映射）改成新地址，旧地址照常能找到旧家具——快照读到的永远是
改写前的内容。

![COW 写入决策](images/snapshot_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/16_cow_snapshot/images/snapshot_flow.html)
> （或本地打开 [`images/snapshot_flow.html`](images/snapshot_flow.html)）。

看图方法：主路径的分岔只看 refs。refs=1 独享 → 原地覆盖；refs>1
（有快照钉着）→ COW 分裂新块、新块号回填映射。旁路的 snapshot_create
（冻结映射 + 引用+1，正是它埋下 COW 的伏笔）与 rollback（映射整体
切回）分别挂在两侧。

一句话心智模型：**快照 = 冻结的映射 + 钉住的引用；COW = 放弃旧块，
而不是修改它。**

## When to Use

三个真实场景：

- **备份前打恢复点**：数据库、虚拟机的卷（volume，对外呈现为一块
  连续可读写空间的虚拟磁盘）在备份前拍快照，秒级完成、不中断业务，
  备份工具从快照读一致数据
- **高危操作前的保命符**：升级、批量改数前拍一份，出问题就回滚
- **找回"过去"的数据**：误删的文件从几分钟前的快照里读回

何时不适用：数据量小到全拷也只花几秒，直接 `cp` 一份更直白。

要"从快照拉起可写副本"，只读快照不够，用克隆（见
[18_snapshot_clone](../18_snapshot_clone/README.md)）；快照要分叉出多级
依赖，用快照树（见 [17_snapshot_tree](../17_snapshot_tree/README.md)）。

同类快照实现对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 全量拷贝 | 创建即复制全部数据，快照与源完全独立 | 数据量小；源会被彻底改写 |
| 重定向写 COW（本实验） | 写入落新块，旧块原地留给快照 | 快照读多、写入按需付费 |
| LVM（Linux 逻辑卷管理器）式先拷再写 | 第一次覆盖前先拷走旧块、再原地改 | 写路径省一次映射切换，可接受快照读绕道 |
| 文件树快照 | 目录与文件元数据一起进快照 | 按目录/文件粒度回滚（见 [filesystem 05](../../filesystem/05_cowfs/README.md)） |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./cow_snapshot.sh              # 一条龙：apply(剧本) -> observe(出图) -> verify(断言) -> clean
./cow_snapshot.sh verify       # 只跑断言：快照隔离 / COW 分裂 / 回滚指回 / 独占块回收
```

apply 重演剧本：写 lba0-3 → snap1 → COW 改写 → snap2 → 回滚 → 删除。删除一步的真实输出：

```
--- [7] snapshot_delete('snap2')：独占块 refs 归零回收 ---
  块账本: #0(refs=2), #1(refs=2), #2(refs=2), #3(refs=2)
  活跃 4 块 / 2048B，已回收 2 块
  回收 2 块: [4, 5]（snap2 独占的 v2 块）；snap1 与卷共享的 v1 块安然无恙
  引用计数不变式: 成立
```

verify 步骤的真实输出：

```
[PASS] 快照隔离: 快照后改写 lba1，快照读回 v1、卷读回 v2
[PASS] COW 分裂: v2 块被 s2 钉住（refs=2），改写 v3 触发 COW，旧块 #1 数据原封不动、refs 降为 1
[PASS] 回滚: 卷映射指回快照 s 时刻的块 #0，读回 v1；孤儿块 #2 归零回收
[PASS] 删除回收: snap2 独占块 [4, 5] 被回收，共享块 #0-#3 refs=2 幸存
[PASS] 不变式: 两个场景全块 refs 与映射引用数严格相等
5/5 断言通过 —— ref>1 才分裂（COW），ref=0 即回收：共享与保护两全
```

诚实预期：模拟器全部跑在内存字典里，不涉及真实磁盘延迟，也没有
持久化；输出中的 refs 数字与回收块号由固定剧本决定，每次运行逐字
一致。

observe 产出 `output/snapshot_chain.png`（三份映射分叉共享块池）与
`output/space_growth.png`（空间台阶：快照不动，COW 抬升，删除落回）。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `write(lba, data)` | 写路径，按 refs 分流，返回 `new` / `inplace` / `cow` |
| `snapshot_create(name)` | 冻结映射 + refs+1，零拷贝 |
| `rollback(name)` | 释放当前引用后切回快照映射，归零块当场回收 |
| `snapshot_delete(name)` | 只让独占块（只被它自己引用的块）归零回收 |
| `check_invariant()` | 对账：每个块的 refs == 引用它的映射数 |

## How It Works

整套机制的核心是写路径的三岔口（`cow_snapshot.py`）：

```python
def write(self, lba: int, data: bytes) -> str:
    old = self.volume.get(lba)
    if old is None:                          # 全新 LBA：直接分配
        self.volume[lba] = self._alloc(data)
        return "new"
    blk = self.blocks[old]
    if blk.ref_count > 1:                    # 有快照钉着：COW
        blk.ref_count -= 1                   # 旧块留给快照
        self.volume[lba] = self._alloc(data) # 新块接新数据
        return "cow"
    blk.data = data                          # refs==1：原地写
    return "inplace"
```

为什么以 `ref_count > 1` 作为分岔条件：refs==1 说明全池只有当前卷一
个使用者，原地覆盖不影响任何快照；refs>1 说明至少还有一份快照映射
指着这块，覆盖等于篡改历史，必须分裂。

verify 第 1、2 条的"快照读回 v1、卷读回 v2"就来自这次分裂；演示剧本
两次改写都断言 `mode == "cow"`——钉住才分裂。

快照三操作都只动映射和计数，不动数据本身：

- **snapshot_create**：拷映射表、每块 refs+1。拍完快照块池（所有
  视图共享的数据块仓库）纹丝不动——零拷贝，活跃空间 2048B 不变
- **rollback**：先释放当前引用（归零的孤儿块——引用已归零但还没
  出池（从池里删除）的块——当场回收），再把卷映射整体切回快照映射
- **snapshot_delete**：只让独占块回收，共享块只减引用。删 snap2 回
  收 [4,5]，snap1 与卷共享的 #0-#3 幸存

引用计数不变式（invariant，任何时刻都必须成立的等式）是整套机制的
账本：**每个块的 refs == 引用它的人数（卷 + 所有快照的映射数）**。
`check_invariant()` 把两侧各数一遍对账。易错点：回滚时"当前卷释放
引用"与"快照映射钉住"两步都要做，漏掉任意一步立刻失衡。

## Pitfalls & Q&A

踩坑清单（开发中真实踩到）：

- **回滚会制造孤儿块**：第一版 rollback 减引用后不回收归零块，不变
  式立刻失衡——refs 归零必须当场回收，修正后多了一条免费断言
- **对 refs=1 的块断言 COW 必挂**：verify 第一版断言第二次改写也是
  COW，实际那次的新块 refs=1，走原地覆盖——每个断言先在心里过一遍
  refs 的值
- **512B 字符串忘了 encode**：`str.ljust` 出来还是 str，`alive_bytes()`
  与 `.decode()` 先后炸错——模拟器坚持全程 bytes，读回展示统一截断

深入问答：

**Q：为什么快照创建是 O(1)（常数时间，与数据总量无关）？**
代价被推迟并摊薄到后续每一次写入：只有真正改写的块才付"分裂"的
成本。快照的本质是把"一次性巨额拷贝"换成"按需小额复制"——fork
（Unix 进程自我复制的机制）与 ZFS 都是这一思路。

**Q：refs 减到 0 的块为什么能立刻回收？**
refs==0 意味着没有任何映射能再到达它——不可达即垃圾。回收时机精确
且局部（不需要全局 GC——Garbage Collection，垃圾回收，全池扫描找
无人引用的数据），快照删除"瞬间完成"就在于：只是删几个 dict 条目。

**Q：与 LVM 式快照、文件树快照差在哪？**
本实现是重定向写（RoW，Redirect-on-Write）：写入落新块、旧块原地
不动；LVM 传统快照是"先拷旧块再原地改"，写路径省一次映射更新，
快照读却要绕道。选型对比见 When to Use 的表。

文件树快照（cowfs，见
[filesystem 05](../../filesystem/05_cowfs/README.md)）以目录与 inode
（文件的元数据结构，记录数据存放在哪些块上）参与快照；本实验以卷
为中心、只有一层映射——层不一样，账本同源。

**Q：这条快照链离生产还差什么？**
差持久化与崩溃一致性（crash consistency：任何时刻断电，各部分数据合
起来仍然自洽）：refs、映射都在内存里，断电全丢。

元数据要进 WAL（Write-Ahead Log，预写日志：先记日志再改数据），思路
见 [03_block_mapping](../03_block_mapping/README.md)。

回收要考虑崩溃后重建，见
[14_index_rebuild](../14_index_rebuild/README.md)。生产 COW 还要
处理写放大（write amplification：实际写进介质的数据量大于上层写入
量）与碎片化。

这两件事由快照树与调度器接力：分叉与删中间节点见
[17_snapshot_tree](../17_snapshot_tree/README.md)，定时拍与到期删见
[20_snapshot_scheduler](../20_snapshot_scheduler/README.md)。
