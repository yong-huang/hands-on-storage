"""
页级映射 FTL v1 · 独立可视化 — 空间账本与写满过程

产出（output/）:
- ftl_v1.png  两块芯片的空间账本（有效/无效/空闲）+ 写满过程曲线

用法: python3 viz.py   （或 ./ftl_v1.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from ftl_v1 import (FtlV1, NandCore, run_workload, fill_to_capacity,
                    PAGES_PER_BLOCK, MAIN_BLOCKS, NUM_LBA, NUM_WRITES, FILL_BLOCKS, FILL_LBA)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization():
    ftl, _ = run_workload()
    fill_ftl = FtlV1(NandCore(FILL_BLOCKS), FILL_LBA)
    prog_curve = []
    i = 0
    while True:
        try:
            fill_ftl.write(i % FILL_LBA, f"fill {i}".encode())
        except RuntimeError:
            break
        prog_curve.append(fill_ftl.programmed)
        i += 1

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('页级映射 FTL v1 — 空间账本与写满边界', fontsize=15,
                 fontweight=600)

    # 左图：两块芯片的空间账本（堆叠柱）
    chips = [f"主芯片\n{MAIN_BLOCKS} 块 × 64 页", f"写满演示芯片\n4 块 × 64 页"]
    main_total = MAIN_BLOCKS * PAGES_PER_BLOCK
    fill_total = FILL_BLOCKS * PAGES_PER_BLOCK
    valid = [len(ftl.map), len(fill_ftl.map)]
    invalid = [len(ftl.invalid), len(fill_ftl.invalid)]
    free = [main_total - sum(v) for v in zip(valid, invalid)]
    x = np.arange(2)
    b1 = ax1.bar(x, valid, 0.5, color='#2e7d32', label='有效页（权威数据）')
    b2 = ax1.bar(x, invalid, 0.5, bottom=valid, color='#ef6c00',
                 label='无效页（垃圾）')
    b3 = ax1.bar(x, free, 0.5, bottom=np.array(valid) + np.array(invalid),
                 color='#c9d4e0', label='空闲页')
    for xi, (v, inv, f) in enumerate(zip(valid, invalid, free)):
        ax1.text(xi, v / 2, f'{v}', ha='center', va='center', color='white',
                 fontsize=10, fontweight=600)
        ax1.text(xi, v + inv / 2, f'{inv}', ha='center', va='center',
                 color='white', fontsize=10, fontweight=600)
        if f > 40:
            ax1.text(xi, v + inv + f / 2, f'{f}', ha='center', va='center',
                     fontsize=10)
    ax1.set_title('千次随机写后的空间账本', fontsize=11, fontweight=600)
    ax1.set_xticks(x, chips, fontsize=9)
    ax1.set_ylabel('物理页数', fontsize=9)
    ax1.set_ylim(0, main_total * 1.08)
    ax1.legend(fontsize=9)
    ax1.grid(axis='y', alpha=0.3)
    ax1.text(0.02, 0.96, '垃圾占比 = 无效 ÷ 编程页；\n垃圾不回收，空闲就是唯一余量',
             transform=ax1.transAxes, va='top', fontsize=9, color='#555')

    # 右图：写满过程曲线（4 块芯片 256 页容量）
    ax2.plot(range(1, len(prog_curve) + 1), prog_curve, color='#5c8ac5',
             linewidth=2.2, label='已编程页数')
    cap = FILL_BLOCKS * PAGES_PER_BLOCK
    ax2.axhline(cap, color='#c62828', linestyle='--', linewidth=1.4)
    ax2.text(len(prog_curve) * 0.55, cap - 18,
             f'容量上限 {cap} 页（4 块 × 64 页）', color='#c62828', fontsize=9)
    ax2.plot([len(prog_curve)], [cap], 'v', color='#c62828', markersize=10)
    ax2.annotate(f'第 {len(prog_curve) + 1} 次写停笔\n可回收陈旧页 {len(fill_ftl.invalid)} 页',
                 xy=(len(prog_curve), cap), xytext=(len(prog_curve) * 0.62, cap * 0.62),
                 fontsize=10, color='#c62828',
                 arrowprops=dict(arrowstyle='->', color='#c62828'))
    ax2.set_title('写满过程：线性吃满容量后 v1 停笔', fontsize=11, fontweight=600)
    ax2.set_xlabel('写入次数', fontsize=9)
    ax2.set_ylabel('已编程物理页数', fontsize=9)
    ax2.set_xlim(0, cap * 1.15)
    ax2.set_ylim(0, cap * 1.15)
    ax2.legend(fontsize=9, loc='lower right')
    ax2.grid(alpha=0.3)

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'ftl_v1.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    out = generate_visualization()
    print(f"图已写入: {out}")
