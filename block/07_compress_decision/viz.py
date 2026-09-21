"""
压缩决策引擎 · 独立可视化 — 复用决策实验的结果出图

产出（output/）:
- entropy_distribution.png  熵值分布与压缩决策（144 块）
- decision_tree.png         两级决策树（熵粗筛 → 采样细判）

用法: python3 viz.py   （或 ./compress_decision.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from compress_decision import H_CEIL, run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_entropy_viz(results, agree, total):
    fig, ax = plt.subplots(figsize=(15, 5.8))
    xs = np.arange(len(results))
    ent = np.array([r[2] for r in results])
    dec = np.array([r[1] for r in results])
    colors = np.where(dec, '#2ecc71', '#e74c3c')

    ax.bar(xs, ent, color=colors, width=1.0)
    ax.axhline(H_CEIL, color='#f39c12', ls='--', lw=1.6,
               label=f'熵粗筛阈值 {H_CEIL} bit/字节')
    ax.text(len(results), H_CEIL, f' {H_CEIL}',
            color='#f39c12', ha='left', va='center', fontsize=10)

    seg = {}
    for i, r in enumerate(results):
        seg.setdefault(r[0], []).append(i)
    last = None
    for i, r in enumerate(results):
        if r[0] != last:
            last = r[0]
            if i > 0:
                ax.axvline(i - 0.5, color='#999', lw=0.7, ls='--')
    for tname, idxs in seg.items():
        ax.text(sum(idxs) / len(idxs), 8.45, tname, ha='center',
                fontsize=10, fontweight='bold')

    # 图例色块说明
    ax.legend(handles=[Patch(facecolor='#2ecc71', label='判定可压缩'),
                       Patch(facecolor='#e74c3c', label='判定不可压缩'),
                       plt.Line2D([0], [0], color='#f39c12', ls='--',
                                  label=f'熵阈值 {H_CEIL}')],
              loc='lower center', fontsize=9, ncol=3)

    ax.set_xlim(-0.5, len(results) - 0.5)
    ax.set_xticks([])
    ax.set_ylim(0, 8.8)
    ax.set_yticks(range(0, 9))
    ax.set_ylabel('Shannon 熵 (bit/字节)')
    ax.set_xlabel('数据块（6 种类型 × 24 块，绿=压缩 / 红=不压缩）')
    ax.set_title(f'① 熵值分布与压缩决策（准确率 {agree / total:.1%}）',
                 fontsize=13, fontweight='bold')
    ax.grid(axis='y', alpha=0.3)
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'entropy_distribution.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  Saved: {path}")


def generate_tree_viz():
    """手绘决策树：熵粗筛 → 采样压缩细判。"""
    fig, ax = plt.subplots(figsize=(13, 7.5))
    ax.axis('off')
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    def box(x, y, text, fc, ec, fs=12):
        ax.text(x, y, text, ha='center', va='center', fontsize=fs, color='#222',
                bbox=dict(boxstyle='round,pad=0.7', fc=fc, ec=ec, lw=1.5))

    def arrow(x1, y1, x2, y2, label=None, lx=None, ly=None):
        ax.annotate('', xy=(x2, y2), xytext=(x1, y1), ha='center',
                    arrowprops=dict(arrowstyle='-|>', lw=1.6,
                                    color='#555', shrinkA=2, shrinkB=2))
        if label:
            ax.text(lx if lx else (x1 + x2) / 2, ly if ly else (y1 + y2) / 2,
                    label, ha='center', va='bottom', fontsize=10, color='#c0392b')

    box(50, 88, '数据块到达', '#fdf2e9', '#e67e22', 13)
    box(50, 68, '计算 Shannon 熵 H (bit/字节)', '#eef6fb', '#2980b9')

    arrow(50, 84, 50, 74)
    arrow(50, 62, 26, 44, 'H > 6.0', lx=38, ly=52)
    arrow(50, 62, 74, 44, 'H ≤ 6.0', lx=62, ly=52)

    box(26, 34, '近似随机数据\n压缩无益', '#fdecea', '#e74c3c')
    box(74, 50, '采样压缩 1KB\n(zlib 实测压缩比 r)', '#eef6fb', '#2980b9', 11.5)

    arrow(74, 44, 60, 28, 'r ≤ 0.85', lx=66, ly=35)
    arrow(74, 44, 88, 28, 'r > 0.85', lx=81, ly=35)

    box(60, 20, '执行压缩\n存储压缩块', '#eafaf1', '#27ae60')
    box(88, 20, '原样存储\n跳过压缩', '#fdecea', '#e74c3c')

    ax.set_title('② 压缩决策树（写入路径上的可压缩性判断）',
                 fontsize=14, fontweight='bold')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'decision_tree.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  Saved: {path}")


if __name__ == "__main__":
    results, agree, total = run_demo(verbose=False)
    generate_entropy_viz(results, agree, total)
    generate_tree_viz()
