# mini-store 性能基准报告（项目 29）

> 测试环境：Apple M 系列 / NVMe SSD / macOS（Darwin arm64）/ Go 1.26
> 工具：`cmd/bench`（bitcask 引擎直测），数字看**相对关系**，绝对值随机器浮动。
> 复现：`go run ./cmd/bench -values 4096,1048576 -concs 1,8 -ops 2000`

## 一、基础矩阵

| 场景 | IOPS | MB/s | P50 | P99 |
|---|---:|---:|---:|---:|
| write-4KB-c1-sync（逐笔 fsync） | 281 | 1.1 | 28.11ms | 40.04ms |
| write-4KB-c1-nosync（组提交风格） | 216013 | 843.8 | 4µs | 15µs |
| write-4KB-c8-sync | 280 | 1.1 | 28.11ms | 40.04ms |
| write-4KB-c8-nosync | 182719 | 713.7 | 4µs | 468µs |
| write-1MB-c1-sync | 242 | 242.4 | 4.00ms | 6.57ms |
| write-1MB-c1-nosync | 1541 | 1541.2 | 327µs | 3.98ms |
| write-1MB-c8-sync | 246 | 245.9 | 32.02ms | 39.88ms |
| write-1MB-c8-nosync | 2949 | 2948.5 | 1.80ms | 6.19ms |
| read-4KB-c1 | 554215 | 2164.9 | 1µs | 11µs |
| read-4KB-c8 | 447381 | 1747.6 | 4µs | 207µs |
| read-1MB-c1 | 3807 | 3807.1 | 252µs | 418µs |
| read-1MB-c8 | 11082 | 11081.6 | 637µs | 1.24ms |

## 二、结论（每条都对应一个实验）

1. **fsync 是唯一的天花板**（实验 01/02）：4KB 写 sync 与 nosync 差 **770 倍**
   （281 vs 216k IOPS）——差的全部是每笔一次 fsync 的价格。并发 1→8 对
   sync 模式毫无帮助（fsync 在文件描述符上串行化），对 nosync 也几乎无益
   （4µs 的内存操作本来就够快）——**组提交才是利用并发的正确姿势**。
2. **1MB 大块把 fsync 摊薄**：sync 模式 1MB 写的 MB/s（242）远高于 4KB
   （1.1）——同样一次 fsync 摊到 1MB 数据上。这是 WAL/顺序日志能扛住的
   根本原因：把小写变大写。
3. **读是内存索引的价格**：4KB 读 55 万 IOPS（P50 1µs = 一次哈希查址 +
   页缓存读），与实验 03 bitcask 的设计承诺一致。1MB 读 c8 提升 3 倍
   ——大块读真正受益于并行。
4. **P99 与 P50 的比值**：nosync 写 P99/P50 ≈ 4~100 倍（页缓存回写抖动），
   sync 写 ≈ 1.4 倍（fsync 本身方差主导）。做延迟 SLO 要看 P99。

## 三、与 MinIO 单机的对比栏（模板）

| 指标 | mini-store v0 | MinIO single（自测填充） |
|---|---:|---:|
| 4KB PUT（无并发） | 281 IOPS（sync）/ 216k（nosync） | _待填_ |
| 4KB GET | 554k IOPS | _待填_ |
| 1MB PUT 吞吐 | 242 MB/s（sync）/ 1.5GB/s（nosync） | _待填_ |
| 1MB GET 吞吐 | 3.8 GB/s | _待填_ |

> minio 本地起服：`minio server /tmp/minio-data`，用 mc 或 s3 bench 工具压测。

## 四、已知优化方向（对应实验编号）

- **组提交**（29）：把"每笔 fsync"改为"每 N 笔/每 T 毫秒一次 fsync"，
  吞吐向 nosync 靠拢，崩溃窗口 = N 笔或 T 毫秒；
- **WAL 压缩/合并**（24 GC + 04 merge）：空间放大已在实验 04 收敛到 1.0；
- **读路径零拷贝**（18）：当前 Get 有两次拷贝（ReadRecord 缓冲 + 值切片）；
- **流水线写**（17）：跨节点的重叠传输已实现，见实验 17 的 3.98×。

## 五、方法论备注

- 全部数字来自 `cmd/bench` 真实运行，机器差异请自行复现；
- bench 直接压 bitcask 引擎（不含 HTTP/S3 层）——分层基准才能定位瓶颈；
- 生产对比务必同硬件同参数，跨机器的绝对值没有可比性。
