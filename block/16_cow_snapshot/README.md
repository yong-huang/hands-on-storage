# 16 · 写时复制（COW）快照：ref>1 才分裂，ref=0 即回收

> 实验 15 的去重让块学会了共享——指纹命中的块可以有很多"主人"。
> 但共享有代价：改写一个被别人引用的块，等于偷偷改了所有人的数
> 据。快照是这个问题的高分答案：**拍快照不拷贝数据**，只冻结
> lba→块号 映射 + 把引用到的块 refs+1；之后写入发现 refs>1 就写
> 时复制——新块接新数据，旧块原封不动留给快照。本实验把这条快照
> 链完整拍出来：写入 → snap1 → COW → snap2 → 回滚 → 删除回收。

## 1. 为什么需要它

把快照实现成全量拷贝，1TB 卷就要先拷 1TB——生产环境没人这么干。
COW 的核心洞察是：**数据不会被"改"，只会被"放弃"**——写入不覆盖
被共享的块，而是分配新块、把映射指过去，旧块留在原地，自然成为快
照的世界：快照创建 O(1)、写入按需付费（只有被改写的块才分裂）、
回滚 = 切映射。支撑这一切的账本只有一个字段 `ref_count`，与一条
不变式等价：**每个块的 refs == 引用它的映射数（卷 + 所有快照）**
——ZFS/btrfs 快照共同的基石，也是本实验 verify 的压轴断言。本实
验以卷为中心、无文件树（filesystem 系列 05 的 cowfs 是文件树视角）。

## 2. 总览：核心机制一图看懂

![COW 写入决策](images/snapshot_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/16_cow_snapshot/images/snapshot_flow.html)
> （或本地打开 [`images/snapshot_flow.html`](images/snapshot_flow.html)）。

看图方法：主路径的分岔只看 refs。refs=1 独享 → 原地覆盖；refs>1
（有快照钉着）→ COW 分裂新块、新块号回填映射。下方旁挂
snapshot_create（冻结映射 + 引用+1，正是它埋下 COW 的伏笔）与
rollback（映射整体切回）。一句话心智模型：**快照 = 冻结的映射 +
钉住的引用；COW = 放弃旧块，而不是修改它。**

## 3. 快速开始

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

observe 产出 `output/snapshot_chain.png`（三份映射分叉共享块池）与
`output/space_growth.png`（空间台阶：快照不动，COW 抬升，删除落回）。

## 4. 核心概念

### 写路径：三岔口

LBA 无块 → 分配新块（`new`）；refs=1（只有卷在用）→ 原地覆盖
（`inplace`）；refs>1（有快照钉着）→ 旧块 refs-1、新块接新数据
（`cow`）。演示剧本两次改写都断言 `mode == "cow"`：钉住才分裂。

### 引用计数不变式：整套机制的账本

`check_invariant()` 把卷和所有快照的映射数一遍，与块头的 refs 对
账，任何快照操作后都必须平衡。易错点：回滚时"当前卷释放引用"和
"快照映射钉住"两步都要做，漏掉任意一步立刻失衡。

### 快照三操作：只动映射，不动数据

snapshot_create 拷映射、refs+1（零拷贝，活跃空间 2048B 纹丝不动）；
rollback 释放当前引用（归零的孤儿块当场回收）再钉住快照映射；
snapshot_delete 只让**独占块**归零回收——删 snap2 回收 [4,5]，共享的 #0-#3 幸存。

## 5. 关键代码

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

坑清单（开发中真实踩到）：

- **回滚会制造孤儿块**：第一版 rollback 减引用后不回收归零块，不
  变式立刻失衡——refs 归零必须当场回收，修正后多了一条免费断言；
- **对 refs=1 的块断言 COW 必挂**：verify 第一版断言"快照后写一
  次"之后的第二次写入也是 COW——其实那次改写的新块 refs=1，走
  的是原地覆盖。每个断言都要先在心里过一遍 refs 的值；
- **512B 字符串忘了 encode**：`str.ljust` 出来还是 str，`alive_bytes()`
  与 `.decode()` 先后炸错——模拟器坚持全程 bytes，payload 刷屏
  则读回展示统一截断成 `v1@lba1…(512B)`。

## 6. 文件结构

```
16_cow_snapshot/
├── README.md                        # 本文档
├── cow_snapshot.sh                  # 主演示脚本：apply/observe/verify/clean
├── cow_snapshot.py                  # 核心：Block/CowVolume + 演示剧本
├── viz.py                           # 独立可视化：快照链分叉图 + 空间演化台阶图
├── images/
│   ├── snapshot_flow.workflow.json  # 图源（Typed JSON IR）
│   ├── snapshot_flow.html           # 交互版工作流
│   └── snapshot_flow.svg            # 双主题矢量版（README 内嵌）
└── output/                          # 运行产物（./cow_snapshot.sh 生成）
    ├── snapshot_chain.png           # 三份映射分叉指向共享块池
    └── space_growth.png             # 活跃块数/字节随剧本步骤的台阶曲线
```

## 7. 深入要点

**Q：为什么快照创建是 O(1)？代价去哪了？**
代价被推迟并摊薄到后续每一次写入：只有真正改写的块才付"分裂"的
成本。快照的本质是把"一次性巨额拷贝"换成"按需小额复制"（fork、
ZFS 同款思路）。

**Q：refs 减到 0 的块为什么能立刻回收？**
refs==0 意味着没有任何映射能再到达它——不可达即垃圾。引用计数回
收时机精确且局部（不需要全局 GC 扫描），快照删除"瞬间完成"的
原因也在此：回收只是删除几个 dict 条目。

**Q：与 LVM 式 COW、filesystem 系列 05 的快照差在哪？**
本实现是重定向写（RoW）：写入落新块，旧块原地不动；LVM 传统快照
是"先拷旧块再原地改"，写路径省一次映射更新，快照读却要绕道。
filesystem 05 的 cowfs 以文件树为中心（目录/inode 参与快照），本
实验以卷为中心、只有一层 lba→块号 映射——层不一样，账本同源。

**Q：这条快照链离生产还差什么？**
差持久化与崩溃一致性：refs、映射都是内存 dict，断电全丢——元数
据要进 WAL/位图（实验 03 思路），回收要考虑崩溃后重建（实验 14
的指纹自证）；生产 COW 还要处理写放大与碎片化，是 17 的接力棒。

## 8. 总结

本实验用一条引用计数不变式撑起完整的快照生命周期：snapshot_create
零拷贝冻结映射、COW 只在 refs>1 时分裂、rollback 切回旧映射并回收
孤儿块、snapshot_delete 只回收独占块 [4,5]——共享与保护不再互相牺牲。

下一篇 [17_snapshot_tree](../17_snapshot_tree/README.md)：单条快照
链够用了，但生产要分叉、要克隆、要删中间节点——快照链长成快照树。
