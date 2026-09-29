# 06 · MinFS：在 16KB 上造一台真正的文件系统

> 拆过零件，这台机器把它们装回整机：superblock、位图、inode 表、数据区，
> 在 64 块 × 256B = 16KB 的"磁盘"上实现 mkfs/open/read/write/ls/stat
> 全套接口。读完你将能回答那个朴素的问题——一个 600 字节的文件，在磁盘
> 上到底占了哪几个字节。

## Background

学习文件系统通常从零件开始：目录项、inode、位图、日志各学一遍。但零件
级认知有个盲区——零件如何协同、每个字节最终落位在哪里，只有把整台机器
铺开才看得见。

具体来说，这些疑问单看零件都得不到答案：目录树和位图如何对上账？写文件
的动作怎么一步步落到具体块号？"文件删了空间没释放"该查哪张表？

MinFS 是按 ext2（Linux 早期的经典文件系统）思路微缩的教学整机：同样的
五大分区、同样的 inode+位图组合，小到 64 块一屏看完，大到足以跑通真实
工作负载——目录树、跨块写、fd 生命周期、stat 元数据。把它读懂，再看
ext4 只是把每个零件放大和加固。

## What

**定义**：MinFS 是一个跑在 16KB 模拟磁盘上的教学文件系统，实现了
mkfs/open/read/write/ls/stat 全套接口；它是 ext2 的微缩版——同样的分区
布局与 inode+位图组合，规模缩小到 64 块 × 256B。

可以把 MinFS 的磁盘想象成一家小型仓库：superblock 是仓库总台账，位图是
货架占用表，inode 表是货物登记卡，数据区是货架本身。但和真实仓库不同的
是：登记卡数量固定（16 个槽位），先到先得——货架再空，登记卡用完了也
存不进新货。

![MinFS 分层与磁盘布局](images/minfs_layout.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/06_minfs/images/minfs_layout.html)
> （或本地打开 [`images/minfs_layout.html`](images/minfs_layout.html)）。

看图方法：自上而下三层。接口层给进程 POSIX（Portable Operating System
Interface，Unix 系操作系统的接口标准）脸面；核心层三件事——路径解析、
inode 管理、块分配。

最底层是磁盘的五段布局，元数据区压在前头，数据区跟在后面。**write 的
新块申请，最终落到那格 Data 位图上翻一个 0→1。**

一句话心智模型：**名字在目录里，元数据在 inode 表里，内容在数据区里——
三张账本各记各的，位图保证谁也别多占。**

## When to Use

什么场景适合造/读这样一台微缩整机：

- **读真实文件系统源码前**：先在 64 块的盘上看全貌，再去读 ext4 的
  多层结构，成本差一个量级；
- **嵌入式或教学场景**：给小型设备造玩具文件系统、给课程做演示，MinFS
  的骨架可以直接扩展；
- **排查资源独立计账问题**："磁盘有空间却创建失败"这类问题，本质是
  inode、块两种资源各记各的账——整机视角才能看清。

何时不适用：生产存储直接用 ext4/XFS 等成熟文件系统——MinFS 没有日志、
没有崩溃恢复，不具备生产条件；要学分布式存储，见姊妹系列
[mini-store](../../mini-store/README.md)。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| MinFS | 16KB 教学整机，无日志，2KB 上限 | 学习布局与全套接口 |
| ext2 | 真实第二代文件系统，同构放大 | 读源码、嵌入式简单场景 |
| ext4 | 日志 + extent，现代 Linux 默认 | 生产通用选择 |
| FAT32 | 结构最简，无权限 | U 盘等兼容性优先的场景 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 `filesystem/` 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./minfs.sh              # 一条龙：apply(整机演示) -> observe(出图) -> verify(断言) -> clean
./minfs.sh verify       # 只跑断言：布局 / 跨块写 / 读回一致 / 位图对账
./minfs.sh observe      # 只出图：磁盘布局 + inode 表 + 架构分层
```

apply 的真实输出（stat 读的是 inode 表——大小、类型都在元数据里）：

```
=== stat /home/code/big.bin ===
  inode: 7
  type:  file
  size:  600 bytes
  links: 1
```

600B 落在 3 个数据块上（256×2=512 < 600 ≤ 768）——write 按字节偏移
`offset // BLOCK_SIZE` 自动翻块，这正是"文件是块列表"的直观呈现。

verify 步骤的真实输出：

```
[PASS] mkfs 布局: 元数据 5 块 + 数据区 59 块，根目录占 1 块 -> free_blocks=58
[PASS] 小文件: 146B 的 README.md 只占 1 个数据块，inode.size=146
[PASS] 跨块写: 600B 自动落到 3 个连续块 [块号随分配而定]
[PASS] 读回一致: read 回来的 600 字节与写入逐字节相同
[PASS] 位图对账: superblock.free_blocks 与位图中 0 的个数完全一致
[PASS] 命名空间: ls / 能看到 README.md——目录项只存「名字 → inode 号」
6/6 断言通过 —— 16KB 上的一台文件系统通过了它该有的全部体检
```

observe 产出图（`output/`）：`minfs_layout.png` 全盘着色布局
（红=superblock、橙=位图、蓝=inode 表、绿/紫=文件/目录数据、灰=空闲）、
`viz_inodes.png` 16 个 inode 的表格视图、`viz_layout.png` 带块号的利用率
视图。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `mkfs()` | 格式化：写 superblock、清零位图、初始化 inode 表 |
| `open(path)` / `close(fd)` | 打开返回 fd，close 归还 |
| `write(fd, data)` / `read(fd)` | 按 fd 里的偏移读写，跨块自动分配 |
| `ls(path)` / `stat(path)` | 列目录项 / 读 inode 元数据 |

