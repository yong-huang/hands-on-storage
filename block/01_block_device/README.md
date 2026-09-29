# 01 · 块设备模拟器：存储世界的原子操作

> 块设备（Block Device）是一切存储系统的地基：文件、目录、快照、分布式副本，
> 最终都要落到"把某几个字节写到某个编号的块上"这一个动作。本实验用约 200 行
> Python 造一台最小的块设备——读完你将掌握"块、三态、稀疏存储"三个核心概念，
> 并能亲手跑通一台带断言验收的模拟器。

## Background

在块设备这个抽象普及之前，应用要直接面对五花八门的物理介质：硬盘按柱面、
磁头、扇区（CHS 寻址）定位数据，磁带只能顺序读写，每种介质的访问流程互不通用。

痛点随之而来：换一种介质就要重写一遍 I/O 代码；"把这几个字节放到哪一格"
这个问题，每个程序都要重新回答一遍，且没有统一的地方做优化。

Unix 给出的答案是分层抽象：把介质统一暴露成**等大小块的线性数组**，编号
0, 1, 2, …, N-1，上层只说"第几块"，不再关心介质细节。块设备从此成为文件
系统、数据库、虚拟磁盘共同的底座，本实验就在这一层动手。

## What

**定义**：块设备是一种以固定大小块（典型 4KB）为单位、按块编号线性寻址的
存储抽象，支持按块读写。

可以把块设备想象成一排编了号的储物柜：每格大小相同，存取以"格"为单位。
但和储物柜不同的是，块设备还维护一本状态账——每格是空、已写入还是已修改，
都有登记：

| 状态 | 含义 | 转换条件 |
|:---|:---|:---|
| `FREE` | 从未写入，读取返回全零 | 初始状态 / `free_block()` |
| `WRITTEN` | 已写入，数据与介质一致 | `write_block()` |
| `DIRTY` | 已修改，与介质不一致 | `mark_dirty()` |

![块状态机](images/block_state.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/01_block_device/images/block_state.html)
> （或本地打开 [`images/block_state.html`](images/block_state.html)）。

看图方法：盯住三个状态框和两条虚线。`write_block()` 让块从 FREE 进入
WRITTEN——写 1 字节也占一整块；`mark_dirty()` 把 WRITTEN 推到 DIRTY；
`free_block()` 是唯一的回收出口，数据删除后读回全零。

一句话心智模型：**块设备就是一台状态机——每次 I/O 都是一次状态迁移，
元数据账本（状态/读写计数/校验和——给每块数据算的"指纹"，用于发现数据
悄悄变化）与数据（一个只记已写块的字典，即"稀疏字典"）分离。**

## When to Use

三个真实场景：

- **读文件系统源码或论文**：ext4（Linux 最常用的文件系统）用 inode（文件
  的元数据结构，记录文件数据存放在哪些块上）组织数据，inode 最终指向块号，
  块是绕不开的第一层
- **做虚拟磁盘/镜像格式**：qcow2、VMDK 的稀疏存储正是本实验 `dict` 介质的工程版
- **讨论存储性能**：IOPS（Input/Output Operations Per Second，每秒读写
  次数）、块大小、随机/顺序这些口径全部定义在块这一层

何时不适用：只是存取文件，直接用文件系统即可；要测真实硬件延迟，内存
介质给不出真实数字，应使用真盘基准（见
[04_benchmark](../04_benchmark/README.md) 及其"诚实边界"说明）。

同类存储接口对比：

| 接口 | 寻址单位 | 典型代表 | 什么时候选它 |
|---|---|---|---|
| 块设备 | 固定大小块 | /dev/sda、iSCSI | 其上要构建文件系统/数据库 |
| 字节流 | 任意偏移 | 普通文件 | 顺序读写、无需块结构 |
| 对象 | 整对象 + 元数据 | S3 | 海量非结构化数据、HTTP 访问 |
| 文件 | 树形路径 | NFS、ext4 | 人与程序共享的通用组织方式 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy（在 block/ 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./block_device.sh              # 一条龙：apply -> observe -> verify -> clean
./block_device.sh verify       # 只跑断言
./block_device.sh observe      # 只出图
```

apply 重演演示剧本：顺序写块 0-9 → 随机写 20 块 → 读回 3 块 → 标记 3 块
DIRTY、释放 2 块 → 打印统计。真实输出（每次运行确定一致）：

```
--- [5] Device Statistics ---
  Total blocks: 2560
  Free:  2532
  Written: 25
  Dirty: 3
  Used:  1.1% (112KB)
  I/O:   30 writes, 3 reads
  Storage file: 28 non-zero blocks on disk
