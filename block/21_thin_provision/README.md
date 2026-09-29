# 21 · Thin Provisioning：卖空的是承诺，兑现的是写入

> 卷（volume，对外呈现为一块连续可读写空间的虚拟磁盘）的传统做法
> 是"创建即占满"：号称 40 块的卷，哪怕一字节没写，池里也先扣 40 块。
> Thin Provisioning（瘦供给，逻辑容量远大于物理容量的超配供给）把
> 承诺与兑现拆开：本实验 4 个瘦卷各虚拟 40 块（合计 160）架在 64 块
> 物理池上，超配 2.5 倍；写时才分配、读未写返回全零、池耗尽抛明确
> 异常。读完你将掌握"按需分配、稀疏读、池耗尽边界"三个核心概念，
> 并实测从"零占用起步"到"第 68 个操作 overflow（池满溢出）"的全
> 过程。

## Background

Thin Provisioning 之前的主流是厚供给（thick provisioning）：按承诺
扣空间。开 1TB 卷，存储池立刻锁 1TB 物理空间，不管你写不写。

痛点是利用率：统计上用户平均只写三成，七成空间从创建那天起睡大觉；
开新卷前还得精算"池里还够不够"，大量容量被占着没用的人锁死，真正
需要的人拿不到。

Thin Provisioning 把"承诺"与"兑现"拆开：虚拟容量随便开，物理块
写到才给。qcow2（常见虚拟磁盘格式）的精简盘、云盘的"最大容量"、
LVM（Linux 逻辑卷管理器）thin 都建立在这上面。

但超配不是免费的：所有卷同时猛写，池子就会见底——本实验用 64 块
的小池把这条边界演出来。

## What

**定义**：Thin Provisioning 是一种逻辑容量远大于物理容量的供给
方式：卷创建时只登记虚拟容量、不分配任何物理块；写入未映射的 LBA
（Logical Block Address，逻辑块地址：上层使用的块编号）才从共享
物理池按需分配；读未写过的地址返回全零。

可以把瘦卷想象成健身房的储物柜服务：500 个柜位（物理池），卖出
2000 张卡（虚拟容量）——卡面承诺"柜位随便用"，但你真来存包
（写入）才占一个柜位。

但和健身卡不同的是，柜位占满后新来的存包会**当场被拒**（抛
PoolExhaustedError 异常），不会排队等待，也不会悄悄挤掉别人的包。

![瘦卷架构](images/thin_arch.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/21_thin_provision/images/thin_arch.html)
> （或本地打开 [`images/thin_arch.html`](images/thin_arch.html)）。

看图方法：从上往下走一次写请求。4 个瘦卷各虚拟 40 块（只是承诺），
write 先查卷的映射表——未映射的 LBA 才由按需分配器向共享物理池
要块；已映射的覆盖写（对已占有的块原地改内容）零成本。"超配 2.5x"
标签就是风险所在。

一句话心智模型：**卖空的是承诺，兑现的是写入——物理块谁写谁占，
不用不花钱，写满即 overflow。**

## When to Use

三个真实场景：

- **云盘按需开通**：用户购买 1TB 实际写 100GB，未写的 900GB 留给
  其他租户（共用同一套存储的其他客户），池利用率大幅提高
- **虚拟机精简盘**：镜像按实际写入增长，批量创建几百台虚拟机不再
  需要等量物理空间
- **开发测试批量开卷**：环境朝不保夕，给足虚拟容量、按真实用量
  付费

何时不适用：写入量接近承诺量、或对"运行中途报错"零容忍的负载，
用预分配一次占满更稳（反向策略，见
[25_preallocate](../25_preallocate/README.md)）；没有水位监控与
扩容手段时，超配等于把耗尽风险原样留给生产。

