# 03 · 块映射表：flash 不能就地覆盖写，那就搬

> 闪存（flash，U 盘与固态硬盘用的存储芯片）有个硬约束：写入过的位置不能
> 就地改写，更新数据得先整块擦除。块映射表是固态硬盘解开这个约束的钥匙：
> 每次更新写到新的物理位置、再改一张"逻辑地址 → 物理地址"的对照表，上层
> 看到的地址始终不变。读完本实验，你将看清更新如何制造垃圾（STALE，已
> 无人引用的旧数据）、垃圾如何被回收复用。

## Background

闪存普及之前，机械硬盘（HDD）更新数据是就地覆盖写：找到位置直接重写，
旧数据自然消失，上层程序都按这个语义写代码。

闪存的物理规则不同：写入按页（page，一次编程写入的小单元）进行，擦除却
按块（erase block，多个页组成的大单元）进行，且写入只能把位从 1 翻成 0
——想让任何一位回到 1，必须整块擦除。也就是说，已写过的位置不能就地
更新。

痛点在于：把这层约束直接暴露给上层，改 1 字节就要先擦除几 MB；擦除又慢
（毫秒级）又伤寿命（每个块只能承受有限次擦写）。每个应用都得自己管理
擦除，还谈不上任何共享优化。

固态硬盘主控（controller，SSD 内部的管理芯片）给出的答案是翻译层：维护
一张"上层地址 → 物理位置"的对照表，更新永远写新位置、再改表，把闪存
伪装成可就地覆盖写的块设备。SSD 越满越慢、TRIM（让上层告知 SSD 哪些
数据已删除的指令）为什么有用，答案都藏在这张表里。

## What

**定义**：块映射表是固态硬盘的 FTL（Flash Translation Layer，闪存翻译
层——位于闪存芯片与上层之间的管理固件）维护的对照表。

它把 LBA（Logical Block Address，逻辑块地址，上层看到的块编号）翻译成
PBA（Physical Block Address，物理块地址，闪存芯片上的实际存放位置）。
有了它，上层永远面对连续稳定的 LBA，物理布局随便搬。

可以把映射表想象成酒店前台：客人（上层程序）永远只报房间号（LBA），前台
翻账本告诉他今晚实际住哪间（PBA），换房时客人无感。但和酒店换房不同的是，
闪存上的"旧房间"不能住着人就打扫——旧块（STALE，曾写入、已无人引用，
俗称垃圾）要等整块确认无人引用后才能回收复用。

一句话心智模型：**更新 = 写新块 + 改指针；垃圾不是空闲，是"还没人敢用"。**

物理块的三态账本（`map()` 建立/更新映射，`unmap()` 删除映射——删除语义
允许"删不存在的东西"）：

| 状态 | 含义 | 转变时机 |
|:---|:---|:---|
| FREE | 空闲，可直接分配 | 初始 / 回收完成 |
| ACTIVE | 被某 LBA 引用，数据有效 | `map()` 落新块 |
| STALE | 曾写入、已无人引用（垃圾） | 更新换块 / `unmap()` |

![LBA→PBA 映射](images/lba_pba.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/03_block_mapping/images/lba_pba.html)
> （或本地打开 [`images/lba_pba.html`](images/lba_pba.html)）。

看图方法：一次更新从左往右走——上层拿 LBA 查映射表，分配器（allocator，
负责挑一个空闲物理位置的部件）供给新 PBA，数据落新块、映射表改指新块。

旧 PBA 顺虚线降级 STALE，回收确认后由分配器复用。整个环里没有任何一步
是"原地改写"。

## When to Use

什么时候会真的需要理解、甚至亲手实现这层映射：

- **读 SSD 固件或 FTL 相关论文/源码**：LBA→PBA 映射是所有闪存管理算法
  的起点
- **在裸闪存芯片上自建存储**（嵌入式设备的常见需求）：映射与回收必须
  自己实现
- **解释运维现象**：SSD 为什么越满越慢、TRIM 为什么能救性能，都能落到
  映射表与垃圾量上

何时不适用：介质本身支持就地覆盖写（HDD、内存模拟）时，一层恒等映射
（LBA 即 PBA）就够，块设备模拟器（见
[01_block_device](../01_block_device/README.md)）正是如此；产品级 FTL
还需要更细的页粒度映射与磨损统计，超出教学模型范围。

