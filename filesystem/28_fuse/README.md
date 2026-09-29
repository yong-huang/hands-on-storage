# 28 · FUSE 骨架：用户态文件系统的最后一公里

> sshfs（经 SSH 协议把远程目录挂成本地盘的工具）、ntfs-3g（在 Linux 上
> 读 Windows NTFS 磁盘的实现）——它们都不是内核代码，而是**用户态
> 进程**。FUSE（Filesystem in Userspace：内核把文件系统请求转发给
> 用户态程序的机制）让"写一个文件系统"不再需要改内核：内核把 VFS
> （Virtual File System，内核中统一文件操作的抽象层）调用经 `/dev/fuse`
> 转发给你写的进程，你的回调返回什么，内核就认为文件系统"是"什么。
> 本实验实现这个调度骨架，回调签名与 fusepy（Python 的 FUSE 绑定库）
> 对齐——换上真内核即可挂载。

> **诚实边界**：真实挂载需要内核 FUSE 模块（macOS 要装 macFUSE，Linux 要
> `/dev/fuse` 且通常要 root）——默认环境不具备。本实验用 KernelShim 扮演
> 内核模拟调度往返，聚焦回调语义本身。

## Background

把文件系统写进内核（ext4 那样）意味着：C 语言、与内核版本耦合、一个
空指针就能 panic（内核崩溃，通常整机宕机）。每让 Linux 认识一种新存储，
都要走改内核、重编译、重启机器的完整周期。

痛点随之而来：想让 Linux 读写远程目录、对象存储、Windows 磁盘这类
"非本土"存储，改内核的门槛与风险都太高，调试一次以周计。

FUSE（2003 年起进入 Linux 主线）把这些全部换成：任意语言、进程级隔离
（崩了只死进程）、改完重启进程即生效。代价是每次文件操作穿越内核边界
两次——"FUSE 税"。

sshfs、s3fs（把 S3 桶挂成目录的工具）、gcsfuse、NTFS-3G 都是拿税换
可能性的产品。理解调度骨架，就理解用户态文件系统的优化方向：性能靠
批量与缓存（减少穿越次数），正确性靠回调语义与 POSIX（Unix 系操作
系统的接口标准）对齐。

## What

**定义**：FUSE 是一种内核转发机制：内核把 VFS 文件请求经 `/dev/fuse`
（内核提供的设备文件，用户态与内核交换 FUSE 请求的通道）发给用户态
文件系统进程，再把回调结果当作文件系统的"真相"还给应用。

可以把 FUSE 想象成一条"问询热线"：内核遇到文件操作就打电话问你，
你答什么它当什么。但和热线不同的是——每一通电话都有固定开销（上下文
切换：CPU 从内核态切到用户态、答完再切回去），话务量越大税越重；而且
答错一个错误码，内核会当真地把错的东西告诉应用。

![FUSE 调度](images/dispatch.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/28_fuse/images/dispatch.html)
> （或本地打开 [`images/dispatch.html`](images/dispatch.html)）。

看图方法：`cat /docs/a.txt` 从用户进程出发，经内核 VFS 查找，转成
FUSE_GETATTR / FUSE_READ 请求写入 `/dev/fuse`；用户态 FS 进程从通道
读出、执行回调、把结果写回通道；内核填好 VFS 结构，数据最终回到进程。
**一来一回，税就交了两次。**

一句话心智模型：**FUSE 是内核与用户态 FS 之间的"问询热线"——内核问，
你答，内核当真。**

## When to Use

三个真实场景：

- **让 Linux 认识新存储**：s3fs 挂对象存储、sshfs 挂远程目录、NTFS-3G
  读 Windows 盘——不改一行内核代码
- **文件系统原型验证**：回调语义在用户态快速迭代、随手打断点，稳定后
  再评估是否值得下沉到内核
- **虚拟机与容器的文件共享**：Docker for Mac 的文件共享走 virtiofs，
  guest（虚拟机里的来宾系统）经 FUSE 协议访问宿主目录

何时不适用：性能敏感的本地盘场景——FUSE 税（每次操作多两轮上下文切换
与一次数据中转）在纯内核实现面前是硬伤；需要内核态特性的（页缓存调优、
零拷贝）同样受限。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 内核文件系统（ext4） | 性能最好；开发门槛是改内核 | 追求本机磁盘极限性能 |
| FUSE（本实验） | 用户态、跨语言、进程级隔离 | 新存储接入、快速原型 |
| virtiofs | guest 经 FUSE 协议访问宿主目录 | 虚拟机/容器文件共享 |
| overlayfs | 纯内核的层叠文件系统 | 容器镜像分层 |

## Quick Start

前置：Python ≥ 3.12（仅标准库）。不需要内核 FUSE 模块——本实验用
KernelShim（扮演内核的模拟层）模拟调度往返，见开头的诚实边界。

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

诚实预期：输出的数字每次运行一致（脚本剧本固定）。`st_mode=33188` 拆开
是 `0o100644`：文件类型位（1）+ 权限位（644）——权限语义见
[04_permission](../04_permission/README.md)。

`fd=756` 的 fd 是文件描述符（进程打开文件的编号句柄）；`ENOENT` 是
"路径不存在"的标准错误码。轨迹条数固定为 16。

verify 步骤的真实输出：

