# 01 · VFS 虚拟文件系统：名字与数据是如何分离的

> VFS（Virtual File System，虚拟文件系统）是 Unix 把"文件名"与"文件数据"
> 拆成两个对象来管理的抽象层——同一份数据可以有很多名字，一个名字也可以
> 只是写着别处的地址。本实验用约 350 行纯 Python 在内存里建出这套模型，
> 读完你将能解释 `ls -l` 的输出、删除一个文件实际删除的是什么、挂载
> （把一块存储的目录树接到某个目录之下）为什么不搬数据就能换内容。

## Background

最自然的理解是把"文件"当成一个整体：一个名字对应一份数据，找到名字就找到
内容。不少自研工具的存档格式确实如此——目录里登记名字，名字后面紧跟内容，
两者绑死成一个整体。

但三个常见需求会让这个方案立刻撞墙：

- **同一份内容要有多个名字**：一份配置既要出现在 `/etc` 下，又要出现在
  用户目录里，存两份就得改两遍，迟早不一致；
- **备份去重**：给同一份大文件再建一个入口，重复存储立刻不可接受；
- **U 盘的目录树**：U 盘插上后，`/mnt/usb` 的内容整个"变成"了 U 盘的，
  这要求不搬动数据就换掉一个路径背后的内容。

名字与数据绑死的方案对这三条都无解。Unix 在 1970 年代给出的答案是把
"文件"拆开：名字组织成一棵树，数据登记在另一张表里，两边用一个编号相连。

三个需求于是成了同一件事的不同说法——多个名字指同一份数据、一个名字写着
别处的地址、某个路径直接换成另一棵树的根。本实验在内存里把这套模型完整
建出来，不碰任何磁盘 I/O。

## What

**定义**：VFS 是操作系统内核中的一层统一接口：向上提供同一套文件调用
（`open/read/stat`），向下接住 ext4（Linux 最常用的文件系统）、NTFS
（Windows 的文件系统）、NFS（网络文件系统）等不同实现。

它的核心拆分，是把每个文件分成两个对象：

- **Inode**（index node，索引节点：文件的元数据结构——元数据即 metadata，
  描述数据属性的数据，如类型、大小、权限；inode 还记录数据存放在哪些
  块上）：管数据的一切描述，唯独没有名字；
- **Dentry**（directory entry，目录项：文件名到 inode 号的映射）：管名字、
  父子关系、路径解析，组成目录树。

可以把 Dentry 与 Inode 的关系想象成路标与房子：路标上只有名字和指向，
房子有完整档案，多块路标可以指向同一栋房子，路标拆了房子还在。但和现实
路标不同的是：这里的"路标"还可以只在牌子上写一段"去别处找"的文字
（符号链接），目标房子拆了，牌子并不知情。

![VFS 双层模型](images/vfs_model.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/01_vfs/images/vfs_model.html)
> （或本地打开 [`images/vfs_model.html`](images/vfs_model.html)）。

看图方法：上排是 Dentry 组成的命名空间（namespace，名字的组织体系，这里
就是目录树），下排是 Inode 表。三条竖线对应三个机制。

两个文件名汇入同一个 inode，是硬链接（hard link，同一 inode 的另一个
名字）；符号链接（symlink，软链接）有自己独立的 inode，内容是目标路径
字符串；挂载点（被接管的那个目录）的线越过本树、指向另一棵树的根——
挂载的实现就是这一下引用替换。

一句话心智模型：**Dentry 是路标，Inode 是房子；硬链接是多块路牌指同一栋房，
符号链接是路牌上写了别处的地址，挂载是走到这里突然换了一张地图。**

## When to Use

什么场景会用到这一层：

- **排查"文件删了，空间却没释放"**：还有进程或别的硬链接握着 inode——
  先数名字，再查占用；
- **读 `ls -l`、做备份与去重**：明白硬链接是"零拷贝的第二个名字"，
  `cp -al`（以硬链接复制目录树）这类操作才用得放心；
- **用挂载组合目录树**：U 盘、NFS、容器 OverlayFS（把多层目录叠成一个
  视角的文件系统）的层叠挂载，全是"引用替换"的工程化。

何时不适用：只是普通地存取文件、不涉及共享/链接/挂载语义时，VFS 可以当
黑盒，直接使用操作系统的文件接口即可。

同类手段对比：

| 手段 | 差异 | 什么时候选它 |
|---|---|---|
| 硬链接 | 同一 inode 的第二个名字，零数据拷贝 | 同文件系统内要多入口、防误删 |
| 符号链接 | 独立 inode，内容是目标路径字符串 | 跨文件系统、指向目录、做快捷方式 |
| 拷贝 | 数据完整复制，内容独立演化 | 修改不应影响原件时 |
| 挂载 | 把另一棵目录树接到某个目录下 | 引入整块设备或另一文件系统的内容 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 `filesystem/` 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

```bash
./vfs.sh              # 一条龙：apply(建树+挂载) -> observe(出图) -> verify(断言) -> clean
./vfs.sh apply        # 只建树：mkdir / touch / 硬链接 / 软链接 / mount
./vfs.sh verify       # 只跑断言：三个机制逐一验证
```

verify 步骤的真实输出（inode 号由 uuid（随机生成的通用唯一标识）生成、
每次运行不同；`inode is` 断言的是 Python 对象同一性，即是否同一个对象，
最严格）：

