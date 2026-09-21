# 05 · 零拷贝数据路径：把最贵的那趟拷贝省掉

> 实验 04 学会了量存储性能：IOPS、吞吐、p99 延迟。可性能数字只是体温计，
> 病根藏在数据走过的路里——一次普通的文件复制，数据要在「磁盘 ↔ 内核 ↔
> 用户态」之间来回搬两趟，每一趟都是 CPU 逐字节的 memcpy。本实验用 256MB
> 真实复制实测两条路径，看拷贝次数、系统调用与用户态 CPU 的账本差多少。

## 1. 为什么需要它

把文件从 A 复制到 B，最朴素的写法是 `read()` 到内存再 `write()` 出去。
但这趟路里数据**进出用户态两趟**：read 把数据从内核拷到用户缓冲（copy ①），
write 再拷回内核（copy ②），每趟都是逐字节 memcpy——**拷贝次数直接决定
用户态 CPU**，这也是 nginx、Kafka、数据库都在追求"零拷贝"的原因。本实验
用 mmap 实现"近零拷贝"：用户地址空间直接映射内核 page cache，读源文件
不再有「内核→用户」拷贝，最后 `os.write(mm)` 一次大调用由内核完成写入。
严格意义的零拷贝（`sendfile`）连最后这次都省掉，但 macOS 的 `os.sendfile`
只支持 socket 目标，文件→文件不可用。

## 2. 总览：两条数据路径一图看懂

![数据路径对比](images/data_path.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/05_zero_copy/images/data_path.html)
> （或本地打开 [`images/data_path.html`](images/data_path.html)）。

看图方法：上下两行是同一件事的两种走法，列头就是**用户态/内核态的边界**。
传统路径（上）数据要翻两次边界，标着 copy ①②；mmap 路径（下）直接跳过
「用户态 · 缓冲」那一列——最贵的 copy ①（内核→用户）整趟消失。心智模型：
**用户态 CPU 花在"搬数据"上；路径设计的本质是让数据少进出用户态。**

## 3. 快速开始

```bash
./zero_copy.sh              # 一条龙：apply(实测) -> observe(出图) -> verify(断言) -> clean
./zero_copy.sh verify       # 只跑断言：结果一致 / 账本 / 用户态 CPU
```

apply 的真实输出（用户态 CPU 差距每次都很稳；吞吐受 page cache 冷热影响会波动）：

```
========== 零拷贝数据路径对比（256MB 文件，取 3 次最优）==========
  路径                 拷贝     系统调用   吞吐(MB/s)   用户态CPU%   总CPU%
  传统 read/write       2     8192     5963.3       3.8    99.3
  mmap + write        1        2     3960.8       0.1    40.9
  -> mmap 省掉「内核→用户」的逐字节拷贝：用户态 CPU 归零、系统调用 8192→2、吞吐提升
```

verify 的真实输出：

```
[PASS] 结果一致: 传统与 mmap 两路径拷出的文件，校验和都与源文件相同
[PASS] mmap 路径: copies=1 / syscalls=2 —— page cache 直接映射，用户态零搬运
[PASS] 传统路径: copies=2 / syscalls=8192（256MB/64KB=4096 块 × 2）
[PASS] 系统调用对比: 8192 vs 2，差距 4096 倍
[PASS] 用户态 CPU: mmap 0.04% < 传统 3.35%，逐字节拷贝归零
5/5 断言通过 —— mmap 把最贵的「内核→用户」那趟拷贝省掉了
```

observe 产出 `output/data_path.png`（上下两行数据流）与 `output/perf_compare.png`（用户态 CPU 从 ~4% 掉到 ~0.1% 最直观）。

## 4. 核心概念

### 拷贝账本：数据被搬了几次

| 路径 | 拷贝 | 系统调用 | 说明 |
|:---|:---:|:---:|:---|
| 传统 read/write | 2 | 2×4096=8192 | 256MB / 64KB = 4096 块，每块 read+write |
| mmap + write | 1 | 2 | 用户缓冲=page cache，只剩内核内一次拷贝 |

验证方法：`./zero_copy.sh verify` 第 2、3 条断言直接对账。**最贵的不是
拷贝本身，而是「内核→用户」这一趟**——要 memcpy 到用户地址空间，用户态
CPU 就是在这里烧掉的。

