"""
介质级负载画像 · 独立可视化 — 带宽矩阵与 QD 收益曲线

产出（output/）:
- load_profile.png  四类负载带宽矩阵（对数轴）+ QD 扫描的并行收益曲线

用法: python3 viz.py   （或 ./load_profile.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from load_profile import run_demo, profile, ParallelMedia, LOAD_KINDS, LOAD_LABELS, CHANNELS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization():
    media = ParallelMedia()
    m1 = profile(media, qd=1)
    m32 = profile(media, qd=32)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('介质级负载画像 — 带宽矩阵与 QD 并行收益', fontsize=15,
                 fontweight=600)

    # 左图：四类负载 × 两档 QD 的带宽（对数轴）
    labels = [LOAD_LABELS[k] for k in LOAD_KINDS]
    v1 = [m1[k] for k in LOAD_KINDS]
    v32 = [m32[k] for k in LOAD_KINDS]
    x = np.arange(4)
    width = 0.36
    b1 = ax1.bar(x - width / 2, v1, width, color='#5c8ac5', label='QD1')
    b2 = ax1.bar(x + width / 2, v32, width, color='#ef6c00', label='QD32')
    for bars in (b1, b2):
        for b in bars:
            ax1.text(b.get_x() + b.get_width() / 2, b.get_height() * 0.85,
                     f'{b.get_height():.2f}', ha='center', va='top',
                     fontsize=8, color='white', fontweight=600)
    ax1.set_yscale('log')
    ax1.set_ylim(0.01, 200)
    ax1.set_title('负载带宽矩阵（KB/模型时间单位，对数轴）', fontsize=11,
                  fontweight=600)
    ax1.set_xticks(x, labels, fontsize=9)
    ax1.set_ylabel('有效带宽（KB/单位）', fontsize=9)
    ax1.legend(fontsize=9)
    ax1.grid(axis='y', alpha=0.3, which='both')
    ax1.text(0.02, 0.96, '随机写 QD1 是唯一塌陷项：改 1 页 = 擦整块 + 重编程',
             transform=ax1.transAxes, va='top', fontsize=9, color='#555')

    # 右图：QD 扫描的并行收益（以随机写为例），饱和于通道数
    qds = list(range(1, 33))
    gains = []
    for qd in qds:
        m = profile(ParallelMedia(), qd=qd)
        gains.append(m["rand_write"] / m1["rand_write"])
    ax2.plot(qds, gains, color='#2e7d32', linewidth=2.2, marker='o',
             markersize=3, label='随机写带宽收益（实测）')
    ax2.axhline(CHANNELS, color='#999', linestyle='--', linewidth=1.2)
    ax2.text(17, CHANNELS + 0.18, f'理想并行 = {CHANNELS} 通道数（收益封顶）',
             fontsize=9, color='#777')
    ax2.plot([32], [gains[-1]], 'o', color='#c62828', markersize=7)
    ax2.annotate(f'QD32 = {gains[-1]:.1f}x', xy=(32, gains[-1]),
                 xytext=(26, gains[-1] - 0.9), fontsize=10, color='#c62828')
    ax2.set_title('QD 扫描：并行收益饱和于通道数', fontsize=11, fontweight=600)
    ax2.set_xlabel('队列深度 QD', fontsize=9)
    ax2.set_ylabel('带宽收益（相对 QD1）', fontsize=9)
    ax2.set_xticks([1, 4, 8, 16, 24, 32])
    ax2.legend(fontsize=9, loc='lower right')
    ax2.grid(alpha=0.3)
    ax2.text(0.40, 0.22, 'QD < 8：收益线性爬坡\nQD ≥ 8：通道忙满，收益封顶',
             transform=ax2.transAxes, fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'load_profile.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    out = generate_visualization()
    print(f"图已写入: {out}")