## How It Works

**磁盘布局：五段分区。**

```
块号:   0            1            2           3-4          5-63
      [Superblock] [Inode 位图] [Data 位图] [Inode 表×2] [数据区×59]
```

superblock 存全局家底（魔数 `0x4D696E46` 即 "MinF"、空闲计数）；两张
位图分别盯 inode 和数据块；inode 表固定 16 个槽位。

**元数据在前、数据在后**，mkfs 一次性画好格子——ext2 的每个块组
（block group，把大盘切成多段重复布局的区）就是这个布局的复制粘贴。
verify 第 1 条断言 `free_blocks == 58`、第 5 条让 superblock 空闲计数与
位图实盘对账（存储系统审计的基本功）。

**inode：direct[8] 与 2KB 上限。** 每个 inode（文件的元数据结构，记录
大小、权限、数据在哪些块上）有 8 个直接块指针，`-1` 表示未用。

单文件上限 = 8 × 256B = 2KB，这是教学简化——天花板怎么破，见
[08_indirect_blocks](../08_indirect_blocks/README.md) 的间接块。

stat 读到的 size 全来自这里，与目录里的名字无关——
[01_vfs](../01_vfs/README.md) 的名字/数据分离，在这里落地成物理布局。

**跨块写：偏移驱动的按需分配。**

```python
def write(self, fd, data):
    ctx = self.fd_table[fd]                 # (ino, offset)
    inode = self.inodes[ctx.ino]
    written = 0
    while written < len(data):
        global_offset = ctx.offset + written
        block_index = global_offset // BLOCK_SIZE     # 落在哪号逻辑块
        if block_index >= len(inode.direct) or inode.direct[block_index] == -1:
            inode.allocate_block(self._alloc_block()) # 按需分配，位图 0→1
        block_no = inode.direct[block_index]
        block_offset = global_offset % BLOCK_SIZE
        n = min(BLOCK_SIZE - block_offset, len(data) - written)
        self.data_blocks[block_no][block_offset:block_offset+n] = data[...]
        written += n
    ctx.offset += written
    inode.size = max(inode.size, ctx.offset)
```

为什么这样写：**分配是写入的副产品**——没有预分配，写到哪一块才申请哪
一块，空间零浪费（对照 [02_disk_block_manager](../02_disk_block_manager/
README.md) 的碎片话题：按需分配 + 固定 256B 块，只产生内部碎片）。

你在 verify 输出看到的"600B 自动落到 3 个连续块"和"位图对账 PASS"，
就是这个 while 循环加位图记账的结果。

**fd 生命周期。** open 返回 fd（file descriptor，文件描述符：进程打开
文件的句柄），read/write 按 fd 找到（inode, offset）上下文，close 归还。

本实验用字符串 fd 便于阅读，内核里对应 `struct file`——偏移量属于打开
描述符而非文件本身，这正是"两个进程读同一文件互不干扰偏移"的原因。

## Pitfalls & Q&A

踩坑清单：

- **位图和 superblock 的空闲计数必须同步更新**：只改一边就是"账实不符"
  ——这是真实 fsck（文件系统检查修复工具）的第一大检查项，见
  [10_fsck](../10_fsck/README.md)；
- **inode 表只有 16 个槽**：第 17 个文件会 `No free inodes`——空间够
  ≠ inode 够，两种资源独立计账；
- **目录的内容也是数据块**（存 `{名字: inode号}` 字典）："目录也是文件"
  在这里有物理形态。

深入问答：

**Q：mkfs 为什么必须先跑？**
它把"一块空白盘"变成"一台文件系统"：写 superblock 魔数（magic number，
标识文件系统类型的固定值）、清零两张位图、初始化 inode 表。

没有魔数，挂载（把文件系统接到目录树上）时内核第一眼就会拒绝——
`dmesg` 里的 `wrong fs type` 多半是这一眼。

**Q：600B 为什么占 3 个块而不是 600/256≈2.34 个？**
块是最小分配单位，600B 需要 ⌈600/256⌉=3 个块，最后一个块只用了 88 字节
——**内部碎片**（internal fragmentation，分配单位内用不到的浪费）。

块越小内部碎片越少，但位图和寻址开销越大；4KB 是现代文件系统的折中。

**Q：read 一个 fd 时偏移存在哪？两个进程会互相干扰吗？**
偏移在 fd（打开描述符）里，不在 inode 里。两个进程各自 open 各自的偏移，
互不干扰；fork（复制出子进程的系统调用）出来的父子进程共享同一打开
描述符，才会共享偏移——这是最容易混淆的语义。

**Q：MinFS 离"能挂载"还差什么？**
差一个块设备层和 FUSE 回调：把 `bytearray` 换成文件或真实块设备，把
open/read/write 接到 FUSE 的接口上（签名一一对应），做法见
[28_fuse](../28_fuse/README.md)。

加上 [03_wal_journal](../03_wal_journal/README.md) 的日志，就是一台可
崩溃恢复的玩具 ext4。

**Q：这 64 块的小盘上，前面各实验的概念都落在哪？**
硬链接=inode 表里的 link_count；日志=superblock 后加一段 journal 区；
权限=inode 里的 9 个位；COW 快照=数据区写时另分配新块。所有抽象最终都
要回答"哪个字节在哪个块上"。

单机到此闭环。把"单机文件系统"换成"分布式对象存储"，同样的思想再打
一遍，见 [mini-store](../../mini-store/README.md)；整系列地图见
[filesystem/README.md](../README.md)。
