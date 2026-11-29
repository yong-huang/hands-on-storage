"""
垃圾回收 v2 · 独立可视化 — 三场景策略对照

产出（output/）:
- gc_v2.png  三个场景下贪心 vs 成本收益的总搬移量对比（对数轴）

用法: python3 viz.py   （或 ./gc_v2.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from gc_v2 import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization():
    r = run_demo(verbose=False)
    scenarios = ['冷热负载\n混合放置', '均匀负载\n访问撒满全表', '冷热负载\n软分区+池感知']
    greedy = [r['mixed_greedy']['gc_copied'], r['uniform_greedy']['gc_copied'],
              r['pool_greedy']['gc_copied']]
    cb = [r['mixed_cb']['gc_copied'], r['uniform_cb']['gc_copied'],
          r['pool_cb']['gc_copied']]

    fig, ax = plt.subplots(figsize=(11.5, 5.6))
    x = np.arange(3)
    width = 0.36
    b1 = ax.bar(x - width / 2, greedy, width, color='#2e7d32', label='贪心（挑无效页最多）')
    b2 = ax.bar(x + width / 2, cb, width, color='#c62828',
                label='成本收益（无效比 × 年龄）')
    for bars in (b1, b2):
        for b in bars:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() * 1.08,
                    f'{int(b.get_height()):,}', ha='center', fontsize=9)
    for xi, (g, c) in enumerate(zip(greedy, cb)):
        ax.text(xi + width / 2, c * 1.28, f'cb = 贪心的 {c / g:.1f}×',
                ha='center', fontsize=10, color='#c62828', fontweight=600)
    ax.set_yscale('log')
    ax.set_ylim(200, 40000)
    ax.set_title('三个场景的策略对照：贪心全部占优（教科书的 cb 优势未复现）',
                 fontsize=13, fontweight=600)
    ax.set_xticks(x, scenarios, fontsize=10)
    ax.set_ylabel('GC 总搬移页数（对数轴）', fontsize=9)
    ax.legend(fontsize=9)
    ax.grid(axis='y', alpha=0.3, which='both')
    ax.text(0.02, 0.04, '负结果即结论：cb 的优势需要"块温度方差 + 清理时机由空间压力触发"'
             '两个前提，\n本模拟器的线性日志放置不产生块温度方差，age 因子反而放大搬运',
            transform=ax.transAxes, fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.93])
    out = os.path.join(OUT_DIR, 'gc_v2.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    out = generate_visualization()
    print(f"图已写入: {out}")
