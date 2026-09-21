# 08 · 压缩块打包：碎块归拢进大卷，索引 8B 定位

> 实验 07 的压缩决策引擎解决了"值不值得压"：4KB 的块压完只剩
> 300B~4KB 不等。可问题紧跟着来了——这些"碎块"如果还按 4KB 一块的
> 物理布局存放，压缩省下的空间又全被内部空洞吃了回去。
> 本实验实现 Packer：把多个压缩块顺序塞进 32KB 的物理卷（extent），
> 用一张 8B/槽的索引表定位，220 个混合块实测空间节省 76.1%、
> 解包零错误。

## 1. 为什么需要它

压缩和存储布局是两个必须咬合的齿轮：压缩把 4KB 块变成平均 ~950B 的
碎块，而物理介质仍按块分配——**一块占一个物理块**，磁盘上看就是大片
小块空洞，且压缩率越高浪费越严重。解决方案是**打包**：以更大的物理卷
（32KB）为分配单位，多个压缩块顺序首适配装箱，一个索引表
（`blk_id → (卷号, 偏移, 长度)`）负责定位。

打包是压缩的配套组件：压缩产生碎块，打包负责归拢。后续实验 09 要回答
"压缩本身值不值（CPU 视角）"，本实验先把"压缩之后怎么存"的地基打好。

## 2. 总览：核心机制一图看懂

![压缩块打包架构](images/packing_arch.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/08_block_packing/images/packing_arch.html)
> （或本地打开 [`images/packing_arch.html`](images/packing_arch.html)）。

看图方法：顺着 S 形主路径走。写路径（内存态）里 4KB 逻辑块被压成碎块、
交给 Packer 顺序首适配装箱，装不下就封存当前卷、开新卷；物理层
（落盘态）里每个 32KB 卷分三段——头部索引区、数据槽位、末尾空闲；
读路径按索引表切片、zlib 解压还原。

一句话心智模型：**打包 = 把"压缩产生的碎块"重新变成"大块连续 I/O"，
代价是一张 8B/槽的索引表。**

## 3. 快速开始

```bash
./packing.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./packing.sh verify       # 只跑断言：解包往返 / 索引账本 / 卷约束 / 空间收益 / 封存时序
./packing.sh observe      # 只出图：打包布局 + 索引表与单卷结构
```

apply 重演演示剧本：220 个混合块（60% 文本 / 20% JSON 日志 / 20% 随机）
逐块压缩打包，再全部解包对账。真实输出（每次运行确定一致）：

```
  逻辑块：220 × 4KB = 857KB 原始数据
  打包后负载：205KB（压缩率 4.18x）
  物理卷数：7 个（每个 32KB，共 224KB）
  末尾卷浪费：19KB (8%)
  索引开销：1760B（8B/槽 × 220槽）
  空间节省：76.1%
  解包验证错误：0
```

verify 步骤的真实输出：

```
[PASS] 完整往返: 220 块解包全部与原始数据一致，0 错误
[PASS] 索引账本: 220 条索引 × 8B = 1760B 元数据开销
[PASS] 物理约束: 7 卷负载全部 ≤ 32KB
[PASS] 空间收益: 857KB -> 205KB，节省 76.1%
[PASS] 封存时序: 先封存再开新卷，抽验 7 卷 × 2 块卷号全部一致
5/5 断言通过 —— 打包是压缩的配套组件：碎块归拢进大卷，索引 8B 定位
```

observe 产出 `output/packing_layout.png`（220 块在 7 个 32KB 卷里的
装箱布局，绿=文本、蓝=JSON、红=随机、灰=索引区、斜纹=空闲）与
`output/index_structure.png`（索引表抽样 + 单卷结构字段图）。

## 4. 核心概念

### 顺序首适配装箱

```python
if self._data is None or self._used + len(data) > self.physical_size:
    self._close()          # 装不下 → 封存当前卷，开新卷
    self._data = bytearray(); self._slots = []; self._used = 0
```

不回头找空洞、不挑"最合适的卷"，顺序追加装不下就换卷——碎片成本最低，
代价是每个卷末尾留一点空闲（本例 7 卷共 19KB / 8%）。

验证方法：`./packing.sh verify` 第 3 条断言封存后各卷负载 ≤ 32KB。
易错点：**必须先 `_close()` 封存再开新卷**——顺序反了，`containers`
列表里先出现的是空的新卷，索引记录的卷号全部错位。

### 索引表：8B 换"逻辑随意写、物理顺序放"

每槽 `blk_id(2B) + offset(4B) + len(2B) = 8B`，220 块索引共 1760B，
约负载的 0.85%。解包时按 `(卷号, 偏移, 长度)` 切片再 zlib 解压：

```python
cidx, off, sz = self.index[blk_id]
return zlib.decompress(self.containers[cidx]['data'][off:off + sz])
```

易错点：索引要在 `add_block` 时用**当前卷号**写入，不能等 `finalize`
后回填——那时已经不知道块落在哪一卷了（verify 第 5 条抽验卷号一致性）。