同类容量供给方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 厚供给 | 创建即占满物理空间 | 要容量确定性、写入密集 |
| 瘦供给（本实验） | 写时才分配，超配有耗尽风险 | 写入远小于承诺、有监控 |
| 预分配（[25](../25_preallocate/README.md)） | 创建时一次占满，换写路径零开销 | 性能敏感、拒绝运行时报错 |
| 稀疏文件 | 文件系统层的同款思想 | 单机文件场景（见 [01](../01_block_device/README.md)） |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./thin_provision.sh              # 一条龙：apply(演示) -> observe(出图) -> verify(断言) -> clean
./thin_provision.sh verify       # 只跑断言：零占用 / 按需分配 / 稀疏读 / 池耗尽 / 超配比
```

apply 重演演示剧本（4 瘦卷轮转写 → 覆盖写 → 写满池）。节选
（操作序号即逻辑时钟——每个操作序号加一，不用真实墙上时钟，每次
运行一致）：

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

诚实预期：overflow 发生在第 68 个操作由固定剧本决定（4 卷轮转、
接力灌满）；模拟器跑在内存字典里，无真实磁盘延迟；池耗尽异常的
文案带"已用 64/64、剩余 0"的具体数字，不是笼统报错。

observe 产出 `output/capacity_compare.png`（左：合计虚拟 160 vs
池 64 的容量承诺对比；右：64 块池被四卷瓜分到 100% 满）与
`output/alloc_map.png`（上：各卷 40 个 LBA 的映射网格；下：物理池
64 块按归属卷染色）。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `ThinVolume.write(lba, payload)` | 未映射→按需分配；已映射→覆盖写 |
| `ThinPool.allocate()` | 空闲集取一块；耗尽时抛 PoolExhaustedError |
| `virtual_size` | 虚拟容量，只作边界检查、不预分配 |
| `mapping` | `dict[LBA, 物理块]`，瘦卷的全部状态 |

## How It Works

瘦卷的全部秘密是一张映射表（`thin_provision.py`）：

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

为什么虚拟容量只是一个 `range` 检查的边界：创建 4 卷共 160 块虚拟
容量，实际只建了 4 个空 dict（Python 哈希表）——verify 第 1 条
"池占用 0 块"印证的就是"承诺不花钱"。

你在 apply 看到的 op 33-35 三次写零代价，是覆盖写直接复用原物理
块、不进 `allocate()` 的效果。

读未映射 LBA 返回全零块（常量 `ZERO_BLOCK`），物理上根本没有这次
访问对应的块——这是 qcow2 精简盘的读语义。

它也是下一实验 UNMAP（通知存储"这块不再要了"的指令）后"读回
全零"的前置（见
[22_space_reclaim](../22_space_reclaim/README.md)）。

池耗尽是超配的风险兑现时刻：`ThinPool.allocate()` 在空闲集为空时
抛 `PoolExhaustedError`，信息带"已用 64/64 块，剩余 0 块"。

易错点：池满后**覆盖写仍然成功**（不需要新块），只有"新 LBA 写入"
才会失败——verify 第 4 条断言的是重试触发异常的那个未映射 LBA。

超配比 = Σ虚拟容量 / 物理池容量 = 160/64 = 2.5x。超配比越高池越
容易见底，监控"兑现率"（Σ已写 / Σ虚拟）比看虚拟容量重要得多。

## Pitfalls & Q&A

踩坑清单（开发中真实踩到）：

- **洪水阶段只灌一个卷灌不满池**：vol1 只剩 32 个新 LBA 可写，而
  池还有 32 空闲——写完循环自然结束，overflow 不触发。改成
  vol1→vol2→vol3 接力灌，才能在第 68 个操作见到异常
- **verify 里"再写一次"写成了覆盖写**：捕获异常后随手重写已映射
  的 LBA 不需要分配，异常没抛——改成重试"触发异常的那个未映射
  LBA"才稳定
- **物理块归属别靠分配顺序反推**：viz 第一版从 timeline 的 allocate
  次序重建"物理块→卷"归属，隐含"池按编号顺序分配"的假设；改成
  直接消费 run_demo 返回的各卷 mapping dict，账目以数据结构为准

深入问答：

**Q：超配 2.5x 安全吗？超配比该怎么定？**
取决于写入未兑现率：兑现率越接近 1，池越危险。生产上按"最坏同时
写入"留余量（常 1.5~3x），配水位告警（监控池使用率、越线即报警）
与自动扩池。

扩池与告警的完整实现（见
[23_capacity_manager](../23_capacity_manager/README.md)）。超配比
不是 SLA（Service Level Agreement，服务等级承诺），兑现率才是。

**Q：覆盖写为什么不占新空间？什么操作才会让占用下降？**
覆盖写复用映射表里的原物理块，原地改内容。瘦卷的占用只增不减——
delete 只是卷内元数据（描述数据的数据，这里是卷内的记录）变动。

让占用下降要显式 UNMAP/TRIM（通知存储"这块不再要了"的指令），见
[22_space_reclaim](../22_space_reclaim/README.md)。

**Q：读未写块返回全零，和读已写块一样快吗？**
模拟器里一样（dict miss，查表未命中）；真实存储上通常更快（无需
访盘，直接返回全零数据）。但"读全零"也可能意味着"数据被 UNMAP
了"——上层要能区分稀疏零与真数据。

**Q：池耗尽时为什么抛异常而不是自动回收？**
回收需要知道"哪些块上层已不要"——池只有映射表，没有语义，没有
UNMAP 信息时任何回收都是赌命。

正解是报错向上、由管理端扩池，或由文件系统发 TRIM（见
[22_space_reclaim](../22_space_reclaim/README.md)）。
