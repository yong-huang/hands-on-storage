"""
一致性哈希 · 独立可视化 — 复用演示剧本的环状态出图

产出（output/）:
- ring_dist.png           哈希环展平视图：vnode 落点 + key 归属 + 迁移高亮
- migration_compare.png   加/删节点时 取模 vs 一致性哈希 的迁移率对比

用法: python3 viz.py   （或 ./consistent_hash.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from consistent_hash import run_demo, _hash

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

NODE_COLOR = {'node-A': '#3b6fb6', 'node-B': '#f59a23',
              'node-C': '#2e9e63', 'node-D': '#9b59b6'}


def generate_ring_viz(st):
    """哈希环展平成 [0,1) 区间：上=3 节点归属，下=加 node-D 后迁移高亮。"""
    keys = st.keys
    pos = np.array([_hash(k) / 2**32 for k in keys])
    vnode3 = st.ring3.vnode_positions()

    fig, axs = plt.subplots(2, 1, figsize=(14, 7.6), sharex=True,
                            gridspec_kw={'height_ratios': [1.15, 1],
                                         'hspace': 0.34})
    fig.suptitle('哈希环展平视图（0 ~ 2³²，vnode=100/节点，10000 个块 key）',
                 fontsize=14, fontweight='bold')

    # ---- 上：3 节点时每个 key 的归属 ----
    ax = axs[0]
    for node in ['node-A', 'node-B', 'node-C']:
        sel = np.array([st.assign3[k] == node for k in keys])
        ax.scatter(pos[sel], np.full(sel.sum(), 0.62), s=1.6, alpha=0.45,
                   color=NODE_COLOR[node], label=f'{node}（{sel.sum()} 块）')
        # vnode 落点：底部短竖线
        ax.plot(vnode3[node], np.full(len(vnode3[node]), 0.10), '|',
                color=NODE_COLOR[node], ms=7, mew=1.4)
    ax.set_ylim(0, 1)
    ax.set_yticks([])
    ax.set_title('3 节点：key 归顺时针第一个 vnode（下方短竖线 = vnode 落点）',
                 fontsize=11, fontweight='bold')
    ax.legend(loc='upper center', ncol=3, fontsize=9, framealpha=0.9,
              markerscale=6)

    # ---- 下：加 node-D 后，只有相邻弧段的 key 换主 ----
    ax = axs[1]
    moved = np.array([st.assign3[k] != st.assign4[k] for k in keys])
    stayed = ~moved
    ax.scatter(pos[stayed], np.full(int(stayed.sum()), 0.62), s=1.6,
               alpha=0.30, color='#95a5a6', label=f'原地不动（{int(stayed.sum())} 块）')
    ax.scatter(pos[moved], np.full(int(moved.sum()), 0.62), s=5,
               alpha=0.85, color='#c0392b', marker='x',
               label=f'迁给 node-D（{int(moved.sum())} 块，{moved.mean():.1%}）')
    vnode4 = st.vnode4_pos
    for node in ['node-A', 'node-B', 'node-C', 'node-D']:
        ax.plot(vnode4[node], np.full(len(vnode4[node]), 0.10), '|',
                color=NODE_COLOR[node], ms=7, mew=1.4,
                label=f'{node} vnode' if node == 'node-D' else None)
    ax.set_ylim(0, 1)
    ax.set_yticks([])
    ax.set_xlabel('环位置（哈希值 / 2³²）', fontsize=10)
    ax.set_title('加入 node-D：只有它顺时针相邻弧段的 key 换主，其余原地不动',
                 fontsize=11, fontweight='bold')
    ax.legend(loc='upper center', ncol=2, fontsize=9, framealpha=0.9)
    ax.set_xlim(-0.01, 1.01)

    fig.subplots_adjust(left=0.045, right=0.98, top=0.90, bottom=0.09)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'ring_dist.png')
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_migration_viz(st):
    """取模 vs 一致性哈希：加/删 1 节点的迁移率对比柱。"""
    scenes = ['加 1 节点（3→4）', '删 1 节点（4→3）']
    mod = [st.mod_add[2] * 100, st.mod_rm[2] * 100]
    ch = [st.ch_add[2] * 100, st.ch_rm[2] * 100]

    x = np.arange(len(scenes))
    w = 0.34
    fig, ax = plt.subplots(figsize=(11, 6.2))
    b1 = ax.bar(x - w / 2, mod, w, color='#e67e22', label='hash % N 取模')
    b2 = ax.bar(x + w / 2, ch, w, color='#3b6fb6', label='一致性哈希（vnode=100）')
    for bars in (b1, b2):
        for r in bars:
            ax.text(r.get_x() + r.get_width() / 2, r.get_height() + 1.2,
                    f'{r.get_height():.1f}%', ha='center', fontsize=11,
                    fontweight='bold')

    # 理论参考线：一致性哈希迁移 ≈ 1/N
    ax.axhline(25, color='#3b6fb6', ls=':', lw=1.3, alpha=0.8)
    ax.text(1.46, 26.5, '理论 ~1/N = 25%', color='#3b6fb6', fontsize=9,
            ha='right')

    ax.set_xticks(x)
    ax.set_xticklabels(scenes, fontsize=12)
    ax.set_ylabel('需要搬家的 key 比例 (%)', fontsize=11)
    ax.set_ylim(0, 92)
    ax.set_title(f'节点增删迁移率对比（{len(st.keys)} 个块 key，同一哈希函数）',
                 fontsize=13, fontweight='bold')
    ax.legend(fontsize=10, loc='upper left')
    ax.grid(axis='y', alpha=0.3)

    note = (f'取模换模几乎全体重排；哈希环只动相邻弧段 —— '
            f'加节点少迁 {mod[0] - ch[0]:.1f} 个百分点')
    fig.text(0.5, 0.015, note, ha='center', fontsize=10, color='#444')
    fig.subplots_adjust(left=0.09, right=0.97, top=0.90, bottom=0.12)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'migration_compare.png')
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    state = run_demo(verbose=False)
    generate_ring_viz(state)
    generate_migration_viz(state)