```
=====> [verify] 断言：硬链接共享 inode / 符号链接独立 inode / 挂载替换 inode
[PASS] 硬链接: '/home/user/file1.txt' 与 '/home/user/file1_hardlink.txt' 共享 inode #83115
[PASS] 硬链接引用计数: 该 inode 被 3 个 Dentry 引用
[PASS] 符号链接: 独立 inode #81168，type=symlink，内容='/home/user/file1.txt'
[PASS] 挂载: '/home/user/mountpoint' 的 inode 已替换为 '/data' 的 inode
4/4 断言通过 —— 三个机制全部按预期工作
```

observe 步骤生成两张图（在 `output/`）：`viz_tree.png` 整棵目录树（颜色区分
目录/文件/软链/挂载点）；`viz_stats.png` 右下角直接数出 Shared inode——
硬链接让 Unique 9 / Shared 1 的格局一目了然。

建树动作与背后机制的对应：

| 演示动作 | 背后发生什么 |
|---|---|
| `touch file1.txt` | 新建 1 个 inode + 1 个 Dentry |
| 硬链接 `file1_hardlink.txt` | 只加 1 个 Dentry，inode 复用 |
| 软链接 `file1_symlink.txt` | 新建 type=symlink 的独立 inode |
| `mount /data mountpoint/` | 挂载点 Dentry 的 inode 引用被替换 |

## How It Works

**路径解析：逐级查子表。** `_resolve_path('/home/user/file1.txt')` 把路径
拆成 `['home','user','file1.txt']`，从根 Dentry 出发逐级查 `children` 字典。

每级 O(1)（耗时与规模无关），整体 O(路径深度)，即耗时随目录层数线性增长。

真实内核的 dentry cache（路标缓存）做的事情相同：把"每级都可能读盘"
变成"多数命中内存"。注意解析的对象是 Dentry 树而非 inode——名字永远
只在命名空间层出现。

**硬链接与符号链接：一个 if 的分野。**

```python
def ln(self, target_path, link_path, symbolic=False):
    target = self._resolve_path(target_path)
    if symbolic:
        inode = Inode(type='symlink', size=len(target_path), ...)  # 新 inode
        dentry = Dentry(name, inode, symlink_target=target_path)   # 存路径
    else:
        inode = target.inode                                       # 复用同一 inode
        dentry = Dentry(name, inode)                               # 只添一个名字
```

硬链接分支不新建 inode、不拷数据，只添一个 Dentry。输出第 1、2 条断言
（两个名字、同一个 inode、引用计数 3）就是这条复用路径的结果；引用计数
（reference count）即"有多少个名字指着自己"。

符号链接分支新建的 inode 只装一个路径字符串，所以输出第 3 条里它的
`size` 等于路径长度，而不是目标文件的大小。

verify 用 `is` 而不是 `==` 断言共享：`is` 比较对象同一性（是不是同一个
Python 对象），`==` 只比较字段值——字段相同的两份拷贝证明不了"同一个"。

**挂载：一行引用替换。**

```python
def mount(self, source_path, mount_point):
    source = self._resolve_path(source_path)
    mount_dentry.inode = source.inode     # 挂载 = 引用替换，一行即是全部
    mount_dentry.is_mount = True
```

路径没变，"穿过路标后看到的房子"换了；输出第 4 条断言验证的正是这次
替换。原目录的旧内容被遮盖（并非删除），umount（卸载，mount 的逆操作）
后原样恢复。

容器 OverlayFS 的层叠挂载是这一语义的工程化。

## Pitfalls & Q&A

踩坑清单：

- **验证共享要用 `is`**：`==` 只比较字段值，证明不了"同一个对象"，会放过
  "值恰好相同的两份拷贝"；
- **本实验的 inode 号每次运行都不同**：由 `uuid4()`（随机唯一标识）转成
  32 位整数；真实文件系统的 inode 号是格式化时预分配的连续整数，号小
  意味着创建早；
- **符号链接的 `size` 是目标路径的长度**，不是目标文件的大小——`ls -l`
  里软链长度是路径字符数，就是这个原因。

深入问答：

**Q：删除文件到底删了什么？**
只删 Dentry（所以系统调用叫 `unlink`——system call，程序请求内核服务的
接口）：inode 的引用计数减 1，减到 0 才真正释放 inode 和数据块。有硬链接
时"删不掉内容"，就是这个计数在挡着。

**Q：为什么硬链接不能指目录，符号链接却可以？**
目录树的 `..` 回溯要求每个目录只有唯一父路径，目录硬链接会造出环；符号
链接不参与父子结构（只是路径字符串），不存在环问题，代价是目标被删后
悬空（dangling，解析失败）、`rm -r` 跟随软链可能出循环。

链接语义的完整展开见 [09_links](../09_links/README.md)。

**Q：挂载点原来的内容去哪了？**
还在 inode 里，只是被新子树遮盖，umount 后立刻可见。生产事故里"mount 到
非空目录后空间凭空消失"多数是这一条。

**Q：VFS 的"虚拟"到底指什么？**
统一接口（`open/read/stat`）后面接多个具体文件系统（ext4/NTFS/NFS），靠
的就是本实验这两张表：Dentry 树只管路径，inode 操作下沉到各文件系统实现。

FUSE（Filesystem in Userspace，让用户态程序充当文件系统实现的内核框架）
是它的用户态版本。

这套模型落到真实磁盘布局上的样子，见
[06_minfs](../06_minfs/README.md)；FUSE 的动手实验见
[28_fuse](../28_fuse/README.md)。
