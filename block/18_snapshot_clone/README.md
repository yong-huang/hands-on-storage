# 18 · 快照克隆与差异比对：永不过期的快照，写时才分配

> 实验 17 的快照树把依赖管得井井有条，但节点仍是只读保险片："从这个
> 时间点拉起一套可写副本"——起测试环境、开实验沙箱、改完再合回——
> 就卡住了。本实验实现 clone：创建时与源**共享全部块**（引用 +1、零
> 拷贝），写时才分配新块，再用 diff 位图按 LBA 对账。实测：克隆创建
> 零新空间，双边写入后 popcount = 6，对账分毫不差。

## 1. 为什么需要它

快照回答"过去长什么样"，克隆回答"从过去长出新分叉"：虚拟机链接克隆、
数据库派生副本、容器镜像层，全是同一招——**初始共享、写时分配**。
做对三件事：创建绝不拷数据；任何一侧写入不穿透另一侧；差异能精确
算清。本实验用 ~200 行 Python 把这三件事落地并可验证。

## 2. 总览：核心机制一图看懂

![克隆与差异比对](images/clone_diff.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/18_snapshot_clone/images/clone_diff.html)
> （或本地打开 [`images/clone_diff.html`](images/clone_diff.html)）。

看图方法：主路径从快照基线出发——克隆只做引用 +1（零拷贝）；原卷与
克隆各自独立写（LBA3 双边各写各的新块）；diff 逐 LBA 比对进一张
32 bit 位图，popcount 即差异块数。一句话心智模型：**克隆 ≈ 永不过期
的快照 + 写时分配——共享靠引用、差异靠位图。**

## 3. 快速开始

```bash
./snapshot_clone.sh             # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./snapshot_clone.sh verify      # 只跑断言：克隆一致 / 写不越界 / 位图精确 / 对账
```

apply 演示剧本：卷写 20 块基线 → 快照 → 克隆 → 双边写 → 位图比对：

```
--- [2] 打快照 snap1，再 clone_from 克隆 ---
  克隆创建后块池仍 20 块；每块 refcount=3（卷/快照/克隆）的有 20 块
  克隆与原卷逐块读比对（32 个 LBA）: 全部一致

--- [4] diff 位图比对 + 数字对账 ---
  位图标记的 LBA: 3,5,8,15,19,27
  对账: 快照基线 20 块 = 仍共享 15 + 已分叉 5
  克隆独占块 4 个（写时分配），块池共 27 块
```

verify 步骤的真实输出：

```
[PASS] 克隆一致: 32 个 LBA 逐块同源、块池仍 20 块，refcount 全为 3
[PASS] 写不越界: 克隆/卷各自新块，快照读回旧值，克隆独占 4 块
[PASS] 位图精确: 差异位 = {3,5,8,15,19,27}，恰为双边写入的 LBA
[PASS] 对账: 差异 6 == popcount，基线 20 = 共享 15 + 分叉 5
[PASS] 快照只读: snap.write 被 TypeError 拒绝，旧值基准安全
[PASS] 剧本对账: 共享 15 / 差异 6，与断言剧本一致
6/6 断言通过 —— 克隆 = 永不过期的快照 + 写时分配，位图算清每一块
```
observe 产出 `output/clone_relation.png`（克隆共享/分叉三视图）与 `output/diff_heatmap.png`（diff 位图热力图）。

## 4. 核心概念

### 可写克隆：创建即共享

`clone_from(snapshot)` = 复制一张 `lba → block_id` 映射表 + 每块引用
+1。20 块的源，克隆后块池仍是 20 块——"秒级派生"由此而来。易错点：
retain 必须覆盖**每一个 LBA**，漏一个，将来释放时会把源还在用的块提前
出池。

### 写时分配与引用纪律

写路径（`BlockView.write`）：分配新块 → 旧块引用 -1 → 改映射。块不可
变，写永不穿透：克隆写 LBA8 后，快照读 LBA8 仍是旧值。易错点：**旧块
-1 别漏**——漏了 release，池里留下永远回收不掉的幽灵块。

### diff 位图与对账口径

