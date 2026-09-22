"""
快照树 · 独立可视化 — 复用演示剧本的树状态出图

产出（output/）:
- tree_structure.png     快照树：谁依赖谁、哪里分叉、叶子删除回收
- space_by_snapshot.png  各快照独占/共享空间堆叠条

用法: python3 viz.py   （或 ./snapshot_tree.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

from snapshot_tree import run_demo, VOLUME

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def _node_box(ax, x, y, name, excl, shared, deleted=False, w=1.7, h=0.78):
    color = '#aab4bd' if deleted else ('#3b6fb6' if name == VOLUME else '#2e8b57')
    box = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                         boxstyle='round,pad=0.06', fc='white',
                         ec=color, lw=2.2 if not deleted else 1.4,
                         linestyle='--' if deleted else '-', zorder=3)
    ax.add_patch(box)
    ax.text(x, y + 0.14, name, ha='center', va='center', fontsize=12,
            fontweight='bold', color=color, zorder=4)
    sub = f'独占 {excl} · 共享 {shared}' + ('（删除前）' if deleted else '')
    ax.text(x, y - 0.16, sub, ha='center', va='center', fontsize=9,
            color='#555' if not deleted else '#98a1a8', zorder=4)


def generate_tree_viz(st):
    fig, ax = plt.subplots(figsize=(13, 6.4))
    pos = {VOLUME: (1.6, 3.0), 's1': (4.6, 3.0), 's2a': (7.8, 4.0), 's2b': (7.8, 2.0)}
    tree = st.tree

    # 边：pre 结构里的父子关系（含已删节点，虚线示其历史位置）
    for name, info in st.pre_nodes.items():
        if info['parent'] is None:
            continue
        x1, y1 = pos[info['parent']]
        x2, y2 = pos[name]
        gone = name in st.deleted
        ax.add_patch(FancyArrowPatch((x1 + 0.9, y1), (x2 - 0.9, y2),
                     arrowstyle='-|>', mutation_scale=16,
                     color='#b9c2ca' if gone else '#5d6d7e',
                     linestyle='--' if gone else '-', lw=1.6, zorder=1))
        mid = ((x1 + x2) / 2, (y1 + y2) / 2 + 0.16)
        ax.text(*mid, 'branch() 分叉' if not gone else 'delete() 已删',
                ha='center', fontsize=8.5,
                color='#98a1a8' if gone else '#5d6d7e')

    for name, (x, y) in pos.items():
        if name in st.deleted:
            e, s = st.pre_usage[name]
            _node_box(ax, x, y, name + '（叶子）', e, s, deleted=True)
            ax.text(x, y - 0.72, f'独占 {st.deleted[name]} 块 refcount 归零回收',
                    ha='center', fontsize=8.5, color='#c0392b')
        else:
            e, s = tree.usage(name)
            label = name if name == VOLUME else name + ('（中间·删除被拒）' if tree.nodes[name].children else '（叶子）')
            _node_box(ax, x, y, label, e, s)

    ax.text(4.6, 1.05, '树根 = 工作卷 · create() 挂一级快照 · branch() 级联分叉',
            ha='center', fontsize=9.5, color='#444')
    ax.text(4.6, 0.62, f'块池 {st.pool_size_before} -> {st.pool_size_after} 块：'
            f'删叶子的收益只有独占块，共享块留给 still-alive 的 s1 / s2b',
            ha='center', fontsize=9.5, color='#c0392b')
    ax.set_xlim(0, 9.6)
    ax.set_ylim(0.2, 4.8)
    ax.axis('off')
    ax.set_title('快照树：谁依赖谁、哪里分叉（演示终态，s2a 已删）',
                 fontsize=14, fontweight='bold')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'tree_structure.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_space_viz(st):
    names = ['volume', 's1', 's2a', 's2b']
    excl = [st.pre_usage[n][0] for n in names]
    shared = [st.pre_usage[n][1] for n in names]
    deleted_mask = [n in st.deleted for n in names]

    fig, ax = plt.subplots(figsize=(11, 6))
    x = range(len(names))
    bars1 = ax.bar(x, excl, width=0.56, color='#f59a23', label='独占块（计入占用）')
    bars2 = ax.bar(x, shared, width=0.56, bottom=excl, color='#3b6fb6',
                   alpha=0.82, label='共享块（不计入占用）')
    for i, (e, s) in enumerate(zip(excl, shared)):
        if e:
            ax.text(i, e / 2, str(e), ha='center', va='center',
                    color='white', fontsize=12, fontweight='bold')
        ax.text(i, e + s / 2, str(s), ha='center', va='center',
                color='white', fontsize=12, fontweight='bold')
        total = e + s
        note = f'引用 {total} 块'
        if deleted_mask[i]:
            note = f'已删除：{st.deleted[names[i]]} 独占块回收'
        ax.text(i, total + 0.25, note, ha='center', fontsize=9.5,
                color='#c0392b' if deleted_mask[i] else '#333')
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, fontsize=11)
    ax.set_ylabel('块数')
    ax.set_ylim(0, max(e + s for e, s in zip(excl, shared)) + 1.6)
    ax.set_title('各快照空间占用 = 独占块数（共享块不计入，删除前快照）',
                 fontsize=13.5, fontweight='bold')
    ax.legend(fontsize=10, loc='upper left')
    ax.grid(axis='y', alpha=0.25, ls='--')
    ax.set_axisbelow(True)
    ax.text(0.99, 0.97, f'删除 s2a：池 {st.pool_size_before} -> {st.pool_size_after} 块\n'
            '三次快照零拷贝：引用 +1 而已',
            transform=ax.transAxes, ha='right', va='top', fontsize=9.5,
            color='#444', bbox=dict(boxstyle='round,pad=0.45', fc='#f4f6f7', ec='#bdc3c7'))
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'space_by_snapshot.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    state = run_demo(verbose=False)
    generate_tree_viz(state)
    generate_space_viz(state)
