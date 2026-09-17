# 01 · VFS 虚拟文件系统：名字与数据是如何分离的

> `ls -l` 里每一行都有一个名字，但磁盘上从来不存"文件名"——存的只是 inode 号。
> 把**名字**和**数据**拆开，Unix 才有了硬链接、符号链接、挂载这些"魔法"。
> 本实验用 350 行纯 Python 把这层拆开给你看：VFS 的全部秘密，就是
> Dentry 与 Inode 的分工。

## 1. 为什么需要它

刚接触文件系统的人都会把"文件"当成一个整体：一个名字，一份数据。可只要追问一句
就会露馅——**两个名字指向同一份内容怎么实现？备份去重怎么只存一份？U 盘插上后
为什么 `/mnt/usb` 就"变成"了 U 盘的内容？**

Unix 的答案是把"文件"拆成两个对象：

- **Inode**：数据的"户口本"——类型、大小、权限、数据块指针，唯独没有名字；
- **Dentry**：命名空间的"路标"——文件名到 inode 的映射，组成目录树。

这一拆，上面三个问题都变成同一句话的不同说法：多个 Dentry 指一个 Inode
（硬链接）、路标上写另一条路径（符号链接）、把挂载点的路标换成另一棵树的根
（挂载）。本实验在内存里把这套模型完整建出来，不碰任何磁盘 I/O。

## 2. 总览：核心机制一图看懂

![VFS 双层模型](images/vfs_model.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/01_vfs/images/vfs_model.html)
> （或本地打开 [`images/vfs_model.html`](images/vfs_model.html)）。

看图方法：上排是 Dentry 命名空间（路标树），下排是 Inode 表（户口本）。
三条竖线就是三个机制——`file1.txt` 和 `file1_hard.txt` 两条线汇到**同一个
inode**（硬链接）；符号链接有**自己的 inode**，里面存的只是目标路径字符串；
挂载点 `usb/` 的线**越过本树**直接指向 `/dev/usb` 的 inode（引用替换）。

一句话心智模型：**Dentry 是路标，Inode 是房子；硬链接是多块路牌指同一栋房，
符号链接是路牌上写了别处的地址，挂载是走到这里突然换了一张地图。**

## 3. 快速开始

```bash
./vfs.sh              # 一条龙：apply(建树+挂载) -> observe(出图) -> verify(断言) -> clean
./vfs.sh apply        # 只建树：mkdir / touch / 硬链接 / 软链接 / mount
./vfs.sh verify       # 只跑断言：三个机制逐一验证
```

verify 步骤的真实输出（inode 号由 uuid 生成、每次运行不同；`inode is` 断言的
是 Python 对象同一性，最严格）：

```
=====> [verify] 断言：硬链接共享 inode / 符号链接独立 inode / 挂载替换 inode
[PASS] 硬链接: '/home/user/file1.txt' 与 '/home/user/file1_hardlink.txt' 共享 inode #83115
[PASS] 硬链接引用计数: 该 inode 被 3 个 Dentry 引用
[PASS] 符号链接: 独立 inode #81168，type=symlink，内容='/home/user/file1.txt'
[PASS] 挂载: '/home/user/mountpoint' 的 inode 已替换为 '/data' 的 inode
4/4 断言通过 —— 三个机制全部按预期工作
```

observe 步骤生成的两张图（在 `output/`）：`viz_tree.png` 整棵目录树（颜色区分
目录/文件/软链/挂载点），`viz_stats.png` 右下角直接数出 Shared inode——
硬链接让 Unique 9 / Shared 1 的格局一目了然。

## 4. 核心概念

### Inode 与 Dentry 的职责分离

| 数据结构 | 管什么 | 现实对应 |
|---------|--------|---------|
| Dentry | 名字、父子关系、路径解析 | 内核 dentry cache（路标缓存） |
| Inode | 类型、大小、权限、数据块指针 | 磁盘上的 inode 结构体 |

关键特性是**解耦**：inode 不知道哪些名字指着自己（只记一个引用计数）；
Dentry 删了，inode 可能还活着。这正是"删除文件"其实是 `unlink`（删路标）的原因。

验证方法：`./vfs.sh verify` 第一条断言用 `is` 比较两个 Dentry 的 inode——
同一对象才算过，硬链接连拷贝都不是，就是同一个 inode。

### 路径解析：逐级查子表

`_resolve_path('/home/user/file1.txt')`：拆成 `['home','user','file1.txt']`，
从根 Dentry 出发，每级在 `children` 字典里 O(1) 查子节点，整体 O(路径深度)。
真实内核的 dentry cache 存在的意义就是把"每级都可能读盘"变成"多数命中内存"。

