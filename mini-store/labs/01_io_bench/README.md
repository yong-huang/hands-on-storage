# 01 · I/O 基石：write() 返回了，数据真的"写完"了吗？

> 存储系统的第一课不在分布式，而在一次最朴素的 `write()` 调用里。本实验用真实
> 测量回答一个问题：**怎样才算"确认写成功"？** 读完你将看清一次内存拷贝与一次
> 真正落盘之间约 30 倍的价格差，并学会用百分位延迟而不是平均值评估存储的写性能。

## Background

刚写完第一个存储程序的人几乎都会被同一个现象迷惑：往文件里写 1GB，"眨眼就
完"。绝大多数应用就此认定 write 返回即写完——对配置文件、文档这类数据，这么
做也确实够用。

快得反常本身就是线索：那不是磁盘在工作，而是数据被拷进了操作系统代管的一份
内存缓存，函数就返回了。真正的磁盘写根本没有发生。

痛点在断电那一刻兑现：这些"已写成功"的数据随缓存一起蒸发。账本、日志、交易
记录——凡是断电后必须还在的数据，write 的承诺都不够用。

Unix 内置了答案：write 之外还有一组同步调用，能把缓存里的数据逼到盘上。代价
真实存在——同步一次约为普通写的 30 倍价格。存储系统与普通应用的分界线，就是
在哪些关键点上愿意付这笔钱。

## What

**定义**：写确认语义是一份契约，规定一次写操作在什么失败场景下（进程崩溃、
机器断电）仍保证数据存在。本地文件上有两个基本档位：`write()` 的"已进内核
内存"，`fsync` 的"已在磁盘上"。

- `write()`：一次内存拷贝，把数据从用户进程的缓冲区（进程自己的内存）拷进
  page cache（内核页缓存：文件内容在内存中的副本，读写都先经过它）。
- 返回后数据谁都能读，甚至进程被 kill -9（强制终止进程的信号，进程没有机会
  做清理）都不丢——缓存挂在内核名下，进程死了内核还活着。但断电时缓存蒸发。
- `fsync(fd)`（fd：文件描述符，进程持有文件连接的编号句柄）：强制把该文件的
  脏页（已修改、尚未写回磁盘的缓存页）刷到磁盘的系统调用（用户程序请求内核
  服务的入口），返回即"已持久"。
- `fdatasync(fd)`：同理，但 Linux 上尽量跳过元数据（mtime 这类文件属性
  信息），少做一次落盘动作。

可以把 page cache 想象成餐厅的传菜台：write 是把菜端上传菜台就算"出餐"，
fsync 是把菜真正送进冷库（磁盘）。但和传菜台不同的是，断电丢的不是个别菜
——整个传菜台上未入库的菜全部蒸发。

![一次写的三条路](images/io_paths.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/01_io_bench/images/io_paths.html)
> （或本地打开 [`images/io_paths.html`](images/io_paths.html)）。

看图方法：数据从 `bench-io`（本实验的基准程序）出发只有两条干线——write 把
数据拷进 page cache 就返回（none 模式：不调用任何 sync，到此为止）；fsync
则强制把脏页刷到 SSD（固态硬盘）才返回。图中虚线是内核的惰性回写（内核挑
空闲时机自己刷盘），它什么时候发生不由你控制。

一句话心智模型：**write() 把数据交给内核，fsync() 才把数据交给磁盘。**

## When to Use

在做什么事的时候，需要想清楚这份契约：

- **给存储引擎定确认点**：账本、日志类数据每笔确认都要付 fsync；可再生的
  缓存数据可以不付。两者价格差约 30 倍，Quick Start 的数字就是账单。
- **评估 SSD 与文件系统**：裸写吞吐没有参考意义，要看加了 sync 后的吞吐与
  延迟长尾——那才是持久写的真实性能。
- **排查"进程被杀数据还在，断电才丢"**：先查写入路径有没有 fsync。进程
  崩溃与机器断电是两个不同的失败模型，应对完全不同。

何时不用的更简替代：写临时文件、草稿、可再生中间数据，直接 write 即可，
每笔 fsync 是白花的钱；数据量小且允许全量重建时，一份重建脚本比持久化机制
更简单。

同类写确认方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| write 不加 sync | 数据只到页缓存，断电即丢 | 临时文件、可再生数据 |
| fdatasync | 只刷数据，Linux 上尽量跳过元数据 | 日志文件的顺序追加 |
| fsync | 数据与元数据都刷，语义最完整 | 通用持久化确认 |
| O_DIRECT | 绕过页缓存直写磁盘的打开标志 | 数据库自带缓存、自管刷盘 |
| F_FULLFSYNC | macOS 上连硬盘缓存一并强制冲刷的选项 | 对断电级持久有硬要求的 macOS 应用 |

## Quick Start

前置：装有 Go 工具链的机器；脚本在 `mini-store/labs/01_io_bench/` 目录下
执行，直跑 bench-io 时在 `mini-store/` 目录下。

```bash
./io_bench.sh              # 一条龙：apply(1MB基准) -> observe(4KB基准) -> verify(断言) -> clean
./io_bench.sh apply        # 只跑默认基准：1MB × 1000 次 × 三种模式
go run ./cmd/bench-io -size-kb 4 -n 5000      # 任意参数直接跑（在 mini-store/ 下）
```

apply 步骤的真实输出：

