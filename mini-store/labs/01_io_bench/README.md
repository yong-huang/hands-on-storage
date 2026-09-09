# 01 · I/O 基石：write() 返回了，数据真的"写完"了吗？

> 存储系统的第一课不在分布式，而在一次最朴素的 `write()` 调用里。后面所有的 WAL、
> 副本、Raft，都要先回答同一个问题：**怎样才算"确认写成功"？** 本实验用真实测量
> 把这个问题钉死——先看清页缓存的"骗局"，后面项目的每一条 durability 语义才有根。

## 1. 为什么需要它

刚写完第一个存储程序的人都有过这样的疑惑：写文件好快啊，1GB 眨眼就完。快是快，
但那不是磁盘在工作，而是 **page cache**（内核页缓存）在垫钱。

> `write()` 的全部承诺只是"数据已从你的进程拷进内核内存"，仅此而已。
> 数据真正落到盘上，需要显式的 `fsync`/`fdatasync` 去逼内核交货。

这个差距决定了存储引擎的基本形态：**不付 fsync 的钱，就只能在断电时丢数据**。
后面实验 02 的 WAL 每次追加、03 的 bitcask 每次确认，代价都从本实验的数字来。

## 2. 总览：一次写，三条路

![一次写的三条路](images/io_paths.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/01_io_bench/images/io_paths.html)
> （或本地打开 [`images/io_paths.html`](images/io_paths.html)）。

看图方法：数据从 `bench-io` 出发只有两条干线——`write(2)` 把数据拷进 page cache
就返回（none 模式到此为止）；`fsync(2)` 则强制把脏页刷到 SSD 才返回。图中虚线
是内核的惰性回写，它什么时候发生不由你控制。

一句话心智模型：**write() 把数据交给内核，fsync() 才把数据交给磁盘。**

## 3. 快速开始

```bash
./io_bench.sh              # 一条龙：apply(1MB基准) -> observe(4KB基准) -> verify(断言) -> clean
./io_bench.sh apply        # 只跑默认基准：1MB × 1000 次 × 三种模式
go run ./cmd/bench-io -size-kb 4 -n 5000      # 任意参数直接跑（在 mini-store/ 下）
```

apply 步骤的真实输出（Apple SSD / APFS，你的数字会不同，**看比例不看绝对值**）：

```
=====> [bench] 顺序写 1024KB × 1000 次 = 1000MB/模式

模式               吞吐 MB/s           平均          P50          P99           最大
none                7824      0.128ms      0.074ms      1.042ms      4.017ms
fdatasync            250      4.004ms      3.992ms      6.105ms     26.001ms
fsync                258      3.878ms      3.976ms      6.081ms     12.730ms
```

**none 比 fsync 快 30 倍**——这就是"确认即持久"的价格标签。

## 4. 核心概念

### write() 与 page cache

`write()` 是一次内存拷贝：用户缓冲区 → 内核 page cache。之后你的进程随时能读回
这块数据（缓存一致），别的进程也能读到，**甚至进程被 kill -9 数据都还在**——缓存
挂在内核名下，进程死了内核还活着。但它扛不住断电：电源一断，缓存蒸发。

验证方法：实验 05 会在压测中 `kill -9` 服务进程，已确认数据一条不丢——但那是因为
我们付了 fsync 的钱，不是因为 kill -9 本身无害。

### fsync / fdatasync

- `fsync(fd)`：强制把该文件的脏页（数据 + 元数据）刷到盘上，返回即"已持久"。
- `fdatasync(fd)`：同上，但 Linux 上尽量跳过元数据（mtime 等），少一次寻道。

**macOS 的坑**：Apple 手册明说 fdatasync 等价于 fsync，所以本机跑出来两行数字
几乎一样是正常现象（见 `cmd/bench-io/sync_other.go` 的注释）。另外 APFS 上真正
的断电级持久需要 `fcntl(F_FULLFSYNC)`——本系列为跨平台简洁统一用 fsync，
生产级要求请知悉这一层差异。

### O_DIRECT 为什么不在本实验里