易错点：解析的是 Dentry 树，不是 inode——**名字永远只在命名空间层出现**。

### 硬链接 vs 符号链接

- **硬链接**：`ln()` 的 `symbolic=False` 分支——新 Dentry 直接引用**目标的
  inode 对象**，没有新 inode、没有数据拷贝。所以不能跨文件系统（inode 号只在
  本文件系统内有意义）、不能指目录（会造出环，`..` 无法回溯）。
- **符号链接**：`symbolic=True` 分支——创建一个 `type='symlink'` 的**全新
  inode**，数据是目标路径字符串。访问时先解析到自己，再按存的路径**二次解析**。
  可以跨文件系统、可以指目录，代价是目标被删后变悬空（dangling）。

### 挂载：inode 引用替换

`mount('/data', '/home/user/mountpoint')` 做的事只有一行：把挂载点 Dentry 的
`inode` 引用换成源目录的 inode。路径没变，"穿过路标后看到的房子"换了。
易错点：挂载后原目录下的旧内容被**遮盖**（并非删除），umount 后原样恢复——
`mount --bind` 和容器 OverlayFS 的层叠挂载都是这个语义的工程化。

## 5. 关键代码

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

```python
def mount(self, source_path, mount_point):
    source = self._resolve_path(source_path)
    mount_dentry.inode = source.inode     # 挂载 = 引用替换，一行即是全部
    mount_dentry.is_mount = True
```

坑清单：

- 验证共享要用 `is`（对象同一性），`==` 只比较字段值，证明不了"同一个"；
- 本实验 inode 号用 `uuid4().int & 0xFFFFFFFF` 生成，真实文件系统的 inode 号
  是格式化时预分配的连续整数——号小意味着创建早；
- 符号链接的 `size` 是**目标路径的长度**，不是目标文件的大小——`ls -l` 里
  软链长度是路径字符数，就是这个原因。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                       # 本文档
├── vfs.sh                          # 主演示脚本：apply/observe/verify/clean
├── vfs.py                          # 核心实现：Inode/Dentry/VFS + 树图绘制
├── viz.py                          # 独立可视化：更丰富的演示树 + inode 统计图
├── images/
│   ├── vfs_model.architecture.json # 图源（Typed JSON IR）
│   ├── vfs_model.html              # 交互版架构图
│   └── vfs_model.svg               # 双主题矢量版（README 内嵌）
└── output/                         # 运行产物（./vfs.sh 生成）
    ├── vfs_tree.png                # 演示树（apply 生成）
    ├── viz_tree.png                # 丰富演示树（observe 生成）
    └── viz_stats.png               # 节点类型 + inode 共享统计（observe 生成）
```

## 7. 深入要点

**Q：删除文件到底删了什么？**
只删 Dentry（所以系统调用叫 `unlink`）：inode 的引用计数 -1，减到 0 才真正
释放 inode 和数据块。一个文件有硬链接时"删不掉内容"，就是这个计数在挡着。

**Q：为什么硬链接不能指目录，符号链接却可以？**
目录树的 `..` 回溯要求每个目录只有唯一父路径；目录硬链接会造出环。符号链接
不参与父子结构（只是路径字符串），不存在环问题——但也因此 `rm -r` 跟着走可能
出循环，`find` 默认不跟随软链。

**Q：符号链接为什么会有"悬空"，硬链接为什么不会？**
软链存的是**路径字符串**，目标名字没了就解析失败；硬链接与目标共享 inode，
只要还有任何一个名字在，inode 和数据就都在。这是"存引用"与"存地址"的差别。

**Q：挂载点原来的内容去哪了？**
还在 inode 里，只是被新子树遮盖。umount 后原内容立刻可见。生产事故里
"mount 到非空目录后空间凭空消失"多数是这一条。

**Q：VFS 层到底"虚拟"在哪？**
它在统一接口（`open/read/stat`）后面接多个具体文件系统（ext4/NTFS/NFS），
靠的就是本实验这两张表：Dentry 树只管路径，inode 操作下沉到各文件系统的
实现。FUSE（sshfs、ntfs-3g）就是让你在用户态实现这套 inode 回调。

## 8. 总结

本实验建立了整个系列的底座：**名字（Dentry）与数据（Inode）分离**。硬链接、
符号链接、挂载不是三个功能，而是这一分离的三个推论。验证手段也统一了——
不满足直觉就断言对象同一性，让代码自己交代真相。

下一篇 [02_disk_block_manager](../02_disk_block_manager/README.md)：inode 里的
"数据块指针"指向的块从哪来？——位图、三种分配策略，以及碎片化怎么量化。
