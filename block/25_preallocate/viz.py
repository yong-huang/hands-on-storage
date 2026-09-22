"""
空间预分配与预留策略 · 独立可视化 — 复用对比场景的统计出图

产出（output/）:
- latency_compare.png  写路径开销对比：分配动作 / 直接落位 / 逻辑写操作
- utilization.png      两策略池物理占用随写入量曲线 + 利用率对比

用法: python3 viz.py   （或 ./preallocate.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from preallocate import POOL_BLOCKS, run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

COLOR_E = '#c0392b'   # eager
COLOR_T = '#1e8449'   # thin


def generate_latency_compare(scene):
    """图 1：同一负载下两策略的写路径开销（逻辑操作数口径）。"""
    e, t = scene.eager.stats, scene.thin.stats
    metrics = ['物理分配动作\n（写路径开销）', '直接按偏移落位', '逻辑写操作']
    eager_vals = [e.allocs, e.direct_writes, e.writes]
    thin_vals = [t.allocs, t.direct_writes, t.writes]

    fig, ax = plt.subplots(figsize=(12.5, 5.6))
    fig.subplots_adjust(left=0.08, right=0.97, top=0.85, bottom=0.15)
    xs = np.arange(len(metrics))
    w = 0.34
    b1 = ax.bar(xs - w / 2, eager_vals, w, label='Eager 预分配（建时全占）',
                color=COLOR_E)
    b2 = ax.bar(xs + w / 2, thin_vals, w, label='Thin 按需（写时分配）',
                color=COLOR_T)
    for bars in (b1, b2):
        for b in bars:
            v = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2, v + 3, f'{v:.0f}',
                    ha='center', fontsize=10, fontweight='bold')

    ax.annotate('thin 的代价：每次首写都要查池分配\neager 的红利：偏移在建卷时已定死',
                xy=(0 + w / 2, t.allocs), xytext=(0.52, 168),
                fontsize=10, color='#444',
                arrowprops=dict(arrowstyle='->', color='#666'))
    ax.set_xticks(xs)
    ax.set_xticklabels(metrics, fontsize=10.5)
    ax.set_ylabel('次数（逻辑操作数）', fontsize=10)
    ax.set_ylim(0, 235)
    ax.set_title(f'写路径开销对比——同一负载写 {scene.thin.stats.writes} 块：'
                 f'thin 分配 {t.allocs} 次，eager 分配 0 次',
                 fontsize=13.5, fontweight='bold')
    ax.legend(fontsize=10, loc='upper right')
    ax.grid(alpha=0.3, axis='y')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'latency_compare.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_utilization(scene):
    """图 2：池物理占用随写入量曲线（eager 建卷即满，thin 线性爬升）。"""
    n = len(scene.eager_trace)
    xs = np.arange(n)                      # 0 = 建卷时点，1..200 = 逐块写入
    eager = np.array(scene.eager_trace, dtype=float)
    thin = np.array(scene.thin_trace, dtype=float)
    util_e = scene.eager.written_blocks / scene.eager.occupied
    util_t = scene.thin.written_blocks / scene.thin.occupied

    fig, ax = plt.subplots(figsize=(13, 6))
    fig.subplots_adjust(left=0.08, right=0.97, top=0.86, bottom=0.13)
    ax.plot(xs, eager, color=COLOR_E, lw=2.4,
            label=f'Eager：建卷即占满 {POOL_BLOCKS} 块（利用率 {util_e:.0%}）')
    ax.plot(xs, thin, color=COLOR_T, lw=2.4,
            label=f'Thin：写多少占多少（利用率 {util_t:.0%}）')
    ax.fill_between(xs, thin, eager, color=COLOR_E, alpha=0.08)
    ax.annotate('eager 的浪费：200 个没写的块\n也被预分配占着（利用率 50%）',
                xy=(120, 300), fontsize=10, color=COLOR_E, ha='center')
    ax.annotate('thin 的超配空间：省下 200 块\n可再挂一倍的虚拟卷（超配 2.0x）',
                xy=(120, 100), fontsize=10, color=COLOR_T, ha='center')
    ax.axhline(POOL_BLOCKS, color='#999', ls=':', lw=1.2)
    ax.text(2, POOL_BLOCKS + 6, '物理池容量 400 块', fontsize=9, color='#666')

    ax.set_xlabel('写入进度（块，0 = 建卷时点）', fontsize=10)
    ax.set_ylabel('池物理占用（块）', fontsize=10)
    ax.set_xlim(0, 200)
    ax.set_ylim(0, 440)
    ax.set_title('两策略的池占用曲线：eager 一次付清 vs thin 随写随付',
                 fontsize=13.5, fontweight='bold')
    ax.legend(fontsize=10, loc='center right')
    ax.grid(alpha=0.3)

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'utilization.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    scene = run_demo(verbose=False)
    generate_latency_compare(scene)
    generate_utilization(scene)
