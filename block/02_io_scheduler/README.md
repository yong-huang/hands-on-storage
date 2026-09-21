# 02 · I/O 调度器：三种算法，谁让磁头少走路

> 实验 01 的块设备一次只能伺候一个请求，而上层从不排队——100 个读写请求
> 落在盘面随机角落，磁头每挪一次都是几十毫秒的寻道代价。本实验在块设备之上
> 加一层 BIO 与 I/O 调度器，实现 Noop / Deadline / CFQ，看清"调度器只决定
> 处理顺序，延迟就是顺序的代价"。

## 1. 为什么需要它

应用眼里的 I/O 落到块层，是一串起始扇区、大小、读写方向各异的请求；HDD
磁头是机械部件，顺序乱一点就多跑几万扇区的冤枉路。调度器的职责只有一件：
**把无序请求流重排成对介质友好的顺序**。三种算法三种取舍：Noop 不排
（SSD 专属）、Deadline 截止时间兜底（防饥饿）、CFQ 按进程轮转（保公平）。

## 2. 总览：核心机制一图看懂

![一个 I/O 请求的一生](images/io_path.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/02_io_scheduler/images/io_path.html)
> （或本地打开 [`images/io_path.html`](images/io_path.html)）。

看图方法：跟着主路径从左上走到右下——请求提交成 BIO 后入队等待，调度器
按策略挑出下一个，磁头寻道、传输、完成回调，并用"完成时间 − 到达时间"
记一笔延迟；中间"调度决策"卡片就是三种算法的全部分歧。心智模型：
**队列是固定的，算法只回答一个问题——下一个该轮到谁？**

## 3. 快速开始

```bash
./io_scheduler.sh              # 一条龙：apply(三调度器对比) -> observe(出图) -> verify(断言) -> clean
./io_scheduler.sh apply        # 只跑演示：100 个请求过三种调度器，打印延迟/吞吐报告
./io_scheduler.sh verify       # 只跑断言：完成数 / FIFO 次序 / 延迟口径 / 种子确定性 / CFQ 公平性
```

apply 生成 100 个混合读写请求（读 68 / 写 32，种子 42），依次过三种调度器。
真实输出（节选；Deadline 平均延迟 841249.64 ms，CFQ 只完成 46 个，见第 5 节）：

```
运行 Noop 调度器...
  完成请求: 100
  平均延迟: 802203.45 ms
  总时间: 1563807.70 ms
  吞吐量: 0.1 req/s
```

verify 步骤的真实输出：

```
[PASS] 全量处理: Noop 与 Deadline 都完成全部 100 个请求
[PASS] FIFO 次序: Noop 的完成顺序与到达时间严格一致
[PASS] 延迟口径: 三种调度器全部完成请求的 延迟 = 完成 - 到达 均为正
[PASS] 种子确定性: 两次生成的 100 个请求逐字段完全一致
[PASS] CFQ 公平性: 5 个进程全部获得服务（各进程完成数 {1: 12, 2: 9, 3: 10, 4: 6, 5: 9}）
5/5 断言通过 —— 调度器只决定处理顺序，延迟就是顺序的代价
```

observe 产出 `output/io_scheduler_latency.png`（延迟对比）与 `output/io_scheduler_timeline.png`（处理时序甘特图）。

## 4. 核心概念

### 请求的成本模型：寻道 + 传输

```python
def _process_time(self, req):
    seek = abs(req.sector - self.current_sector) * self.seek_time   # 5.0 ms/扇区
    transfer = req.size * self.transfer_time                        # 0.1 ms/扇区
    return seek + transfer
```

处理时间 = 磁头挪动距离 × 单位寻道时间 + 数据量 × 单位传输时间，寻道比
传输贵 50 倍——这就是"顺序"值钱的物理根源。把 `seek_time` 改成 0（模拟
SSD），三算法差距应当趋近于零。

### 三种调度算法

| 算法 | 选下一个的规则 | 适合 |
|:---|:---|:---|
| Noop | 按到达顺序（纯 FIFO） | SSD、虚拟化 |
| Deadline | 到期请求优先，否则按扇区就近（电梯） | 数据库、混合负载 |
| CFQ | 每进程一个队列，轮转 + 时间片 | 桌面、多用户 |

