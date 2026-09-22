# 22 · 空间回收（UNMAP/TRIM）：delete ≠ 自动回收，要显式 TRIM

> 实验 21 的瘦卷"写时才分配"省下了未写空间，但它有一半真相没说完：
> **占用只增不减**。文件系统 delete 一个文件只是卷内元数据的变动，
> 物理块依旧被映射着——池再紧张也不会还给你。存储需要一条显式的
> "不要了"通道：UNMAP/TRIM。本实验实现 `unmap(lba)` 与
> `unmap_range(lba, n)`：解除映射、物理块回空闲池、读已 unmap 块
> 返回全零；并实测"散布 vs 整段删除"——同样回收 16 块，碎片率
> 0.300 vs 0.050。

## 1. 为什么需要它

瘦卷解决"空间何时给"，UNMAP 解决"空间何时还"。上层删除数据后如果
不发 TRIM，存储层永远不知道哪些块成了垃圾：SSD 的 GC 拿不到可擦除
页、瘦池的水位只涨不降。Linux 的 `fstrim`、虚拟化 discard、云盘
UNMAP 全是同一条通道。本实验把它做成可验证的 Python：5 条断言钉住
"读全零、账实对账、幂等、碎片方向性、回收即复用"。

## 2. 总览：核心机制一图看懂

![UNMAP 工作流](images/unmap_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/22_space_reclaim/images/unmap_flow.html)
> （或本地打开 [`images/unmap_flow.html`](images/unmap_flow.html)）。

看图方法：沿主路径走一次 UNMAP 请求。范围校验拒绝越界、幂等跳过
未写块 → 逐块解除 LBA→物理块映射（只有已写且仍映射的块才真正
回收）→ 物理块回空闲池立即可复用 → 重算占用与碎片率。

一句话心智模型：**delete ≠ 自动回收——要显式 TRIM/UNMAP，存储才知道哪些物理块可以还给空闲池。**

## 3. 快速开始

```bash
./space_reclaim.sh              # 一条龙：apply(演示) -> observe(出图) -> verify(断言) -> clean
./space_reclaim.sh verify       # 只跑断言：TRIM 语义 / 回收对账 / 幂等 / 碎片方向 / 回收复用
```

apply 演示剧本（卷 64 个 LBA，先写满 0..39，再散布删 16 块，种子
固定每次一致）。节选：

```
  op 1  unmap( 8) 回收 1 块 -> 占用 39, 碎片率 0.080
  op16  unmap(21) 回收 1 块 -> 占用 24, 碎片率 0.300
  散布删除后: 占用 24 / 空闲 LBA 40 / 空闲区 12 段 / 碎片率 0.300

--- [3] 整段删除对照：unmap_range(0, 16) ---
  对比: 同样回收 16 块，散布碎片率 0.300 vs 整段 0.050（差 0.250）
```

verify 步骤的真实输出：

```
[PASS] TRIM 语义: unmap 后 LBA 7 读回全零，物理块已归还
[PASS] 回收对账: unmap_range(5,10) 命中已写 5 块，占用 10 -> 5
[PASS] 幂等: 重复 unmap 回收 0 块，占用 0 与碎片率 0.016 不变
[PASS] 碎片方向性: 散布 0.300 > 整段 0.050（同样回收 16 块，空闲被切成 12 段 vs 2 段）
[PASS] 回收复用: unmap 4 块归池后立即被新写复用；越界范围被 ValueError 拦截
5/5 断言通过 —— 文件系统 delete ≠ 自动回收：要显式 UNMAP/TRIM
```

observe 产出 `output/before_after.png`（回收前后映射网格对比，× 标
删除位置）与 `output/frag_curve.png`（占用与碎片率双轴曲线，附整段
删除对照虚线）。

## 4. 核心概念

### TRIM 语义：删过的块读全零，反复删也无副作用

`unmap` 解除 LBA→物理块映射后，该 LBA 与"从未写过"无法区分——读
返回 `ZERO_BLOCK`（计数 `trim_reads`），这正是实验 21 稀疏读的复用。
对未映射 LBA 再 unmap 返回 0、占用与碎片率纹丝不动（SCSI UNMAP
规范即此语义）：`mapping.pop(a, None)` 弹不出就跳过，重发 TRIM 既
不会重复回收也不会出错。而归还 `free_pool` 的物理块马上能被新写入
分配——回收不"挂起等待"，池的空闲账本当场更新、立即复用。

