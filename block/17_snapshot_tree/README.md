# 17 · 快照树与级联快照：一棵树管住多级快照的依赖与空间

> 实验 16 的 CoW 快照是一条独苗直线链：想拉多份独立历史、或安全清掉
> 中间某一代就露怯了——删中间一代要一路合并差异。本实验把快照组织成
> **树**：create/branch 随处分叉、节点带 parent/children，块池引用计数
> 记账。实测：三次快照零拷贝，删叶子回收 3 块、池 13→10，中间删除被拒。

## 1. 为什么需要它

快照的价值在"秒级创建、几乎零空间"，前提是**多份快照共享底层数据**；
快照多了必须回答三问：怎么组织（谁依赖谁）、怎么回收（删一个能释放
多少 → 只有独占块）、怎么兜底（中间快照被下游依赖 → 删除守卫）。
btrfs、ZFS 都用"快照树 + 引用计数"作答——本实验把它造出来。

## 2. 总览：核心机制一图看懂

![快照树架构](images/snapshot_tree.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/17_snapshot_tree/images/snapshot_tree.html)
> （或本地打开 [`images/snapshot_tree.html`](images/snapshot_tree.html)）。

看图方法：卷 `create()` 出 s1，s1 `branch()` 出 s2a/s2b，每次只引用
+1；叶子 s2a 删后独占 3 块出池（13→10），中间 s1 被删除守卫拒绝。

一句话心智模型：**快照树 = 父子指针管依赖 + 引用计数管空间——共享零
拷贝，回收只回收独占。**

## 3. 快速开始

```bash
./snapshot_tree.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./snapshot_tree.sh verify       # 只跑断言：分支隔离 / 删除守卫 / 叶子回收 / 空间对账
```

apply 重演演示剧本：卷写 8 块基线 → create s1 → branch s2a/s2b →
两分支各自写入 → 删中间被拒 → 删叶子回收。真实输出（每次运行确定一致）：

```
--- [3] 两分支各自写入（LBA 冲突也互不干扰）---
  s2a LBA0 = 's2a-w0-9042'
  s2b LBA0 = 's2b-w0-1041'
  s1  LBA0 = 'gen0-lba00-2951'  <- 上游不受影响

--- [5] 删除叶子 s2a -> 独占块回收、共享块只减引用 ---
  s2a 独占块 3 个 refcount 归零，出池回收；池 13 -> 10 块
```

verify 步骤的真实输出：

```
[PASS] 分支隔离: s2a/s2b 同写 LBA0 互不干扰，s1 与卷不受影响
[PASS] 删除守卫: s1 有子节点 s2a/s2b，delete 被 RuntimeError 拒绝
[PASS] 叶子回收: 删 s2a 回收 3 个独占块，块池 13 -> 10
[PASS] 共享保全: 共享块只减引用，s1/s2b 基线数据读回无损
[PASS] 空间对账: s2b 独占 2/共享 6；Σ独占 2 + 共享种数 8 = 池 10
[PASS] 剧本对账: 删 s2a 回收 3 块，池 13 -> 10，与断言剧本一致
6/6 断言通过 —— 快照树用引用计数管共享，用依赖关系管删除
```
observe 产出 `output/tree_structure.png`（快照树依赖结构）与 `output/space_by_snapshot.png`（独占/共享堆叠条）。

## 4. 核心概念

### 不可变块 + 引用计数

块一旦写入就不再改写（写 = 分配新块），这是共享的前提——块若可变，
上游快照读到的内容会被下游写坏。块池里每个 `PoolBlock(data, refcount)`
的 `refcount` 回答"几个节点指着这块"：fork 时 +1，节点改写/删除时 -1，
归零出池。验证方法：verify 第 4 条断言删 s2a 后 s1/s2b 基线数据读回
无损。易错点：写节点时**旧块要 -1**——漏了这步，被覆盖的旧块永远
回收不掉（存储版内存泄漏）。

### create / branch：树形分叉

`create(name)` 从工作卷拍一级快照，`branch(name, parent)` 从任意快照
再分叉。`_fork` 只做两件事：复制 `lba → block_id` 映射表 + 每块引用
+1。8 块 × 3 份快照，数据仍是 8 块——映射表浅共享是关键。

### 删除语义：守卫 + 回收（拒绝路线）

