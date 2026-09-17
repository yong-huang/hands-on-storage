# 12 · mmap：文件出现在地址空间里

> read/write 的世界观是"搬运"：数据在用户缓冲区和页缓存之间来回复制。
> mmap 换了一种姿势——**把文件映射进地址空间，指针即内容**。数据库的
> 存储引擎、加载大模型权重、读写大文件的业务，都靠这一招省掉拷贝。
> 本实验在 8MB 实测文件上回答三问：改内存是不是改文件？快不快？什么时候
> 反而慢？

## 1. 为什么需要它

`read()` 一次至少两次拷贝：磁盘 → 页缓存 → 用户缓冲区。对"随机访问大文件"
的场景，这种搬运既慢又费内存——你只想看 4KB，却要先拷 4KB。mmap 把文件
地址空间映射进进程：**访问映射的指针 = 访问页缓存本身**，零拷贝、零系统
调用（只有缺页）。SQLite、LMDB、Kafka 的消息索引、PyTorch 的
`mmap=True` 加载，全是这个机制。

但 mmap 不是银弹——本实验会诚实地展示它在 Python 里反而更慢的实测数字，
以及"什么时候该用、什么时候别用"。

## 2. 总览：核心机制一图看懂

![mmap 两条路径](images/mmap_paths.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/12_mmap/images/mmap_paths.html)
> （或本地打开 [`images/mmap_paths.html`](images/mmap_paths.html)）。

看图方法：左边 read/write 走"用户缓冲区 ↔ 页缓存"两次显式拷贝；右边
mmap 把进程的虚拟页**直接架在页缓存上**——解引用就是读，缺页由内核从
磁盘调入，脏页由内核择机回写。页缓存自始至终只有一份。

一句话心智模型：**read/write 是搬运工，mmap 是给地址——搬家公司失业了。**

## 3. 快速开始

```bash
./mmap.sh              # 一条龙：apply(三问实测) -> observe(出图) -> verify(断言) -> clean
./mmap.sh verify       # 只跑断言：正确性语义（性能不入断言）
```

apply 的真实输出（8MB 文件 / 500 次随机 4KB / Apple SSD，**看比例不看绝对值**）：

```
[1] 改内存 == 改文件: mmap 写入 b'HELLO'，read 通道读到同样内容
[2] 500 次随机 4KB 访问: seek+read   1.49ms | mmap   3.57ms | 纯内存切片   0.08ms
    seek+read 每次两个系统调用；mmap 只有缺页，无系统调用
[3] 8MB 全文查找: read-all  10.72ms（含 8MB 拷贝）| mmap  10.53ms（零拷贝）
[OK] 三问全部验证（性能数字看量级与比例，机器不同数值不同）
```

**注意 [2] 的反直觉**：mmap 反而比 seek+read 慢——Python 每次下标访问的
解释器开销（对象创建、边界检查）远超省下的两次系统调用。mmap 的性能红利
属于"指针热循环"（C/Rust）或"省拷贝的大块共享"场景，不属于逐字节解释器
访问。这是本实验最诚实的测量。

verify 步骤的真实输出：

```
[PASS] 映射写入落盘: mmap 写的 5 字节，read 通道原样可见
[PASS] 大偏移写读: 600B 随机内容在偏移 3000 写入读回逐字节一致
[PASS] 检索一致: mmap.find 与 read().find 同为偏移 0
[PASS] 空文件拒绝: length=0 映射抛 ValueError（映射不是 read 的替身）
4/4 断言通过 —— mmap：文件出现在地址空间，指针即内容
```

observe 产出图（`output/viz_mmap.png`）：左图两条路径的示意（拷贝 vs 共享
页），右图本机实测的三种访问方式柱状图。

## 4. 核心概念

### 共享页缓存：改内存就是改文件

映射建立后，进程的虚拟页直接指向页缓存的物理页。`mm[0:5] = b"HELLO"`
写的是页缓存里的脏页，`mm.flush()` 是**建议**内核尽快回写——不是强制
（对照 mini-store 01 的 fsync 语义）。所以"另一个 read 通道立刻可见"，
因为大家看的是同一份。

### 缺页：懒加载的粒度

