# 29 · I/O 追踪：让文件操作现出原形

> "这个程序到底在动哪些文件？"——性能分析、安全审计、容量归因都从这一问
> 开始。strace/fs_usage 能追真系统调用，但 macOS 的 SIP 把门、Linux 需要
> root。Python 3.8+ 的 **sys.addaudithook** 提供了语言级的等价观测点：
> 零特权、跨平台、可编程。本实验追踪一段演示负载的全部 open 事件，
> 聚成「文件 × 操作」矩阵并上色成图。

## 1. 为什么需要它

I/O 行为是程序的指纹：配置文件读几次、日志写多少、临时文件用完删没删——
这些决定了缓存友好性与磁盘寿命。可惜多数程序的 I/O 行为是**不可见的**：
库层层封装，调用点散落各处。追踪工具把不可见变成矩阵——热力图上一格
深红，就是"这个文件被读了 5 次"的现场。

追踪的三要素在本实验全部落实为断言：**全捕获**（17 次一个不少）、
**准分类**（读/写/追加各归其位）、**可对账**（矩阵与原始事件逐格相等）。

## 2. 总览：核心机制一图看懂

![追踪管线](images/trace_pipeline.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/29_io_trace/images/trace_pipeline.html)
> （或本地打开 [`images/trace_pipeline.html`](images/trace_pipeline.html)）。

看图方法：负载的每次 open 都触发 audit hook（安全关卡，无法绕过）；
hook 按 `(文件名, 操作)` 计数聚合进 Counter；最终矩阵上色——深色格 =
高频热点，一眼锁定"谁在读谁、谁在狂写"。

一句话心智模型：**audit hook 是 Python 世界的 strace——事件流进来，
矩阵出去。**

## 3. 快速开始

```bash
./io_trace.sh              # 一条龙：apply(追踪) -> observe(出图) -> verify(断言) -> clean
./io_trace.sh verify       # 只跑断言：全捕获 / 准分类 / 可对账
```

apply 的真实输出（三个文件、不同读写配比的负载）：

```
[捕获] 共 17 次 open 事件（audit hook 实时观测）

file                     append   read  write
trace_demo_a.log         0      5      1
trace_demo_b.log         2      3      1
trace_demo_c.dat         4      0      1

[SAVED] 矩阵数据 -> output/trace_matrix.txt
[OK] audit hook = Python 世界的 strace：零特权、跨平台、可编程
```

verify 步骤的真实输出：

```
[PASS] 全量捕获: 17 次 open 全部进入计数（3 初始写 + 14 演示操作）
[PASS] 配比正确: a=5读 / b=3读+2追加 / c=4追加，与负载脚本一一对应
[PASS] 视图一致: 矩阵逐格等于原始事件计数——聚合无丢失
[PASS] 范围过滤: 矩阵只含演示负载的文件，无噪声路径
4/4 断言通过 —— 追踪的三要素：全捕获、准分类、可对账
```

observe 产出图（`output/viz_trace.png`）：文件 × 操作热力图，数字即
open 调用次数——a.log 一列深绿（读为主），c.dat 一行橙红（追加为主）。

## 4. 核心概念

### audit hook：语言级系统调用观测点

`sys.addaudithook` 注册的回调在预置事件（open、os.read、socket.connect、
exec……）发生时同步触发，**代码无法绕过也无法卸载**（设计如此，防恶意
掩盖）。本实验只订阅 `open` 事件，从 mode 参数分类 read/write/append。

### 聚合：从事件流到矩阵

原始事件流（17 条）按 `(basename, op)` 分桶进 Counter，再透视成矩阵。
**原始流留证、矩阵做呈现**——两层视图必须逐格对得上（verify 第 3 条），
这是所有可观测系统的可信度底线。

### 范围过滤：只看该看的

hook 会看见进程里所有 open（包括 Python 解释器自己的），用路径前缀过滤
目标文件。过滤器写宽了全是噪声，写窄了漏掉真凶——范围即语义。

易错点：追加模式（`open(path, "a")`）的 mode 串是 `a`，不是 `rw`——
分类逻辑要按真实的 mode 字符串建表，而不是想当然。

## 5. 关键代码

```python
def start(self):
    def hook(event, args):
        if event == "open":                    # 只订阅 open 事件
            path, mode, flags = args
            path = str(path)
            if "trace_demo" in path:           # 范围过滤
                op = {"r": "read", "w": "write",
                      "a": "append"}.get(str(mode), str(mode))
                self.events[(os.path.basename(path), op)] += 1
    sys.addaudithook(hook)                     # 注册后不可卸载
```

坑清单：

- audit hook **无法移除**是特性——但它会轻微拖慢所有系统调用，生产进程
  只在诊断期挂载；
- `open` 事件也覆盖 `os.open` 与 `pathlib`——统一观测点的好处：换个 API
  追踪不丢事件；
- 追踪代码自己也会 open（写结果文件）——要么先 stop 再落盘，要么把输出
  路径也纳入过滤（本实验选择后者并断言无噪声）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── io_trace.sh                        # 主演示脚本：apply/observe/verify/clean
├── io_trace.py                        # 核心：IOTracer + 负载 + 矩阵透视
├── viz.py                             # 独立可视化：文件 x 操作热力图
├── images/
│   ├── trace_pipeline.dataflow.json   # 图源（Typed JSON IR）
│   ├── trace_pipeline.html            # 交互版数据流图
│   └── trace_pipeline.svg             # 双主题矢量版（README 内嵌）
└── output/
    ├── trace_matrix.txt               # apply：矩阵原始数据
    └── viz_trace.png                  # observe：热力图
```

## 7. 深入要点

**Q：audit hook 与 strace 各适合什么场景？**
strace 看全系统真系统调用（含其他进程、C 扩展的调用），特权要求高；
audit hook 只看 Python 层、零特权、能直接关联到业务对象。跨语言程序
用 strace 定位，Python 服务用 audit hook 归因——两层互补。

**Q：为什么 open 事件就能代表 I/O 行为？**
open 是每次文件交互的必经之路且自带意图（mode）。read/write 的次数
可以从 fd 生命周期推导——但若要精确字节数，订阅更多事件（如
`os.read`）即可，框架不变。

**Q：矩阵还能往哪些维度展开？**
时间（何时读的）、时延（每次多久）、字节量（读写多少）——维度越多
热力图越接近"全息照片"。生产级方案是 eBPF + 火焰图；思路同为
"事件 → 聚合 → 可视"。

**Q：安全审计怎么用同一套机制？**
把过滤器换成"敏感路径"（/etc、密钥目录），把动作换成告警——
audit hook 就从性能工具变成防泄漏探针。PEP 578 的立项动机正是它。

**Q：热力图为什么用文件 x 操作，而不是时间 x 操作？**
维度选择取决于要回答的问题：性能归因看"谁被折腾"，容量归因看"何时
被折腾"。同一份事件流，换个透视就是另一张图——保留原始流是关键。

## 8. 总结

本实验把"程序的 I/O 性格"变成了可对账的矩阵：**全捕获、准分类、双视图
一致**。追踪不是装监控，是给自己装后视镜。

下一篇 [30_io_bench](../30_io_bench/README.md)：真盘实测——顺序与随机、
块大小矩阵、IOPS 与延迟百分位，mini-store 01 的 Python 姊妹篇。
