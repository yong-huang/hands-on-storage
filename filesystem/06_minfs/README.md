# 06 · MinFS：在 16KB 上造一台真正的文件系统

> 前五个实验拆零件：Dentry/Inode、位图、日志、权限、COW。本实验把它们装回
> 一台整机——superblock、位图、inode 表、数据区，在 64 块 × 256B = 16KB 的
> "磁盘"上实现 mkfs/open/read/write/ls/stat 全套接口。文件在磁盘上到底长
> 什么样，这一篇给最终答案。

## 1. 为什么需要它

读过 inode 和位图，仍然很难回答一个朴素的问题：**一个 600 字节的文件，在磁盘
上到底占了哪几个字节？** 答案必须把整台文件系统铺开才看得见：superblock 记
家底、位图记占用、inode 表记"文件→块"的映射、数据区放内容——四张表各司
其职，一个字节都不多。

MinFS 是 ext2 的微缩版（同样的五大分区思路、同样的 inode+位图组合），小到
64 块一屏看完，大到足以跑通真实工作负载：目录树、跨块写、fd 生命周期、
stat 元数据。把它读懂，再看 ext4 只是把每个零件放大和加固。

## 2. 总览：核心机制一图看懂

![MinFS 分层与磁盘布局](images/minfs_layout.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/06_minfs/images/minfs_layout.html)
> （或本地打开 [`images/minfs_layout.html`](images/minfs_layout.html)）。

看图方法：自上而下三层。接口层给进程 POSIX 脸面；核心层三件事——路径解析、
inode 管理、块分配；最底层是磁盘的五段布局，元数据区（superblock+两张位图+
inode 表共 5 块）压在前头，59 块数据区跟在后面。**write 的新块申请最终落到
那格 Data 位图上翻一个 0→1。**

一句话心智模型：**名字在目录里，元数据在 inode 表里，内容在数据区里——
三张账本各记各的，位图保证谁也别多占。**

## 3. 快速开始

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

observe 产出图（`output/`）：`minfs_layout.png` 全盘着色布局（红=superblock、
橙=位图、蓝=inode 表、绿/紫=文件/目录数据、灰=空闲）、`viz_inodes.png` 16 个
inode 的表格视图、`viz_layout.png` 带块号的利用率视图。

## 4. 核心概念

### 磁盘布局：五段分区

```
块号:   0            1            2           3-4          5-63
      [Superblock] [Inode 位图] [Data 位图] [Inode 表×2] [数据区×59]
```

superblock 存全局家底（魔数 `0x4D696E46` 即 "MinF"、空闲计数）；两张位图
分别盯 inode 和数据块；inode 表固定 16 个槽位。**元数据在前、数据在后**，
mkfs 一次性画好格子——ext2 每个块组就是这个布局的复制粘贴。

验证方法：verify 第 1 条断言 `free_blocks == 59`；第 5 条让 superblock 的
空闲计数与位图实盘对账（存储系统审计的基本功）。

### Inode：direct[8] 与 2KB 上限

每个 inode 有 8 个直接块指针，`-1` 表示未用。单文件上限 = 8 × 256B = 2KB——
这个"天花板"是教学简化，真实 ext4 用直接+间接+二级间接+三级间接层层扩展。
stat 读到的 size/blocks 全来自这里，与目录里的名字无关（实验 01 的分离
在这里落地成物理布局）。

### 跨块写：偏移驱动的按需分配

`write` 逐段推进：`global_offset // BLOCK_SIZE` 算出目标块号，超过已分配
范围就 First-Fit 扫位图要新块。**分配是写入的副产品**——没有预分配，空间
零浪费（对照实验 02 的碎片话题：按需分配 + 固定 256B 块 = 只有内部碎片）。

### fd 生命周期：open/read/write/close

open 返回 fd，read/write 按 fd 找到（inode, offset）上下文，close 归还。
本实验用字符串 fd 便于阅读，内核里对应 `struct file`——偏移量属于打开
描述符而非文件本身，这正是"两个进程读同一文件互不干扰偏移"的原因。

## 5. 关键代码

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

坑清单：

- 位图和 superblock 的空闲计数**必须同步更新**，只改一边就是"账实不符"——
  真实 fsck 的第一大检查项（实验 03 的 WAL 就是为这种时刻准备的）；
- inode 表只有 16 个槽：第 17 个文件会 `No free inodes`——空间够 ≠ inode 够，
  两种资源独立计账；
- 目录的内容也是数据块（存 `{名字: inode号}` 字典），"目录也是文件"在这里
  有了物理形态。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                           # 本文档
├── minfs.sh                            # 主演示脚本：apply/observe/verify/clean
├── minfs.py                            # 核心：Superblock/Inode/MinFS 全套接口
├── viz.py                              # 独立可视化：布局着色/inode 表/架构分层
├── images/
│   ├── minfs_layout.architecture.json  # 图源（Typed JSON IR）
│   ├── minfs_layout.html               # 交互版架构图
│   └── minfs_layout.svg                # 双主题矢量版（README 内嵌）
└── output/                             # 运行产物（./minfs.sh 生成）
    ├── minfs_layout.png                # apply：全盘着色布局
    ├── viz_layout.png                  # observe：块号 + 利用率
    ├── viz_inodes.png                  # observe：16 inode 表格
    └── viz_architecture.png            # observe：四层架构
```

## 7. 深入要点

**Q：mkfs 为什么必须先跑？**
它把"一块空白盘"变成"一台文件系统"：写 superblock 魔数、清零两张位图、
初始化 inode 表。没有魔数，挂载时内核第一眼就会拒绝——`dmesg` 里的
`wrong fs type` 多半是这一眼。

**Q：600B 为什么占 3 个块而不是 600/256≈2.34 个？**
块是最小分配单位，600B 需要 ⌈600/256⌉=3 个块，最后一个块只用了 88 字节——
**内部碎片**。块越小内部碎片越少，但位图和寻址开销越大；4KB 是现代文件
系统的折中。

**Q：read 一个 fd 时偏移存在哪？两个进程读同一文件会互相干扰吗？**
偏移在 fd（打开描述符）里，不在 inode 里。两个进程各自 open 各自的偏移，
互不干扰；fork 出来的父子进程共享同一打开描述符，才会共享偏移——经典考题。

**Q：MinFS 离"能挂载"还差什么？**
差一个块设备层和 FUSE 回调：把 `bytearray` 换成文件或真实块设备，把
open/read/write 接到 FUSE 的接口上（签名一一对应）。加上实验 03 的日志
就是一台可崩溃恢复的玩具 ext4。

**Q：这 64 块的小盘上，实验 01~05 的概念各落在哪？**
硬链接=inode 表里的 link_count；日志=superblock 后加一段 journal 区；
权限=inode 里的 9 个位；COW 快照=数据区写时另 allocated 新块。所有抽象
最终都要回答"哪个字节在哪个块上"。

## 8. 总结

MinFS 把六篇实验合上最后一页：**目录管名字、inode 管元数据、数据区管内容、
位图管记账、superblock 管家底**。16KB 的玩具与 PB 级的生产系统，差别只在
每个零件的放大倍数，不在设计思想。

系列到这里完成闭环。回到 [filesystem/README.md](../README.md) 看整张地图，
或跳到姊妹系列 [mini-store](../../mini-store/README.md)——把"单机文件系统"
换成"分布式对象存储"，同样的思想再打一遍。
