# 09 · 符号链接与硬链接：引用计数、悬空与两大禁手

> 实验 01 用 Dentry/Inode 解释了链接"是什么"，本实验把链接当主角，钉死三个
> 工程事实：**删除是卸名不是删除**（nlink 到 0 才释放）、**软链会悬空**
> （它只是一张写着路径的纸条）、**硬链接有两大禁手**（跨文件系统与指目录）。
> `rm` 删不掉"还有别名"的文件、`find` 怕软链成环、`ln` 报 EXDEV——全部有解。

## 1. 为什么需要它

链接是多用户与工程化系统的日常：版本切换（`current -> releases/v2.3`）、
去重备份（相同内容只存一份）、包管理器的依赖展开（node_modules 的硬链接
池）。但这些日常操作各有暗礁：删了软链目标，所有别名瞬间悬空；硬链接
把"删除"的语义从"删文件"变成了"卸一个名"——理解不到位，就会出现
"文件删了空间没释放"或"软链失效服务起不来"的经典事故。

本实验用 100 行 Python 复刻这套语义（含 ELOOP 环检测与 EXDEV 跨文件系统
拒绝），并逐一验证。

## 2. 总览：核心机制一图看懂

![软链解析](images/symlink_resolve.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/09_links/images/symlink_resolve.html)
> （或本地打开 [`images/symlink_resolve.html`](images/symlink_resolve.html)）。

看图方法：`resolve('/alias.txt')` 查到的是一个**独立的 symlink inode**，
内容是路径串 `'/b.txt'`。解析器取出路径串**重新走一遍解析**——目标在就
读到数据；目标已卸名就是 dangling；路径串成环则 ELOOP 封顶。

一句话心智模型：**硬链接共享 inode（计数），软链共享名字（纸条）——纸条
会指向空处，计数不会。**

## 3. 快速开始

```bash
./links.sh              # 一条龙：apply(四组事实) -> observe(出图) -> verify(断言) -> clean
./links.sh verify       # 只跑断言：卸名 / 悬空 / 相对软链 / 禁手 / ELOOP
```

apply 的真实输出：

```
[1] 硬链接后 nlink=2: #768(rootfs) -> 2
    unlink /a.txt 后 nlink=1，/b.txt 仍可读: 'payload'
[2] 符号链接 #160(rootfs) 内容='/b.txt'（独立 inode，nlink=1）
    删除目标 /b.txt 后：alias.txt 悬空? True
[3] 软链指目录 OK / 软链自环: resolve(/loop-a) -> ELOOP: too many symlink levels
[4] 跨文件系统硬链接 -> EXDEV / 目录硬链接 -> IsADirectoryError
[OK] 四组事实全部按 Unix 语义发生
```

verify 步骤的真实输出：

```
[PASS] 卸名语义: 3 名 -> 逐一卸名 -> nlink=0 才释放，/c.txt 全程可读
[PASS] 悬空判定: 目标删除后软链仍在命名空间，resolve 返回 None
[PASS] 相对软链: 'real.txt' 相对 /dir 解析成功
[PASS] 两大禁手: 跨 fs -> EXDEV；目录硬链接 -> IsADirectoryError
[PASS] ELOOP: 软链自环在深度上限处被拒绝（内核默认 40 层）
5/5 断言通过 —— 链接的边界行为与真实 Unix 一致
```

observe 产出图（`output/viz_links.png`）：左图是 nlink 随卸名逐步递减的
柱状图（到 0 标红 = FREED），右图是软链解析的两条岔路（目标存活 OK /
已删除 dangling）。

## 4. 核心概念

### 硬链接：删除的真相是卸名

`ln a b` 后同一个 inode 有两个名字、`nlink=2`。`unlink` 只把一个名字从
命名空间摘掉并 nlink-1——**数据直到 nlink=0 才释放**。这就是"打开着的
日志文件删了磁盘不腾空间"的原因：进程还握着 fd，算一个隐藏引用。

验证方法：verify 第 1 条逐个卸名三个名字，断言最后一个名字全程可读。

### 符号链接：一张会过期的纸条

