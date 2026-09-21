# 01 · 块设备模拟器：存储世界的原子操作

> 文件、目录、快照、分布式副本——无论上层多么花哨，最终都要落到
> "把某几个字节写到某个编号的块上"这一个动作。
> 块设备就是存储世界的原子操作：所有 I/O 以固定大小块为单位、
> 通过线性地址空间寻址。本实验用 200 行 Python 把这台"最底层的机器"
> 造出来，看清 FREE / WRITTEN / DIRTY 三态账本和稀疏存储的门道。

## 1. 为什么需要它

上层软件眼里，磁盘是"一个文件"；硬件眼里，它是**等大小块的线性数组**。
无论你写 1 字节还是 4KB，底层都操作一整个块（4KB）——文件系统之所以要把
逻辑偏移换算成块编号（`block_id = offset // BLOCK_SIZE`），就是因为这是
硬件唯一听得懂的语言。

理解块设备是理解一切存储系统的前提：位图管理的是"哪些块被占了"（实验 02）、
WAL 保证的是"块写入的崩溃一致性"、FTL 维护的是"逻辑块到物理块的映射"
（实验 03）。本实验先把这个地基打好：一台支持按块读写、状态追踪、
稀疏存储与 I/O 统计的模拟块设备。

## 2. 总览：核心机制一图看懂

![块状态机](images/block_state.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/01_block_device/images/block_state.html)
> （或本地打开 [`images/block_state.html`](images/block_state.html)）。

看图方法：盯住三个状态框和两条虚线。`write_block()` 让块从 FREE 进入
WRITTEN——**写 1 字节也占一整块**（数据 pad 到 4KB），同时 SHA-256 校验和
落账；`mark_dirty()` 把 WRITTEN 推到 DIRTY，表示"账面与介质不一致"，
等 write-back 写回；`free_block()` 是唯一的回收出口——数据从稀疏字典里
删除，读回全零。

一句话心智模型：**块设备就是一台状态机——每次 I/O 都是一次状态迁移，
元数据账本（状态/计数/校验和）与数据（稀疏字典）分离。**

## 3. 快速开始

```bash
./block_device.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./block_device.sh verify       # 只跑断言：稀疏存储 / 状态迁移 / 校验和 / 剧本对账
./block_device.sh observe      # 只出图：块分配地图 + I/O 热力图
```

apply 重演演示剧本：顺序写块 0-9 → 随机写 20 块 → 读回 3 块 →
标记 3 块 DIRTY、释放 2 块 → 打印统计。真实输出（每次运行确定一致）：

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

verify 步骤的真实输出：

```
[PASS] 稀疏存储: 未写入的块读回全零，存储字典里没有它
[PASS] 写入: 状态 FREE -> WRITTEN，SHA-256 校验和落账
[PASS] 脏标记: WRITTEN -> DIRTY，等 write-back 写回
[PASS] 释放: free 后数据消失，读回全零
[PASS] 边界: 越界读写被 ValueError 拦截
[PASS] 剧本对账: 30 写 / 25 WRITTEN / 3 DIRTY / 3 读，统计分毫不差
6/6 断言通过 —— 一切 I/O 都是块状态机上的一次迁移
```

observe 产出 `output/block_device.png`：左上是块分配地图
（灰=FREE、蓝=WRITTEN、橙=DIRTY，红框圈出顺序写入区 0-9，随机写入
散布全盘），右侧三张热力图按访问/读/写次数给块染色——颜色越深次数越多，
一眼看出"顺序热带 + 随机散点"的分布差异。

## 4. 核心概念

### 固定大小块与线性地址空间

```python
BLOCK_SIZE = 4096          # 4KB per block (typical HDD/SSD)
DEVICE_SIZE = 10 * 1024 * 1024
NUM_BLOCKS = DEVICE_SIZE // BLOCK_SIZE   # 2560 blocks
```

整个存储空间被切分为等大的块，每块有唯一编号 0..N-1。这是"块"与
"字节流"的本质区别：块设备的接口永远是 `(block_id, 4KB)`，不是
`(offset, n bytes)`。

### 三种块状态

| 状态 | 含义 | 转换条件 |
|:---|:---|:---|
| `FREE` | 从未写入，读取返回全零 | 初始状态 / `free_block()` |
| `WRITTEN` | 已写入，数据与磁盘一致 | `write_block()` |
| `DIRTY` | 已修改，与磁盘不一致 | `mark_dirty()` |