映射方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 就地更新（无映射） | 原地覆盖写 | 支持覆盖写的介质（HDD、内存） |
| 块级映射（本实验） | 块粒度，映射表小 | 教学、简化模型 |
| 页级映射 | 页粒度，表大而灵活 | 大容量 SSD 的主流 |
| 混合映射 | 页级缓存 + 块级表 | 兼顾表大小与性能的产品实现 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./block_mapping.sh              # 一条龙：apply(生命周期剧本) -> observe(出图) -> verify(断言) -> clean
./block_mapping.sh apply        # 只跑剧本：顺序写 -> 热点更新 -> 扩展 -> 删除 -> 复用
./block_mapping.sh verify       # 只跑断言：分配范围 / out-of-place / unmap / 往返 / stale 复用
```

apply 演完五幕 SSD 生命周期剧本（随机种子固定为 7，每次运行一致）。
verify 是断言（自动核对运行结果是否符合预期的检查）。

真实输出（每次运行确定一致）：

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

90 步操作后：43 个 LBA 在册，37 块 STALE 等回收，FREE 已耗尽——后续
写入全靠复用垃圾块续命。`get(7) -> 79` 是点睛之笔：LBA 7 的最新数据落在
79 号物理块（spare 区，即物理块比逻辑块多出的预留部分），全靠映射表
指路。

verify 步骤的真实输出：

```
[PASS] 分配范围: 演示剧本的 43 个映射 PBA 全部落在 [0, 80)
[PASS] out-of-place: 重复 map LBA3 -> 新 PBA 1 激活，旧 PBA 0 变 STALE
[PASS] unmap 释放: get 返回 None，PBA 2 降级为 STALE 等回收
[PASS] 往返一致: 5 个 LBA 的 get/unmap 返回值逐条相等
[PASS] stale 复用: FREE 耗尽后 map 复用 STALE 块 PBA 3（模拟垃圾回收）
5/5 断言通过 —— 上层地址永远不变，物理布局随便搬
```

observe 产出 `output/mapping_heatmap.png`（物理块状态时间线 + 映射分布
热力图）与 `output/mapping_trace.png`（6 个 LBA 的 PBA 迁移轨迹，断线
表示删除）。

诚实预期：本模型用"FREE 耗尽后复用 STALE"模拟最朴素的回收，没有真实
SSD 的擦除时延与磨损统计——数字用于看结构演化，不代表绝对性能。

核心接口速览（`block_mapping.py`）：

| 接口 | 作用 |
|---|---|
| `map(lba, pba=None)` | 建立/更新映射：写新 PBA，旧 PBA 降级 STALE |
| `get(lba)` | 查映射：返回当前 PBA，未映射返回 `None` |
| `unmap(lba)` | 删除映射：对应 PBA 降级 STALE 等回收 |
| `_alloc()` | 分配器：FREE 优先，耗尽后复用 STALE |

## How It Works

先看 out-of-place 更新（不就地改写、总写到新位置的更新方式）——改指针
不改数据：

```python
def map(self, lba, pba=None):
    old = self.table.get(lba)
    pba = pba or self._alloc()      # 永远拿新块
    if old is not None:
        self.stale.add(old)         # 旧块降级为垃圾
    self.table[lba] = pba           # 热路径只改一次指针
```

为什么这样写：闪存不能就地覆盖，更新物理上只能落到新位置；旧数据还占着
介质、是否真无人引用要等回收时确认，所以先降级 STALE 而不是直接当 FREE。

验证方法：重复 `map` 同一 LBA，旧 PBA 应立刻变 STALE、`get` 只指向新 PBA
（verify 第 2 条）；`mapping_trace.png` 里每个更新都是一次 PBA 跳变。

再看分配器——FREE 优先，STALE 兜底：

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

为什么这样写：顺序指针（`alloc_next`）推进让写入集中在低地址，对教学
模型够用；FREE 耗尽后取最小编号 STALE，模拟最朴素的垃圾回收（GC，
Garbage Collection——确认无人引用后把空间还给分配器的过程）。

你在 Quick Start 看到的数字由此而来：90 步剧本后 FREE 清零、STALE=37，
此后每次 `map` 都走"回收最小编号垃圾"这条兜底路径；`get(7) -> 79` 里的
79 号块就落在 spare 区——更新在回收完成前，先由这段预留空间兜住。

## Pitfalls & Q&A

踩坑清单（真实踩过的）：

- **分配器只认 FREE 会把剧本演死**：out-of-place 更新天生产垃圾，FREE
  很快耗尽、工作负载中途抛 `RuntimeError`——必须在空闲不足时复用 STALE
- **macOS 系统自带 Python 3.9 不认 `int | None`**：类型注解（在代码里
  标注变量类型的写法）要用 `Optional[int]`，运行时才不会报 `TypeError`
- **matplotlib 默认的 DejaVu Sans 没有中文字形**：图上中文全是方框，需设
  `font.sans-serif` 为 PingFang SC / Hiragino Sans GB（macOS 自带中文字体）
- **`unmap` 一个未映射的 LBA 不是错误**：返回 `None` 且不留痕迹——删除
  语义本就允许"删不存在的东西"，对账时别把它算进 `history`

深入问答：

**Q：映射表为什么必须驻留 RAM（内存）？**
每次 I/O 都要查它，是名副其实的热路径（每次操作都要经过的代码路径）。
真实 SSD 把映射表放 DRAM（内存芯片，访问快但断电丢数据）里。

更大的盘再做"局部缓存 + 按需换页"（约每 1GB 闪存配 1MB 表项）——映射表
本身成了 SSD 里最贵的部件之一。

**Q：为什么物理块 80 比逻辑块 64 多 16 块？**
out-of-place 更新在回收前必然"虚占"空间：数据 64 块，但 ACTIVE+STALE
可以超过 64。多出的 16 块就是 spare 区（真实产品约占 7%~28%），垃圾在
回收前先被它兜住。

**Q：STALE 越多意味着什么？**
意味着"虚满"：剧本结束时 stale=37、free=0，新写入全靠回收复用续命。
真实 SSD 里垃圾过多会拖垮写入（先搬幸存数据再擦除），控制器要在空闲时
主动回收；TRIM 则帮它提前确认哪些数据已是垃圾。

**Q：复用 STALE 块为什么不担心磨损？**
要担心——这正是磨损均衡（wear leveling，把擦写次数摊平到全盘的策略）
的领地。本实验"永远回收最小编号"会把磨损集中在低地址块；真实 FTL 优先
回收擦写次数少的块，把磨损摊平。

**Q：这层映射和块设备模拟器什么关系？**
[01_block_device](../01_block_device/README.md) 的 `BlockDevice` 按
block_id 直存直取，映射是恒等的；本实验插入了动态翻译：LBA 是上层文件
系统的视角，PBA 是介质的视角，映射表负责在两个视角之间翻译。

设备性能如何度量，见 [04_benchmark](../04_benchmark/README.md)。
