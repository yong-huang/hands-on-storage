"""
NAND 芯片模拟器 · 独立可视化 — 复用演示剧本的芯片状态出图

产出（output/）:
- nand_simulator.png  三原语时延不对称（对数轴）+ 万次负载的次数/耗时占比对比

用法: python3 viz.py   （或 ./nand_simulator.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from nand_simulator import run_demo, T_READ, T_PROG, T_ERASE, OP_UNITS, OP_LABELS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization(chip):
    stats = chip.stats()
    ops = ["read", "program", "erase"]
    labels = [OP_LABELS[op] for op in ops]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('NAND 芯片模拟器 — 三原语时延不对称与负载时间构成',
                 fontsize=15, fontweight=600)

    # 左图：单次操作时延（对数轴），1 : 10 : 100
    units = [OP_UNITS[op] for op in ops]
    colors = ['#2e7d32', '#ef6c00', '#c62828']
    bars = ax1.bar(labels, units, color=colors, width=0.55)
    ax1.set_yscale('log')
    ax1.set_ylim(0.5, 300)
    for b, v in zip(bars, units):
        ax1.text(b.get_x() + b.get_width() / 2, v * 1.15, f'{v}×',
                 ha='center', fontsize=12, fontweight=600)
    ax1.set_title('单次操作时延（模型时间单位，对数轴）', fontsize=11, fontweight=600)
    ax1.set_ylabel('时延（相对单位）', fontsize=9)
    ax1.grid(axis='y', alpha=0.3, which='both')
    ax1.text(0.02, 0.96, '读 : 编程 : 擦除 ≈ 1 : 10 : 100\n擦除比读贵两个数量级',
             transform=ax1.transAxes, ha='left', va='top', fontsize=9, color='#555')

    # 右图：万次负载的次数占比 vs 耗时占比（擦除的反差是重点）
    op_share = [stats['counts'][op] / stats['total_ops'] for op in ops]
    time_share = [stats['time_share'][op] for op in ops]
    x = np.arange(3)
    width = 0.36
    b1 = ax2.bar(x - width / 2, op_share, width, color='#5c8ac5', label='操作次数占比')
    b2 = ax2.bar(x + width / 2, time_share, width, color='#c75454', label='耗时占比')
    for bars in (b1, b2):
        for b in bars:
            ax2.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.015,
                     f'{b.get_height():.0%}', ha='center', fontsize=9)
    ax2.set_title(f"混合负载 {stats['total_ops']:,} 次：次数占比 vs 耗时占比",
                  fontsize=11, fontweight=600)
    ax2.set_xticks(x, labels)
    ax2.set_ylim(0, 0.85)
    ax2.set_ylabel('占比', fontsize=9)
    ax2.legend(fontsize=9)
    ax2.grid(axis='y', alpha=0.3)
    ax2.text(0.02, 0.96, '擦除次数最少（5%）却吃掉最多时间——\n"少擦除"是 SSD 一切机制的出发点',
             transform=ax2.transAxes, ha='left', va='top', fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'nand_simulator.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    chip = run_demo(verbose=False)
    out = generate_visualization(chip)
    print(f"图已写入: {out}")