状态转换：`FREE → WRITTEN → DIRTY`。DIRTY 块需要 flush（写回介质）后才
算落定——这是 write-back cache 的基础，也是实验 03 WAL 要解决的
"脏块遇上断电"问题的源头。

### 稀疏存储：dict 就是虚拟磁盘

```python
self._storage: dict[int, bytes] = {}   # 只存写过的块
```

真实 HDD/SSD 总是"存满"的，但模拟器用 dict 只保存实际写入过的块，
未写入的块读取时补全零。10MB 设备只写 28 块，内存里就只有 28×4KB——
这同样是 qcow2、VMDK 等虚拟磁盘格式的核心思路（实验 21 的 thin
provisioning 会把它做成正式特性）。

### I/O 统计与日志

每次读写都追加到 `io_log`，每块的 `BlockMeta` 追踪 `read_count`、
`write_count` 与 SHA-256 校验和（前 16 位）。这三样是后续所有分析
的原料：热力图看访问模式、checksum 验数据完整性。

## 5. 关键代码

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

坑清单：

- **校验和算的是 pad 后的整块**，不是传入的原始 data——验证时要用
  `data.ljust(BLOCK_SIZE, b'\x00')` 对照，否则 verify 第 2 条过不去；
- **DIRTY 不是 WRITTEN 的子状态**：`stats()` 里两者分开计数，30 次写入、
  3 块转 DIRTY、2 块释放后，WRITTEN 是 25 而不是 28——对账时最容易
  算错的就是这个口径；
- **读不改状态**：`read_block` 只加 `read_count`，FREE 块读一万次还是
  FREE——"读到全零"和"读到坏数据"是两回事；
- 模块名里的 `STORAGE_FILE` 只是历史脚注：介质是内存 dict，落盘文件
  从未存在——文档要与实现诚实一致。

## 6. 文件结构

```
01_block_device/
├── README.md                  # 本文档
├── block_device.sh            # 主演示脚本：apply/observe/verify/clean
├── block_device.py            # 核心：BlockState/BlockMeta/BlockDevice + 演示剧本
├── viz.py                     # 独立可视化：块分配地图 + I/O 热力图 + 设备摘要
├── images/
│   ├── block_state.lifecycle.json  # 图源（Typed JSON IR）
│   ├── block_state.html            # 交互版状态机
│   └── block_state.svg             # 双主题矢量版（README 内嵌）
└── output/                    # 运行产物（./block_device.sh 生成）
    └── block_device.png       # 块分配地图 + I/O 热力图 + 设备摘要
```

## 7. 深入要点

**Q：为什么写 1 字节也要占一整块？**
因为块是介质的最小读写单元：HDD 按扇区（512B）、SSD 按页（4KB~16KB）
寻址，"改半个块"意味着读-改-写整个块。文件系统的块对齐、padding 开销、
"小块写放大"，全是这条物理约束的下游后果。

**Q：DIRTY 和 WRITTEN 到底差在哪？**
WRITTEN = 内存账本与介质一致；DIRTY = 内容改过但还没写回介质。
write-back cache 的性能红利与数据风险都来自这个窗口期——断电丢 DIRTY
数据，正是实验 03 WAL 预写日志要解决的问题。

**Q：稀疏存储和真磁盘差在哪？**
真磁盘的"读未写块"也要走一次物理读（或缓存命中）；模拟器里它是 dict
 miss，零成本。所以本模拟器测不了真实延迟——那是以设备延迟模型为题的
 实验 04（基准测试）的活。

**Q：为什么每块都要存 SHA-256 校验和？**
静默数据损坏（bit rot）在真实介质上真实存在。checksum 让"读到的数据
是否还是写下的数据"变得可验证——mini-store 系列的副本对账、ZFS 的
end-to-end 校验，用的都是同一招。

**Q：allocate_block() 为什么是 FIFO 扫描？**
最简单的空闲块分配策略：找到第一个 FREE 就返回。它的缺陷（分配不均、
O(n) 扫描）正是实验 02 里 First/Best/Worst Fit 与位图加速要解决的问题。

## 8. 总结

本实验把存储世界的"原子操作"摆上了桌面：**等大小的块、线性的地址、
三态的状态机、稀疏的介质**。30 次写入、25 块 WRITTEN、3 块 DIRTY 的
账本分毫不差——后面所有实验都在这台最小机器上添砖加瓦。

下一篇 [02_io_scheduler](../02_io_scheduler/README.md)：块设备有了，
请求却是一拥而上的——BIO 层与三种 I/O 调度算法，看磁头怎么少走路。
