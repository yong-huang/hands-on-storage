# 28 · FUSE 骨架：用户态文件系统的最后一公里

> sshfs 能把远程目录挂成本地盘，ntfs-3g 能在 Linux 上读 NTFS——它们都
> 不是内核代码，而是**用户态进程**。FUSE（Filesystem in Userspace）的
> 机制是：内核把 VFS 调用经 `/dev/fuse` 转发给你写的进程，你的回调返回
> 什么，内核就认为文件系统"是"什么。本实验实现这个调度骨架，回调签名
> 与 fusepy 对齐——换上真内核即可挂载。

> **诚实边界**：真实挂载需要内核 FUSE 模块（macOS 要装 macFUSE，Linux 要
> `/dev/fuse` 且通常要 root）——默认环境不具备。本实验用 KernelShim 扮演
> 内核模拟调度往返，聚焦回调语义本身。

## 1. 为什么需要它

把文件系统写进内核（ext4 那样）意味着：C 语言、内核版本耦合、一个空指针
panic 全机。FUSE 把这些换成：**任意语言、进程级隔离、改完重启进程即生效**。
代价是每次 VFS 操作穿越内核边界两次（"FUSE 税"）。sshfs、s3fs、gcsfuse、
NTFS-3G——所有"让 Linux 认识新存储"的产品，都是这个税换来的。

理解 FUSE 的调度骨架，你就理解了为什么用户态文件系统的性能优化方向是
批量与缓存（减少穿越次数），而正确性优化的方向是回调语义的 POSIX 对齐。

## 2. 总览：核心机制一图看懂

![FUSE 调度](images/dispatch.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/28_fuse/images/dispatch.html)
> （或本地打开 [`images/dispatch.html`](images/dispatch.html)）。

看图方法：`cat /docs/a.txt` 从用户进程出发，经内核 VFS 查找，转成
FUSE_GETATTR / FUSE_READ 请求写入 `/dev/fuse`；用户态 FS 进程从通道读出、
执行回调、把结果写回通道；内核填好 VFS 结构，数据最终回到进程。
**一来一回，税就交了两次。**

一句话心智模型：**FUSE 是内核与用户态 FS 之间的"问询热线"——内核问，
你答，内核当真。**

## 3. 快速开始

```bash
./fuse.sh              # 一条龙：apply(回调演示) -> observe(出图) -> verify(断言) -> clean
./fuse.sh verify       # 只跑断言：回调语义与 POSIX 对齐
```

apply 的真实输出：

```
[挂载] FuseFS 经 KernelShim 提供 VFS 语义
readdir(/)          -> ['docs']
getattr(notes.txt)  -> {'st_mode': 33188, 'st_size': 10}
open -> fd=756, read -> b'hello fuse'
getattr(/nope)      -> None (ENOENT)

[调度轨迹] 内核与 FUSE 的往返共 16 条：
  kernel -> FUSE: mkdir('/docs',)
  kernel -> FUSE: write('/docs/notes.txt', b'hello fuse', 0)
  FUSE -> kernel: write -> 10
```

`st_mode=33188` 拆开是 `0o100644`：文件类型位（1）+ 权限（644）——
实验 04 的权限位在这里与 `stat` 的输出会师。

verify 步骤的真实输出：

```
[PASS] getattr: 目录/文件的类型位与 st_size 语义正确
[PASS] 偏移写: 偏移 5 写入 3B，中间自动补零（类稀疏文件）
[PASS] readdir: 只列直接孩子，不递归——与 ls 语义一致
[PASS] 错误语义: ENOENT / EEXIST / ENOTDIR 各就各位
[PASS] unlink: inode 移除 + 父目录除名
5/5 断言通过 —— 回调签名对齐 fusepy，换上真内核即可挂载
```

observe 产出图（`output/viz_fuse.png`）：一条 `cat` 命令的完整穿越轨迹——
VFS → /dev/fuse → 回调 → 返回，每个箭头都是一次内核边界的穿越。

## 4. 核心概念

### 回调集：文件系统的"接口契约"

FUSE 定义了 40 多个回调，常用的八个——getattr / readdir / mkdir /
create / open / read / write / unlink——覆盖 95% 的日常语义。**每个回调
都有 POSIX 对应物与错误码**：getattr 查无此路径对应 ENOENT，mkdir 已存在
对应 EEXIST。本实验的 verify 逐一对齐这些语义。