```python
def diff_bitmap(a, b):
    return [1 if a.read(i) != b.read(i) else 0 for i in range(NUM_LBA)]
```

按**内容**比较而非块号——两边写相同数据时不误报。位图覆盖全部 32 个
LBA，一侧稀疏、一侧已写（LBA27）也会被标记；差异 = popcount。对账：
基线 20 = 共享 15 + 分叉 5；差异 6 = 分叉 5 + 新写稀疏位 1。LBA3
双边都写过也只数一次——按 LBA 归类，不按写入次数。

## 5. 关键代码

```python
class Clone(BlockView):
    def __init__(self, store, name, source: Snapshot):
        super().__init__(store, name)
        for lba, bid in source.table.items():   # 全共享：引用 +1
            store.retain(bid)
            self.table[lba] = bid
    def exclusive_blocks(self):                 # 写时分配出来的增量
        return sum(1 for bid in self.table.values()
                   if self.store.blocks[bid].refcount == 1)
```

坑清单（开发中真实踩到）：

- **对账口径第一次写错**：想当然写"共享 + 差异 = 基线 20"，一跑是
  15+6=21——LBA27 不在基线里。改为"基线 = 共享 + 分叉；差异 = 分叉
  + 新写稀疏位"才自洽；
- **diff 按块号还是按内容**：按块号会把"两边写了相同数据"误报为差异，
  `read(i) != read(i)` 比 `table[i] != table[i]` 更诚实；
- **dataflow 图首版踩三条规则**：flow 漏 label 直接 validate 不过；
  跨两行用 straight 画出对角线触发 orthogonal-arrows 失败，换
  vertical-channel 走 L 形；重复标签贴线 0px，删冗余边并 labelDy 错开。

## 6. 文件结构

```
18_snapshot_clone/
├── README.md                          # 本文档
├── snapshot_clone.sh                  # 主演示脚本：apply/observe/verify/clean
├── snapshot_clone.py                  # 核心：BlockStore/BlockView/Volume/Snapshot/Clone + diff
├── viz.py                             # 独立可视化：克隆关系三视图 + diff 位图热力图
├── images/
│   ├── clone_diff.dataflow.json       # 图源（Typed JSON IR）
│   ├── clone_diff.html                # 交互版数据流图
│   └── clone_diff.svg                 # 双主题矢量版（README 内嵌）
└── output/
    ├── clone_relation.png             # 三视图逐 LBA 共享/分叉对齐图
    └── diff_heatmap.png               # diff 位图热力图
```

## 7. 深入要点

**Q：克隆和可写快照是一回事吗？**
语义几乎相同（都是 CoW 分叉），差别在管理身份：快照挂在前代时间线上
（受删除守卫约束），克隆是独立命名的卷（可再快照、再克隆、回写合并）。
VMware 链接克隆、ZFS clone 同此分法。

**Q：克隆创建后，谁付第一笔空间账？**
谁先写谁付：写入者独占新块（refcount==1），旧块留给其他视图。克隆
独占块数就是它的"增量足迹"——本例 4 块，恰为它写过的 4 个 LBA。

**Q：怎么把克隆的修改合回源？**
按 diff 位图回放：把克隆侧每个差异 LBA 的新块写回源卷。位图就是合并
的"变更清单"——也是实验 17 埋的"merge 后删"的实现基础。

**Q：refcount 会成为瓶颈吗？**
本实验是池级字典，O(1) 但有争抢；真实系统（btrfs backref、ZFS
bpobj）把计数摊进元数据树，批量加减、延迟落盘，语义相同。

## 8. 总结

本实验把"只读保险片"升级成"可写分叉"：clone_from 零拷贝拉起副本、
写时才分配新块、diff 位图把差异算到个位——克隆创建后块池仍 20 块，
双边写后共享 15、差异 6，popcount 与统计分毫不差。快照家族既能"回到
过去"，也能"长出未来"。

下一篇 [19_consistency_group](../19_consistency_group/README.md)：
克隆再好也只是单卷视角——转账跨两卷，各拍各的快照恢复后钱会凭空
消失。一致性组用一个全局 commit_seq 把多卷钉在同一个原子点上。
