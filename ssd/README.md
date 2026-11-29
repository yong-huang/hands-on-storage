# ssd：SSD 主控 35 实验系列（进行中）

> 用 35 个可真实跑通的实验把 SSD 拆开：从 NAND 介质三原语搭到 FTL、垃圾
> 回收、磨损均衡、SLC 缓存与掉电一致性，串成 mini-SSD 整机，再延伸到
> 芯片面（NVMe 协议、裸机固件、RTL 仿真）。每个实验带断言验收与交互
> 架构图，全部在沙箱内运行、不碰真实磁盘。

## Background

学存储通常停在块设备这层黑盒：文件系统、数据库都构建在"按块覆写"的
抽象上，但 SSD 的真实行为——写放大、越用越慢、缓存用完掉速——在这层
抽象里找不到解释，根因全在介质与主控固件里。

生产源码（Linux 驱动、NVMe 协议栈、厂商固件）动辄几万行，论文又默认
你已掌握 page/block/erase 词汇。本系列补的就是中间这截台阶：每个实验
几十到两百五十行代码实现一层机制，配演示脚本、真机断言与交互架构图。

## What

七个阶段、35 个实验，编号即建议顺序（完整规划与验收标准见
[`docs/ssd.md`](../docs/ssd.md)）：

| # | 实验 | 一句话目标 |
|---|------|-----------|
| 1 | ✅ [NAND 芯片模拟器](01_nand_simulator/README.md) | 擦除先行，一切 SSD 机制的源头 |
| 2 | ✅ [擦写寿命与 P/E 循环计数](02_pe_cycles/README.md) | 磨损是擦出来的 |
| 3 | ✅ [擦除先行的代价](03_erase_cost/README.md) | 为什么必须有 FTL |
| 4 | ✅ [介质级负载画像](04_load_profile/README.md) | 随机写是唯一短板 |
| 5 | ✅ [页级映射 FTL v1](05_ftl_v1/README.md) | 追加写 + 查表直达 |
| 6 | ✅ [映射表内存账本](06_map_memory/README.md) | 页级映射的 DRAM 账单 |
| 7 | ✅ [垃圾回收 v1](07_gc_v1/README.md) | 贪心挑最脏的块 |
| 8 | ✅ [垃圾回收 v2](08_gc_v2/README.md) | 教科书优势的复现失败（负结果对照） |
| 9 | ✅ [写放大 WAF 计量](09_waf_meter/README.md) | 你写 1 页，介质写了 3.56 页 |
| 10 | 超配 OP 与 GC 压力 | OP 越大 WAF 越低 |
| 11 | 动态磨损均衡 | 日志结构的天然均衡 |
| 12 | 静态磨损均衡 | 冷数据搬移收敛方差 |
| 13 | Trim/UNMAP 与 GC 联动 | discard 让 GC 少搬一半 |
| 14 | 坏块管理与重映射 | 坏块表与替换块池 |
| 15 | FTL 写缓冲 | 写合并省下 40% 编程 |
| 16 | SLC 缓存与降速落盘 | "缓存用完变慢"复现 |
| 17 | 通道与平面并行 | 多 die 条带化近线性扩展 |
| 18 | 出厂态 vs 稳态 | "越用越慢"成因分解 |
| 19 | ECC 纠错与误码率 | 位级纠错与 UBER |
| 20 | 读干扰与数据保持 | 阈值触发与刷新搬移 |
| 21 | FTL 元数据掉电一致性 | 映射表日志与 commit 点 |
| 22 | 掉电矩阵压测 | 50 次 kill -9 零丢失 |
| 23 | NVMe 队列对模拟 | SQ/CQ 与门铃协议 |
| 24 | ⛓️ mini-SSD 整机 v1 | 全组件串联 + 一键报表 |
| 25 | 🏁 综合验收与失效演习 | 出厂→稳态→掉电矩阵一条龙 |
| 26 | 真机只读对照观察 | 模拟参数 vs 本机真盘 |
| 27 | NVMe 协议命令流追踪 | opcode 实测对照规范 |
| 28 | Linux NVMe 驱动源码精读 | host 侧导读地图 |
| 29 | NVMeVirt 虚拟设备实战 | 真实 host 栈打模拟设备端 |
| 30 | QEMU RISC-V 裸机固件入门 | 无 OS 的 C：UART/中断 |
| 31 | mini-FTL 裸机移植 | FTL 固件真机化 |
| 32 | MQSim 研究级仿真器对照 | Sim2Sim 趋势对齐 |
| 33 | NAND 通道控制器 RTL 微实现 | Verilog FSM + Verilator |
| 34 | 开源 NVMe 核精读与局部仿真 | 工业核的 RTL 全路径 |
| 35 | FPGA 主控原型真板调研与决策 | 买不买的四维决策 |

