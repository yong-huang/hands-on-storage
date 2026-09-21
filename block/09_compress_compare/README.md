# 09 · 压缩算法对比：压缩率与吞吐的 Pareto 前沿

> 实验 08 把压缩块打包成 32KB 大卷，空间节省 76.1%——但压缩本身
> 是 **CPU 换字节**的买卖：压得越狠通常越慢，ZSTD-19 比 ZSTD-1 多省
> 空间却慢上百倍。选哪种压缩算法，本质是在空间与 CPU 之间挑工作点。
> 本实验对 6 种算法配置（LZ4 / LZ4-HC / ZSTD-1 / ZSTD-19 / GZIP-1 /
> GZIP-9）在 3 类 4MB 数据集上实测压缩率与吞吐，画出 Pareto 前沿：
> 没有任何算法能同时"更省且更快"。

## 1. 为什么需要它

实验 06~08 反复在用压缩，但一直回避了一个问题：**压缩的 CPU 成本怎么
算**。真实存储（ZFS、btrfs、RocksDB）都要在写路径上回答"用哪一档压缩"——
选错方向的代价是真金白银：热路径上用 ZSTD-19，CPU 先被打满；归档层用
LZ4，存储容量白白多花一倍。

回答这个问题不能靠背参数表，要靠**测量**：对每类真实负载，把候选算法
全部跑一遍，得到 (压缩率, 吞吐) 点集，再用 Pareto 支配关系筛出前沿——
前沿之外的点被全面碾压，永远不该选；前沿之内的点按场景挑。

## 2. 总览：核心机制一图看懂

![压缩算法对比实验室](images/pareto_lab.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/09_compress_compare/images/pareto_lab.html)
> （或本地打开 [`images/pareto_lab.html`](images/pareto_lab.html)）。

看图方法：从左往右是数据流——3 类数据集喂入 6 档算法注册表，逐组合
压缩并 best-of-3 计时，得到 18 个 (压缩率, 吞吐) 测量点；最后一步
支配判定：谁在二维上都 ≥ 且至少一项严格 >，谁就把对手挤出前沿。

一句话心智模型：**不存在全能的压缩算法——选型就是在前沿上挑一个
"当前场景够好"的工作点。**

## 3. 快速开始

```bash
./algo_compare.sh              # 一条龙：apply(实测) -> observe(出图) -> verify(断言) -> clean
./algo_compare.sh verify       # 只跑断言（512KB 缩小数据集，秒级）
./algo_compare.sh observe      # 只出图（会静默重跑测量，约 1 分钟）
```

apply 是全量测量：4MB × 3 类数据集 × 6 算法，每格 best-of-3 计时，
约 30~60 秒。真实输出（吞吐随机器浮动，压缩率确定一致）：

```
  round-trip 验证错误：0

  算法        数据集            压缩率    吞吐(MB/s)
  LZ4      JSON 日志     4.03        1567
  LZ4-HC   JSON 日志     4.03        1606
  ZSTD-1   JSON 日志     6.65        1142
  ZSTD-19  JSON 日志     9.55           6
  GZIP-1   JSON 日志     5.51         452
  GZIP-9   JSON 日志     8.39          43
```

verify 用 512KB 缩小数据集自测（不必等全量测量），真实输出：

```
[PASS] round-trip: 6 算法 × 3 数据集 = 18 次往返，全部字节级还原
[PASS] 随机不可压: 6 算法压缩率全部落在 1.00~1.00（≈1.0，越压越花钱）
[PASS] 快阵营: JSON 数据上 LZ4 1969 MB/s > GZIP-9 43 MB/s（45 倍）
[PASS] Pareto 前沿: 3 个点两两互不支配（文本·LZ4-HC, 文本·ZSTD-1, 文本·ZSTD-19）
4/4 断言通过 —— 不存在全能压缩算法，选型就是在前沿上挑工作点
```

observe 产出 `output/pareto_frontier.png`：左图是 18 个点的
压缩率-吞吐散点（log-log，红虚线为 Pareto 前沿），右图是各算法的
平均压缩率与平均吞吐对比——高压缩算法在吞吐轴上垫底一目了然。

## 4. 核心概念

### 两个互相矛盾的指标

- **压缩率** ratio = 原始 / 压缩后，越高省得越多；
- **吞吐量** MB/s，越高 CPU 时间越少。

理想算法在右上角（又省又快），现实里只存在权衡曲线。以最贴近真实的
JSON 日志（4MB）实测：

| 算法 | 压缩率 | 吞吐 (MB/s) | 定位 |
|:---|:---:|:---:|:---|
| LZ4 | 4.03 | **1567** | 极快、省得一般 |
| LZ4-HC | 4.03 | 1606 | 同 LZ4 |
| ZSTD-1 | 6.65 | 1142 | **甜点**：又快又省 |
| GZIP-1 | 5.51 | 452 | 中速中省 |
| GZIP-9 | 8.39 | 43 | 省得多但慢 30 倍 |
| ZSTD-19 | 9.55 | 6 | 极省、几乎不能热用 |

ZSTD-19 比 ZSTD-1 多省 ~44% 空间，但吞吐掉到 **1/190**。现代存储默认
档都是低 level 的 ZSTD-1/LZ4——在线热路径上多花 200 倍 CPU 换 44%
空间几乎总是不值。

