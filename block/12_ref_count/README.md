# 12 · 引用计数管理：共享块的生死簿

> 实验 11 的指纹索引认得出"老面孔"——600 块写入认出 314 次。可它只回答
> "是不是同一个块"，回答不了"**有几个 LBA 在用这个块**"。多个 LBA 指向
> 同一 PBA 时，谁能动它？谁还依赖它？什么时候能删？没有账本，去重就是
> 一场数据事故：一个引用者重写，其余人的数据原地蒸发。本实验造出这本
> 账：引用计数——共享怎么形成、COW 怎么分离、ref=0 怎么回收。

## 1. 为什么需要它

去重把"存 N 份"变成"存 1 份 + N 个指针"，物理块从私有财产变成公共
设施。公共设施需要两样东西：一本"谁在用"的账（引用计数），和一条
"想改别动公共的"的纪律（写时复制，Copy-on-Write）。重写共享块的
引用者拿一块新块自己写去，旧块引用 -1；引用减到 0 的块无人认领，
立即回收并从指纹表摘除——否则下一个相同内容会"命中"一个已经消失
的块。

注意视角：filesystem 系列的 [05_cowfs](../../filesystem/05_cowfs/README.md)
讲 COW 是为了**保护快照的历史**；本实验讲 COW 是为了**管好共享块的
生死**——同一个机制，"谁引用了块"的账本视角。

## 2. 总览：核心机制一图看懂

![物理块的引用生涯](images/ref_lifecycle.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/12_ref_count/images/ref_lifecycle.html)
> （或本地打开 [`images/ref_lifecycle.html`](images/ref_lifecycle.html)）。

看图方法：跟着一个物理块走完一生——出生 ref=1（独占），其他 LBA 写了
相同内容后被 inc_ref 推进共享态（ref>1）；此后只有两条出路：某个引用者
重写触发 COW 分裂（旧块 ref-1，新块从 ref=1 重新出发），或引用被逐个
释放减到 0，进回收列表、摘指纹。

一句话心智模型：**引用计数是共享块的生死簿——inc 是上场，dec 是下场，
减到 0 就地正法。**

## 3. 快速开始

```bash
./ref_count.sh              # 一条龙：apply(剧本) -> observe(出图) -> verify(断言) -> clean
./ref_count.sh verify       # 只跑断言：对称 / 回收 / 共享 / COW / 摘指纹 / 对账
./ref_count.sh observe      # 只出图：引用阶梯曲线 + 共享关系图
```

apply 跑两幕剧本：6 个 LBA 写重复数据形成共享，再逐个重写拆散共享。
节选（每次运行确定一致，固定种子 42）：

```
--- [1] 写入后映射与引用 ---
  LBA 0 -> PBA 0（ref=3，内容 A）
  LBA 1 -> PBA 1（ref=2，内容 B）
  LBA 2 -> PBA 0（ref=3，内容 A）
  LBA 3 -> PBA 2（ref=1，内容 C）
  LBA 4 -> PBA 0（ref=3，内容 A）
  LBA 5 -> PBA 1（ref=2，内容 B）
  共享组: PBA 0 被 3 个 LBA 引用（ref=3），PBA 1 ref=2，PBA 2 独占 ref=1
  物理块从 6 个压缩到 3 个：重复内容只存一份

--- [2] 幕二：逐个重写（新内容各不相同）---
    步  LBA   旧PBA   新PBA  事件
     7    0      0      3  [cow] COW 分裂：旧 PBA 0 ref 3->2，新块 ref=1
     9    4      0      5  [rewrite] 新块落盘（ref=1，独占）；旧 PBA 0 ref=0 已回收
    12    3      2      8  [rewrite] 新块落盘（ref=1，独占）；旧 PBA 2 ref=0 已回收

--- [3] 期末账本 ---
  在册 6 块 / 共享 0 组 / 在账引用 6（全部独占 ref=1）
  inc 12 次 / dec 6 次，差额 6 = 在账引用 6（每笔 inc 都有一笔 dec 与之配对，只是还没发生）
  回收列表: [0, 1, 2] —— 三个老块引用归零，全部进了回收账单
```

verify 步骤的真实输出：

```
[PASS] inc/dec 对称: 3 加 2 减后 PBA 7 ref=1，不变量 inc-dec == 在账引用
[PASS] 归零回收: ref=0 即进回收列表，再减抛 KeyError——账本不容透支
[PASS] 共享发现: 两个 LBA 写同一内容 -> 同一 PBA 0，ref=2
[PASS] COW 分裂: LBA0 重写 -> 旧块 ref 2->1、新块 ref=1，两边读回各自数据
[PASS] 归零连指纹: 回收块指纹同步摘除，相同内容再写分配全新 PBA
[PASS] 剧本对账: PBA 0 阶梯 [1, 1, 2, 2, 3, 3, 2, 1, 0]，回收 [0,1,2]，期末 6 LBA 各占独占块
6/6 断言通过 —— 引用计数是共享块的生死簿：共享、COW、归零回收
```

observe 产出 `output/ref_curve.png`（PBA 0/1/2 的引用阶梯：共享爬升
1→3，COW 分裂下行 3→0，× 标出回收时刻）与 `output/sharing_map.png`
（两幕对比：6 LBA→3 PBA 的共享网，重写后 6 LBA 各占一块、老块变灰）。

## 4. 核心概念

### 引用计数账本

```python
def inc_ref(self, pba: int) -> int: ...
def dec_ref(self, pba: int) -> int:   # 减到 0 -> 回收列表 + 回调
```