### 碎片率：本实验口径 = 空闲区段数 / 空闲块总数

把 LBA 地址空间里"连续未映射段"记为空闲区：全满时空闲 0 定义
碎片率 0；全空闲是 1 段长区，比率接近 0；散布删除把空闲空间切成
单块小洞（40 块 12 段 → 0.300），整段删除只留少数长段（2 段 →
0.050）。口径自定，但 verify 与 viz 全程一致。

## 5. 关键代码

```python
def unmap_range(self, lba: int, n: int) -> int:
    if n < 0 or not 0 <= lba or lba + n > self.size:
        raise ValueError(...)
    self.unmap_calls += 1
    freed = 0
    for a in range(lba, lba + n):
        blk = self.mapping.pop(a, None)    # 未映射：幂等跳过
        if blk is None:
            continue
        self.free_pool.add(blk)            # 物理块回池，立即可复用
        freed += 1
    self.reclaimed_blocks += freed
    return freed
```

坑清单（开发中真实踩到）：

- **图源加 viewBox 反而编译失败**：照模板写 `[1080, 620]`，validate
  报 `viewbox-capacity`——readable-v2 排版最少要 816×660；改
  `[1080, 660]` 又报 desktop-readability，节点文字投影 5.68px < 6px；
- **节点不给显式 width，页面会"越改越高"**：validate 过了，visual-
  check 却报 1440×900 纵向溢出——运行时检测到小字号会放大整图。
  给全部节点写 width 130~150、缩短 sublabel 才让页面回到 900 内；
- **verify 的"全卷扫一遍"断言数错**：`unmap_range(0, SIZE) == 5`
  不是拍脑袋——此前 `unmap_range(5,10)` 已回收 10..14，全卷再扫
  只剩 15..19 共 5 块可回收，账要对着前序操作一步步算。

## 6. 文件结构

```
22_space_reclaim/
├── README.md                       # 本文档
├── space_reclaim.sh                # 主演示脚本：apply/observe/verify/clean
├── space_reclaim.py                # 核心：ReclaimVolume/OpRecord/ReclaimResult/run_demo
├── viz.py                          # 独立可视化：回收前后网格 + 碎片率双轴曲线
├── images/
│   ├── unmap_flow.workflow.json    # 图源（Typed JSON IR，schema v2）
│   ├── unmap_flow.html             # 交互版工作流
│   └── unmap_flow.svg              # 双主题矢量版（README 内嵌）
└── output/                         # 运行产物（./space_reclaim.sh 生成）
    ├── before_after.png            # 回收前后映射网格对比
    └── frag_curve.png              # 占用与碎片率双轴曲线
```

## 7. 深入要点

**Q：为什么文件系统 delete 不自动触发回收？**
存储层看不懂卷内元数据——它只知道"LBA 被写过"，不知道哪些 LBA
属于同一个已删除文件。语义划分是上层的职责；让存储去猜，猜错的
代价是吃掉活数据。

**Q：散布删除的碎片率 0.300 有什么实际危害？**
空闲空间碎，后续大块写入就要拆散映射，顺序读退化成随机读；SSD
侧还会放大 GC 搬迁量。所以数据库常建议整段分配、`fstrim` 批量
定期回收，而不是让删除零散发生。

**Q：UNMAP 之后数据真的"没了"吗？物理上呢？**
逻辑上没了（读全零）；物理上多数实现只是解除映射，块内容要等
复用覆盖或擦除才消失——TRIM 不是清零，退役盘要安全擦除。

**Q：这套离真实设备还差什么？**
差异步与粒度：真实 UNMAP 是异步命令、按 512B/4KB 对齐粒度批量
提交，设备可能延迟到 GC 才真正回收。但"校验→解映射→回池→
重算指标"的骨架同源。

## 8. 总结

本实验补上了瘦供给的最后一块拼图：**显式回收**。unmap/unmap_range
解除映射、物理块当拍归还、读回全零、反复调用幂等；碎片率口径
（空闲区段数/空闲块数）量化了删除模式的影响——散布 0.300 vs
整段 0.050。卷的生命周期就此闭环：按需分配、用完归还、水位看守。

下一篇 [23_capacity_manager](../23_capacity_manager/README.md)：
池活了就需要一支水位计：容量告警与自动扩展，越线必警、扩容必账。