Linux 的 O_DIRECT 可以绕过页缓存直写磁盘，但 macOS/APFS 基本不支持。本实验的
核心对照（有 sync vs 无 sync）不需要它；Linux 机器上可自行加一个模式做延伸实验。

### 延迟百分位为什么重要

吞吐是平均值，掩盖长尾。看上面表格里 P99 与平均值的关系：fsync 模式 P99（6ms）
是平均（3.9ms）的 1.5 倍——存储引擎的写放大、组提交等设计（实验 29）全是为了
压这个长尾。**做存储，永远看 P99，不看平均。**

## 5. 关键代码

```go
res := benchResult{}
for i := 0; i < count; i++ {
    t0 := time.Now()
    if _, err := f.Write(block); err != nil {   // 只是拷进 page cache
        return err
    }
    if syncFn != nil {
        if err := syncFn(f); err != nil {       // fdatasync 或 fsync，见下
            return err
        }
    }
    res.latencies = append(res.latencies, time.Since(t0))  // 写+刷盘 算一笔延迟
}
```

```go
//go:build linux
func fdatasyncFile(f *os.File) error { return syscall.Fdatasync(int(f.Fd())) }
```

```go
//go:build !linux
func fdatasyncFile(f *os.File) error { return f.Sync() }  // macOS：fdatasync≈fsync，诚实退化
```

坑清单：

- 用 `bufio.Writer` 计时会测到的是**用户态缓冲**的延迟，不是磁盘的——本实验直接
  `os.File.Write`，每笔都是真系统调用；
- 基准文件和被测数据同盘（默认 /tmp）时，测的是同一块盘：换 `-dir` 可对比不同卷；
- 写全零块可能被某些文件系统优化，代码里用 `i*31` 底纹填充。

## 6. 文件结构

```
labs/01_io_bench/
├── README.md              # 本文档
├── io_bench.sh            # 主演示脚本：apply/observe/verify/clean 四步
└── images/
    ├── io_paths.architecture.json  # 图源（Typed JSON IR）
    ├── io_paths.html               # 交互版架构图
    └── io_paths.svg                # 双主题矢量版（README 内嵌）

mini-store/cmd/bench-io/
├── main.go                # 基准主体：三模式循环、延迟统计、对比表格
├── sync_linux.go          # fdatasync 的 Linux 实现
└── sync_other.go          # 其他平台诚实退化为 fsync（附原因）
```

## 7. 深入要点

**Q：write() 返回后进程崩溃，数据会丢吗？断电呢？**
进程崩溃不丢——数据在内核 page cache 里，不随进程走；断电会丢——缓存蒸发，
只有 fsync 过的数据才安全。这两个失败模型（进程崩溃 vs 机器崩溃）是存储系统
一切持久化讨论的起点。

**Q：fsync 和 fdatasync 的区别？**
fsync 刷数据+元数据；fdatasync 在 Linux 上尽量只刷数据。当文件长度/位置没变时
fdatasync 省一次元数据落盘，是数据库日志文件的常见选择。

**Q：为什么数据库不直接每次 write 都 fsync，而要 WAL？**
WAL 把随机写变成顺序追加，让"每笔确认都 fsync"变得可承受（顺序 fsync 是磁盘
最擅长的负载）；再靠组提交把多次确认摊薄成一次 fsync。没有 WAL，fsync 的代价
（本实验的 30 倍）会直接按随机写的形态砸在数据结构上。

**Q：页缓存让"写完"变假，操作系统为什么不默认同步写？**
吞吐。页缓存把多次小写合并、把写延迟到空闲时段，是吞吐的来源。存储系统的职责
就是在需要 durability 的那几个点上，显式地、少量地付出 sync 的代价。

## 8. 总结

本实验用真实数字钉死了一条铁律：**write() ≠ 写完，fsync() 才算**。页缓存垫的
钱在断电时全部收回，"确认即持久"的每一笔都要真金白银地付 fsync。

下一篇 [02_wal](../02_wal/README.md)：既然 fsync 这么贵，就把贵的东西省着用——
把所有写入变成顺序追加的 WAL，让每一条确认都值得托付。
