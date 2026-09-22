# 21 · Thin Provisioning：卖空的是承诺，兑现的是写入

> 实验 20 的快照靠"共享基底 + 独占增量"省出了空间，但卷本身还是
> "创建即占满"的粗放模式：号称 40 块的卷，哪怕一个字节没写，
> 池里也先扣 40 块——绝大部分空间从创建那天起就在睡大觉。
> 本实验实现 Thin Provisioning：4 个瘦卷各虚拟 40 块（Σ160）架在
> 64 块物理池上，超配 2.5 倍；写时才分配、读未写返回全零、
> 池耗尽抛明确异常——超配魔术与它的风险兑现时刻都摆上台面。

## 1. 为什么需要它

传统厚供给（thick provisioning）按"承诺"扣空间：开 1TB 卷就真锁
1TB，而统计上用户平均只写三成——七成空间被闲置。Thin Provisioning
把"承诺"与"兑现"拆开：**卷的虚拟容量随便开，物理块写到才给**，
是 qcow2 精简盘、云盘"最大容量"、LVM thin 的共同底座。但超配不是
免费的：所有卷同时猛写，池子就会见底（pool exhausted）。本实验用
64 块的小池把这条边界演出来：从"零占用起步"到"第 68 个操作 overflow"。

## 2. 总览：核心机制一图看懂

![瘦卷架构](images/thin_arch.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/21_thin_provision/images/thin_arch.html)
> （或本地打开 [`images/thin_arch.html`](images/thin_arch.html)）。

看图方法：从上往下走一次写请求。4 个瘦卷各虚拟 40 块（只是承诺），
write 先查卷的映射表——未映射的 LBA 才由按需分配器向共享物理池
要块；已映射的覆盖写零成本。"超配 2.5x"标签就是风险所在。

一句话心智模型：**卖空的是承诺，兑现的是写入——物理块谁写谁占，不用不花钱，写满即 overflow。**

## 3. 快速开始

```bash
./thin_provision.sh              # 一条龙：apply(演示) -> observe(出图) -> verify(断言) -> clean
./thin_provision.sh verify       # 只跑断言：零占用 / 按需分配 / 稀疏读 / 池耗尽 / 超配比
```

apply 重演演示剧本（4 瘦卷轮转写 → 覆盖写 → 写满池）。节选
（操作序号即逻辑时钟，每次运行一致）：

```
--- [3] 覆盖写：op 33-35 三次写 0 代价，池占用保持 32 ---
--- [4] 写满池：继续写新 LBA，物理块用光即 overflow ---
  op 68  vol2 写 LBA 24 -> PoolExhaustedError!
        ThinPool 已满：无法分配新物理块 (已用 64/64 块，剩余 0 块)——超配池的虚拟容量已兑现完毕，需删除数据/UNMAP 或扩池
```

verify 步骤的真实输出：

```
[PASS] 零占用起步: 4 卷虚拟 160 块，池占用 0 块——承诺不花一分物理空间
[PASS] 按需分配: 写 32 个新块 -> 池占用 32；覆盖写 2 次 -> 占用仍 32
[PASS] 稀疏读: 未写 LBA 39 读回全零，物理上根本没有这个块
[PASS] 池耗尽: PoolExhaustedError 带明确数字 -> ThinPool 已满：无法分配新物理块 (已用 64/64 块，剩...
[PASS] 超配比: 160/64 = 2.5x；演示写满 64 块，第 68 个操作 overflow
5/5 断言通过 —— Thin Provisioning：卖空的是承诺，兑现的是写入
```

observe 产出 `output/capacity_compare.png`（左：Σ虚拟 160 vs 池 64
的容量承诺对比；右：64 块池被四卷瓜分到 100% 满）与
`output/alloc_map.png`（上：各卷 40 个 LBA 的映射网格；下：物理池
64 块按归属卷染色）。

## 4. 核心概念

### 按需分配与稀疏读

`ThinVolume.mapping: dict[LBA, 物理块]` 是瘦卷的全部秘密：write 时
LBA 不在映射表才向池 `allocate()`；覆盖写复用原物理块。创建 160
块虚拟容量只建了 4 个空 dict。易错点：虚拟容量是 `range` 检查的
边界，不是分配的数量。读未映射 LBA 则返回全零块（`ZERO_BLOCK`），
物理上根本没有这次访问对应的块——这是 qcow2 精简盘的读语义，也是
下一篇 UNMAP 后"读回全零"的前置。