### st_mode：类型位与权限位同框

getattr 返回的 `st_mode = 类型位 | 权限位`：目录 0o040000、文件 0o100000，
低 12 位是实验 04 的 rwxrwxrwx。`ls -l` 第一列的 `drwxr-xr-x` 就是这个
数字的字符串化。

### 偏移写与稀疏语义

write 带 offset：偏移超出文件尾时中间补零——这正是稀疏文件（实验 08）
在 FUSE 层的体现。`dd if=/dev/zero of=f bs=1 seek=1G count=1` 之所以
不占 1GB 磁盘，就是这条路径。

### KernelShim：把"内核"变成可读的

真实 FUSE 里内核会缓存属性与 dentry（attr_timeout/dentry_timeout），
本实验的 Shim 每次都透传——教学上更诚实：你能看见每一次穿越。

## 5. 关键代码

```python
class KernelShim:
    def syscall(self, op, *args):
        self.log.append(f"kernel -> FUSE: {op}{args}")
        fn = getattr(self.fs, op)        # /dev/fuse 转发
        result = fn(*args)               # 用户态回调执行
        self.log.append(f"FUSE -> kernel: {op} -> {result}")
        return result                    # 内核当真

# fusepy 的真实签名（对照）：
#   def getattr(self, path):
#   def readdir(self, path):
#   def read(self, path, size, offset, fh):
#   def write(self, path, data, offset, fh):
```

坑清单：

- readdir 返回的**不含 "." 与 ".."**（fusepy 会补），自己实现时补不补
  要与挂载目标约定一致；
- FUSE 回调是**多线程并发**调用的——本实验单线程串行化以聚焦语义；
  真实现里 inode 操作要加锁（对照实验 03 的并发话题）；
- 忘记实现 `release`（close 的回调）会泄漏打开文件表——fd 生命周期
  （实验 06）在 FUSE 里同样成立。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── fuse.sh                            # 主演示脚本：apply/observe/verify/clean
├── fuse_sim.py                        # 核心：FuseFS 回调集 + KernelShim
├── viz.py                             # 独立可视化：FUSE 往返时序
├── images/
│   ├── dispatch.sequence.json         # 图源（Typed JSON IR）
│   ├── dispatch.html                  # 交互版时序图
│   └── dispatch.svg                   # 双主题矢量版（README 内嵌）
└── output/
    └── viz_fuse.png                   # observe：调度往返图
```

## 7. 深入要点

**Q：FUSE 税到底有多重？**
一次读写多两轮上下文切换 + 数据经内核中转，顺序大块读一般损失 10-30%，
4KB 随机小 IO 可能腰斩。优化三板斧：内核缓存（attr/entry 超时）、大块
读写、splice 减少拷贝。

**Q：为什么 sshfs 慢，s3fs 更慢？**
延迟叠加：sshfs 每次读是一次网络 RTT；s3fs 的 GET 有对象存储的 50ms 级
延迟 + 最小块大小。**FUSE 骨架只是搬运工，慢在远端**——优化要按 24 实验的
思路加缓存。

**Q：FUSE 能并行处理请求吗？**
能——内核会并发下发，fusepy 默认单线程处理（`-s`），多线程模式（默认
在 libfuse3）用线程池。并发回调意味着你的实现必须线程安全。

**Q：如何在 macOS 上真挂载？**
装 macFUSE 后，把 KernelShim 换成 `fuse.Operation` 的子类跑
`fuse.FUSE(FuseFS(), mountpoint, foreground=True)`——回调签名一致，
替换点只有调度层（这正是本实验把 Shim 独立出来的原因）。

**Q：FUSE 与 virtiofs / overlayfs 的关系？**
virtiofs 让虚拟机里的 guest 通过 FUSE 协议访问宿主目录（Docker for Mac
的文件共享）；overlayfs 则是纯内核实现。FUSE 是"协议"，谁实现协议谁是
文件系统。

## 8. 总结

本实验把 FUSE 还原成一句话：**内核问，你答，内核当真**。回调集是契约，
错误码是礼节，穿越次数是税。至此"写一个文件系统"的全部门槛只剩一个
mount 系统调用。

下一篇 [29_io_trace](../29_io_trace/README.md)：让 I/O 行为现出原形——
操作追踪与热力图。