每个 PBA 一个整数，纪律只有两条：**inc/dec 必须与映射变化严格配对**
（不变量 `inc - dec == 在账引用`，期末差额 6 = 6 个 LBA 各占一块），
**ref=0 必须回收**（验证：verify 第 1/2 条，含"无引用可减抛 KeyError"
的透支防护）。易错点：同一 LBA 重写相同内容，inc 和 dec 会互相抵消成
泄漏——必须按幂等处理，引用不变。

### 共享怎么形成：指纹发现

写入口先算指纹（实验 11 的"指纹即身份"），同指纹直接把映射指向已有
PBA 并 inc_ref。演示里 6 个 LBA 写 A/B/C 三种内容，物理块从 6 个压到
3 个（验证：verify 第 3 条，两个 LBA 写同一内容共享同一 PBA）。

### COW 分裂：共享块不可原地改

`write_lba` 从不覆盖 `store[pba]`：旧映射 `dec_ref`、新数据分配新块。
旧块 ref>1 时这次重写就是 COW 分裂——写者拿新块，其余引用者留在旧块
上，数据彻底分离（验证：verify 第 4 条，重写后两边读回各自的内容）。

### 归零回收要连指纹一起摘

ref=0 的块进回收列表，同时回调把它的指纹从 `fp2pba` 摘掉。不摘的后果：
相同内容再写入会"命中"一个已回收的死块，映射指向数据早已消失的位置
（验证：verify 第 5 条）。

## 5. 关键代码

```python
if fp in self.fp2pba:                        # 命中：内容重复，共享
    pba = self.fp2pba[fp]
    ref_after = self.refmgr.inc_ref(pba)
else:                                        # 未命中：新块落盘
    pba = self._allocate(data)
    self.fp2pba[fp] = pba
    ref_after = self.refmgr.inc_ref(pba)
    if pba_old is not None and ref_old > 1:
        op = "cow"                           # 旧块仍被别人引用 -> COW 分裂
if pba_old is not None and pba_old != pba:
    self.refmgr.dec_ref(pba_old)             # 旧映射断开，引用 -1
```

坑清单（开发中真实踩到）：

- **verify 先于剧本背叛了我**：手算 PBA 0 阶梯写成 `[1,1,2,1,2,3,...]`，
  跑出来是 `[1,1,2,2,3,3,...]`——B/C 内容的写入虽不改 PBA 0，但快照
  每步都记。断言要服从重新推导的事实，不是记忆；
- **幂等重写泄漏引用**：同一 LBA 重写相同内容会走共享分支 +1、又不
  dec，白涨一个引用——加了 `pba_old == fp2pba[fp]` 的幂等短路才堵住；
- **回收不摘指纹是定时炸弹**：初版 `reclaimed` 只记 PBA，重写相同内容
  就命中死块；把摘指纹做成 `on_reclaim` 回调才闭环；
- **"inc/dec 成对"不等于 inc==dec**：在账的引用本来就该有差额，诚实
  的不变量是 `inc - dec == total_refs`，报告措辞跟着改。

## 6. 文件结构

```
12_ref_count/
├── README.md                        # 本文档
├── ref_count.sh                     # 主演示脚本：apply/observe/verify/clean
├── ref_count.py                     # 核心：RefCountManager/SharedVolume + 两幕剧本
├── viz.py                           # 独立可视化：引用阶梯曲线 + 共享关系图
├── images/
│   ├── ref_lifecycle.lifecycle.json # 图源（Typed JSON IR）
│   ├── ref_lifecycle.html           # 交互版生命周期图
│   └── ref_lifecycle.svg            # 双主题矢量版（README 内嵌）
└── output/                          # 运行产物（./ref_count.sh 生成）
    ├── ref_curve.png                # 引用计数阶梯：共享爬升 / COW 下行 / 回收
    └── sharing_map.png              # LBA->PBA 共享关系：幕一共享 vs 幕二分离
```

## 7. 深入要点

**Q：为什么引用计数放在物理块上，而不是 LBA 上？**
生死由物理块承担：删的是"位置上的数据"。LBA 只是映射表的键，删映射
（unmap）触发 dec，账记在 PBA 头上——这也是 filesystem 05 与 ZFS 的
同款选择：块头/块位图记 refcount。

**Q：为什么共享块不能原地改，独占块就可以？**
ref=1 时改的就是你自己的数据，原地写性能最好；ref>1 时原地写等于篡改
别人的盘。COW 把"要不要复制"的判断推迟到第一次写——读时永远共享，
写时才付分离的成本（所以生产去重系统对太热的块干脆设引用阈值不共享）。

**Q：ref 减到 0 就立刻删，会不会太急？**
本实验如此（教学清晰）。真实系统通常异步：先进回收队列，批量 TRIM/
GC，还可以和快照的代龄（generation）配合延迟回收——但"归零即可回收"
这个正确性边界是不变的。

**Q：崩溃时账本和数据谁先坏？**
映射、引用计数、指纹都是易失的内存账本；先落数据再改账本、或用 WAL
（filesystem 03）保证原子性。实验 14 会看到：就算账本全丢，指纹可以
从数据重算——但引用计数不行，它是唯一没有"数据自证"渠道的账。

## 8. 总结

本实验给共享块立了账：**指纹发现共享、计数决定生死、COW 保证分离、
归零连带摘指纹**。6 个 LBA 写 3 种内容只占 3 块，逐个重写后 PBA 0 走完
`1→3→0` 的一生、三个老块全部凭账回收，inc−dec 恒等于在账引用。

下一篇 [13_dedup_write](../13_dedup_write/README.md)：指纹（11）与引用
账本（12）都就位了，把它们串成一条完整的去重写入路径——切块、查指纹、
命中引用、未命中落盘，用三种重复率实测命中率与空间节省。