软链是独立 inode，数据就是目标路径字符串（`ls -l` 里它的"大小"就是路径
长度）。解析时取出路径串**从头上重新解析**——所以绝对/相对语义不同：
相对软链相对**软链所在目录**解析（verify 第 3 条），搬移目录树时相对软链
更健壮。

### 两大禁手与一个环

- **跨文件系统**：inode 号只在自家文件系统内有意义，`ln` 报 `EXDEV`；
- **目录硬链接**：`..` 回溯要求唯一父节点，硬链目录会造环，直接禁止；
- **软链成环**：`a->b, b->a` 解析无限递归，内核用深度上限（默认 40）封顶
  报 `ELOOP`——本实验设 8 层同理。

## 5. 关键代码

```python
def link(self, target, new):
    ino = self.names[target]
    if ino.kind == "dir":
        raise IsADirectoryError(...)          # 禁手一：目录
    if ino.fsid != self.name:
        raise OSError("EXDEV: cross-fs")      # 禁手二：跨文件系统
    self.names[new] = ino                     # 只添名字，不造新对象
    ino.nlink += 1

def resolve(self, path, _depth=0):
    ino = self.names.get(path)
    if ino.kind != "symlink":
        return ino                            # 普通文件/目录：结束
    if _depth > 8:
        raise OSError("ELOOP")                # 环封顶
    return self.resolve(ino.data, _depth + 1) # 纸条：重新解析
```

坑清单：

- `rm -rf` 跟随软链可能删到树外——GNU `rm` 默认不跟随命令行参数之外的软链，
  `find -L` 则会，语义差别要心里有数；
- 软链的 `size` 是路径长度不是目标大小；`stat` 跟随软链、`lstat` 不跟随——
  工具读哪个决定它看到的是纸条还是房子；
- 卸名到 0 才释放 = **fd 也是引用**：`lsof +L1` 找"已卸名但仍被打开"的
  大文件，是磁盘告警排查的经典动作。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                            # 本文档
├── links.sh                             # 主演示脚本：apply/observe/verify/clean
├── links.py                             # 核心：FS/link/symlink/resolve/ELOOP
├── viz.py                               # 独立可视化：nlink 生命周期 + 悬空岔路
├── images/
│   ├── symlink_resolve.workflow.json    # 图源（Typed JSON IR）
│   ├── symlink_resolve.html             # 交互版流程图
│   └── symlink_resolve.svg              # 双主题矢量版（README 内嵌）
└── output/
    └── viz_links.png                    # observe：nlink 生命周期图
```

## 7. 深入要点

**Q：为什么包管理器偏爱硬链接，版本切换偏爱软链？**
硬链接省空间且目标"永不存在悬空"，适合内容寻址的去重池（pip、cargo 的
缓存）；软链可以指目录、指"一个会变的最新版名字"，适合切换语义——代价是
必须接受悬空的可能。

**Q：nlink=1 但目录项没了的文件还存在吗？**
存在——被打开的文件至少有 fd 这个引用。`/proc/<pid>/fd/N` 还能访问它的
内容，恢复误删日志就靠这一扇门（前提是进程没退出）。

**Q：软链为什么要限制深度而不是检测环？**
环检测需要记住整条解析路径（开销大）；深度上限是 O(1) 的乐观策略——
40 层已远超正常使用，超限即视为环。工程上"设上限"往往比"判真环"便宜。

**Q：备份工具为什么默认不复制软链指向的目标？**
`tar -h` 跟随软链会把同一份数据复制多份，还可能跟着纸条走出备份边界。
默认保留纸条本身（`tar` 默认存软链），恢复时链接关系原样重现。

## 8. 总结

本实验把两种链接的性格钉死：**硬链接靠 nlink 计数共享 inode，删除即卸名；
软链靠路径字符串间接引用，灵活但会悬空**。两大禁手与 ELOOP 是这三行语义
的必然推论，不是任意规定。

下一篇 [10_fsck](../10_fsck/README.md)：nlink 会算错、块会双重引用、inode
会变孤儿——当这些账目真的错乱时，谁来回收秩序？fsck 的五项检查。
