"""
块级压缩性能分析 · 独立可视化 — 复用实测数据画 Pareto 前沿

产出（output/）:
- pareto_frontier.png  压缩率 vs 吞吐散点（log-log）+ Pareto 前沿 + 算法平均对比

用法: python3 viz.py   （或 ./algo_compare.sh observe）
注意: 会静默重跑一遍完整测量（4MB×3 数据集×6 算法 best-of-3，约 1 分钟）。
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from algo_compare import run_demo, pareto_frontier, ALGOS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization(points, errors):
    fig, axes = plt.subplots(1, 2, figsize=(17, 6.6),
                             gridspec_kw={'width_ratios': [1.35, 1]})
    colors = {alg: color for alg, color, _ in ALGOS}
    shapes = {'文本': 'o', 'JSON 日志': 's', '随机数据': '^'}

    # ---- 左：Pareto 前沿散点 ----
    ax = axes[0]
    for dname, alg, ratio, tput in points:
        ax.scatter(ratio, tput, color=colors[alg], marker=shapes[dname],
                   s=90, edgecolor='white', lw=0.6, zorder=3)

    front = pareto_frontier(points)
    fr = sorted([(p[2], p[3]) for p in front])
    ax.plot([p[0] for p in fr], [p[1] for p in fr], color='#c0392b',
            ls='--', lw=2, alpha=0.85, zorder=2, label='Pareto 前沿')

    ax.set_xscale('log')
    ax.set_yscale('log')
    ax.set_xlabel('压缩率（原始 / 压缩后，越大越好 →）')
    ax.set_ylabel('吞吐量 (MB/s，越大越好 ↑)')
    ax.set_title('① 压缩率 vs 吞吐量 Pareto 前沿', fontsize=13, fontweight='bold')
    ax.grid(alpha=0.3, which='both')

    ax.text(0.02, 0.97,
            '右/上 = 更好；前沿上的点：想再压一半就得显著变慢（反之亦然）',
            transform=ax.transAxes, fontsize=8.5, va='top', color='#555')
    ax.legend(loc='lower left', fontsize=8)

    # ---- 右：算法平均对比（各数据集平均）----
    ax = axes[1]
    algs = [a for a, _, _ in ALGOS]
    avg_r = [np.mean([p[2] for p in points if p[1] == a]) for a in algs]
    avg_t = [np.mean([p[3] for p in points if p[1] == a]) for a in algs]
    x = np.arange(len(algs))

    ax.bar(x - 0.2, avg_r, width=0.4, color=[colors[a] for a in algs],
           label='平均压缩率')
    ax.set_ylabel('平均压缩率', color='#333')
    ax.set_xticks(x)
    ax.set_xticklabels(algs, rotation=0, fontsize=9)
    ax.set_title('② 算法平均对比', fontsize=13, fontweight='bold')
    ax2 = ax.twinx()
    ax2.bar(x + 0.2, avg_t, width=0.4, color='#b0b0b0', alpha=0.85,
            label='平均吞吐(MB/s)')
    ax2.set_ylabel('平均吞吐量 (MB/s)', color='#555')
    ax2.set_yscale('log')

    handles = [Patch(facecolor='#999', label='平均压缩率'),
               Patch(facecolor='#b0b0b0', label='平均吞吐量(MB/s)')]
    ax.legend(handles=handles, loc='upper left', fontsize=8)

    fig.suptitle(f'块级压缩算法对比（round-trip 错误：{errors}）',
                 fontsize=14, fontweight='bold')
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'pareto_frontier.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    points, errors = run_demo(verbose=False)
    generate_visualization(points, errors)