### 混合负载与最坏情况

数据集刻意混了三种可压缩度：文本（压完 ~300B）、JSON 日志（~1KB）、
随机块（~4KB 几乎不缩）。随机块 zlib 后 ~4112B 装不进普通槽位，但仍远
小于 32KB 物理卷——**超过物理卷大小的块**才抛错（真实系统会让它绕过
打包直接写）。

## 5. 关键代码

```python
def add_block(self, blk_id, raw):
    data = zlib.compress(raw, level=6)
    if len(data) > self.physical_size:
        raise ValueError(f"压缩后 {len(data)}B 超过物理卷大小")
    if self._data is None or self._used + len(data) > self.physical_size:
        self._close()                                   # 先封存，再开新卷
        self._data = bytearray(); self._slots = []; self._used = 0
    self.index[blk_id] = (len(self.containers), self._used, len(data))
    self._slots.append((blk_id, self._used, len(data)))
    self._data += data; self._used += len(data)
```

坑清单（改写自踩坑记录）：

- **封存与开卷的顺序是隐式契约**：`_close()` 在前、新建卷在后，一旦写反，
  索引里的卷号与实际所在卷错位，且当前卷数据被覆盖——verify 用"每卷首尾
  两块抽验卷号"来钉死这条时序；
- **随机块是装箱的试金石**：zlib 后 ~4112B 的块挤占一整个普通槽位还留下
  大空洞，布局图上红色大槽一目了然；大于物理卷的块要单独处理而非静默截断；
- **索引写入时机**：`index` 记录必须在 `add_block` 内完成（此刻卷号才是
  "当前卷"），`finalize` 只是收尾封存，不该承担记账职责；
- 验证必须走**完整往返**：压缩 → 打包 → 索引 → 切片 → 解压，任一环节位错
  都还原不回原始数据——220 块逐块比对才算数。

## 6. 文件结构

```
08_block_packing/
├── README.md                        # 本文档
├── packing.sh                       # 主演示脚本：apply/observe/verify/clean
├── packing.py                       # 核心：Packer + make_block + 演示剧本
├── viz.py                           # 独立可视化：打包布局 + 索引表/单卷结构
├── images/
│   ├── packing_arch.architecture.json  # 图源（Typed JSON IR）
│   ├── packing_arch.html               # 交互版架构图
│   └── packing_arch.svg                # 双主题矢量版（README 内嵌）
└── output/                          # 运行产物（./packing.sh 生成）
    ├── packing_layout.png           # 220 块在 7 个 32KB 卷里的装箱布局
    └── index_structure.png          # 索引表抽样 + 单卷索引区/槽位/空闲
```

## 7. 深入要点

**Q：末尾 8% 的空闲是浪费吗？**
是装箱的唯一"浪费"，且可量化权衡：卷越大（64KB）索引和卷数更省但末尾
空闲概率更高；卷越小（8KB）浪费少但卷数和索引条目膨胀。32KB 是本例的
工作点——19KB 空闲换 7 卷的连续大块，划算。

**Q：8B 的索引槽为什么够用？**
`blk_id(2B)` 支持 65536 个逻辑块、`offset(4B)` 覆盖 4GB 卷内偏移、
`len(2B)` 上限 64KB（恰好 ≥ 卷大小）。这是"按工作负载定字段宽度"的
典型设计——每个字段都卡在边界内，一个字节都不多花。

**Q：为什么不用 best-fit 挑最合适的卷？**
best-fit 能把末尾空闲压到更低，但要维护"各卷剩余空间"的有序结构、
装箱从 O(1) 变 O(log n)，还把写路径串行化。顺序首适配的浪费本例只有
8%，为这点空间付复杂度不值——先量化再优化。

**Q：打包和文件系统的 extent 有什么关系？**
同一思想的两层实现：文件系统把连续逻辑块合并成 extent 减少映射条目；
打包把多个压缩块合并成卷减少分配次数。索引表 `blk_id → (卷号, 偏移,
长度)` 就是 LBA→PBA 映射（实验 03）在压缩层的再次应用。

**Q：怎么证明"先封存再开新卷"真的对了？**
verify 第 5 条：对每个封存卷取首、尾两块的槽位记录，断言
`index[blk_id][0] == 实际卷号`——7 卷 × 2 块全部一致，时序契约被
机器验证而不是口说。

## 8. 总结

本实验补上了压缩管线的"最后一公里"：压缩把 4KB 变碎块，打包把碎块
归拢成 32KB 的连续大卷，8B/槽的索引表付定位成本——857KB 原始数据
落到 224KB 物理空间、节省 76.1%、解包零错误。至此"存得省"已经闭环。

下一篇 [09_compress_compare](../09_compress_compare/README.md)：
压缩是 CPU 换字节的买卖——6 种算法在 3 类数据集上实测压缩率与吞吐，
画出 Pareto 前沿，看清"又省又快"为什么不存在。
