# 03 · 块映射表：flash 不能就地覆盖写，那就搬

> 实验 02 解决了"先处理谁"，但介质还有更硬的约束：flash 的擦除以块为单位、
> 且一旦写过就不能原地改——更新一个块必须写到新的物理位置。本实验实现
> SSD FTL 的核心 LBA→PBA 映射表：上层永远看到连续的逻辑地址，物理布局
> 随便搬；顺带看清 out-of-place 更新如何制造垃圾（STALE）、垃圾如何被
> 回收复用。

## 1. 为什么需要它

flash 写入按页、擦除按块，且**不能就地覆盖**——更新一个块得先擦整块，
又慢又伤寿命。FTL（Flash Translation Layer）的解法粗暴而优雅：**每次
更新都写到新物理块，再改映射表**；旧块没人引用，降级为垃圾（STALE）
等回收。这层间接让上层完全无感——文件系统继续用连续 LBA，磨损均衡、
垃圾回收全藏在映射表背后。SSD 为什么越满越慢、TRIM 为什么有用，
答案都在这里。

## 2. 总览：核心机制一图看懂

![LBA→PBA 映射](images/lba_pba.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/03_block_mapping/images/lba_pba.html)
> （或本地打开 [`images/lba_pba.html`](images/lba_pba.html)）。

看图方法：一次更新从左往右走——上层拿 LBA 查映射表，分配器供给新 PBA，
数据落新块、映射表改指新块；旧 PBA 顺虚线降级 STALE，回收确认后由分配器
复用。整个环里**没有任何一步是"原地改写"**。心智模型：**更新 = 写新块 +
改指针；垃圾不是空闲，是"还没人敢用"。**

## 3. 快速开始

```bash
./block_mapping.sh              # 一条龙：apply(生命周期剧本) -> observe(出图) -> verify(断言) -> clean
./block_mapping.sh apply        # 只跑剧本：顺序写 -> 热点更新 -> 扩展 -> 删除 -> 复用
./block_mapping.sh verify       # 只跑断言：分配范围 / out-of-place / unmap / 往返 / stale 复用
```

apply 演完五幕 SSD 生命周期剧本（种子 7）。真实输出（每次运行确定一致）：

```
========== 结果 ==========
  映射条目 : 43/64
  物理块   : active=43  stale=37  free=0
  查询演示 :
    get(0) -> 0
    get(7) -> 79
    get(31) -> 31
    get(63) -> 3
```

90 步操作后：43 个 LBA 在册，37 块 STALE 等回收，FREE 已耗尽——后续写入
全靠复用垃圾块续命。`get(7) -> 79` 是点睛之笔：LBA 7 的最新数据落在
79 号物理块（spare 区），全靠映射表指路。

verify 步骤的真实输出：

```
[PASS] 分配范围: 演示剧本的 43 个映射 PBA 全部落在 [0, 80)
[PASS] out-of-place: 重复 map LBA3 -> 新 PBA 1 激活，旧 PBA 0 变 STALE
[PASS] unmap 释放: get 返回 None，PBA 2 降级为 STALE 等回收
[PASS] 往返一致: 5 个 LBA 的 get/unmap 返回值逐条相等
[PASS] stale 复用: FREE 耗尽后 map 复用 STALE 块 PBA 3（模拟垃圾回收）
5/5 断言通过 —— 上层地址永远不变，物理布局随便搬
```

observe 产出 `output/mapping_heatmap.png`（状态时间线 + 映射分布热力图）
与 `output/mapping_trace.png`（6 个 LBA 的 PBA 迁移轨迹，断线 = unmap）。

## 4. 核心概念

### 物理块三态：FREE / ACTIVE / STALE

| 状态 | 含义 | 转变时机 |
|:---|:---|:---|
| FREE | 空闲，可直接分配 | 初始 / 回收完成 |
| ACTIVE | 被某 LBA 引用，数据有效 | `map()` 落新块 |
| STALE | 曾写入、已无人引用（垃圾） | 更新换块 / `unmap()` |

易错点：STALE 不是 FREE——垃圾块的数据还占着介质，分配器"复用"它的
前提是整块都不再被引用（本模型按块映射恰好成立；按页映射时还得先把
幸存页搬走，那才是真正的 GC）。verify 第 3/5 条专门盯这个口径。

### out-of-place 更新：改指针不改数据

```python
def map(self, lba, pba=None):
    old = self.table.get(lba)
    pba = pba or self._alloc()      # 永远拿新块
    if old is not None:
        self.stale.add(old)         # 旧块降级为垃圾
    self.table[lba] = pba           # 热路径只改一次指针
```

