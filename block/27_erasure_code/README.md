# 27 · 纠删码（EC）核心实现：50% 冗余扛 2 片丢失

> 实验 26 的同步复制把数据抄了 3 份——一致性有了，账单也来了：存
> 1TB 付 3TB，200% 冗余换容错，多数场景奢侈得肉疼。纠删码说：4 块
> 数据算出 2 块校验，6 片任丢 2 片都能算回来——同样容 2 份冗余只有
> 50%。本实验在 GF(2^8) 上手写 RS 纠删码，C(6,2)=15 种组合逐一验证。

## 1. 为什么需要它

副本是最直白的容错：3 副本扛 2 台故障，代价是每字节写 3 份，冷数据
成堆时这笔开销占成本大头。纠删码（Erasure Code）用线性代数换空间：
k 个数据块编码成 k+m 个分片，**任意 k 个幸存片即可解出全部数据**。

代价也真实：写多一轮矩阵乘、恢复 1 块要读 4 片（副本抄 1 份即可）。
本实验把它做实并全程可复现——这也是看懂 Ceph EC 池与 HDFS-RS 的前提。

## 2. 总览：核心机制一图看懂

![EC 编码与恢复数据流](images/ec_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/27_erasure_code/images/ec_flow.html)
> （或本地打开 [`images/ec_flow.html`](images/ec_flow.html)）。

看图方法：上排编码——数据切块、GF(2^8) 矩阵乘出 2 校验块、6 片分布
存储；下排恢复——幸存 4 片当 4 个线性方程，消元解出 D 重算丢失片；
靠的是 Cauchy"任 4 行可逆"。

一句话心智模型：**EC = 用可逆线性变换把数据摊到 k+m 个片上，丢片
就是丢方程，只要方程数 ≥ k 就能解回去。**

## 3. 快速开始

```bash
./erasure_code.sh              # 一条龙：apply(演示剧本) -> observe(出图) -> verify(断言) -> clean
./erasure_code.sh verify       # 只跑断言：GF 运算律 / roundtrip / 15 组合 / 丢 3 拒解
./erasure_code.sh observe      # 只出图：条带布局 + 恢复路径
```

apply 重演演示剧本：编码 6 片 → 丢 2 片 → 恢复 → 15 组合全验（节选）：

```
  恢复出的片与原片逐字节一致: True        # 丢 [0,5]，从 [1,2,3,4] 恢复
  15 种组合全部恢复且数据一致: True（15/15）
--- [6] 3 副本 vs EC(4,2)：同样容 2 份，冗余差 4 倍 ---
  3 副本 : 冗余 200%，存 1B 花 3B，空间效率 33.3%
  EC(4,2): 冗余  50%，存 1B 花 1.5B，空间效率 66.7%
```

verify 步骤的真实输出：

```
[PASS] GF(2^8) 运算律: 200 组抽查，交换律/结合律/分配律全部成立
[PASS] GF 除法: mul(a, div(b, a)) == b，200 组抽查全部还原
[PASS] roundtrip: 无丢失时前 K 片 == 原数据，逐字节一致
[PASS] 纠删能力: C(6,2)=15 种丢 2 组合全部恢复一致；15 个 4 行子矩阵全部可逆（Cauchy）
[PASS] 超限拒绝: 幸存 3 片 < k=4 -> ValueError『不可恢复』（丢 3 > m=2）
5/5 断言通过 —— 50% 冗余的 EC(4,2) 硬扛任意 2 片丢失
```

observe 产出 `output/stripe_layout.png`（6 片条带布局，数据蓝/校验橙，
标注 sha16）与 `output/recovery_path.png`（丢失 -> 幸存 4 方程 -> 还原）。

## 4. 核心概念

### GF(2^8)：让字节能做乘法

```python
def gf_mul(a, b):                      # 查表：乘法变加法（对数域）
    return 0 if a == 0 or b == 0 else GF_EXP[GF_LOG[a] + GF_LOG[b]]
```

字节不是数，要让"系数 × 字节"自洽必须在伽罗瓦域 GF(2^8) 里运算：
加法 = XOR，乘法对 0x11D 取模；预建 log/exp 表把乘法降为查表——
RS 实现第一课。验证：verify 对 200 组随机三元组抽查三条运算律。

### 系统性编码：Cauchy 矩阵

