"""
擦写寿命模拟器 · 独立可视化 — 磨损分布与寿命消耗曲线

产出（output/）:
- pe_cycles.png  全片磨损分布（坏块标注）+ 热点 vs 背景的寿命消耗曲线

用法: python3 viz.py   （或 ./pe_cycles.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from pe_cycles import run_demo, ENDURANCE, NUM_BLOCKS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization(chip):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('擦写寿命与 P/E 循环 — 磨损分布与寿命消耗', fontsize=15,
                 fontweight=600)

    # 左图：演示剧本后的全片磨损分布（块 0 顶到极限变坏块）
    wears = [chip.wear[b] for b in range(NUM_BLOCKS)]
    colors = ['#c62828' if b in chip.bad else '#5c8ac5' for b in range(NUM_BLOCKS)]
    bars = ax1.bar(range(NUM_BLOCKS), wears, color=colors, width=0.6)
    ax1.axhline(ENDURANCE, color='#c62828', linestyle='--', linewidth=1.4)
    ax1.text(NUM_BLOCKS - 0.4, ENDURANCE + 60, f'耐久极限 {ENDURANCE:,} 次',
             color='#c62828', fontsize=9, ha='right')
    for b, w in enumerate(wears):
        ax1.text(b, w + 60, f'{w:,}', ha='center', fontsize=9)
    ax1.annotate('坏块 @ 3000', xy=(0, ENDURANCE), xytext=(1.1, ENDURANCE * 0.82),
                 fontsize=10, color='#c62828', fontweight=600,
                 arrowprops=dict(arrowstyle='->', color='#c62828'))
    ax1.set_title(f"压测后全片磨损分布（坏块 {sorted(chip.bad)}）",
                  fontsize=11, fontweight=600)
    ax1.set_xlabel('块编号', fontsize=9)
    ax1.set_ylabel('P/E 循环次数', fontsize=9)
    ax1.set_ylim(0, ENDURANCE * 1.12)
    ax1.grid(axis='y', alpha=0.3)

    # 右图：寿命消耗曲线——热点块直线坠落，背景块几乎不动
    ks = np.linspace(0, ENDURANCE, 200)
    hotspot_life = ENDURANCE - ks                    # 热点块：擦一次少一次
    bg_life = ENDURANCE - ks / 50                    # 背景块：同期只被轻写
    ax2.plot(ks, hotspot_life, color='#c62828', linewidth=2.2,
             label='热点块（块 0，连续压测）')
    ax2.plot(ks, bg_life, color='#5c8ac5', linewidth=2.2,
             label='背景块（同期轻负载，均值）')
    ax2.plot(ENDURANCE, 0, 'v', color='#c62828', markersize=11)
    ax2.annotate('寿命耗尽，坏块诞生', xy=(ENDURANCE, 0), xytext=(ENDURANCE * 0.55, ENDURANCE * 0.18),
                 fontsize=10, color='#c62828',
                 arrowprops=dict(arrowstyle='->', color='#c62828'))
    ax2.set_title('寿命消耗：同一时间窗内热点与背景的差距', fontsize=11,
                  fontweight=600)
    ax2.set_xlabel('热点块 P/E 循环次数', fontsize=9)
    ax2.set_ylabel('剩余寿命（P/E 次数）', fontsize=9)
    ax2.legend(fontsize=9, loc='upper right')
    ax2.grid(alpha=0.3)
    ax2.text(0.02, 0.04, '差距悬殊的磨损分布正是磨损均衡（实验 11/12）\n要解决的问题：把擦除摊薄到每一块',
             transform=ax2.transAxes, fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'pe_cycles.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    chip = run_demo(verbose=False)
    out = generate_visualization(chip)
    print(f"图已写入: {out}")