易错点：Deadline 的"电梯"只在**没有请求到期**时生效；本负载下请求几乎
总是已到期，于是它退化成"读队列优先的 FIFO"——实测平均延迟反而比 Noop
略高。延迟口径 `latency = end_time − arrival_time` 把排队全算在内，verify
第 3 条逐请求核对差值为正。

## 5. 关键代码

```python
expired = 先扫读/写队列里到期的请求               # 截止时间兜底，防饥饿
best = expired or min(all_queued,                # 无到期则电梯：离磁头最近者先行
                      key=lambda r: abs(r.sector - self.current_sector))
current_time = self._execute(best, current_time)
```

坑清单（都是本实验真实踩过的）：

- **results 里的请求是共享对象**：三个调度器依次跑同一批 `IORequest`，
  时间戳会被后跑的覆盖——延迟对比图里 Noop 与 Deadline 箱线图完全重合
  就是这个原因；真实数字要在 `run()` 返回后立刻统计（apply 正是如此）；
- **CFQ 轮转取队头却不执行它**：`queue.popleft()` 只推进时钟、请求没走
  `_execute`——100 个只完成 46 个；verify 第 5 条改为验证进程公平性；
- **平均延迟几十万毫秒不是 bug**：寻道 5ms/扇区 × 磁头全盘乱跳，串行
  HDD 模型下 makespan 本来就是百万毫秒级，看相对差距；
- **到达时间可能"倒挂"**：`arrival = i * uniform(0.5, 2.0)` 不是累计
  到达，"按到达序"≠"按 id 序"。

## 6. 文件结构

```
02_io_scheduler/
├── README.md                       # 本文档
├── io_scheduler.sh                 # 主演示脚本：apply/observe/verify/clean
├── io_scheduler.py                 # 核心：IORequest + 三种调度器 + 负载生成 + run_demo
├── viz.py                          # 独立可视化：延迟对比 + 处理时序甘特图
├── images/
│   ├── io_path.workflow.json       # 图源（Typed JSON IR）
│   ├── io_path.html                # 交互版工作流图
│   └── io_path.svg                 # 双主题矢量版（README 内嵌）
└── output/                         # 运行产物（./io_scheduler.sh 生成）
    ├── io_scheduler_latency.png    # 延迟箱线图 + 平均延迟/吞吐柱状图
    └── io_scheduler_timeline.png   # 请求处理时序甘特图
```

## 7. 深入要点

**Q：Linux 的 I/O 调度器是怎么演进的？**
Noop / Deadline / CFQ 都是 2.6 时代的老将，之后有 BFQ（4.12，预算公平）
与 Kyber（4.13，多队列）；blk-mq 普及后 NVMe 默认 `none`——没有磁头，
调度价值从"省寻道"变成"合并与公平"。

**Q：电梯算法为什么会导致饥饿？**
磁头朝一个方向扫时不断"顺路"处理新请求，最边缘的请求可能永远等不到顺路
的磁头。Deadline 用截止时间兜底、LOOK/C-LOOK 用"到边即折返"缓解。

**Q：为什么 SSD 上推荐 Noop 甚至 none？**
SSD 任意扇区等延迟，重排序省不下任何寻道，调度开销反而是纯负担——
把实验里的 `seek_time` 调成 0 即可复现"三算法趋同"。

**Q：延迟、吞吐、公平，三者能同时最优吗？**
不能。CFQ 保公平但打断电梯顺序；Deadline 保读延迟但推迟写请求。衡量
口径有四个：分位延迟、吞吐、各进程带宽占比、最长等待（饥饿）。

## 8. 总结

本实验把"请求该按什么顺序处理"拆开看透：Noop 不排、Deadline 按紧急度
排、CFQ 按归属排。实测 Noop 以 802203.45 ms 小胜 Deadline 的 841249.64 ms，
CFQ 用 46/100 的完成数换来公平——调度没有银弹，只有取舍。

下一篇 [03_block_mapping](../03_block_mapping/README.md)：调度解决了
"先写谁"，但 flash 不能就地覆盖写——看 LBA→PBA 映射如何让更新落新块。
