# 29 · I/O 追踪：让文件操作现出原形

> "这个程序到底在动哪些文件？"——性能分析、安全审计、容量归因都从这一问
> 开始。strace（Linux 的系统调用追踪工具）能追真系统调用，但 macOS 的
> SIP（系统完整性保护）拦在门外、Linux 需要 root（管理员权限）；Python
> 3.8+ 的 sys.addaudithook（语言级审计钩子）提供了等价观测点：零特权、
> 跨平台、可编程。本实验追踪一段
> 演示负载的全部 open（打开文件）事件，聚成「文件 × 操作」矩阵并上色
> 成图——读完你将掌握"全捕获、准分类、可对账"的追踪三要素。

## Background

要回答"程序在动哪些文件"，传统做法是在操作系统层面挂追踪工具：Linux 用
strace（逐条打印进程发起的系统调用——程序请求内核代劳的操作——的
工具），macOS 用 fs_usage（苹果自带的文件系统访问追踪工具）。

痛点有两层。第一层是特权门槛：macOS 的 SIP（System Integrity
Protection，系统完整性保护）阻止普通权限进程追踪系统调用，Linux 的
strace 需要 root；第二层是不可见：库层层封装，调用点散落各处，多数程序
的 I/O 行为对使用者是黑盒。

而 I/O 行为值得看清：配置文件读几次、日志写多少、临时文件用完删没删——
这些决定缓存友好性与磁盘寿命。PEP 578（Python 审计钩子提案）在 3.8
落地 sys.addaudithook：解释器在预置事件发生时同步调用回调，应用代码
无法绕过——语言级观测点由此出现。

## What

**定义**：I/O 追踪是一类观测技术——记录程序的每一次文件打开操作（动了
哪个文件、以什么模式），聚合成可对账的统计视图。本实验的追踪器 =
audit hook 捕获 + Counter（collections.Counter，按键累加计数的字典
子类）聚合 + 热力图（用颜色深浅表示数值大小的矩阵图）。

可以把 audit hook 想象成 Python 世界的 strace——事件流进来，矩阵出去。
但和 strace 不同的是：它只观测本 Python 进程、零特权，看不见其他进程
与 C 扩展（用 C 语言编译的 Python 扩展模块）的直接调用——两层互补，
不是替代。

一句话心智模型：**audit hook 是语言级观测点——每次 open 都触发回调，
事件按 (文件名, 操作) 计数，透视成矩阵。**

![追踪管线](images/trace_pipeline.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/29_io_trace/images/trace_pipeline.html)
> （或本地打开 [`images/trace_pipeline.html`](images/trace_pipeline.html)）。

看图方法：负载的每次 open 都触发 audit hook（安全关卡，无法绕过）；
hook 按 `(文件名, 操作)` 计数聚合进 Counter；最终矩阵上色——深色格 =
高频热点，一眼锁定"谁在读谁、谁在狂写"。

## When to Use

三个"在做什么事时"的场景：

- **性能归因**：程序变慢或盘很忙时，热力图直接指出"谁在读谁、谁在
  狂写"，不用在代码里到处插日志再猜
- **安全审计**：把过滤器换成敏感路径（/etc、密钥目录），把动作换成
  告警，audit hook 就从性能工具变成防泄漏探针——PEP 578 的立项动机
  正是它
- **容量归因**：临时文件用完删没删、日志涨多快，矩阵一格一个答案

何时不适用：要追 C 扩展、其他进程或全系统行为，audit hook 看不见，
应使用 strace 或 eBPF（Linux 内核的可编程观测框架）；一次性的小脚本，
直接读代码更快。

同类追踪方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| audit hook | 只看本 Python 进程，零特权、可编程 | Python 服务的归因与审计 |
| strace | 全系统真系统调用，含其他进程与 C 扩展 | 特权可用时的跨语言定位 |
| fs_usage | macOS 自带，面向文件系统事件 | macOS 上快速人工排查 |
| eBPF + 火焰图（调用栈堆叠图） | 内核级、生产级开销可控 | 大规模线上持续观测 |

## Quick Start

前置：Python ≥ 3.12，依赖在 filesystem/ 目录执行
`bash scripts/load_resources.sh` 一次性装好。audit hook 自 Python 3.8
起可用（PEP 578）。

```bash
./io_trace.sh              # 一条龙：apply(追踪) -> observe(出图) -> verify(断言) -> clean
./io_trace.sh verify       # 只跑断言：全捕获 / 准分类 / 可对账
```