mmap 建立时不读任何数据；第一次触碰某页才触发缺页中断，内核把对应的
4KB 从磁盘调入。这就是"映射 8GB 文件瞬间完成"的原因——**映射是登记，
不是加载**。

### 随机访问的胜负手

胜负不在系统调用次数，而在**每次访问的固定开销**：seek+read 的开销是
两次系统调用 + 参数检查；mmap 的开销是缺页处理 + 解释器下标开销。谁赢
取决于访问模式（顺序大块 → mmap 赢在零拷贝；离散小访问 + 高级语言 →
read 反而稳）。

易错点：映射空文件（length=0）直接 `ValueError`——没有页可映射；mmap
不提供"读进来"的语义，它只负责"架桥"。

## 5. 关键代码

```python
with open(path, "r+b") as f:
    with mmap.mmap(f.fileno(), 0) as mm:   # 整文件映射（length=0）
        mm[0:5] = b"HELLO"                 # 写页缓存：指针即内容
        mm.flush()                         # 建议回写脏页（非 fsync 语义）
    # 出 with 块自动 munmap：映射解除，脏页仍由内核管理
with open(path, "rb") as f:
    f.seek(0); assert f.read(5) == b"HELLO"  # 另一通道看同一份数据
```

坑清单：

- `ACCESS_READ` 映射上写一笔就是 `TypeError`——权限在映射时锁死；
- 顺序扫描大文件时 mmap.find 省掉了 8MB 拷贝，但逐字节 Python 循环会输给
  `in` / 正则——**C 层一次调用永远快过解释器一万次**；
- Windows 上 mmap 需要显式长度且行为差异多（跨平台代码要小心）；macOS 的
  断电级持久需要 `F_FULLFSYNC`，flush 只是"尽快"。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                           # 本文档
├── mmap.sh                             # 主演示脚本：apply/observe/verify/clean
├── mmap_lab.py                         # 核心：三问实测（改名避开标准库 mmap）
├── viz.py                              # 独立可视化：路径示意 + 实测柱状图
├── images/
│   ├── mmap_paths.architecture.json    # 图源（Typed JSON IR）
│   ├── mmap_paths.html                 # 交互版架构图
│   └── mmap_paths.svg                  # 双主题矢量版（README 内嵌）
└── output/
    └── viz_mmap.png                    # observe：路径与性能图
```

## 7. 深入要点

**Q：mmap 写入断电会丢吗？**
会——脏页还在页缓存里，`flush()` 只是建议。要断电级持久得走 `msync(MS_SYNC)`
乃至 macOS 的 `F_FULLFSYNC`。mmap 解决的是"拷贝与寻址"，不是持久性。

**Q：数据库为什么有的用 mmap（LMDB）有的坚决不用（PostgreSQL）？**
mmap 让内核的页替换策略接管数据库缓存——数据库失去了对驱逐顺序的Control
（脏页风暴、缺页抖动）。LMDB 接受这个代价换取零拷贝；PG 选择自己管缓冲池。
这是"复用内核 vs 自主可控"的经典权衡。

**Q：映射大于地址空间的文件怎么办？**
分段映射（`mmap(offset, length)` 窗口滑动）——这也是 32 位时代大文件的
标准操作。64 位地址空间几乎不再需要。

**Q：mmap 和 shared memory 什么关系？**
同一个机制：`MAP_SHARED` 映射同一文件的两个进程，天然共享物理页——
这就是最简单的进程间共享内存。

**Q：什么时候我会真的想用 mmap？**
三个信号：文件大于内存且随机访问、多个进程要共享只读数据、C/Rust 层的
指针热循环。三者不占全，`read()` 往往更省心。

## 8. 总结

本实验把 mmap 拆开看：**架桥（映射）→ 缺页（懒加载）→ 共享页（改内存即
改文件）**。也实测了它的边界：解释器开销会吞掉系统调用的节省。选 I/O 姿势
的正确姿势是量，不是信仰。

单机文件系统十二篇到此完结。下一篇进入分布式：
[13_global_namespace](../13_global_namespace/README.md)——把多个文件系统
挂成一棵全局树，Alluxio/HDFS 命名空间的最小模型。
