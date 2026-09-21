"""
压缩感知自适应策略 · 独立可视化 — 复用仿真状态出图

产出（output/）:
- state_machine.png   四档位状态机：采样决策 + 迟滞 ±1 档转移
- adaptive_curve.png  负载/档位/写盘字节随时间变化曲线

用法: python3 viz.py   （或 ./adaptive_compression.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from adaptive_compression import simulate, LEVELS, N_LEVEL, CPU_HIGH

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_state_viz():
    """状态机：4 档位 + 转移条件（带迟滞时每次 ±1 档）。"""
    fig, ax = plt.subplots(figsize=(12.5, 6.5))
    ax.axis('off')
    ax.set_xlim(0, 100); ax.set_ylim(0, 100)

    pos = {0: (12, 30), 1: (40, 30), 2: (68, 30), 3: (88, 62)}
    color = {0: '#95a5a6', 1: '#2ecc71', 2: '#3498db', 3: '#e74c3c'}

    def box(x, y, text, fc, ec, nw=False):
        ax.text(x, y, text, ha='center', va='center', fontsize=11,
                color='white', fontweight='bold',
                bbox=dict(boxstyle='round,pad=0.75', fc=fc, ec=ec, lw=2))

    # 输入条件
    ax.text(50, 92, '每周期采样：CPU 利用率 与 IO 压力',
            ha='center', fontsize=12, color='#333',
            bbox=dict(boxstyle='round,pad=0.6', fc='#fdf2e9', ec='#e67e22'))
    for lv, (x, y) in pos.items():
        box(x, y, f"L{lv} {LEVELS[lv]['name']}\n（ratio {LEVELS[lv]['ratio']}x, "
                  f"cpu+{LEVELS[lv]['cpu']:.0%}）", color[lv], color[lv])

    def arrow(x1, y1, x2, y2, label):
        ax.annotate('', xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle='-|>', lw=1.5, color='#555',
                                    connectionstyle='arc3,rad=0.18',
                                    shrinkA=3, shrinkB=3))
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + 7
        ax.text(mx, my, label, ha='center', fontsize=9, color='#c0392b')

    arrow(50, 86, 14, 36, 'CPU>0.8（不压）')
    arrow(50, 86, 42, 34, 'IO<0.4（LZ4）')
    arrow(50, 86, 70, 34, '0.4≤IO<0.7')
    arrow(50, 86, 90, 58, 'IO≥0.7')

    # 档位间相邻转移（迟滞）
    arrow(18, 30, 34, 30, '+1 档')
    arrow(46, 30, 62, 30, '+1 档')
    arrow(74, 34, 87, 56, '+1 档')
    arrow(85, 56, 76, 34, '-1 档')
    arrow(60, 30, 44, 30, '-1 档')
    arrow(32, 30, 18, 30, '-1 档')

    ax.set_title('压缩感知自适应策略状态机（迟滞：每周期最多 ±1 档）',
                 fontsize=13, fontweight='bold')
    fig.subplots_adjust(left=0.02, right=0.98, top=0.95, bottom=0.02)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'state_machine.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_curve_viz(hist, raw_per_tick):
    fig, axs = plt.subplots(3, 1, figsize=(14, 9), sharex=True,
                            gridspec_kw={'height_ratios': [1.15, 0.7, 1],
                                         'hspace': 0.28})
    t = np.arange(len(hist))
    cpu = hist[:, 0]; io = hist[:, 1]; levels = hist[:, 2].astype(int)
    color = {0: '#95a5a6', 1: '#2ecc71', 2: '#3498db', 3: '#e74c3c'}

    # ① 负载与档位
    ax = axs[0]
    ax.plot(t, cpu, color='#e74c3c', lw=1.6, label='CPU 利用率')
    ax.plot(t, io, color='#8e44ad', lw=1.6, label='IO 压力')
    for lv in range(N_LEVEL):
        m = levels == lv
        if m.any():
            ax.fill_between(t, 0, 1, where=m, alpha=0.18,
                            color=color[lv], label=f"档 {LEVELS[lv]['name']}")
    ax.axhline(CPU_HIGH, color='#c0392b', ls=':', lw=1.2)
    ax.text(0, CPU_HIGH + 0.02, f'CPU 阈值 {CPU_HIGH}', color='#c0392b',
            fontsize=8)
    ax.set_ylabel('负载 (0-1)')
    ax.set_ylim(0, 1.05)
    ax.set_title('自适应压缩：负载与档位随时间', fontsize=13, fontweight='bold')
    ax.legend(loc='upper left', ncol=2, fontsize=8, framealpha=0.9)

    # ② 档位阶梯
    ax = axs[1]
    ax.step(t, levels, where='mid', color='#333', lw=2)
    ax.set_yticks(range(N_LEVEL))
    ax.set_yticklabels([f"L{lv}\n{LEVELS[lv]['name']}" for lv in range(N_LEVEL)],
                       fontsize=9)
    ax.set_ylabel('压缩档位')
    ax.set_ylim(-0.3, N_LEVEL - 0.7)
    ax.grid(axis='y', alpha=0.3)
    ax.set_title('档位阶梯（迟滞：相邻转移）', fontsize=11, fontweight='bold')

    # ③ 写盘字节与节省
    ax = axs[2]
    bytes_out = raw_per_tick / np.array([LEVELS[lv]['ratio'] for lv in levels])
    ax.bar(t, bytes_out / 1024 / 1024, color=[color[lv] for lv in levels],
           alpha=0.9, width=0.9)
    ax.axhline(raw_per_tick / 1024 / 1024, color='#555', ls='--', lw=1.2,
               label='不压缩基线 64MB')
    ax.set_ylabel('写盘 (MB/周期)')
    ax.set_xlabel('周期')
    ax.set_title('写盘字节（无压缩时每周期 64MB）', fontsize=11, fontweight='bold')
    ax.legend(loc='upper right', fontsize=8)

    fig.subplots_adjust(left=0.055, right=0.98, top=0.95, bottom=0.07)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'adaptive_curve.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    hist, raw_per_tick, avg_cpu, total_bytes = simulate(verbose=False)
    generate_state_viz()
    generate_curve_viz(hist, raw_per_tick)