```

verify 的真实输出：

```
[PASS] 稀疏存储: 未写入的块读回全零，存储字典里没有它
[PASS] 写入: 状态 FREE -> WRITTEN，SHA-256 校验和落账
[PASS] 脏标记: WRITTEN -> DIRTY，等 write-back 写回
[PASS] 释放: free 后数据消失，读回全零
[PASS] 边界: 越界读写被 ValueError 拦截
[PASS] 剧本对账: 30 写 / 25 WRITTEN / 3 DIRTY / 3 读，统计分毫不差
6/6 断言通过 —— 一切 I/O 都是块状态机上的一次迁移
```

observe 产出 `output/block_device.png`：块分配地图（灰=FREE、蓝=WRITTEN、
橙=DIRTY，红框为顺序写入区 0-9）与三张访问热力图，颜色越深次数越多。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `read_block(block_id)` | 读一块；未写入的块返回全零 |
| `write_block(block_id, data)` | 写一块；不足 4KB 补零，超出截断 |
| `mark_dirty(block_id)` | 标记脏块：内容已改、介质未写回（write-back 语义） |
| `free_block(block_id)` | 释放块：数据从介质删除 |
| `allocate_block()` | FIFO 找第一个 FREE 块 |
| `stats()` | 状态/读写计数/占用的统计口径 |

## How It Works

一次 `write_block()` 的完整路径（`block_device.py`）：

```python
def write_block(self, block_id: int, data: bytes) -> None:
    if block_id < 0 or block_id >= self.num_blocks:
        raise ValueError(...)          # 越界拦截：块设备的第一道纪律
    if len(data) < self.block_size:    # pad/truncate：写多少都占一整块
        data = data + b'\x00' * (self.block_size - len(data))
    self._storage[block_id] = data     # 稀疏字典 = 虚拟介质
    meta = self.meta[block_id]
    meta.state = BlockState.WRITTEN    # 状态迁移
    meta.write_count += 1
    meta.checksum = hashlib.sha256(data).hexdigest()[:16]
```

三个机制解释你在 Quick Start 看到的现象：

- **稀疏存储**：介质是 `dict[int, bytes]`，只存写过的块。2560 块的设备
  剧本只写了 30 块，内存里就只有 28 个条目（另 2 块已释放）——这是输出里
  "Storage file: 28" 的来源，也是 qcow2/VMDK 稀疏特性的原理。
- **pad 到整块**：写 1 字节也占一整块，所以 `Used: 1.1%` 按块数而非字节数
  计算。
- **校验和**：每块存 SHA-256 前 16 位，用于发现静默数据损坏（bit rot，
  即介质无报错地返回错误字节）。verify 第 2 条断言用
  `data.ljust(BLOCK_SIZE, b'\x00')` 复算校验和——核对对象是 pad 后的整块。

`mark_dirty()` 只改一次状态（`WRITTEN -> DIRTY`）：它模拟 write-back
缓存——"内容已改、介质未写回"的窗口期。

断电丢 DIRTY 数据正是 WAL（预写日志，Write-Ahead Log，先记日志再改数据）
要解决的问题，见
[mini-store labs 02](../../mini-store/labs/02_wal/README.md)。

## Pitfalls & Q&A

踩坑清单：

- **校验和算的是 pad 后的整块**，不是传入的原始 data。验证时要用
  `data.ljust(BLOCK_SIZE, b'\x00')` 对照，否则 verify 第 2 条过不去
- **DIRTY 与 WRITTEN 分开计数**：30 次写入、3 块转 DIRTY、2 块释放后，
  `stats()` 里 WRITTEN 是 25 而不是 28——对账时最容易算错的就是这个口径
- **读不改状态**：`read_block` 只加 `read_count`，FREE 块读一万次还是
  FREE；"读到全零"与"读到坏数据"是两回事
- 源码里的 `STORAGE_FILE` 常量是历史脚注：介质是内存 dict，落盘文件
  并不存在

深入问答：

**Q：为什么写 1 字节也要占一整块？**
块是介质的最小读写单元：HDD 按扇区（512B）、SSD 按页（4KB~16KB）寻址，
改半个块意味着读-改-写整个块。文件系统的块对齐、padding 开销、小块写放大，
都是这条物理约束的下游后果。

**Q：DIRTY 和 WRITTEN 到底差在哪？**
WRITTEN 表示账本与介质一致；DIRTY 表示内容改过但未写回介质。
write-back 缓存的性能红利与断电丢数据风险都来自这个窗口期。

**Q：稀疏存储和真磁盘差在哪？**
真磁盘读未写块也要走物理读（或缓存命中）；模拟器里是 dict miss，零成本。
因此本模拟器测不了真实延迟，延迟测量见
[04_benchmark](../04_benchmark/README.md) 的延迟模型。

**Q：每块都存 SHA-256 校验和，防的是什么？**
静默数据损坏（bit rot）：介质在无报错的情况下返回错误字节。校验和让
"读到的还是写下的"变得可验证；ZFS 的端到端校验、副本对账用的是同一招。

**Q：`allocate_block()` 的 FIFO 扫描有什么问题？**
最坏 O(n) 全扫，且分配位置不均衡。

位图加速与 First/Best/Worst Fit 策略的完整展开，见 filesystem 系列的
[disk_block_manager](../../filesystem/02_disk_block_manager/README.md)。