每个实验目录自包含五件：六段式 README、主脚本 `xxx.sh`（apply →
observe → verify → clean）、核心实现、`images/` 交互架构图三件套、
`output/` 运行产物。

## When to Use

- **从零学 SSD**：按编号顺序读；01-04 介质地基，05-09 FTL 与 GC 核心，
  10-14 空间与磨损管理，15-18 缓存与稳态，19-22 可靠性与掉电，
  23-26 整机交付，27-35 芯片面扩展
- **查具体机制**：写放大、OP、Trim、SLC 缓存这类术语都有独立实验，
  每篇 When to Use 节可直接定位
- **姊妹系列衔接**：块层黑盒视角见 [block](../block/README.md)；
  eMMC（管理型 NAND 的嵌入式形态）规划见 [`docs/emmc.md`](../docs/emmc.md)

何时不适用：找生产级可部署固件——本系列是教学实现；凡时延、带宽数字
均来自比例模型而非真盘测量，各篇 README 写明诚实边界。

## Quick Start

前置：Python ≥ 3.12 + [uv](https://docs.astral.sh/uv/)；依赖仅
matplotlib / numpy，`uv.lock` 锁定版本。芯片面实验（27-35）另需
QEMU / Verilator / Linux VM，用到时见各篇 README。

```bash
# 环境检查 + 依赖安装（创建 .venv）
bash scripts/load_resources.sh

# 跑单个实验（一条龙：apply -> observe -> verify -> clean）
cd 01_nand_simulator && ./nand_simulator.sh
```

verify 步骤打印断言结果（每篇 4~6 条），全部 `[PASS]` 即实验通过；
产物图写入各实验的 `output/`。macOS/Linux 均可，无 Docker、无 root、
不碰真实磁盘。

## How It Works

四个阶段闭环（与全仓库方法一致）：

- **apply**：运行演示剧本，重演机制的关键行为，打印带数字的中文报告
- **observe**：独立可视化脚本（`viz.py`）把内部状态画成图
- **verify**：断言验收——用不变量（守恒、比例、单调性、异常拦截）
  裁决机制是否真的按声明工作
- **clean**：清理缓存，`output/` 保留供 README 引用

README 统一六段式，架构图为"图源 JSON + 交互 HTML + 双主题 SVG"
三件套。本系列的诚实边界：所有时延按 1 : 10 : 100 比例模型记账
（真实 NAND 约为 50µs / 300µs / 3ms 量级）；介质为内存中的稀疏字典
而非真实芯片；真机观测仅限只读命令白名单。

## Pitfalls & Q&A

- **`uv: command not found`**：uv 通常装在 `~/.local/bin`，不在 PATH 时
  用 `~/.local/bin/uv`，或先安装：
  `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **脚本要在系列根装依赖、实验目录里跑**：`bash scripts/load_resources.sh`
  在 ssd/ 下执行；`./xxx.sh` 在各实验目录下执行
- **规划中实验以 [`docs/ssd.md`](../docs/ssd.md) 为准**：02 号起的实验
  尚未交付，清单中的验收标准与编号在实现时可能微调
- **模型数字不是真盘数字**：本系列的时延/带宽来自比例模型，用于理解
  机制与量级，不用于性能结论；涉及真机的 26 号实验只读、不写盘