```
=====> [bench] 顺序写 1024KB × 1000 次 = 1000MB/模式

模式               吞吐 MB/s           平均          P50          P99           最大
none                7824      0.128ms      0.074ms      1.042ms      4.017ms
fdatasync            250      4.004ms      3.992ms      6.105ms     26.001ms
fsync                258      3.878ms      3.976ms      6.081ms     12.730ms
```

表中"平均"是延迟均值，P50/P99 是第 50/99 百分位延迟（99% 的写快于 P99 的
值），吞吐是每秒写入的 MB 数。

诚实预期：这是本机 Apple SSD（APFS——Apple 的文件系统）的实测，数字随机器
与 SSD 型号浮动，**看比例不看绝对值**。none 比 fsync 快 30 倍，这就是"确认
即持久"的价格标签。fdatasync 与 fsync 两行几乎相同，原因见 How It Works。

工具速览：

| 工具/参数 | 作用 |
|---|---|
| `./io_bench.sh` | 四步一条龙：apply → observe → verify → clean |
| `go run ./cmd/bench-io` | 基准主体，任意参数直跑 |
| `-size-kb` / `-n` | 每笔写的大小（KB）/ 写多少笔 |
| `-dir` | 基准文件所在目录（默认 /tmp）；换盘对比用 |

## How It Works

基准的主体是三模式循环（`cmd/bench-io/main.go`），none/fdatasync/fsync 各把
同一负载跑一遍：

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

为什么这样写：计时区间覆盖 `Write` 与 `syncFn` 两次调用——度量的对象是"一次
确认"的完整延迟（写加刷盘算一笔）；延迟逐笔记录，P99 才有样本可用。

sync 的实现按平台分两份，这就是输出里两行数字几乎相同的原因：

```go
//go:build linux
func fdatasyncFile(f *os.File) error { return syscall.Fdatasync(int(f.Fd())) }
```

```go
//go:build !linux
func fdatasyncFile(f *os.File) error { return f.Sync() }  // macOS：fdatasync≈fsync，诚实退化
```

macOS 手册明说 fdatasync 等价于 fsync（见 `cmd/bench-io/sync_other.go` 的
注释），所以本机跑出两行相同数字是正常现象。

另外 APFS 上真正的断电级持久需要 `fcntl(F_FULLFSYNC)`（fcntl 是设置文件选项
的系统调用）。本系列为跨平台简洁统一用 fsync，生产级要求请知悉这一层差异。

三个机制解释 Quick Start 的数字：

- **none 快 30 倍**：write 是一次内存拷贝（用户缓冲区 → page cache），fsync
  要等物理盘落盘——258 与 7824 MB/s 的差距，就是"拷内存"与"写盘"的差距。
- **P99 长尾**：fsync 模式 P99（6ms）是平均（3.9ms）的 1.5 倍。吞吐与平均都
  掩盖长尾；存储引擎的写放大（一次逻辑写引发的额外物理写）、组提交（把多次
  确认攒成一次 fsync）等设计全是为了压长尾。**做存储，永远看 P99，不看平均。**
- **全零块会被优化**：某些文件系统对全零块做特殊处理，基准用 `i*31` 底纹
  填充，保证每笔写都有真实数据要落。

Linux 的 O_DIRECT 可以绕过页缓存直写磁盘，但 macOS/APFS 基本不支持；本实验
的核心对照（有 sync 与无 sync）不需要它。Linux 机器可自行加一个模式做延伸
实验。

## Pitfalls & Q&A

踩坑清单：

- **用 `bufio.Writer` 计时**（Go 标准库的带缓冲写包装器）：测到的是用户态
  缓冲的延迟，不是磁盘的。本实验直接 `os.File.Write`，每笔都是真系统调用。
- **基准文件与被测数据同盘**（默认 /tmp）：两个负载互相干扰，测的是同一块
  盘。换 `-dir` 可对比不同卷（挂载的不同存储分区）。
- **全零块被优化**：现象是部分块"写完读回极快"；原因与解法见 How It Works
  的底纹填充。
- **把 macOS 的 fdatasync 当真**：它等价 fsync；跨平台代码要么按平台区分
  断言语义，要么显式用 F_FULLFSYNC。

深入问答：

**Q：write() 返回后进程崩溃，数据会丢吗？断电呢？**

进程崩溃不丢——数据在 page cache，不随进程走；断电会丢——缓存蒸发，只有
fsync 过的数据才安全。这两个失败模型（进程崩溃与机器崩溃）是一切持久化讨论
的起点。

**Q：既然每笔 fsync 这么贵，数据库怎么活？**

它们不把 fsync 按随机写的形态砸在数据结构上：先写顺序追加的日志，让"每笔
确认一次 fsync"落在磁盘最擅长的负载上；再靠组提交摊薄成本。

这条路线就是 WAL（Write-Ahead Log，预写日志：先记日志再改数据），见
[02_wal](../02_wal/README.md)。

**Q：页缓存让"写完"变假，操作系统为什么不默认同步写？**

吞吐。页缓存把多次小写合并、把写延迟到空闲时段，是吞吐的来源。存储系统的
职责，是在需要持久性的那几个点上显式地、少量地付出 sync 的代价。

**Q：怎么端到端验证"已确认的不丢"？**

带压测与 kill -9 的对账最直接，见
[05_single_store](../05_single_store/README.md) 的验收——那份数据不丢是因为
付了 fsync 的钱，不是因为 kill -9 本身无害。