验证方法：跑 `./algo_compare.sh apply` 对照上表；断言见 verify 第 3 条
（LZ4 吞吐必须高于 GZIP-9）。

### Pareto 支配与前沿

一个点被**支配**，当存在另一个点二维上都 ≥ 且至少一项严格 >：

```python
dominated = any(q[2] >= r and q[3] >= t and (q[2] > r or q[3] > t)
                for q in points if q is not p)
```

不被支配的点连起来就是前沿。前沿是"值得考虑的选项集合"，不是答案
本身——前沿上挑哪个，取决于场景缺空间还是缺 CPU。

易错点：支配判定必须**两维都看**，只比压缩率会错把 ZSTD-19 当最优；
平局（二维都相等）不算支配，两个点可以同时留在前沿上。

### best-of-3 测量

吞吐波动大（cache 预热、CPU 频率漂移），单点计时不可信。每格取 3 次
最优：`min` 掉调度噪声，保留算法真实速度。即便如此，跨机器比较吞吐
仍无意义——**只比同机同批的相对关系**。

## 5. 关键代码

```python
def benchmark(data, fn):
    """best-of-N 计时，返回吞吐 MB/s 与压缩率。"""
    best = float('inf')
    for _ in range(BEST_OF):
        t0 = time.perf_counter()
        comp = fn(data)
        best = min(best, time.perf_counter() - t0)
    return len(data) / best / 1e6, len(data) / max(len(comp), 1)
```

坑清单（改写自踩坑记录）：

- **Snappy 装不上**：`snappy` 模块名被 SnapPy（拓扑学软件）占用，
  `python-snappy` 装完也被遮蔽 → 用 LZ4 顶替"快速阵营"，四类算法对比
  依然成立；
- 数据集拼接 `b''.join(str列表)` 会 `TypeError` → 先 `"\n".join` 再
  `.encode()`；
- **文本数据集的压缩率会飙到千倍级**（构造性重复，ZSTD-1 实测
  8507x）、吞吐数十 GB/s，把 log-log 图压扁——这类数据在真实存储里
  罕见，解读以 JSON 日志为准；
- round-trip 验证别省：每种算法的解压器不同（lz4/zstandard/zlib），
  6 × 3 组合逐个解压比对，0 错误才算测量有效。

## 6. 文件结构

```
09_compress_compare/
├── README.md                        # 本文档
├── algo_compare.sh                  # 主演示脚本：apply/observe/verify/clean
├── algo_compare.py                  # 核心：数据集 + 算法注册表 + benchmark + Pareto
├── viz.py                           # 独立可视化：Pareto 散点 + 算法平均对比
├── images/
│   ├── pareto_lab.dataflow.json     # 图源（Typed JSON IR）
│   ├── pareto_lab.html              # 交互版数据流图
│   └── pareto_lab.svg               # 双主题矢量版（README 内嵌）
└── output/                          # 运行产物（./algo_compare.sh 生成）
    └── pareto_frontier.png          # 压缩率-吞吐散点 + 前沿 + 平均对比
```

## 7. 深入要点

**Q：为什么不存在全能的压缩算法？**
压缩率与吞吐吃同一种资源：找重复越彻底，计算越多。LZ4 用 4KB 窗口
浅匹配换速度，ZSTD-19 用大窗口深搜索换比率——前沿的形状就是这条
物理权衡的投影。前沿上都是"真"选项，前沿内都是伪选项。

**Q：为什么 ZSTD-1 被叫"甜点档"？**
JSON 日志上 6.65x 压缩率 + 1142 MB/s：相比 LZ4 压缩率 +65%
（4.03→6.65）而吞吐只 -27%；再往上 ZSTD-19 压缩率再 +44%
（6.65→9.55）却要付约 190 倍 CPU。边际收益骤降的拐点就是甜点——
ZFS/btrfs 默认档选它同理。

**Q：随机数据为什么"越压越快"？**
熵 ≈ 8 bit/字节，match finder 扫几眼就放弃，early-exit 反而省了
搜索时间（实测 6 算法压缩率全部 1.00，LZ4 压随机数据 30 GB/s）。
这正是实验 07"写盘前先判可压缩性"的依据——压不动的数据跳过压缩，
连这点 CPU 都省下。

**Q：GZIP-1 到 GZIP-9 值得升级吗？**
压缩率 5.51 → 8.39（+52%），吞吐 452 → 43（-90%）。ZSTD 系列在同
比率区间全面更快，GZIP 的存在价值只剩兼容性——新系统没有理由选它。

**Q：怎么保证测量本身可信？**
三道防线：round-trip 全部还原（测的是真压缩不是空转）、best-of-3
压掉计时噪声、随机数据集当"阴性对照"（若某算法压随机数据比率偏离
1.0，说明测量或实现有 bug）。verify 四条断言就是这三道的机器化。

## 8. 总结

本实验把"选压缩算法"从玄学变成测量题：6 种配置 × 3 类数据集实测出
18 个点，Pareto 支配判定筛出前沿——LZ4 守住快、ZSTD-19 守住省、
ZSTD-1 站在甜点上。但负载是变的：CPU 紧张和 IO 瓶颈时的最优档不同，
固定一档总有吃亏的时候。

下一篇 [10_adaptive_compression](../10_adaptive_compression/README.md)：
让系统自己换挡——按 (CPU, IO) 采样动态选择压缩档位，带迟滞防抖，
写盘量节省 66.5%。
