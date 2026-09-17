# 11 · Buffered I/O：read4 问题家族与跨调用 buffer

> 操作系统从不承诺 `read(2)` 一次给足你要的字节数——socket `recv()` 返回
> 半截更是常态。**partial read 是常态，不是异常**。本实验把这道经典题做全：
> 底层接口一次只给 4 字节（read4），在上面实现单次精确读、跨调用续读、
> 以及"只向前"流上的偷看——三个零件凑成一堂 buffer 管理的完整课程。

## 1. 为什么需要它

所有流式 I/O 的应用层都要回答同一个问题：**底层给的和你想要的对不齐怎么
办？** 一次性调用读不满（v1 的困境：多读的尾巴只能丢弃，浪费了一次系统
调用的功劳）；多次调用又要从"上回断的地方"继续（v2 的核心：内部 buffer
跨调用记性好）。这两个模型就是 C 标准库 `FILE*`、Go 的 `bufio.Reader`、
Java 的 `BufferedInputStream` 的存在理由。

读懂本实验，`read()` 返回值小于请求值时你不会再写 `if`，而是写循环。

## 2. 总览：核心机制一图看懂

![read4 管线](images/buffer_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/11_read4/images/buffer_flow.html)
> （或本地打开 [`images/buffer_flow.html`](images/buffer_flow.html)）。

看图方法：数据从左到右流过三级——`read4()` 一次从数据源取满 4B；用不掉
的**尾巴留在内部 buf4**（0~3 字节）；应用每次 `read(n)` **先吃残留再取新块**。
v1 与 v2 的分水岭就是中间那个 buf4 存不存在。

一句话心智模型：**read4 是批发，read(n) 是零售——buf4 是零售店的库存。**

## 3. 快速开始

```bash
./read4.sh              # 一条龙：apply(三件套) -> observe(出图) -> verify(断言) -> clean
./read4.sh verify       # 只跑断言：与朴素读取逐字节等价
```

apply 的真实输出（底层流 8 字节）：

```
[v1] read_n(n= 5) -> 'ABCDE'
[v2] 两次 read(5): 'ABCDE' + 'FGH' （内部 buffer 缓冲 read4 多读的尾巴）
[pk] peek+next 序列: [1, 1, 2, 2, 3, 3]（peek 不消耗元素）
```

v1 的 `pos` 停在 8 而不是 5——多读的 F/G/H 被丢弃，这正是 v2 存在的理由。

verify 步骤的真实输出：

```
[PASS] v1 read_n: 9 组 n 输出与朴素切片一致；pos 按 4 字节块封顶 EOF
[PASS] v2 Read4Buffer: 5 组随机请求序列拼接后与原文逐字节一致（残留续读正确）
[PASS] EOF 幂等: 读空之后继续读，稳定返回空串不抛异常
[PASS] PeekingIterator: peek 幂等不消耗，next 推进，has_next 收敛
4/4 断言通过 —— partial read 是常态，buffer 管理是应用层的责任
```

observe 产出图（`output/viz_buffer.png`）：每次调用的三格状态——file 指针、
内部 buf4（黄=有残留）、输出，逐行看懂"先吃残留再取新块"的次序。

## 4. 核心概念

### v1 单次调用：贪心 + 截断

循环 read4 直到凑满 n 或 EOF；最后一次只取需要的前缀。缺陷清晰可见：
`read(5)` 实际从流里拉了 8 字节，多读的 3 字节**没有地方放**，只能丢弃——
文件还好（下次重读），socket 就真丢了。

### v2 跨调用：内部 buffer 的记性

`Read4Buffer` 把 read-ahead 的尾巴存进 `buf4`，下次 `read(n)` **先清库存再
进货**。库存最多 3 字节，恒定内存。这就是"带缓冲的 reader"的最小内核：
`bufio.Reader` 的 `Buffer()`、`StringIO` 的游标，全是这个形状的放大版。

验证方法：verify 第 2 条用随机长度请求序列随机打断，拼接结果必须与原文
逐字节一致——续读逻辑对任意切分成立才算正确。

### PeekingIterator：缓存一个"未来"

在只向前的流上偷看一步 = 把"下一个"提前取出缓存。`peek()` 幂等（不消耗），
`next()` 消费缓存再前进。词法分析器、 lookahead 优化全靠它。

### EOF 的幂等语义

读空之后再读，稳定返回空串而不是异常——调用方因此可以写统一的 `while
(chunk := read(n)):` 循环。**EOF 是状态不是错误**，这是流式 API 的通用约定。

## 5. 关键代码

```python
class Read4Buffer:
    def read(self, n: int) -> str:
        out = []
        take = min(len(self.buf4), n)      # 1) 先吃内部残留
        out.extend(self.buf4[:take]); del self.buf4[:take]; n -= take
        while n > 0:                        # 2) 不够再整块取
            got = read4(self.file, self.pos, self.buf4)
            if got == 0:
                break                       # EOF：状态，不是异常
            self.pos += got
            take = min(got, n)              # 3) 又截断，尾巴留给下次
            out.extend(self.buf4[:take]); del self.buf4[:take]; n -= take
        return "".join(out)
```

坑清单：

- 别把 `del buf4[:take]` 写成 `buf4 = []`——外部还持有旧列表引用时悄悄漏数据；
- v1 的 `pos` 停在 4 的倍数不是 bug，是"无库存"的必然代价——语义要写进文档；
- 真实 `recv()` 的超时/中断（EINTR）会把循环再复杂一层：**重试要从中断点
  继续，已收字节不能重发**（对写而言）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                        # 本文档
├── read4.sh                         # 主演示脚本：apply/observe/verify/clean
├── read4.py                         # 核心：read4/read_n/Read4Buffer/Peek
├── viz.py                           # 独立可视化：三格状态逐步变化
├── images/
│   ├── buffer_flow.dataflow.json    # 图源（Typed JSON IR）
│   ├── buffer_flow.html             # 交互版数据流图
│   └── buffer_flow.svg              # 双主题矢量版（README 内嵌）
└── output/
    └── viz_buffer.png               # observe：buffer 状态图
```

## 7. 深入要点

**Q：为什么底层一次只给 4 字节这么小？**
教学缩放。真实的 `read(2)` 给的是"最多你要求的字节数"，但内核缓冲区、
TLS record、UDP 报文边界都可能让单次返回变短——量级不同，形状相同。

**Q：v2 的 buf4 为什么最多只装 3 字节？**
因为 read4 一次最多 4B，请求至少要消费 1B——最坏残留是 3。库存上限由
"批发粒度 - 最小零售量"决定，与总数据量无关：**内存 O(1)**。

**Q：这跟 asyncio 的流式协议解析有什么关系？**
完全同构：`asyncio` 的 `StreamReader.readexactly(n)` 就是用内部 buffer 实现
的"精确读"；协议解析器（如 HTTP 头行）依赖它把 partial read 挡在下面。

**Q：什么时候该直接上 v2，什么时候 v1 够用？**
"读一次就不用了"（读整个文件、读定长头部之后重开）v1 够；"同一数据源上
多次变长读取"必须 v2——否则每次都丢尾巴。判断标准只有一条：**数据源能
不能 seek 回去**。

## 8. 总结

read4 家族把"接口比需求小"这件尴尬事变成了三个可验证的模式：贪心截断、
库存续读、缓存偷看。**partial read 是流世界的地心引力——要么建库存，
要么被它绊倒。**

下一篇 [12_mmap](../12_mmap/README.md)：换一种 I/O 姿势——不去"读"文件，
让文件直接出现在地址空间里：mmap 与页缓存。
