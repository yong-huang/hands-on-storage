"""
COW 快照 · 独立可视化 — 复用演示剧本的快照链状态出图

产出（output/）:
- snapshot_chain.png   快照链：卷/snap1/snap2 三份映射如何分叉共享块
- space_growth.png     空间演化：写入/快照/COW/回滚/删除各步骤的活跃空间

用法: python3 viz.py   （或 ./cow_snapshot.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from cow_snapshot import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

V1_COLOR = '#2c7fb8'      # v1 块
V2_COLOR = '#f39c12'      # v2 块
DEAD_COLOR = '#bdc3c7'    # 已回收块
MAP_COLORS = {'卷(当前)': '#27ae60', 'snap1': '#8e44ad', 'snap2': '#e74c3c'}


def block_color(label: str) -> str:
    return V2_COLOR if label.startswith('v2') else V1_COLOR


def generate_chain_viz(state):
    """快照链：三份映射 → 共享块池，COW 分流一目了然"""
    vol = state.vol
    mappings = [('卷(当前)', state.vol.volume, False),
                ('snap1', state.snap1_map, False),
                ('snap2（已删除）', state.snap2_map, True)]

    all_bids = sorted(set(state.block_labels) | set(vol.blocks))
    fig, ax = plt.subplots(figsize=(13.5, 7))
    ax.set_xlim(0, 14)
    ax.set_ylim(-0.8, 6.6)
    ax.axis('off')

    # ---- 左列：三份映射 ----
    map_pos = {}
    for i, (name, _, dead) in enumerate(mappings):
        y = 5.4 - i * 1.7
        map_pos[name.split('（')[0]] = (1.7, y)
        box = FancyBboxPatch((0.55, y - 0.42), 2.3, 0.84,
                             boxstyle='round,pad=0.06',
                             fc=MAP_COLORS[name.split('（')[0]], alpha=1.0,
                             ec='none')
        ax.add_patch(box)
        ax.text(1.7, y, name, ha='center', va='center', fontsize=11,
                color='white', fontweight='bold')

    # ---- 底行：块池 ----
    bid_x = {}
    for i, bid in enumerate(all_bids):
        x = 4.6 + i * 1.55
        bid_x[bid] = (x, 0.4)
        alive = bid in vol.blocks
        label = state.block_labels.get(bid, '?')
        refs = vol.blocks[bid].ref_count if alive else 0
        fc = block_color(label) if alive else DEAD_COLOR
        ax.add_patch(FancyBboxPatch((x - 0.62, 0.05), 1.24, 0.9,
                                    boxstyle='round,pad=0.05', fc=fc,
                                    alpha=0.92 if alive else 0.45,
                                    ec='#555' if alive else '#999',
                                    ls=':' if not alive else '-',
                                    hatch='//' if not alive else ''))
        ax.text(x, 0.62, f'#{bid} {label[:2]}', ha='center', va='center',
                fontsize=9, color='white', fontweight='bold')
        ax.text(x, 0.3, label, ha='center', va='center', fontsize=7,
                color='white')
        status = f'refs={refs}' if alive else '已回收'
        ax.text(x, -0.32, status, ha='center', va='center', fontsize=8,
                color='#c0392b' if alive else '#777')

    # ---- 映射 → 块 的箭头 ----
    for name, mapping, dead in mappings:
        key = name.split('（')[0]
        mx, my = map_pos[key]
        for lba in sorted(set(mapping.values())):
            bx, by = bid_x[lba]
            arrow = FancyArrowPatch((mx, my - 0.45), (bx, by + 0.95),
                                    arrowstyle='-|>', mutation_scale=11,
                                    color=MAP_COLORS[key],
                                    alpha=0.75 if not dead else 0.30,
                                    lw=1.5 if not dead else 1.1,
                                    ls='-' if not dead else '--',
                                    shrinkA=2, shrinkB=2)
            ax.add_patch(arrow)

    ax.text(7.1, 6.35, 'COW 快照链：三份映射共享一个块池',
            fontsize=14, fontweight='bold', ha='center')
    ax.text(4.6, 1.45,
            '改写 lba1/lba2 时目标块 refs>1 → COW：v2 新块 #4/#5 出生，'
            'v1 旧块留给快照；snap2 删除后独占块归零回收（虚线箭头随之消失）',
            fontsize=9, color='#555')
    ax.text(4.6, -0.75, '灰底斜纹 = 已回收；refs = 引用该块的映射数（卷 + 快照）',
            fontsize=8, color='#888')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'snapshot_chain.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_growth_viz(state):
    """空间演化：每一步事件后的活跃块数与活跃字节"""
    labels = [e.label for e in state.events]
    blocks = [e.alive_blocks for e in state.events]
    kbytes = [e.alive_bytes / 1024 for e in state.events]
    x = range(len(labels))

    fig, ax1 = plt.subplots(figsize=(12, 5.6))
    ax1.step(x, blocks, where='mid', color='#2c7fb8', lw=2.2,
             marker='o', label='活跃块数')
    ax1.set_xlabel('卷的生命线（时间步）')
    ax1.set_ylabel('活跃块数', color='#2c7fb8')
    ax1.tick_params(axis='y', labelcolor='#2c7fb8')
    ax1.set_xticks(list(x))
    ax1.set_xticklabels(labels, fontsize=9)
    ax1.set_ylim(0, 8)
    ax1.grid(alpha=0.3, ls='--')

    ax2 = ax1.twinx()
    ax2.step(x, kbytes, where='mid', color='#e67e22', lw=2.2,
             marker='s', ls='--', label='活跃字节 (KB)')
    ax2.set_ylabel('活跃字节 (KB)', color='#e67e22')
    ax2.tick_params(axis='y', labelcolor='#e67e22')
    ax2.set_ylim(0, 4.2)

    # 关键节点注释
    ax1.annotate('快照零拷贝\n（台阶不动）', (1, blocks[1]),
                 xytext=(1.05, blocks[1] + 1.4), fontsize=9, color='#27ae60',
                 arrowprops=dict(arrowstyle='->', color='#27ae60'))
    ax1.annotate('两次 COW：+2 块', (2, blocks[2]),
                 xytext=(1.7, blocks[2] + 1.4), fontsize=9, color='#c0392b',
                 arrowprops=dict(arrowstyle='->', color='#c0392b'))
    ax1.annotate('删除 snap2：独占块回收', (5, blocks[5]),
                 xytext=(3.6, blocks[5] + 1.4), fontsize=9, color='#8e44ad',
                 arrowprops=dict(arrowstyle='->', color='#8e44ad'))

    ax1.set_title('空间演化：快照不花钱，COW 与回收才动台阶',
                  fontsize=13, fontweight='bold')
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc='upper left', fontsize=9)

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'space_growth.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    st = run_demo(verbose=False)
    generate_chain_viz(st)
    generate_growth_viz(st)