验证方法：重复 `map` 同一 LBA，旧 PBA 应立刻变 STALE、get 只指向新 PBA
（verify 第 2 条）；`mapping_trace.png` 里每个更新都是一次 PBA 跳变。

### 分配策略：FREE 优先，STALE 兜底

分配器先扫 FREE（顺序指针推进）；FREE 耗尽后取最小编号的 STALE 复用，
模拟最朴素的垃圾回收。验证方法：用 `BlockMapping(4, 4)` 把小盘逼到
FREE=0，unmap 一个再 map，必须原位复用刚释放的块（verify 第 5 条）——
否则只能抛 `no free PBA`。

## 5. 关键代码

```python
def _alloc(self) -> int:
    # 先取 FREE；空闲用尽后复用 stale 块（模拟垃圾回收）
    for start in (self.alloc_next, 0):
        for p in range(start, self.num_pba):
            if p in self.free:
                self.alloc_next = p + 1
                return p
    if self.stale:
        p = min(self.stale)         # 最简 GC：回收最小编号的垃圾块
        self.stale.remove(p)
        return p
    raise RuntimeError("no free PBA")
```

坑清单（blog 时代的真实踩坑记录）：

- **分配器只认 FREE 会把剧本演死**：out-of-place 更新天生产垃圾，FREE
  很快耗尽、工作负载中途 `RuntimeError`——必须在空闲不足时复用 stale；
- **macOS 系统自带 Python 3.9 不认 `int | None`**：类型注解要用
  `Optional[int]`，运行时才不会 `TypeError`；
- **matplotlib 默认 DejaVu Sans 没有中文字形**：图上中文全是方框，需设
  `font.sans-serif` 为 PingFang SC / Hiragino Sans GB；
- **`unmap` 一个未映射的 LBA 不是错误**：返回 `None` 且不留痕迹——
  删除语义本就允许"删不存在的东西"，对账时别把它算进 history。

## 6. 文件结构

```
03_block_mapping/
├── README.md                       # 本文档
├── block_mapping.sh                # 主演示脚本：apply/observe/verify/clean
├── block_mapping.py                # 核心：BlockMapping 三态账本 + 生命周期剧本 + run_demo
├── viz.py                          # 独立可视化：状态时间线 + 映射分布 + 迁移轨迹
├── images/
│   ├── lba_pba.dataflow.json       # 图源（Typed JSON IR）
│   ├── lba_pba.html                # 交互版数据流图
│   └── lba_pba.svg                 # 双主题矢量版（README 内嵌）
└── output/                         # 运行产物（./block_mapping.sh 生成）
    ├── mapping_heatmap.png         # 物理块状态时间线 + 映射分布热力图
    └── mapping_trace.png           # LBA 的 PBA 迁移轨迹
```

## 7. 深入要点

**Q：映射表为什么必须驻留 RAM？**
每次 I/O 都要查它，是名副其实的热路径。真实 SSD 把映射表放 DRAM（约每
1GB 闪存配 1MB 表项），更大的盘再做"局部缓存 + 按需换页"——它本身就成了
SSD 里最贵的部件之一。

**Q：为什么 NUM_PBA=80 比 NUM_LBA=64 多 16 块？**
out-of-place 更新在回收前必然"虚占"空间：数据 64 块，但 ACTIVE+STALE
可以超过 64。多出的 16 块就是 SSD 的 spare 区（真实产品约 7%~28%），
垃圾在回收前先被它兜住。

**Q：STALE 越多意味着什么？**
意味着"虚满"：剧本结束时 stale=37、free=0，新写入全靠 GC 复用续命。
真实 SSD 里垃圾过多会拖垮写入（先搬幸存数据再擦），控制器要在空闲时
主动回收，TRIM 则帮它提前确认哪些页已是垃圾。

**Q：复用 stale 块为什么不担心磨损？**
要担心——这正是磨损均衡（wear leveling）的领地。本实验"永远回收最小编号"
会把磨损集中在低地址块；真实 FTL 优先回收擦写次数少的块，把磨损摊平全盘。

**Q：这层映射和实验 01 的块设备什么关系？**
01 的 `BlockDevice` 按 block_id 直存直取，映射是恒等的；本实验插入了动态
翻译：LBA 是文件系统的视角，PBA 是介质的视角，映射表是两个世界的汇率。

## 8. 总结

本实验立起了 FTL 的地基：**三态账本、out-of-place 更新、FREE 优先
STALE 兜底的分配器**。90 步演完，43 个映射、37 块垃圾、FREE 清零——
垃圾不是故障，是 out-of-place 的必然副产品，回收才是日常。

下一篇 [04_benchmark](../04_benchmark/README.md)：设备能存了，但性能
如何度量？看 FIO 风格的基准测试如何用 IOPS、吞吐量与 p99 延迟给设备体检。