编码矩阵 G = [I₄; C]：前 4 行单位阵让数据片原样保留（读路径零开销），
后 2 行 Cauchy 矩阵 C[j][i] = 1/(x_j⊕y_i)。**MDS 性质**：任意 4 行
子矩阵满秩——"任丢 2 片可恢复"的数学根源；Vandermonde 在 GF 上可能
奇异，当不了编码矩阵。

### 恢复 = 解线性方程组，冗余账本 200% vs 50%

```python
rows = sorted(present)[:self.k]        # 任取 k 个幸存片
data = self._solve([self.g[r] for r in rows], ...)
rebuilt = self.encode(data)            # 重算丢失片
```

幸存片 s = G[行]·D 正是线性方程；取 k 行消元解出 D 再重编码补齐。
丢 3 片时方程 3 个 < 未知数 4 个——无解，必须抛 `不可恢复`。账本：
同样容 2 份，3 副本冗余 200%/效率 33.3%，EC(4,2) 冗余 50%/效率
66.7%，代价是恢复读放大 ×4——实验 28 的重建即此路径。

## 5. 关键代码

```python
def _solve(self, mat, shards):   # 增广 [M | I] -> [I | M^-1]
    for col in range(self.k):
        piv = next(r for r in range(col, self.k) if a[r][col] != 0)
        a[col], a[piv] = a[piv], a[col]
        inv = gf_inv(a[col][col]); a[col] = [gf_mul(inv, v) for v in a[col]]
        for r in range(self.k):
            if r != col and a[r][col]:
                a[r] = [gf_add(v, gf_mul(a[r][col], w))
                        for v, w in zip(a[r], a[col])]
```

坑清单（开发中真实踩到）：

- **`hash()` 是进程内加盐的**：指纹每次运行都变——确定性输出必须
  用 `hashlib.sha256`；
- **消元结果拼装方向搞反**：按位置解出的解直接当块 append，成了
  64 个 1 字节块——要按块下标转置拼回；
- **独立写的可逆性检查误判 14 个子矩阵奇异**：那份消元漏了主元
  归一化而 `_solve` 有——GF 消元这步一步都不能省；
- **校验片是任意字节**：`s[:12].decode()` 抛 UnicodeDecodeError。

## 6. 文件结构

```
27_erasure_code/
├── README.md                        # 本文档
├── erasure_code.sh                  # 主演示脚本：apply/observe/verify/clean
├── erasure_code.py                  # 核心：GF(2^8) 运算/ErasureCode/高斯消元 + 演示
├── viz.py                           # 独立可视化：条带布局 + 恢复路径
├── images/
│   ├── ec_flow.dataflow.json        # 图源（Typed JSON IR）
│   └── ec_flow.html / .svg          # 交互版数据流图 + 矢量版（README 内嵌）
└── output/                          # 运行产物（脚本生成）
    └── stripe_layout.png / recovery_path.png   # 条带布局 + 恢复路径
```

## 7. 深入要点

**Q：为什么 50% 冗余就能扛 2 片丢失，3 副本却要 200%？**
k+m 片里任意 k 片都携带全部信息的线性组合（MDS），丢 m 片只是少 m
个方程；同样容 m 份，冗余 m/(k+m)，k 越大越省。

**Q：EC 的读放大在什么时候疼？**
恢复与降级读：拿回 1 块要凑 k=4 片跑消元，副本只需照抄 1 份——生产
EC 池常配局部校验或让热数据绕开（实验 28 的重建读即此路径）。

**Q：GF(2^8) 凭什么"乘法查表"？为什么选 Cauchy？**
0x11D 下非零元素构成 255 阶循环群，a·b = g^(log a+log b)，乘法变
加法；Cauchy 保证任意方子矩阵可逆，Vandermonde 在 GF 上可能奇异。

**Q：纯 Python 实现离生产差在哪？**
差 3 个数量级：实测编码约 10 MB/s（9.6~10.9 浮动），ISA-L 用 SIMD
在 GB/s 级。但 GF、Cauchy、消元的数学骨架与本实验完全同款。

## 8. 总结

本实验把"抄三份"换成"算出来"：**EC(4,2) 用 50% 冗余扛住全部
C(6,2)=15 种 2 片丢失**，五条断言可查；纯 Python 编码实测约 10 MB/s
（教学实现），冗余 200% → 50% 才是主角——冷存储的成本密码。

下一篇 [28_failure_recovery](../28_failure_recovery/README.md)：能恢复
还要会察觉——心跳、怀疑、判死、重建做成闭环，看"抖动为何不能急判死"。