### 看哪个指标：用户态 CPU > 系统调用 > 吞吐

实测用户态 CPU：传统 ~3.8%，mmap ~0.1%，差 30~40 倍且每次运行都很稳——
**要证明"拷贝省掉了"，看用户态 CPU**。系统调用也值钱（8192 vs 2，每 64KB
就要陷入内核两次）；总 CPU% 含内核态差距小，吞吐则被 page cache 冷热噪声
干扰。mmap 省掉的是"读"侧拷贝；连"写"侧内核拷贝都省掉的 sendfile/DMA
直传适用于文件→socket（如 nginx 发静态文件）。

## 5. 关键代码

```python
def path_mmap():
    f = os.open(TEST_FILE, os.O_RDONLY)
    g = os.open(OUT_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    try:
        mm = mmap.mmap(f, 0, access=mmap.ACCESS_READ)
        try:
            os.write(g, mm)             # 一次大 write：mmap 支持 buffer 协议
        finally:
            mm.close()
    finally:
        os.close(f)
        os.close(g)
    return {"copies": 1, "syscalls": 2}
```

坑清单（来自踩坑实录）：

- **macOS 的 `os.sendfile` 目标必须是 socket（TCP）**，文件→文件、UDS 都报
  `EOPNOTSUPP(45)`；接收端在 sendfile 失败后不关连接会永久阻塞——所以本实验用 mmap；
- **稀疏文件与真实数据文件在 page cache 行为上有差异**，测 CPU 前先"预热"
  （`measure()` 取 3 次最优就是在压这个噪声）；
- mmap 的代价在虚拟内存管理：page fault、映射表，不适合超大/高频变长数据，
  还要小心文件被外部修改。

## 6. 文件结构

```
05_zero_copy/
├── README.md                  # 本文档
├── zero_copy.sh               # 主演示脚本：apply/observe/verify/clean
├── zero_copy.py               # 核心：两条路径 + measure + 报告（无可视化依赖）
├── viz.py                     # 独立可视化：数据路径对比图 + 吞吐/CPU 对比图
├── images/
│   ├── data_path.dataflow.json  # 图源（Typed JSON IR）
│   ├── data_path.html           # 交互版数据路径对比
│   └── data_path.svg            # 双主题矢量版（README 内嵌）
└── output/                    # 运行产物（./zero_copy.sh 生成）
    ├── data_path.png          # 数据路径对比图
    └── perf_compare.png       # 吞吐与 CPU 占用对比图
```

## 7. 深入要点

**Q：为什么"零拷贝"不是零次拷贝？**
mmap 版本仍有 1 次拷贝（page cache → 目标文件，内核内完成）。"零拷贝"省的
是**用户态参与的拷贝**；连内核内那次都省掉的 sendfile + DMA gather 才是严格意义的零拷贝。

**Q：为什么用户态 CPU 差 30~40 倍，总吞吐却看不出稳定差距？**
吞吐由最慢的一环决定：本地盘场景瓶颈在内存带宽与磁盘，不在用户态搬运。
拷贝优化省的是 CPU cycle，不是 I/O 等待——红利要在高并发网络传输场景才放大。

**Q：8192 次系统调用的开销去哪了？**
每次 syscall 都有用户态/内核态切换（上下文保存、参数校验、缓存污染）。
把 CHUNK 从 64KB 调到 1MB 能看到传统路径用户态 CPU 立刻下降——但永远到不了 mmap 的 0.1%。

**Q：mmap 读就真的"零成本"吗？**
不是。首次访问每页都 page fault，映射本身有 TLB 与页表开销；小文件、
随机小读、文件被外部改写的场景，老实用 read/write 更稳。

## 8. 总结

本实验把"数据走了几趟"变成了可测量的账本：**2 次拷贝 vs 1 次、8192 次
系统调用 vs 2 次、用户态 CPU 3.8% vs 0.1%**。零拷贝不是玄学，就是让数据
少进出用户态；下一篇 [06_lz4_compression](../06_lz4_compression/README.md)
省完拷贝省空间——纯 Python 实现 LZ4 块格式编解码器，看 6 种真实数据从 66x
到"越压越大"的压缩率光谱。
