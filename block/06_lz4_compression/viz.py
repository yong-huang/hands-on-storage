"""
LZ4 压缩算法模拟 · 独立可视化 — 复用压缩实验的测量结果出图

产出（output/）:
- block_compare.png    压缩前后块大小对比（6 类 × 24 块）
- cr_distribution.png  压缩率分布直方图

用法: python3 viz.py   （或 ./lz4_compression.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from lz4_compression import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization(results):
    type_colors = {
        '全零块': '#4c72b0', '重复文本': '#dd8452', '结构化日志': '#55a868',
        '二进制记录': '#c44e52', '随机数据': '#8172b3', '已压缩数据': '#937860',
    }

    os.makedirs(OUT_DIR, exist_ok=True)

    # ---- 图 1：压缩前后块大小对比 ----
    fig, ax = plt.subplots(figsize=(15, 5.5))
    xs = np.arange(len(results))
    orig = np.array([r[2] for r in results]) / 1024
    comp = np.array([r[3] for r in results]) / 1024

    ax.bar(xs, orig, color='#cfcfcf', width=1.0, label='原始块大小 4KB', alpha=0.6)
    ax.bar(xs, comp, color=[type_colors[r[0]] for r in results],
           width=1.0, label='压缩后块大小', alpha=0.95)

    bounds = []
    last = None
    for i, r in enumerate(results):
        if r[0] != last:
            last = r[0]
            bounds.append((i, r[0]))
    for b0, tname in bounds:
        if b0 > 0:
            ax.axvline(b0 - 0.5, color='#999', lw=0.7, ls='--')
    # 类型标签画在各自分组中央
    seg = {}
    for i, r in enumerate(results):
        seg.setdefault(r[0], []).append(i)
    for tname, idxs in seg.items():
        mid = sum(idxs) / len(idxs)
        ax.text(mid, 4.72, tname, ha='center',
                fontsize=10, color=type_colors[tname], fontweight='bold')

    ax.set_xlim(-0.5, len(results) - 0.5)
    ax.set_xticks([])
    ax.set_xlabel('块（6 种数据类型 × 24 块）')
    ax.set_ylabel('块大小 (KB)')
    ax.set_ylim(0, 4.8)
    ax.set_title('① 压缩前后块大小对比（LZ4 风格）', fontsize=13, fontweight='bold')
    ax.legend(loc='upper right', fontsize=9)
    fig.tight_layout()
    path = os.path.join(OUT_DIR, 'block_compare.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  Saved: {path}")

    # ---- 图 2：压缩率分布 ----
    fig, ax = plt.subplots(figsize=(10.5, 5.5))
    ratios = [r[4] for r in results]
    bins = [1, 1.5, 2, 3, 5, 8, 16, 32, 64, 128]
    counts, edges = np.histogram(ratios, bins=bins)
    centers = edges[:-1] + np.diff(edges) / 2
    width = [0.62 * np.diff(edges)[i] for i in range(len(centers))]

    colors_bins = ['#e74c3c' if c == 0 else '#2e86de' for c in counts]
    ax.bar(centers, counts, width=width, color=colors_bins,
           edgecolor='white', alpha=0.92)
    ax.set_xscale('log')
    ax.set_xticks([1, 2, 4, 8, 16, 32, 64, 128])
    ax.set_xticklabels(['1x', '2x', '4x', '8x', '16x', '32x', '64x', '128x'])
    ax.set_xlabel('压缩率（原始大小 / 压缩后大小）')
    ax.set_ylabel('块数量')
    ax.set_title('② 压缩率分布', fontsize=13, fontweight='bold')

    avg = sum(r[2] for r in results) / sum(r[3] for r in results)
    incompress = sum(1 for r in results if r[4] < 1.1)
    ax.axvline(avg, color='#c0392b', ls='--', lw=1.6,
               label=f'整体平均 {avg:.2f}x')
    ax.text(avg, ax.get_ylim()[1] * 0.86, f'{avg:.2f}x', color='#c0392b',
            fontsize=11, fontweight='bold', va='center')
    ax.text(0.02, 0.97,
            f'不可压缩块（≈1x）：{incompress} / {len(results)}',
            transform=ax.transAxes, fontsize=9, va='top',
            bbox=dict(boxstyle='round,pad=0.35', fc='#ffe9d6', ec='#f5a623'))
    ax.legend(loc='upper right', fontsize=9)
    ax.grid(axis='y', alpha=0.35)
    fig.tight_layout()
    path = os.path.join(OUT_DIR, 'cr_distribution.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  Saved: {path}")


if __name__ == "__main__":
    results = run_demo(verbose=False)
    generate_visualization(results)
