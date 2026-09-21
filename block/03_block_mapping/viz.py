"""
块设备映射表 · 独立可视化 — 复用演示剧本的映射状态出图

产出（output/）:
- mapping_heatmap.png  物理块状态时间线 + LBA->PBA 映射分布热力图
- mapping_trace.png    代表性 LBA 的 PBA 迁移轨迹

用法: python3 viz.py   （或 ./block_mapping.sh observe）
"""

import os
from collections import defaultdict

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from block_mapping import run_demo, NUM_LBA, NUM_PBA

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def viz_heatmap(m):
    """映射表分布热力图：
    (左) 物理块状态时间线：y=PBA, x=step, 颜色=FREE/ACTIVE/STALE
    (右) LBA->PBA 映射矩阵：cell 颜色 = 该映射被更新次数（越亮越热点）
    """
    snap = np.array(m.snapshots).T          # (NUM_PBA, steps)
    fig, axes = plt.subplots(1, 2, figsize=(17, 7))

    ax = axes[0]
    cmap = matplotlib.colors.ListedColormap(['#e0e0e0', '#2e7d32', '#ff8f00'])
    ax.imshow(snap, cmap=cmap, aspect='auto', interpolation='nearest',
              vmin=0, vmax=2)
    ax.set_title('物理块状态时间线（y=PBA，x=操作步）', fontsize=13,
                 fontweight='bold', pad=12)
    ax.set_xlabel('操作步 (step)', fontsize=11)
    ax.set_ylabel('物理块地址 PBA', fontsize=11)
    ax.invert_yaxis()
    ax.legend(handles=[
        Patch(facecolor='#e0e0e0', label='FREE'),
        Patch(facecolor='#2e7d32', label='ACTIVE'),
        Patch(facecolor='#ff8f00', label='STALE(垃圾)'),
    ], loc='upper right', fontsize=9)
    ax.text(0.02, -0.06,
            '更新落新块 → 旧块变 stale（橙色）；复用后回 FREE',
            transform=ax.transAxes, fontsize=9, color='#333')

    ax = axes[1]
    count = defaultdict(int)
    for h in m.history:
        if h["op"] == "map":
            count[(h["lba"], h["pba"])] += 1
    mat = np.zeros((NUM_LBA, NUM_PBA))
    for (lba, pba), c in count.items():
        mat[lba, pba] = c
    ax.imshow(mat, cmap='YlOrRd', aspect='auto', interpolation='nearest')
    ax.set_title('映射表分布（y=LBA，x=PBA，越亮更新越频繁）', fontsize=13,
                 fontweight='bold', pad=12)
    ax.set_xlabel('物理块地址 PBA', fontsize=11)
    ax.set_ylabel('逻辑块地址 LBA', fontsize=11)
    cb = plt.colorbar(ax.images[0], ax=ax, fraction=0.046)
    cb.set_label('映射更新次数', fontsize=9)
    ax.invert_yaxis()
    s = m.stats()
    ax.text(0.02, -0.06,
            f'映射条目 {s["mapped"]}  |  active={s["active"]}  '
            f'stale={s["stale"]}  free={s["free"]}',
            transform=ax.transAxes, fontsize=9, color='#333')

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'mapping_heatmap.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def viz_trace(m):
    """映射变化轨迹：跟踪几个 LBA 的 PBA 随时间的变化（断线=未映射）。"""
    targets = [3, 7, 15, 23, 30, 35]
    colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#17becf']
    fig, ax = plt.subplots(figsize=(14, 6))

    for t, c in zip(targets, colors):
        xs, ys = [], []
        for h in m.history:
            if h["lba"] != t:
                continue
            xs.append(h["step"])
            ys.append(h["pba"])
            if h["op"] == "unmap":
                xs.append(h["step"])
                ys.append(None)              # 断线：此刻未映射
        ax.plot(xs, ys, marker='o', markersize=4, lw=1.6, color=c,
                label=f'LBA {t}')

    ax.set_title('映射变化轨迹：LBA 的 PBA 随时间迁移', fontsize=14,
                 fontweight='bold', pad=14)
    ax.set_xlabel('操作步 (step)', fontsize=11)
    ax.set_ylabel('物理块地址 PBA', fontsize=11)
    ax.set_ylim(-1, NUM_PBA)
    ax.legend(ncol=3, fontsize=10)
    ax.text(0.01, -0.1,
            '每个更新都让 LBA 跳到新的 PBA（out-of-place）；断线处 = unmap 后未重新映射',
            transform=ax.transAxes, fontsize=9.5, color='#333')

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'mapping_trace.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    m = run_demo(verbose=False)
    viz_heatmap(m)
    viz_trace(m)