```python
if node.children:                       # 删除守卫：有子即拒
    raise RuntimeError(f"拒绝删除 {name}: 子快照仍依赖它")
freed = sum(self._unref(bid) for bid in node.table.values())  # 只回收独占
```

叶子可删（独占块归零出池，共享块只减引用）；中间快照必须拒绝。另一条
路是"merge 后删"（差异压给子节点），留给实验 20 的调度清理课题。

### 空间口径：占用 = 独占块数

`usage()` 返回 `(独占, 共享)`，快照占用只数独占块（refcount==1）。全局
恒等式：**池大小 = Σ各节点独占 + 共享种数**。删 s2a 后终态 0+0+2 独占
+ 8 共享种 = 10 块，分毫不差。

## 5. 关键代码

```python
def delete(self, name: str) -> int:
    node = self.nodes.get(name)
    if node.children:                      # 删除守卫：有子即拒
        raise RuntimeError(f"拒绝删除 {name}：子快照 ... 仍依赖它")
    freed = sum(self._unref(bid) for bid in node.table.values())
    self.nodes[node.parent].children.remove(name)
    del self.nodes[name]
    return freed                           # 回收的独占块数
```

坑清单（开发中真实踩到）：

- **verify 的写入序列必须和演示剧本逐 LBA 一致**：第一版 verify 里
  s2a 只写 1 个 LBA，池断言 13 实际 12，当场挂——对账数字来自剧本，
  剧本改一步断言就得跟着改；
- **viz.py 把柱子下标当 dict 键**：`st.deleted[i]` 报 KeyError，键是
  快照名 `st.deleted[names[i]]`；
- **架构图第一版对角线交叉 + 中文标签压框**：s1→s2b 与 s2a→pool 必然
  相交，调 fromSide 两次无效——重排网格（pool 挪到第二行左端、守卫
  降级为 s1 的 tag）后交叉消失；竖边标签按诊断的 `labelAt` 挪出即过。

## 6. 文件结构

```
17_snapshot_tree/
├── README.md                            # 本文档
├── snapshot_tree.sh                     # 主演示脚本：apply/observe/verify/clean
├── snapshot_tree.py                     # 核心：SnapshotTree/SnapNode/PoolBlock + 演示剧本
├── viz.py                               # 独立可视化：快照树结构 + 独占/共享堆叠条
├── images/
│   ├── snapshot_tree.architecture.json  # 图源（Typed JSON IR）
│   ├── snapshot_tree.html               # 交互版架构图
│   └── snapshot_tree.svg                # 双主题矢量版（README 内嵌）
└── output/
    ├── tree_structure.png               # 快照树：依赖、分叉与删除回收
    └── space_by_snapshot.png            # 各快照独占/共享空间堆叠条
```

## 7. 深入要点

**Q：为什么中间快照宁可拒绝也不自动合并？**
merge 要把差异块改挂到子快照，差异越大越慢、中途断电还会留下半合并
状态；拒绝是 O(1)、绝对安全。ZFS destroy 非叶子同样要求先删子代。

**Q：删一个快照能回收多少空间？快照本身又花多少？**
每份快照只多一张映射表（16 个 LBA 槽）+ 每块 refcount 加 1，元数据
O(LBA)、数据 0 字节；删除恰好回收它的独占块（s2a 的 3 块），共享块只
减引用——想多回收就得连下游一起剪枝，或 merge 转嫁引用（代价见上）。

**Q：refcount 由谁维护、写路径变贵了吗？**
写路径 = 分配新块 + 旧块 -1，两次 O(1) 内存操作。btrfs 用树节点级
backref 代替全局计数避免热块争抢，语义相同。

## 8. 总结

本实验把快照从"一条链"升级为"一棵树"：parent/children 管依赖、
refcount 管共享、删除守卫管安全——三次快照零拷贝，删叶子回收 3 块、
池 13→10，"Σ独占 + 共享种数 = 池大小"被 verify 钉死。快照有了家谱，
branch 本身已是"可写快照"，clone 还会走得更远。

下一篇 [18_snapshot_clone](../18_snapshot_clone/README.md)：想"从某个
时间点拉起一套可写副本"就得克隆——共享源块、写时分配，再用一张
diff 位图逐 LBA 对账两边差异。
