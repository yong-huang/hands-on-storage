# 02 · 磁盘块管理器：位图与三种分配策略

> 上一篇的 inode 手里攥着一把"数据块指针"，本篇回答指针指向的那些块**从哪来、
> 回哪去**：位图怎么记账、请求 n 个连续块时怎么挑地方，以及为什么同样多的
> 空闲块，有的策略越用越碎、有的还能守住大块。

## 1. 为什么需要它

文件在文件系统眼里不是"字节流"而是"块列表"。写一个文件 = 找到空闲块、登记、
把块号记进 inode。这个"找"的动作每天发生百万次，策略选错，磁盘就从"大块空旷"
退化成"处处holes"——**空闲空间明明够，文件却写不进去**，因为分配要求连续。

理解位图 + 分配策略，是理解一切"空间管理器"的入场券：文件系统的块分配器、
数据库的表空间、内存的页帧分配，全是同一个模型换了名字。本实验用 256 块的
模拟磁盘把这三种经典策略跑给你看，碎片化直接量化成分数。

## 2. 总览：核心机制一图看懂

![allocate 的旅程](images/alloc_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/02_disk_block_manager/images/alloc_flow.html)
> （或本地打开 [`images/alloc_flow.html`](images/alloc_flow.html)）。

看图方法：一次 `allocate(size)` 先顺序扫位图得到**同一份**空闲区间表，然后
三种策略按各自口味挑一个区间——First 挑第一个放得下的，Best 挑最小的放得下
的，Worst 挑最大的；选中后登记位图，顺带重算碎片化评分。

一句话心智模型：**位图是账本，扫描是盘点，策略是挑房间——First 图快，Best 图
合身，Worst 图留大件。**

## 3. 快速开始

```bash
./disk_block_manager.sh              # 一条龙：apply(模拟) -> observe(对比图) -> verify(断言) -> clean
./disk_block_manager.sh apply        # 三策略各跑 30 分配 + 40% 释放 + 10 再分配
./disk_block_manager.sh verify       # 只跑断言：三种口味各挑各的区间
```

apply 的真实输出（随机种子 42，**每次运行数字完全一致**）：

```
First Fit:
  Used: 155, Free: 101
  Fragmentation: 0.426
Best Fit:
  Used: 160, Free: 96
  Fragmentation: 0.365
Worst Fit:
  Used: 146, Free: 110
  Fragmentation: 0.482
```

**Best Fit 碎片最低（0.365），Worst Fit 最高（0.482）**——但三者的利用率
（Used/256）几乎一样。差别不在"用了多少"，在"剩下的还连不连续"。

observe 步骤产出三张对比图（`output/`）：`viz_heatmaps.png`（三策略最终布局
并排）、`viz_metrics.png`（碎片/利用率柱状图）、`viz_timeline.png`（分配-释放
-再分配全程使用量曲线，失败时曲线走平）。

## 4. 核心概念

### 位图（Bitmap）

`np.zeros(256, dtype=np.int8)`：0 空闲、1 占用。256 块只要 256 字节，查询与
翻转都是 O(1)。ext4/FAT32 里块位图就排在 superblock 之后，是最基础的元数据。
本实验初始化时随机预占 30% 块，模拟"磁盘上已有数据"的碎片环境。

### 空闲区间扫描

`_find_free_regions()` 顺序扫一遍位图，输出 `[start, end, len]` 列表——所有
策略共用这一份扫描结果，O(n) 一趟。这是"策略只决定怎么挑，不决定怎么看"的
分层：扫描逻辑与挑选逻辑解耦。

### 三种适应策略

| 策略 | 规则 | 优点 | 代价 |
|------|------|------|------|
| First Fit | 第一个放得下的 | 快，扫到就用 | 低位地址堆小碎片 |
| Best Fit | 最小的放得下的 | 剩余浪费最小 | 全表遍历；切出"垃圾碎屑" |
| Worst Fit | 最大的区间 | 剩余仍是较大块 | 大块被快速消耗 |

验证方法：`./disk_block_manager.sh verify` 在手工摆好的位图（空洞
[2..5]、[10..20]、[30..32]）上请求 3 块，断言三者分别选中 2、30、10——
各口味各挑各的。

### 碎片化评分

