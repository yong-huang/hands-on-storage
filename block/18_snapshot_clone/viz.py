"""
快照克隆 · 独立可视化 — 复用演示剧本的克隆状态出图

产出（output/）:
- clone_relation.png  原卷/快照/克隆 三视图逐 LBA 的共享与分叉
- diff_heatmap.png    diff 位图热力图（按 LBA 标记差异）

用法: python3 viz.py   （或 ./snapshot_clone.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch, Rectangle

from snapshot_clone import run_demo, NUM_LBA

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

# 0 共享(三方同块) 1 快照独持(旧块) 2 卷新写 3 克隆新写 4 稀疏
CAT_COLORS = ['#4c9f70', '#b8c2cc', '#3b6fb6', '#f59a23', '#f2f4f6']
CAT_NAMES = ['三方共享块', '仅快照持有(旧值)', '原卷新写', '克隆新写', '稀疏未写']


def _classify(st, lba):
    vol_id = st.vol.table.get(lba)
    snap_id = st.snap.table.get(lba)
    clone_id = st.clone.table.get(lba)
    if vol_id is None and clone_id is None:
        return 4
    if vol_id is not None and vol_id == snap_id == clone_id:
        return 0
    if vol_id is None or clone_id is None:
        return 3 if clone_id is not None and vol_id is None else 2
    if vol_id == clone_id:
        return 0
    if snap_id == clone_id:
        return 2          # 卷改了，克隆仍持旧块
    if snap_id == vol_id:
        return 3          # 克隆改了，卷仍持旧块
    return 1              # 两边都改（快照独持旧块），如 LBA3


def generate_relation_viz(st):
    fig, ax = plt.subplots(figsize=(13, 4.6))
    rows = ['原卷 vol', '快照 snap1', '克隆 clone1']
    views = [st.vol, st.snap, st.clone]
    for r, view in enumerate(views):
        for lba in range(NUM_LBA):
            bid = view.table.get(lba)
            color = '#ffffff' if bid is None else CAT_COLORS[_classify(st, lba)]
            ax.add_patch(Rectangle((lba, 2 - r), 0.92, 0.82,
                                   facecolor=color, edgecolor='#d5dbdf', lw=0.6))
            if bid is not None:
                ax.text(lba + 0.46, 2 - r + 0.41, str(bid), ha='center',
                        va='center', fontsize=6.2, color='white')
        ax.text(-0.5, 2 - r + 0.41, rows[r], ha='right', va='center', fontsize=11)
    for lba in range(NUM_LBA):
        if st.bitmap[lba]:
            ax.add_patch(Rectangle((lba, 3.08), 0.92, 0.16,
                                   facecolor='#c0392b', edgecolor='none'))
            ax.text(lba + 0.46, 3.42, str(lba), ha='center', fontsize=7.5,
                    color='#c0392b')
    ax.set_xlim(-3.4, NUM_LBA)
    ax.set_ylim(-0.55, 3.75)
    ax.axis('off')
    ax.set_title(f'克隆关系：三方逐 LBA 对齐（格内数字 = 物理块号，顶部红条 = diff 位图差异位）',
                 fontsize=13, fontweight='bold', loc='left')
    ax.legend(handles=[Patch(facecolor=CAT_COLORS[i], label=CAT_NAMES[i])
                       for i in range(5)],
              loc='lower left', bbox_to_anchor=(0.0, -0.02), ncol=5, fontsize=9,
              frameon=False)
    ax.text(NUM_LBA - 0.4, -0.42,
            f'克隆创建零拷贝：初始 20 块全部引用 +1；写时才分配新块（橙）',
            ha='right', fontsize=9, color='#444')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'clone_relation.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_heatmap_viz(st):
    cols, rows_n = 8, 4
    grid = np.array(st.bitmap, dtype=float).reshape(rows_n, cols)
    fig, ax = plt.subplots(figsize=(9.5, 5.4))
    cmap = matplotlib.colors.ListedColormap(['#eef1f3', '#c0392b'])
    ax.imshow(grid, cmap=cmap, vmin=0, vmax=1, aspect='equal',
              interpolation='nearest')
    ax.set_xticks(np.arange(-0.5, cols, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, rows_n, 1), minor=True)
    ax.grid(which='minor', color='white', linewidth=1.6)
    ax.tick_params(which='minor', size=0)
    for lba in range(NUM_LBA):
        r, c = divmod(lba, cols)
        diff = st.bitmap[lba] == 1
        ax.text(c, r - 0.16, f'{lba}', ha='center', va='center', fontsize=9,
                fontweight='bold' if diff else 'normal',
                color='white' if diff else '#555')
        tag = ''
        if lba in st.vol_writes and lba in st.clone_writes:
            tag = '双写'
        elif lba in st.vol_writes:
            tag = '卷写'
        elif lba in st.clone_writes:
            tag = '克写'
        ax.text(c, r + 0.22, tag, ha='center', va='center', fontsize=7.5,
                color='#ffe3e0' if diff else '#999')
    ax.set_xticks(range(cols))
    ax.set_xticklabels([f'c{c}' for c in range(cols)], fontsize=8)
    ax.set_yticks(range(rows_n))
    ax.set_yticklabels([f'r{r}' for r in range(rows_n)], fontsize=8)
    ax.set_title(f'diff 位图热力图：差异 {st.diff} 个 LBA / 共享 {st.shared} 块',
                 fontsize=13, fontweight='bold')
    ax.text(0.99, -0.14,
            'popcount(bitmap) == 差异块数 == 6；双写 = 两边各写各的新块（如 LBA3）',
            transform=ax.transAxes, ha='right', fontsize=9, color='#444')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'diff_heatmap.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    state = run_demo(verbose=False)
    generate_relation_viz(state)
    generate_heatmap_viz(state)