```
[PASS] getattr: 目录/文件的类型位与 st_size 语义正确
[PASS] 偏移写: 偏移 5 写入 3B，中间自动补零（类稀疏文件）
[PASS] readdir: 只列直接孩子，不递归——与 ls 语义一致
[PASS] 错误语义: ENOENT / EEXIST / ENOTDIR 各就各位
[PASS] unlink: inode 移除 + 父目录除名
5/5 断言通过 —— 回调签名对齐 fusepy，换上真内核即可挂载
```

observe 产出图（`output/viz_fuse.png`）：一条 `cat` 命令的完整穿越
轨迹——VFS → /dev/fuse → 回调 → 返回，每个箭头都是一次内核边界的穿越。

## How It Works

### 调度骨架：KernelShim 的一个方法

整个内核的角色浓缩在一个方法里（`fuse_sim.py`）：

```python
class KernelShim:
    def syscall(self, op, *args):
        self.log.append(f"kernel -> FUSE: {op}{args}")
        fn = getattr(self.fs, op)        # /dev/fuse 转发
        result = fn(*args)               # 用户态回调执行
        self.log.append(f"FUSE -> kernel: {op} -> {result}")
        return result                    # 内核当真
```

为什么这样写：`getattr(self.fs, op)` 按操作名动态找到回调——这正是
`/dev/fuse` 转发的教学版：内核只管把请求递过来，怎么执行全看你注册了
哪些回调；双向 `log` 让每一次穿越可见。真实内核会在中途缓存，Shim
刻意透传，你能看见完整往返。

apply 输出对上号：`[调度轨迹] 的 16 条` 来自 `self.log`；
`FUSE -> kernel: write -> 10` 对应 write 回调返回 10（写入了 10 字节）。

### 回调集：文件系统的接口契约

FUSE 定义了 40 多个回调，常用的八个——getattr / readdir / mkdir /
create / open / read / write / unlink——覆盖 95% 的日常语义。

**每个回调都有 POSIX 对应物与错误码**：getattr 查无此路径返回
ENOENT（No such file or directory），mkdir 已存在返回 EEXIST（File
exists），非目录上做目录操作返回 ENOTDIR（Not a directory）。

verify 的 5 条断言逐一对齐这些语义。

### st_mode：类型位与权限位同框

getattr 返回的 `st_mode = 类型位 | 权限位`：目录 0o040000、文件
0o100000，低 12 位是 rwx 权限（展开见
[04_permission](../04_permission/README.md)）。

`ls -l` 第一列的 `drwxr-xr-x` 就是这个数字的字符串化——apply 输出里
的 33188 即 0o100644（普通文件 + rw-r--r--）。

### 偏移写与稀疏语义

write 带 offset 参数：偏移超出文件尾时，中间自动补零——这正是稀疏
文件（只有写入过的片段占空间，机制见
[08_indirect_blocks](../08_indirect_blocks/README.md)）在 FUSE 层的
体现。

`dd`（按块复制文件的工具）命令
`dd if=/dev/zero of=f bs=1 seek=1G count=1` 之所以不占 1GB 磁盘，
走的就是这条路径（verify 第 2 条断言）。

## Pitfalls & Q&A

踩坑清单：

- **readdir 不返回 `.` 与 `..`**（当前目录与上级目录这两个特殊项；
  fusepy 会补），自己实现时补不补要与挂载目标约定一致
- **FUSE 回调是多线程并发调用的**——本实验单线程串行化以聚焦语义；
  真实现里 inode（索引节点：文件系统里文件的元数据对象）操作要加锁
- **忘记实现 `release`**（close 对应的回调）会泄漏打开文件表——fd
  生命周期在 FUSE 里同样成立

深入问答：

**Q：FUSE 税到底有多重？**
一次读写多两轮上下文切换，数据还要经内核中转：顺序大块读损失 10-30%，
4KB 随机小 IO 可能腰斩。优化三板斧：内核缓存（attr/entry 超时）、大块
读写、splice（零拷贝：数据不经用户态中转的内核管道技术）减少拷贝。

**Q：为什么 sshfs 慢，s3fs 更慢？**
延迟叠加：sshfs 每次读是一个网络 RTT（往返耗时）；s3fs 的 GET 有对象
存储 50ms 级延迟加最小块大小——**FUSE 骨架只是搬运工，慢在远端**。

优化思路按缓存层实验来，见
[24_cache_dfs](../24_cache_dfs/README.md)。

**Q：FUSE 能并行处理请求吗？**
能——内核会并发下发。fusepy 默认单线程模式（`-s`），libfuse3 默认用
线程池。并发回调意味着你的实现必须线程安全（本实验的串行只是教学简化）。

**Q：如何在 macOS 上真挂载？**
装 macFUSE 后，把 KernelShim 换成 `fuse.Operation` 的子类，跑
`fuse.FUSE(FuseFS(), mountpoint, foreground=True)`——回调签名一致，
替换点只有调度层（这正是 Shim 独立出来的原因）。

**Q：FUSE 与 virtiofs / overlayfs 的关系？**
virtiofs 让虚拟机里的 guest 通过 FUSE 协议访问宿主目录（Docker for
Mac 的文件共享）；overlayfs 则是纯内核实现。FUSE 本质是"协议"——
谁实现协议，谁就是文件系统。
