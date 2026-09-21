# 06 · LZ4 压缩：写盘前把块压一遍

> 实验 05 省的是搬运——让数据少进出用户态；但数据本身还占着整块空间。
> 块存储为了省钱，通常给数据块压缩后再下盘，而 LZ4 以极高吞吐成为块级
> 压缩的默认选择。本实验用纯 Python 实现一个自包含的 LZ4 风格编解码器，
> 在 6 种真实感数据上验证无损往返，看清 66x 到"越压越大"的完整光谱。

## 1. 为什么需要它

压缩的本质是找重复。LZ77 的思路：把刚处理过的前面一段数据当作字典
（滑动窗口），新数据能与窗口里某处匹配上时，不再存数据本身，只记一条
指令 `<offset, length>`；LZ4 在此之上加了哈希表加速匹配与紧凑的 token 块
格式。块存储选它有三个理由：4KB 一块独立压、吞吐极高（接近 memcpy）、格式
自描述。但压缩收益完全取决于数据形态——随机数据压完反而膨胀，这正是
实验 07 "写盘前的压缩决策"要解决的问题。

## 2. 总览：压缩管线一图看懂

![LZ4 压缩管线](images/lz4_codec.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/06_lz4_compression/images/lz4_codec.html)
> （或本地打开 [`images/lz4_codec.html`](images/lz4_codec.html)）。

看图方法：盯住主循环中间的菱形"命中且窗口内?"。命中走下方延伸匹配，把
攒下的字面量和 `<offset, 匹配长>` 打成一个 token 写进压缩流；未命中走旁路
只前进 1 字节，字面量随下一个 token 一起写出。心智模型：**压缩流 = 一串
token；每个 token = 字面量 + 一条"回到 offset 处抄 length 字节"的复制指令。**

## 3. 快速开始

```bash
./lz4_compression.sh              # 一条龙：apply(压缩验证) -> observe(出图) -> verify(断言) -> clean
./lz4_compression.sh verify       # 只跑断言：无损往返 / 膨胀边界 / 确定性
```

apply 的真实输出（每次运行确定一致，数据生成用固定种子）：

```
  Round-trip errors: 0

  类型              原始(MB)    压缩后(KB)      平均压缩率
  全零块             0.09          1     66.06x
  重复文本            0.09          4     22.76x
  结构化日志           0.09         26      3.69x
  二进制记录           0.09         27      3.50x
  随机数据            0.09         96      1.00x
  已压缩数据           0.09         97      0.99x
```

verify 的真实输出：

```
[PASS] 无损往返: 6 类 × 24 块共 144 次 decompress(compress(x)) == x，零错误
[PASS] 全零块: 最大压缩后 62B < 200B，压缩率 66x —— 重复 = 可压缩
[PASS] 随机数据: 24 块压缩后全部 >= 4096B（实测 4114B），印证「越压越大」
[PASS] 压缩率量级: 重复文本最低 22.8x（>10x），随机数据最高 1.00x（<1.1x）
[PASS] 编解码确定性: 同一输入两次压缩字节级一致，往返仍然无损
5/5 断言通过 —— 无损压缩的全部收益都来自数据里的重复
```

observe 产出 `output/block_compare.png`（144 根柱子按类型分区）与 `output/cr_distribution.png`（压缩率对数轴直方图）。

## 4. 核心概念

### LZ77 + 哈希表：用"过去的数据"替代"重复的数据"

滑动窗口 64KB（`WINDOW_SIZE`）是 offset 的 2 字节编码上限；匹配长度最小
4 字节（再短 offset 开销不划算）、最长 273。朴素前向扫描是 O(n²)，LZ4 的
加速法：取当前位置 4 字节算哈希查表拿候选位置（存"位置+1"，0 为空），
能对上就逐字节延伸到最长——压缩的全部 CPU 都花在"找匹配"。

### Token 块格式

`token = 字面量长度<<4 | (匹配长度-4)`，后随字面量扩展字节（≥15 时续以 255）→ 字面量数据 → 2 字节 offset → 匹配长度扩展字节。布局与真实 LZ4 块兼容，错一处就解不出来。