脚本四个阶段：

| 阶段 | 在做什么 |
|:---|:---|
| apply | 挂载 audit hook，重演三文件负载，聚成矩阵 |
| observe | 出「文件 × 操作」热力图 |
| verify | 断言（用程序自动检查性质是否成立）全捕获、准分类、可对账 |
| clean | 清理运行产物 |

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

诚实预期：追踪有代价——audit hook 挂载后会轻微拖慢进程里的每一次系统
调用，且注册后无法移除；生产进程只在诊断期挂载，跑完即弃。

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

## How It Works

追踪管线三步：捕获（hook 回调）→ 聚合（Counter 分桶）→ 透视（矩阵）。
本节按这条链走一遍代码。

### 捕获：hook 回调里的三道工序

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

为什么这样写：hook 按 event 字符串分发，本实验只订阅 `open` 事件；
`open` 事件统一覆盖内建的 open、os.open 与 pathlib（Python 面向对象的
路径库）——换 API 不丢事件。mode 是打开模式字符串（r 读 / w 写 /
a 追加），分类按它的真实值查表。

`sys.addaudithook` 注册的回调无法卸载、应用代码无法绕过（设计如此，
防恶意掩盖），所以挂载点要放在诊断开始处。

mode 分类按真实 mode 字符串查表："a" 就是追加。想当然把 "a" 当 "rw"
是最容易踩的分类坑，现象与解法见下节踩坑清单。

### 聚合与透视：两层视图必须逐格相等

原始事件流（17 条）按 `(basename, op)` 分桶进 Counter——basename 是
路径最后一段的文件名；再透视（把明细按两个维度重排成行列汇总表）成
矩阵。原始流留证、矩阵做呈现，verify 第 3 条断言两层逐格相等——聚合
一旦丢事件，图就不再反映真实行为。

你在 Quick Start 看到的 `trace_demo_a.log  0  5  1` 就来自这里：5 次
read 是负载脚本对 a.log 的 5 次读，被 hook 逐条记下后按格累加。

### 范围过滤：只看该看的

hook 会看见进程里所有 open——包括 Python 解释器自己的。用路径前缀
过滤目标文件：过滤器写宽了全是噪声，写窄了漏掉真正的目标文件——
范围即语义。

追踪代码自己也要 open（写结果文件）。本实验把输出路径一并纳入过滤，
并让 verify 第 4 条断言矩阵无噪声路径。

### 三要素落实为断言

verify 的断言分别守住：全捕获（17 次 = 3 次初始写 + 14 次演示操作，
一个不少）、准分类（读/写/追加各归其位）、可对账（矩阵与原始事件
逐格相等）、范围过滤（无噪声路径）。断言通过，矩阵才可信。

## Pitfalls & Q&A

踩坑清单：

- **追踪代码自己也产生 open**：现象是矩阵混进输出文件这一行；原因是
  hook 看见进程里所有 open；解法是先停止追踪再落盘，或像本实验那样
  把输出路径纳入过滤
- **追加被记成读写**：现象是 append 列全为零、write 列虚高；原因是
  按想象把 mode "a" 当成 "rw"；解法是按真实 mode 字符串查表分类
- **挂了 hook 摘不掉**：现象是诊断结束后进程整体变慢；原因是 audit
  hook 无法移除且拖慢每次系统调用；解法是只在诊断期挂载，跑完弃进程

深入问答：

**Q：为什么 open 事件就能代表 I/O 行为？**
open 是每次文件交互的必经之路，且自带意图（mode 决定读/写/追加）。
读写次数可以从 fd（file descriptor，文件描述符——进程持有已打开文件
的编号）生命周期推导；要精确到字节数，订阅 os.read 等事件即可，框架不变。

**Q：矩阵还能往哪些维度展开？**
时间（何时读）、时延（每次多久）、字节量（读写多少）——维度越多，越接近完整的 I/O 画像。
维度选择取决于要回答的问题：性能归因看"谁被折腾"，容量归因看"何时被折腾"。
同一份事件流，换个透视就是另一张图——保留原始流是关键。

**Q：热力图之外，生产级方案长什么样？**
eBPF + 火焰图（把调用栈堆叠成条、宽度即耗时的图）是线上大盘的标准配置，
思路同为"事件 → 聚合 → 可视"；audit hook 的优势在零特权与可编程，适合单进程深挖。
时延实测见 [30_io_bench](../30_io_bench/README.md)。
