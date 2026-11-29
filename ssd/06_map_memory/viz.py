"""
映射表内存账本 · 独立可视化 — 内存阶梯与命中率对比

产出（output/）:
- map_memory.png  映射表内存阶梯（对数轴）+ 热冷/均匀负载命中率对比

用法: python3 viz.py   （或 ./map_memory.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from map_memory import (run_demo, run_hot_cold, run_uniform,
                        capacity_ladder, CACHE_ENTRIES, NUM_LBA, HOT_LBA)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization():
    rows = capacity_ladder()
    hot = run_hot_cold()
    uni = run_uniform()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('映射表内存账本 — DRAM 阶梯与按需缓存命中率', fontsize=15,
                 fontweight=600)

    # 左图：内存阶梯（对数轴）
    caps = [f"{tb:g}TB" for tb, _, _ in rows]
    mbs = [mb for _, _, mb in rows]
    colors = ['#5c8ac5'] * (len(rows) - 1) + ['#c62828']
    bars = ax1.bar(caps, mbs, color=colors, width=0.55)
    for b, mb in zip(bars, mbs):
        ax1.text(b.get_x() + b.get_width() / 2, b.get_height() * 1.08,
                 f'{mb:,} MB', ha='center', fontsize=9)
    ax1.set_yscale('log')
    ax1.set_ylim(20, 3000)
    ax1.set_title('页级映射表的 DRAM 需求阶梯（对数轴）', fontsize=11,
                  fontweight=600)
    ax1.set_xlabel('盘容量（十进制口径）', fontsize=9)
    ax1.set_ylabel('映射表内存（MB）', fontsize=9)
    ax1.grid(axis='y', alpha=0.3, which='both')
    ax1.text(0.02, 0.96, '容量翻倍，账单翻倍——1TB 盘要\n约 1GB DRAM 只为放一张映射表',
             transform=ax1.transAxes, va='top', fontsize=9, color='#555')

    # 右图：两种负载的命中率（缓存同样 256 项）
    labels = ['热冷负载\n92% 访问集中 200 个热 LBA', '均匀负载\n访问撒满全表']
    rates = [hot.hit_rate(), uni.hit_rate()]
    bars = ax2.bar(labels, rates, width=0.45, color=['#2e7d32', '#c62828'])
    ax2.axhline(0.90, color='#2e7d32', linestyle='--', linewidth=1.4)
    ax2.text(1.42, 0.915, '验收线 90%', color='#2e7d32', fontsize=9, ha='right')
    chance = CACHE_ENTRIES / NUM_LBA
    ax2.axhline(chance, color='#777', linestyle=':', linewidth=1.2)
    ax2.text(0.58, chance + 0.02, f'理论随机命中 ≈ {chance:.1%}（缓存÷全表）',
             color='#777', fontsize=9, ha='right')
    for b, r in zip(bars, rates):
        ax2.text(b.get_x() + b.get_width() / 2, r + 0.02, f'{r:.1%}',
                 ha='center', fontsize=11, fontweight=600)
    ax2.set_title(f'按需缓存命中率对比（缓存 {CACHE_ENTRIES} 项 / 全表 {NUM_LBA:,} 项）',
                  fontsize=11, fontweight=600)
    ax2.set_ylabel('命中率', fontsize=9)
    ax2.set_ylim(0, 1.12)
    ax2.grid(axis='y', alpha=0.3)
    ax2.text(0.03, 0.04, '缓存只帮得了有热点的负载——均匀负载命中率\n退化到理论随机值，这正是混合映射要解的另一头',
             transform=ax2.transAxes, fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'map_memory.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    out = generate_visualization()
    print(f"图已写入: {out}")