### 压缩率光谱：从 66x 到"越压越大"

| 数据类型 | 单块压缩后 | 压缩率 | 为什么 |
|:---|:---:|:---:|:---|
| 全零块 | ~62B | **66x** | 一条指令即可复制整块 |
| 重复文本 | ~180B | **23x** | 段落级重复 |
| JSON 日志 | ~1.1KB | **3.7x** | 模板固定，字段值随机 |
| 二进制记录 | ~1.1KB | **3.5x** | 字段级重复 |
| 随机数据 | 4114B | 1.00x | 无重复，纯付 token 开销 |
| 已压缩数据 | ~4.2KB | 0.99x | zlib 输出已近似随机 |

跨度两个数量级——**"一律压缩"是错误策略**。

## 5. 关键代码

```python
def _emit_match(self, out, data, anchor, pos, match_len, dist):
    lit_len = pos - anchor
    mp = match_len - MIN_MATCH
    out.append((15 if lit_len >= 15 else lit_len) << 4
               | (15 if mp >= 15 else mp))
    if lit_len >= 15:
        self._ext_encode(out, lit_len - 15)
    out += data[anchor:pos]
    out.append(dist & 0xFF)          # LZ4：offset 在匹配长度扩展字节之前
    out.append((dist >> 8) & 0xFF)
    if mp >= 15:
        self._ext_encode(out, mp - 15)
```

坑清单（来自踩坑实录）：

- **offset 与匹配长度扩展字节的顺序**：真实 LZ4 先写 offset 再写长度扩展字节，写反了解码端直接 `index out of range`；
- **最小匹配长度必须为 4**：更短的匹配省下的字节抵不过 offset 开销；
- 生成函数漏 `.encode()` 会把 str 混进 `^` 位运算报 `TypeError`；`randbytes` 需 Python 3.9+。

## 6. 文件结构

```
06_lz4_compression/
├── README.md                    # 本文档
├── lz4_compression.sh           # 主演示脚本：apply/observe/verify/clean
├── lz4_compression.py           # 核心：LZ4Codec + 6 类数据生成 + 演示入口
├── viz.py                       # 独立可视化：块大小对比 + 压缩率分布
├── images/
│   ├── lz4_codec.workflow.json  # 图源（Typed JSON IR）
│   ├── lz4_codec.html           # 交互版压缩管线
│   └── lz4_codec.svg            # 双主题矢量版（README 内嵌）
└── output/                      # 运行产物（./lz4_compression.sh 生成）
    ├── block_compare.png        # 压缩前后块大小对比
    └── cr_distribution.png      # 压缩率分布直方图
```

## 7. 深入要点

**Q：为什么全零块能压到 66x？**
整块 0x00 是"回到 1 字节前、复制 N 字节"的一条指令：62 字节描述 4096 字节——重复越长越密，压缩率越高。

**Q：为什么随机数据会"越压越大"？**
LZ4 是贪婪匹配，随机序列几乎找不到 4 字节重复，但每个 token 还要付
1 字节 token + 2 字节 offset 的固定开销；已压缩数据同理——熵已近 8。

**Q：解压为什么能比压缩快？**
解压不需要搜索：按 token 顺序重放即可——抄字面量、按 offset 回溯复制；
压缩的 CPU 都花在找匹配上，解压一步都不用找。

**Q：4KB 一块独立压，不浪费跨块重复吗？**
会，但换来任意块可独立解压与损坏不扩散；跨块匹配（LZ4 块链）的代价是解压依赖链——压缩率与随机读的经典取舍。

## 8. 总结

本实验把"重复 = 可压缩"变成了可运行的账本：**144 块无损往返零错误，压缩率
从 66x 一路降到 0.99x**；但压缩要花 CPU，压不动的数据白花 CPU 还膨胀。下一篇
[07_compress_decision](../07_compress_decision/README.md) 给压缩管线装上闸门。
