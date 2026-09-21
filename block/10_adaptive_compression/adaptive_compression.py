"""
压缩感知自适应策略 — Compression-Aware Adaptive Strategy

项目 10：压缩是 CPU 换 IO 的买卖——压得狠省磁盘字节但烧 CPU，
压得轻省 CPU 但写盘多。本项目实现 AdaptiveCompressor：
每周期采样 (CPU 利用率, IO 压力)，决策压缩档位
  level: 0=none(不压缩) 1=LZ4 2=ZSTD-1 3=ZSTD-19
带 ±1 档迟滞（避免档位抖动），并仿真 6 段负载场景验证策略。

各档位参数来自项目 9 实测（JSON 日志）：压缩率与 CPU 开销。

用法: python3 adaptive_compression.py   # 60 周期仿真，打印逐周期档位与统计
"""

import random

import numpy as np

# 档位参数（项目 9 实测，JSON 日志场景）
LEVELS = [
    {'name': 'none', 'ratio': 1.00, 'cpu': 0.00},
    {'name': 'LZ4', 'ratio': 4.03, 'cpu': 0.05},
    {'name': 'ZSTD-1', 'ratio': 6.65, 'cpu': 0.12},
    {'name': 'ZSTD-19', 'ratio': 9.55, 'cpu': 0.45},
]
N_LEVEL = len(LEVELS)

CPU_HIGH = 0.80   # CPU 紧张：顶不住再压一个档位
IO_HIGH = 0.70    # IO 瓶颈：开始深度压缩
IO_MED = 0.40     # IO 中等：适度压缩


def choose_target(cpu, io):
    """纯策略：不看当前档位，直接给出目标档位。"""
    if cpu > CPU_HIGH:
        return 0              # CPU 最紧张 → 不压
    if io >= IO_HIGH:
        return 3              # IO 瓶颈 → ZSTD-19 拼命省字节
    if io >= IO_MED:
        return 2              # IO 中等 → ZSTD-1
    return 1                  # 平稳 → LZ4 快档


class AdaptiveCompressor:
    """带滞后、可观测状态的自适应压缩器。"""

    def __init__(self):
        self.level = 1        # 初始平稳档
        self.history = []     # 每个周期的 (cpu, io, level)

    def step(self, cpu, io):
        target = choose_target(cpu, io)
        # 迟滞：每周期最多移动 1 档，避免来回抖动
        if target > self.level:
            self.level = min(target, self.level + 1)
        elif target < self.level:
            self.level = max(target, self.level - 1)
        self.history.append((cpu, io, self.level))
        return self.level

    def metrics(self, raw_bytes):
        """按每周期档位累加 CPU 开销与写盘字节。"""
        total_cpu = 0.0
        total_bytes = 0.0
        for cpu, io, lv in self.history:
            total_cpu += cpu + LEVELS[lv]['cpu']
            total_bytes += raw_bytes / LEVELS[lv]['ratio']
        return total_cpu / len(self.history), total_bytes


def simulate(verbose: bool = True):
    """60 周期、6 段负载场景仿真。

    返回 (hist, raw_per_tick, avg_cpu, total_bytes)：
    hist 为 (cpu, io, level) 的 (60, 3) 数组，raw_per_tick 为每周期
    原始字节数，avg_cpu/total_bytes 为含压缩开销的均值与写盘总量；
    verbose=False 时静默（viz.py 复用同一场景重跑）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(10)
    t = np.arange(0, 60)

    # 负载场景：平稳 → CPU 尖峰 → IO 瓶颈 → 平稳 → 轻度压力 → 收尾
    cpu = np.array([0.30] * 60); io = np.array([0.30] * 60)
    cpu[15:25] = 0.90                       # CPU 尖峰
    io[25:35] = 0.85                        # IO 瓶颈
    cpu[35:45] = 0.35; io[35:45] = 0.35     # 回复
    cpu[45:55] = 0.62; io[45:55] = 0.48     # 轻度压力
    cpu += np.array([rng.uniform(-0.04, 0.04) for _ in t])
    io += np.array([rng.uniform(-0.04, 0.04) for _ in t])
    cpu = np.clip(cpu, 0.02, 0.99)
    io = np.clip(io, 0.02, 0.99)

    comp = AdaptiveCompressor()
    for c, i in zip(cpu, io):
        comp.step(c, i)

    hist = np.array(comp.history)           # (cpu, io, level)
    levels = hist[:, 2].astype(int)
    raw_per_tick = 64 * 1024 * 1024         # 每周期 64MB 原始数据
    avg_cpu, total_bytes = comp.metrics(raw_per_tick)

    say("=" * 60)
    say("Adaptive Compression -- Demo Mode")
    say(f"  每周期 64MB 原始数据 × 60 周期\n")
    say(f"  {'周期':<4} {'CPU':>5} {'IO':>5} {'档位':>12}")
    for i, (c, io_, lv) in enumerate(comp.history):
        say(f"  {i:<4} {c:>5.2f} {io_:>5.2f} {LEVELS[lv]['name']:>12}")

    say(f"\n  平均 CPU 开销(含压缩)：{avg_cpu:.2f}")
    say(f"  写盘总量：{total_bytes / 1024 / 1024:.0f}MB"
        f"（{1 - total_bytes / (raw_per_tick * 60):.1%} 节省）")
    say(f"  档位分布：")
    for lv in range(N_LEVEL):
        say(f"    {LEVELS[lv]['name']:<9} {(levels == lv).sum():>3} 周期")

    return hist, raw_per_tick, avg_cpu, total_bytes


if __name__ == "__main__":
    simulate()
