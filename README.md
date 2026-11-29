# hands-on-storage

> 用"每篇都能真实跑通"的方式学存储：四条系列、120+ 个递进实验，从块设备
> 一路搭到 S3 兼容的分布式对象存储，再拆开 SSD 看介质与主控。读完你可以
> 独立看懂一种存储系统的设计文档，并动手复现它的核心机制。

## Background

学存储系统通常有两条路：读教材（抽象、正确、但摸不着）和读生产源码
（LevelDB、Ceph、etcd——真实但一上手就是几万行）。两条路之间缺一截
台阶：一个足够小、能单人在 MacBook 上跑通、又足够真、概念与生产系统
一一对应的中间层。

本仓库就是这截台阶：每个实验用几十到三百行代码实现一个完整的存储
机制，配演示脚本、真实输出、断言验收与交互架构图。全部实验在本仓库
开发过程中真实运行过，README 里的输出都是真机粘贴而非编造。

## What

递进的系列，共享同一套实验形态：

| 目录 | 主题 | 规模 |
|------|------|------|
| [`block/`](block/README.md) | 块存储：块设备 → 压缩 → 去重 → 快照 → 复制/EC → 自愈整机 | 30 实验（Python） |
| [`filesystem/`](filesystem/README.md) | 文件系统：VFS → MinFS 整机 → 分布式 → Raft/Paxos → 终极串联 | 31 实验（Python） |
| [`mini-store/`](mini-store/README.md) | 分布式对象存储：S3 兼容，Raft 元数据，副本/EC，自愈 | 30 实验（Go） |
| [`ssd/`](ssd/README.md) | SSD 主控：NAND 介质 → FTL/GC → 缓存/掉电 → mini-SSD 整机 → 芯片面 | 35 实验（Python/C/Verilog，进行中） |

每个实验目录自包含五件东西：六段式 `README.md` 教程、`xxx.sh` 主脚本
（apply → observe → verify → clean 一条龙）、核心实现代码、`images/`
交互架构图三件套（JSON 图源 + 交互 HTML + 双主题 SVG）、`output/`
运行产物。

### 学习清单全景（docs/）

每条系列对应一份可勾选的学习清单（周计划、里程碑与每个项目的开始
提示词），按领域分两层：

| 清单 | 领域分层 | 规模 |
|:---|:---|:---|
| [`block.md`](docs/block.md) | 存储系统软件层：块设备 | 30 项 |
| [`filesystem.md`](docs/filesystem.md) | 存储系统软件层：文件系统 | 31 项 |
| [`distributed.md`](docs/distributed.md) | 存储系统软件层：KV/LSM/B+Tree 存储引擎 | 30 项 |
| [`backup.md`](docs/backup.md) | 存储系统软件层：备份与灾备 | 27 项 |
| [`ssd.md`](docs/ssd.md) | 设备固件层：SSD 主控（介质/FTL/芯片面） | 35 项 |
| [`emmc.md`](docs/emmc.md) | 设备固件层：eMMC 嵌入式存储 | 15 项 |
| [`testing.md`](docs/testing.md) | 测试工程层：存储测试（横跨两层，被测对象取自各系列） | 29 项 |

block/filesystem 两份已随系列全部交付，distributed/backup/ssd/emmc/
testing 为进行中的规划线（进度见各清单总进度表）。

分层口径：存储系统软件层在芯片边界以上；设备固件层对应主控固件与
总线协议，即存储 IC 领域的软件面；半导体器件层（颗粒物理、工艺、
流片）不在本仓库范围。测试工程层横跨芯片边界两侧，只测不造。

## When to Use

- **从零学存储**：按 block → filesystem → mini-store 的顺序读，块设备
  是一切的地基，去重/快照/容错是现代存储的标配层；想拆开黑盒看介质
  与主控，接 [ssd](ssd/README.md) 系列
- **查某个具体机制**：每篇 README 的 When to Use 节与系列总目录的
  实验表格可以直接定位（比如"一致性哈希"同时在 block/29 与
  filesystem/14 出现，一个讲原理一个讲工程版）
- **技术分享/温习前快速过点**：每篇的 Pitfalls & Q&A 收录了该机制最容易
  翻车的地方，比重读论文快得多

何时不适用：找生产级可部署代码——本仓库是教学实现，诚实边界（哪些
数字来自模型而非真盘、哪些是逻辑时钟仿真）都在各篇 README 里写明。

## Quick Start

前置：Python ≥ 3.12 + [uv](https://docs.astral.sh/uv/)（block/filesystem/ssd
系列）、Go ≥ 1.2x（mini-store，见其 README）。macOS/Linux 均可，无
Docker、无 root。

```bash
# 安装某系列的 Python 依赖（在该系列目录下）
cd block && bash scripts/load_resources.sh

# 跑第一个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_block_device && ./block_device.sh

# 依次跑完整条主线
for d in 0*/ 1*/ 2*/ 3*/; do (cd "$d" && ./*.sh); done
```

verify 步骤会打印断言结果（每篇 4~6 条），全部 `[PASS]` 即实验通过；
产物图写入各实验的 `output/`，README 直接引用。

## How It Works

每个实验遵循同一套方法论，四步闭环：

- **apply**：运行演示剧本，重演该机制的关键行为（建快照、注入故障、
  触发淘汰……），打印带数字的中文报告
- **observe**：独立可视化脚本把内部状态画成图，产出 `output/*.png`
- **verify**：断言验收——用不变量（守恒、逐字一致、单调性）裁决机制
  是否真的按声明工作，而不是靠肉眼
- **clean**：清理缓存，不留残留

架构图是"图源 JSON + 交互 HTML + 双主题 SVG"三件套：README 内嵌
SVG，每张图下方有在线/本地两个交互版入口。

README 统一为六段式（Background / What / When to Use / Quick Start /
How It Works / Pitfalls & Q&A），真实输出块与脚本实际打印逐字一致。

## Pitfalls & Q&A

- **`uv: command not found`**：uv 通常装在 `~/.local/bin`，不在 PATH 时
  用 `~/.local/bin/uv` 或先 `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **脚本必须在实验目录里跑**：`./xxx.sh` 内部已 `cd` 到自身目录，但
  `bash scripts/load_resources.sh` 要在系列根目录执行
- **性能数字每次不同**：涉及真实测量（零拷贝、真盘基准、mmap）的实验，
  吞吐/CPU 数字随机器浮动，README 标注了哪些结论稳定、哪些会变；
  verify 断言只用确定性不变量，永远可复现
- **交互图打不开**：在线版依赖 GitHub Pages（master/root）；离线环境用
  每张图下方标注的本地相对路径，浏览器直接打开 `images/*.html`