`碎片化评分 = 空闲区间数 / 空闲块数`，越低越连续：全部空闲块连成一片时趋近
0，每块各自为政时为 1。**它度量的是"形状"，不是"多少"**——利用率相同的一块
磁盘，评分可以差出一倍。

## 5. 关键代码

```python
def allocate(self, size):
    regions = self._find_free_regions()          # 先盘点
    fits = [r for r in regions if r[2] >= size]  # 再筛"放得下"
    if not fits:
        return None                              # 连续 n 块没有——直接失败
    if self.strategy == 'first_fit':
        chosen = fits[0]
    elif self.strategy == 'best_fit':
        chosen = min(fits, key=lambda r: r[2])   # 最小的放得下
    else:
        chosen = max(fits, key=lambda r: r[2])   # 最大的
    # 登记位图、写 history，返回块号列表
```

坑清单：

- **"总空闲够"不等于"能分配"**：需要连续 n 块，零散空闲再多也凑不出来——
  这是本实验所有失败的根源；
- 评分低 ≠ 一定好：Best Fit 切出的碎屑块（1~2 块）几乎不可再利用，评分却
  未必反映这种"死空间"；
- `random.seed(42)` + `np.random.seed(42)` 双种子才能完全复现——Python `random`
  管分配序列，NumPy 管初始碎片，少一个都会漂。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                             # 本文档
├── disk_block_manager.sh                 # 主演示脚本：apply/observe/verify/clean
├── disk_block_manager.py                 # 核心：位图 + 三策略 + 单策略模拟
├── viz.py                                # 独立可视化：三策略对比热力图/指标/时间线
├── images/
│   ├── alloc_flow.workflow.json          # 图源（Typed JSON IR）
│   ├── alloc_flow.html                   # 交互版流程图
│   └── alloc_flow.svg                    # 双主题矢量版（README 内嵌）
└── output/                               # 运行产物（./disk_block_manager.sh 生成）
    ├── disk_heatmap_first_fit.png        # apply：First Fit 最终布局
    ├── disk_heatmap_best_fit.png         # apply：Best Fit 最终布局
    ├── disk_heatmap_worst_fit.png        # apply：Worst Fit 最终布局
    ├── fragmentation_comparison.png      # apply：碎片化对比柱状图
    ├── viz_heatmaps.png                  # observe：三策略并排热力图
    ├── viz_metrics.png                   # observe：碎片化/利用率指标
    └── viz_timeline.png                  # observe：操作时间线
```

## 7. 深入要点

**Q：既然碎片化不可避免，真实文件系统为什么还能工作？**
现代文件系统早就放弃"文件必须连续"：ext4 用 extent（一段连续区间）+ 索引树
把不连续的 extent 串起来；代价是随机读变多。本实验的"分配失败"在 ext4 里
表现为"文件被打碎成多个 extent"，而非失败。

**Q：Linux 内存管理为什么用伙伴系统（Buddy System）？**
伙伴系统按 2 的幂切分和合并，释放时"找到伙伴就合并"，把碎片治理做进了释放
路径——本质是 First Fit + 硬性块大小梯度 + 自动合并，牺牲粒度换速度和低碎片。

**Q：Worst Fit 有翻盘场景吗？**
有：负载是"偶尔来一个大请求 + 大量小请求"时，Worst Fit 保住了大块，大请求
不用失败。它的衰落是因为实践里大请求往往迟于碎片化到来，等不到那一天。

**Q：SSD 时代还需要关心碎片吗？**
闪存没有寻道成本，"物理碎片"几乎无害；但两层逻辑仍在：FTL 内部要做垃圾回收
和磨损均衡（本质还是块管理），且逻辑碎片会放大读写请求数，依然拖性能。

**Q：为什么评分不直接用"最大空闲区间长度"？**
那个指标更贴近"还能不能分配大文件"，但只反映最好的一面；区间数/块数反映整体
破碎程度。工程上两个都看——ext4 的 `e4defrag` 报告就是两者并列。

## 8. 总结

本实验把"空间从哪来"变成了一道可量化的小题：位图记账、扫描盘点、策略挑选、
评分复盘。真机数字站队 Best Fit（0.365），但真正带走的是**"碎片是形状不是
数量"**这个观察角度。

下一篇 [03_wal_journal](../03_wal_journal/README.md)：位图改到一半突然断电
怎么办？——预写日志（WAL）与 ARIES 三阶段恢复，让"改一半"永远能退回去。