### 池耗尽与超配比：风险的刻度

`ThinPool.allocate()` 在空闲集为空时抛 `PoolExhaustedError`，信息带
"已用 64/64 块，剩余 0 块"的明确数字。超配比 = Σ虚拟/物理 =
160/64 = 2.5x，超配比越高池越容易见底，监控"实际兑现率"比看虚拟
容量重要得多。易错点：池满后**覆盖写仍然成功**（不需要新块），
只有"新 LBA 写入"才会失败。

## 5. 关键代码

```python
def write(self, lba: int, payload: str = "D") -> str:
    if not 0 <= lba < self.virtual_size:
        raise ValueError(...)          # 虚拟边界检查
    if lba in self.mapping:            # 覆盖写：复用已映射物理块
        self.data[self.mapping[lba]] = payload
        return "overwrite"
    blk = self.pool.allocate()         # 按需分配：池满在此抛异常
    self.mapping[lba] = blk
    self.data[blk] = payload
    self.alloc_ops += 1
    return "allocate"
```

坑清单（开发中真实踩到）：

- **洪水阶段只灌一个卷灌不满池**：vol1 只剩 32 个新 LBA 可写，而池
  还有 32 空闲——写完循环自然结束，overflow 不触发。改成
  vol1→vol2→vol3 接力灌，才能在第 68 个操作见到异常；
- **verify 里"再写一次"写成了覆盖写**：池满测试捕获异常后随手重写
  已映射的 LBA 不需要分配，异常没抛——改成重试"触发异常的那个
  未映射 LBA"才稳定；
- **物理块归属别靠分配顺序反推**：viz 第一版从 timeline 的 allocate
  次序重建"物理块→卷"归属，隐含"池按编号顺序分配"的假设；改成
  直接消费 run_demo 返回的各卷 mapping dict，账目以数据结构为准。

## 6. 文件结构

```
21_thin_provision/
├── README.md                        # 本文档
├── thin_provision.sh                # 主演示脚本：apply/observe/verify/clean
├── thin_provision.py                # 核心：ThinPool/ThinVolume/PoolExhaustedError/run_demo
├── viz.py                           # 独立可视化：容量对比 + 分配网格
├── images/
│   ├── thin_arch.architecture.json  # 图源（Typed JSON IR）
│   ├── thin_arch.html               # 交互版架构图
│   └── thin_arch.svg                # 双主题矢量版（README 内嵌）
└── output/                          # 运行产物（./thin_provision.sh 生成）
    ├── capacity_compare.png         # 虚拟 vs 物理容量/兑现对比
    └── alloc_map.png                # LBA 映射网格 + 物理池归属
```

## 7. 深入要点

**Q：超配 2.5x 安全吗？超配比该怎么定？**
取决于写入未兑现率：Σ已写/Σ虚拟 越接近 1，池越危险。生产上按
"最坏同时写入"留余量（常 1.5~3x），配水位告警与自动扩池（实验
23 的主题）。超配比不是 SLA，兑现率才是。

**Q：覆盖写为什么不占新空间？什么操作才会让占用下降？**
覆盖写复用映射表里的原物理块，原地改内容。瘦卷的占用只增不减——
delete 只是卷内元数据变动，让占用下降要显式 UNMAP/TRIM，这正是
下一篇（22_space_reclaim）的主题。

**Q：读未写块返回全零，和读已写块一样快吗？**
模拟器里一样（dict miss）；真实存储上通常更快（无需访盘，直接
返零页）。但"读全零"也可能意味着"数据被 UNMAP 了"——上层要能
区分稀疏零与真数据。

**Q：池耗尽时为什么抛异常而不是自动回收？**
回收需要知道"哪些块上层已不要"——池只有映射表，没有语义，没有
UNMAP 信息时任何回收都是赌命。正解是报错向上、由管理端扩池或
由文件系统发 TRIM（实验 22）。

## 8. 总结

本实验把"承诺"与"兑现"拆开：4 卷 160 块虚拟承诺架在 64 块物理池
上（2.5x 超配），零占用起步、写时才分配、覆盖写零成本、池满即
明确的 PoolExhaustedError。但瘦卷占用只增不减——删掉的数据依旧
占着物理块，下一篇把"还回来"补上。

下一篇 [22_space_reclaim](../22_space_reclaim/README.md)：
文件删了空间不回来？UNMAP 的一生：范围校验、逐块解映射、物理块
归池，还有散布删除留下的碎片。
