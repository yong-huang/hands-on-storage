"""COW 文件系统可视化：快照 DAG + 数据块共享 + 写入时复制流程"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np

from cowfs import COWFS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    cowfs = COWFS()

    # 创建文件
    cowfs.create_file('file_A.txt', 'hello world')
    cowfs.create_file('file_B.txt', 'foo bar baz')

    # 快照 1
    cowfs.snapshot('snap_1')

    # 修改文件 A (触发 COW)
    cowfs.write_file('file_A.txt', 'hello universe')

    # 快照 2
    cowfs.snapshot('snap_2')

    # 再修改
    cowfs.write_file('file_A.txt', 'final version')
    cowfs.write_file('file_B.txt', 'updated content')

    # 快照 3
    cowfs.snapshot('snap_3')

    block_info = cowfs.get_block_info()
    snap_tree = cowfs.get_snapshot_tree()

    # ---- Fig 1: 快照 DAG + 写入时复制示意图 ----
    fig1, (ax1a, ax1b) = plt.subplots(1, 2, figsize=(18, 9), gridspec_kw={'width_ratios': [1.2, 1]})

    # 左: 快照 DAG
    ax1a.set_xlim(-1, 10)
    ax1a.set_ylim(-2, 7)
    ax1a.axis('off')

    snap_positions = {
        'root': (2, 6),
        'snap_1': (5, 4),
        'snap_2': (8, 2),
        'snap_3': (5, 0),
    }
    snap_colors = {
        'root': '#f5a623',
        'snap_1': '#4c72b0',
        'snap_2': '#55a868',
        'snap_3': '#c44e52',
    }

    for name, (x, y) in snap_positions.items():
        color = snap_colors[name]
        box = FancyBboxPatch((x - 1, y - 0.5), 2, 1,
                              boxstyle="round,pad=0.15",
                              facecolor=color, edgecolor='white', linewidth=2, alpha=0.85)
        ax1a.add_patch(box)
        ax1a.text(x, y, name, ha='center', va='center', fontsize=11,
                  color='white', fontweight='bold')

    # DAG 边 (parent -> child)
    edges = [('root', 'snap_1'), ('snap_1', 'snap_2'), ('snap_2', 'snap_3')]
    for parent, child in edges:
        px, py = snap_positions[parent]
        cx, cy = snap_positions[child]
        ax1a.annotate('', xy=(cx - 1, cy), xytext=(px + 1, py),
                      arrowprops=dict(arrowstyle='->', color='#888', lw=2.5,
                                      connectionstyle='arc3,rad=0.15'))

    # 标注: COW 事件
    cow_events = [
        (5, 3.0, 'write file_A\n→ COW block', '#c44e52'),
        (8, 1.0, 'write file_A\n→ COW block', '#c44e52'),
        (5, -1.0, 'write A, B\n→ COW blocks', '#c44e52'),
    ]
    for x, y, text, color in cow_events:
        ax1a.text(x, y, text, ha='center', va='center', fontsize=8,
                  color=color, fontstyle='italic',
                  bbox=dict(boxstyle='round,pad=0.3', facecolor='white',
                            edgecolor=color, alpha=0.9))

    ax1a.set_title('Snapshot DAG (Version History)', fontsize=13, fontweight='bold', pad=10)

    # 右: COW 操作流程图
    ax1b.set_xlim(-1, 10)
    ax1b.set_ylim(-2, 8)
    ax1b.axis('off')

    def draw_step(ax, x, y, text, color, w=2.2, h=0.9):
        box = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                              boxstyle="round,pad=0.1",
                              facecolor=color, edgecolor='white', linewidth=2)
        ax.add_patch(box)
        ax.text(x, y, text, ha='center', va='center', fontsize=9,
                color='white', fontweight='bold')

    def arrow(ax, x1, y1, x2, y2, label=''):
        ax.annotate('', xy=(x2, y2), xytext=(x1, y1),
                     arrowprops=dict(arrowstyle='->', color='#666', lw=2))
        if label:
            ax.text((x1 + x2) / 2 + 0.1, (y1 + y2) / 2, label,
                    fontsize=8, color='#888', fontstyle='italic')

    draw_step(ax1b, 2, 7, '1. File exists\nblock ref=1', '#4c72b0')
    draw_step(ax1b, 7, 7, '2. Snapshot taken\nref becomes 2', '#55a868')
    arrow(ax1b, 3.1, 7, 5.9, 7, 'snapshot')

    draw_step(ax1b, 7, 5, '3. Write request\ncheck ref_count', '#f5a623')
    arrow(ax1b, 7, 6.5, 7, 5.5)

    # 分支判断
    draw_step(ax1b, 4, 3, 'ref == 1?\nallocate new', '#c44e52', w=2.5)
    draw_step(ax1b, 8, 3, 'ref > 1?\nCOW: copy + write', '#bd10e0', w=2.5)
    arrow(ax1b, 7, 4.5, 4, 3.5, 'Yes')
    arrow(ax1b, 7, 4.5, 8, 3.5, 'No')

    draw_step(ax1b, 4, 1, '4. Done\nnew block written', '#55a868')
    arrow(ax1b, 4, 2.5, 4, 1.5)

    draw_step(ax1b, 8, 1, '4. Old ref--\nNew block created', '#55a868')
    arrow(ax1b, 8, 2.5, 8, 1.5)

    ax1b.set_title('Copy-on-Write Flow', fontsize=13, fontweight='bold', pad=10)

    fig1.suptitle('COW File System: Snapshots & Copy-on-Write', fontsize=16,
                 fontweight='bold', y=1.02)
    fig1.tight_layout()
    fig1.savefig(os.path.join(OUT_DIR, 'viz_dag.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 2: 数据块共享分析 ----
    fig2, (ax2a, ax2b) = plt.subplots(1, 2, figsize=(16, 7))

    # 收集所有块及其引用计数
    blocks = cowfs.get_block_info()
    if blocks:
        ref_data = blocks
        block_ids = list(ref_data.keys())
        ref_counts = [ref_data[bid]['ref_count'] for bid in block_ids]
        block_data_preview = [ref_data[bid]['data'][:15] for bid in block_ids]
    else:
        block_ids = ['B1', 'B2', 'B3', 'B4']
        ref_counts = [1, 2, 3, 1]
        block_data_preview = ['hello world', 'hello worl', 'foo bar ba', 'final vers']

    # 左: 引用计数柱状图
    colors_ref = ['#55a868' if rc == 1 else '#f5a623' if rc == 2 else '#c44e52'
                  for rc in ref_counts]
    y_pos = range(len(block_ids))
    bars = ax2a.barh(y_pos, ref_counts, color=colors_ref, edgecolor='white', height=0.6)
    ax2a.set_yticks(y_pos)
    ax2a.set_yticklabels([f'{bid}: {bd}' for bid, bd in zip(block_ids, block_data_preview)],
                        fontsize=9, fontfamily='monospace')
    ax2a.set_xlabel('Reference Count')
    ax2a.set_title('Block Reference Counts', fontsize=12, fontweight='bold')

    for bar, val in zip(bars, ref_counts):
        ax2a.text(bar.get_width() + 0.05, bar.get_y() + bar.get_height() / 2,
                  f'ref={val}', va='center', fontsize=9, fontweight='bold')

    # 图例
    legend_items = [
        mpatches.Patch(color='#55a868', label='Unique (ref=1)'),
        mpatches.Patch(color='#f5a623', label='Shared (ref=2)'),
        mpatches.Patch(color='#c44e52', label='Highly Shared (ref>2)'),
    ]
    ax2a.legend(handles=legend_items, loc='lower right', fontsize=9)

    # 右: 快照文件版本对比
    if snap_tree:
        # 统计每个快照的文件数
        snap_names = [s[1] for s in snap_tree]
        # 从 COWFS 内部获取快照数据
        snapshot_objs = list(cowfs.snapshot_tree)

        if snapshot_objs:
            snap_names_local = [s.name for s in snapshot_objs]
            file_counts = [len(s.files) for s in snapshot_objs]

            colors_snap = ['#f5a623'] + ['#4c72b0', '#55a868', '#c44e52'][:len(snapshot_objs) - 1]
            # 确保颜色列表足够长
            while len(colors_snap) < len(snapshot_objs):
                colors_snap.append('#8172b2')

            ax2b.barh(range(len(snapshot_objs)), file_counts,
                        color=colors_snap[:len(snapshot_objs)],
                        edgecolor='white', height=0.5)
            ax2b.set_yticks(range(len(snapshot_objs)))
            ax2b.set_yticklabels(snap_names_local, fontsize=10)
            ax2b.set_xlabel('Files in Snapshot')
            ax2b.set_title('Files per Snapshot', fontsize=12, fontweight='bold')
            ax2b.grid(axis='x', alpha=0.3)

            for i, (name, count) in enumerate(zip(snap_names_local, file_counts)):
                ax2b.text(count + 0.05, i, str(count), va='center', fontsize=10, fontweight='bold')
        else:
            ax2b.text(0.5, 0.5, 'No snapshot data', ha='center', fontsize=14, color='gray')
            ax2b.axis('off')
    else:
        ax2b.text(0.5, 0.5, 'No snapshot data', ha='center', fontsize=14, color='gray')
        ax2b.axis('off')

    fig2.tight_layout()
    fig2.savefig(os.path.join(OUT_DIR, 'viz_blocks.png'), dpi=150)

    print("Saved: viz_dag.png, viz_blocks.png")


if __name__ == '__main__':
    main()
