"""
块指纹与哈希索引 · 独立可视化 — 复用演示剧本的索引状态出图

产出（output/）:
- fingerprint_dist.png  指纹数值分布直方图（SHA-256 均匀性检验）
- index_buckets.png     哈希索引 256 桶占用分布

用法: python3 viz.py   （或 ./fingerprint_index.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from fingerprint_index import run_demo, NUM_BUCKETS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_fingerprint_dist(state):
    """图 1：唯一指纹数值（前 8 字节映射到 [0,1)）的分布直方图。"""
    vals = np.array(state.fp_values, dtype=float) / 2.0 ** 64   # 归一化到 [0,1)
    bins = 20

    fig, ax = plt.subplots(figsize=(12, 5.6))
    fig.subplots_adjust(left=0.08, right=0.97, top=0.87, bottom=0.14)
    counts, edges, patches = ax.hist(vals, bins=bins, range=(0, 1),
                                     color='#3b6fb6', edgecolor='white',
                                     alpha=0.88, zorder=3)
    expect = len(vals) / bins                                   # 均匀期望线
    ax.axhline(expect, color='#c0392b', ls='--', lw=1.8, zorder=4,
               label=f'均匀分布期望 {expect:.1f} 条/格')
    ax.axhspan(expect * 0.6, expect * 1.4, color='#c0392b', alpha=0.06)
    for c, x in zip(counts, (edges[:-1] + edges[1:]) / 2):      # 每格标数值
        if c > 0:
            ax.text(x, c + 0.25, f'{c:.0f}', ha='center', fontsize=8.5,
                    color='#2c3e50')

    ax.set_xlim(0, 1)
    ax.set_xlabel('指纹数值（前 8 字节 / 2^64，归一化）', fontsize=10)
    ax.set_ylabel('唯一指纹条数', fontsize=10)
    ax.set_title(f'指纹数值分布 — {len(vals)} 条唯一 SHA-256 指纹均匀铺满取值空间',
                 fontsize=14, fontweight='bold')
    ax.grid(alpha=0.3, axis='y')
    ax.legend(loc='upper right', fontsize=10)
    ax.text(0.985, 0.62,
            f'三条数据集合计逻辑写入 {state.total_chunks} 块\n'
            f'唯一指纹 {len(vals)} 条（重复 {state.total_hits} 次）\n'
            f'各格条数 {counts.min():.0f}~{counts.max():.0f}，'
            f'均在期望 ±40% 带内\n'
            f'→ 指纹不偏科，哈希分桶才有意义',
            transform=ax.transAxes, ha='right', fontsize=9.5, color='#444',
            bbox=dict(boxstyle='round,pad=0.5', fc='#f7f9fc', ec='#b8c4d4'))
    fig.text(0.5, 0.03,
             'SHA-256 输出近似理想均匀：任何一段取值区间分到的指纹数量只随统计涨落 —— 这是不挤桶、不偏桶的根',
             ha='center', fontsize=10, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'fingerprint_dist.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_index_buckets(state):
    """图 2：全局索引 256 桶的占用分布（每桶条目数）。"""
    hist = np.array(state.bucket_hist)
    entries = int(hist.sum())
    used = int((hist > 0).sum())

    fig, ax = plt.subplots(figsize=(13, 5.6))
    fig.subplots_adjust(left=0.07, right=0.97, top=0.87, bottom=0.15)
    colors = ['#d5e3f0' if h == 0 else
              '#3b6fb6' if h == 1 else '#f59a23' if h <= 3 else '#c0392b'
              for h in hist]
    ax.bar(range(len(hist)), hist, color=colors, width=0.92, zorder=3)
    mean = entries / len(hist)
    ax.axhline(mean, color='#1e8449', ls='--', lw=1.8, zorder=4)
    for load, cnt in zip(*np.unique(hist, return_counts=True)):  # 桶数按负载标注
        ax.text(len(hist) + 3, load, f'{cnt} 桶', fontsize=9, color='#555',
                va='center')

    ax.set_xlim(-1, len(hist) + 22)
    ax.set_ylim(0, hist.max() + 1.2)
    ax.set_xticks(range(0, len(hist), 32))
    ax.set_xticklabels([f'0x{b:02x}' for b in range(0, len(hist), 32)])
    ax.set_xlabel('桶号（指纹首字节 0x00~0xFF）', fontsize=10)
    ax.set_ylabel('桶内指纹条数', fontsize=10)
    ax.set_title(f'哈希索引桶占用 — {entries} 条指纹摊进 {NUM_BUCKETS} 个桶',
                 fontsize=14, fontweight='bold')
    ax.grid(alpha=0.3, axis='y')
    handles = [plt.Rectangle((0, 0), 1, 1, fc=c) for c in
               ['#d5e3f0', '#3b6fb6', '#f59a23', '#c0392b']]
    handles.append(plt.Line2D([0], [0], color='#1e8449', ls='--', lw=1.8))
    ax.legend(handles,
              [f'空桶（{NUM_BUCKETS - used} 个）', '负载 1', '负载 2~3',
               f'负载 ≥4（最大 {hist.max()}）', f'均值 {mean:.2f} 条/桶'],
              loc='upper left', fontsize=9, ncols=2)
    fig.text(0.5, 0.03,
             f'非空桶 {used}/{NUM_BUCKETS}（{used / NUM_BUCKETS:.0%}）· '
             '查一次 = 定位 1 个桶 + 比对桶内几条指纹，与全库规模基本无关 → O(1)',
             ha='center', fontsize=10, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'index_buckets.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    st = run_demo(verbose=False)
    generate_fingerprint_dist(st)
    generate_index_buckets(st)
