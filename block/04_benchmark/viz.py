"""
FIO 风格基准测试 · 独立可视化 — IOPS vs 队列深度 + 延迟分布

产出（output/）:
- iops_qd.png      IOPS vs 队列深度（4K/64K 两面板，4 条曲线 + 并行度瓶颈线）
- latency_hist.png 四种模式的延迟分布直方图（标 mean/p50/p99）

用法: python3 viz.py   （或 ./benchmark.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from benchmark import BLOCK_SIZES, NUM_OPS, PATTERNS, QUEUE_DEPTHS, run_all

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

COLORS = {'seq-read': '#1f77b4', 'seq-write': '#2ca02c',
          'rand-read': '#ff7f0e', 'rand-write': '#d62728'}
MARKERS = {'seq-read': 'o', 'seq-write': 's', 'rand-read': '^', 'rand-write': 'D'}


def viz_iops(bench):
    """IOPS vs 队列深度：4K 与 64K 两个面板，4 条曲线。"""
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    for ax, bs in zip(axes, BLOCK_SIZES):
        ax.set_title(f'IOPS vs 队列深度（块大小 {bs // 1024}K）',
                     fontsize=13, fontweight='bold', pad=12)
        ax.set_xlabel('队列深度 (QD)', fontsize=11)
        ax.set_ylabel('IOPS', fontsize=11)
        for mode, rw in PATTERNS:
            pts = sorted([r for r in bench.results
                          if r["block_size"] == bs and r["mode"] == mode
                          and r["rw"] == rw], key=lambda r: r["qd"])
            key = f'{mode}-{rw}'
            ax.plot([p["qd"] for p in pts], [p["iops"] for p in pts],
                    marker=MARKERS[key], lw=2, color=COLORS[key], label=key)
        ax.set_xscale('log', base=2)
        ax.set_xticks(QUEUE_DEPTHS)
        ax.get_xaxis().set_major_formatter(
            matplotlib.ticker.ScalarFormatter())
        ax.axvline(4, color='#888', ls='--', lw=1)
        ax.text(4.2, ax.get_ylim()[1] * 0.92, '设备并行度=4\n(瓶颈线)',
                fontsize=8.5, color='#666')
        ax.legend(fontsize=9)
        ax.grid(alpha=0.3)
        ax.text(0.01, -0.12,
                'QD≤并行度：IOPS 线性增长（并发吃满设备）；QD 再大 IOPS 只平缓爬升',
                transform=ax.transAxes, fontsize=9, color='#333')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'iops_qd.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def viz_latency(bench):
    """延迟分布直方图：四种模式各一个子图（4K，QD=4）。"""
    s = bench.summary()
    fig, axes = plt.subplots(2, 2, figsize=(14, 9))
    for ax, (mode, rw) in zip(axes.flat, PATTERNS):
        key = f'{mode}-{rw}'
        r = s[key]
        lats = r["latencies"]
        ax.hist(lats, bins=50, color=COLORS[key], alpha=0.85,
                edgecolor='white')
        ax.axvline(r["lat_p99"], color='#c62828', ls='--', lw=1.6)
        ax.axvline(r["lat_p50"], color='#111', ls=':', lw=1.4)
        ax.set_title(f'{key} 延迟分布（n={NUM_OPS}）', fontsize=11,
                     fontweight='bold')
        ax.set_xlabel('延迟 (ms)', fontsize=10)
        ax.set_ylabel('次数', fontsize=10)
        ax.text(0.98, 0.95,
                f'mean={r["lat_mean"]:.3f}\np50={r["lat_p50"]:.3f}\n'
                f'p99={r["lat_p99"]:.3f} ms',
                transform=ax.transAxes, ha='right', va='top', fontsize=9,
                color='#333',
                bbox=dict(boxstyle='round,pad=0.3', fc='white', alpha=0.9))
    fig.suptitle('延迟分布直方图（QD=4，块大小 4K；虚线=分位点）',
                 fontsize=14, fontweight='bold', y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    path = os.path.join(OUT_DIR, 'latency_hist.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    bench = run_all()
    viz_iops(bench)
    viz_latency(bench)
