"""MinFS 可视化：磁盘布局 + Inode 表 + 文件系统操作流程"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch
import numpy as np

from minfs import MinFS, TOTAL_BLOCKS, BLOCK_SIZE, DATA_START, INODE_COUNT

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fs = MinFS()
    fs.mkfs()

    # 创建文件和目录
    fs.mkdir("/dir1")
    fs.mkdir("/dir1/subdir")
    fs.mkdir("/dir2")
    fs.touch("/file1.txt")
    fs.touch("/file2.txt")
    fs.touch("/dir1/file3.txt")

    # 写入文件
    fd = fs.open("/file1.txt", "w")
    fs.write(fd, b"Hello, MinFS world! " * 3)
    fs.close(fd)

    fd = fs.open("/file2.txt", "w")
    fs.write(fd, b"This is file 2 content.")
    fs.close(fd)

    fd = fs.open("/dir1/file3.txt", "w")
    fs.write(fd, b"Nested file content here.")
    fs.close(fd)

    # ---- Fig 1: 磁盘布局 ----
    fig1, ax1 = plt.subplots(figsize=(18, 5))
    ax1.set_xlim(-0.5, TOTAL_BLOCKS + 0.5)
    ax1.set_ylim(-1.5, 2.5)
    ax1.axis('off')

    # 颜色方案
    zone_colors = {
        'superblock': '#c44e52',
        'inode_bitmap': '#4c72b0',
        'data_bitmap': '#55a868',
        'inode_table': '#8172b2',
        'dir_data': '#f5a623',
        'file_data': '#2ca02c',
        'free': '#f0f0f0',
    }

    # 确定每个块的类型
    block_types = ['free'] * TOTAL_BLOCKS

    # 元数据区域 (0-4)
    block_types[0] = 'superblock'
    block_types[1] = 'inode_bitmap'
    block_types[2] = 'data_bitmap'
    block_types[3] = 'inode_table'
    block_types[4] = 'inode_table'

    # 数据区域: 从 fs 内部获取
    used_blocks = set()
    for ino in range(INODE_COUNT):
        inode = fs.inodes[ino]
        if inode.type != 0:  # 已使用
            for bn in inode.used_blocks():
                if bn < TOTAL_BLOCKS:
                    block_types[bn] = 'dir_data' if inode.type == 2 else 'file_data'
                    used_blocks.add(bn)

    # 画块
    block_w = 0.9
    block_h = 1.2
    for i in range(TOTAL_BLOCKS):
        x = i * (block_w + 0.08)
        color = zone_colors.get(block_types[i], '#f0f0f0')
        rect = plt.Rectangle((x, 0), block_w, block_h,
                              facecolor=color, edgecolor='white', linewidth=1)
        ax1.add_patch(rect)

        # 块编号
        if block_types[i] != 'free' or i < DATA_START:
            ax1.text(x + block_w / 2, block_h / 2, str(i),
                     ha='center', va='center', fontsize=5,
                     color='white' if block_types[i] != 'free' else '#999',
                     fontweight='bold')

    # 区域标注
    zone_labels = [
        (0, 1, 'SB', 'superblock'),
        (1, 2, 'IB', 'inode_bitmap'),
        (2, 3, 'DB', 'data_bitmap'),
        (3, 5, 'InodeTbl', 'inode_table'),
    ]
    for start, end, label, key in zone_labels:
        cx = (start + end) / 2 * (block_w + 0.08)
        ax1.text(cx, block_h + 0.4, label, ha='center', fontsize=8,
                 fontweight='bold', color=zone_colors[key])
        # 下划线
        ax1.plot([start * (block_w + 0.08) - 0.04, end * (block_w + 0.08) - 0.04],
                 [block_h + 0.1, block_h + 0.1], color=zone_colors[key], linewidth=2)

    ax1.text(DATA_START * (block_w + 0.08) / 2 + 2, block_h + 0.4, 'Data Blocks',
             ha='center', fontsize=8, fontweight='bold', color='#333')

    # 统计信息
    n_used = sum(1 for t in block_types if t != 'free')
    n_free = TOTAL_BLOCKS - n_used
    ax1.text(TOTAL_BLOCKS * 0.55, -0.6,
             f'Total: {TOTAL_BLOCKS} blocks ({BLOCK_SIZE}B each)  |  '
             f'Used: {n_used}  |  Free: {n_free}  |  '
             f'Utilization: {n_used / TOTAL_BLOCKS * 100:.1f}%',
             fontsize=10, color='#555')

    # 图例
    legend_items = [mpatches.Patch(color=c, label=k.capitalize())
                    for k, c in zone_colors.items() if k != 'free']
    legend_items.append(mpatches.Patch(color='#f0f0f0', edgecolor='#ddd', label='Free'))
    ax1.legend(handles=legend_items, loc='upper right', ncol=3, fontsize=9, framealpha=0.9)

    ax1.set_title('MinFS Disk Layout', fontsize=15, fontweight='bold', pad=15)
    fig1.tight_layout()
    fig1.savefig(os.path.join(OUT_DIR, 'viz_layout.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 2: Inode 表 ----
    fig2, ax2 = plt.subplots(figsize=(16, 6))
    ax2.set_xlim(-0.5, 9)
    ax2.set_ylim(-1, INODE_COUNT + 1)
    ax2.axis('off')

    columns = ['Ino', 'Type', 'Size', 'Links', 'Direct Blocks']
    col_x = [0, 1.2, 2.4, 3.6, 5.0]

    # 表头
    for ci, col in enumerate(columns):
        ax2.text(col_x[ci], INODE_COUNT, col, ha='center', va='center',
                 fontsize=11, fontweight='bold', color='#333')
    # 表头下划线
    ax2.plot([-0.3, 9], [INODE_COUNT - 0.4, INODE_COUNT - 0.4], color='#333', linewidth=1.5)

    type_names = {0: 'Free', 1: 'File', 2: 'Dir'}
    type_colors = {0: '#eeeeee', 1: '#2ca02c', 2: '#f5a623'}

    for ino in range(INODE_COUNT):
        inode = fs.inodes[ino]
        y = INODE_COUNT - 1 - ino
        ino_type = inode.type

        # 行背景
        if ino_type != 0:
            ax2.add_patch(plt.Rectangle((-0.3, y - 0.35), 9.3, 0.7,
                                        facecolor=type_colors[ino_type], alpha=0.1))

        # Ino
        ax2.text(col_x[0], y, str(ino), ha='center', va='center',
                 fontsize=10, fontfamily='monospace',
                 color=type_colors[ino_type], fontweight='bold')
        # Type
        ax2.text(col_x[1], y, type_names[ino_type], ha='center', va='center',
                 fontsize=10, color=type_colors[ino_type])
        # Size
        size_str = str(inode.size) if ino_type != 0 else '-'
        ax2.text(col_x[2], y, size_str, ha='center', va='center',
                 fontsize=10, fontfamily='monospace')
        # Links
        ax2.text(col_x[3], y, str(inode.link_count), ha='center', va='center',
                 fontsize=10, fontfamily='monospace')
        # Direct Blocks
        blocks = inode.used_blocks()
        blocks_str = ', '.join(str(b) for b in blocks[:8]) if blocks else '-'
        ax2.text(col_x[4], y, blocks_str, ha='left', va='center',
                 fontsize=9, fontfamily='monospace', color='#555')

        # 行分隔线
        ax2.plot([-0.3, 9], [y - 0.35, y - 0.35], color='#eee', linewidth=0.5)

    # 图例
    legend_items = [mpatches.Patch(color=type_colors[k], alpha=0.3, label=f'{v}')
                    for k, v in type_names.items() if k != 0]
    ax2.legend(handles=legend_items, loc='lower right', fontsize=10, framealpha=0.9)

    ax2.set_title('MinFS Inode Table', fontsize=15, fontweight='bold', pad=15)
    fig2.tight_layout()
    fig2.savefig(os.path.join(OUT_DIR, 'viz_inodes.png'), dpi=150)

    # ---- Fig 3: MinFS 架构层次图 ----
    fig3, ax3 = plt.subplots(figsize=(16, 8))
    ax3.set_xlim(-1, 11)
    ax3.set_ylim(-2, 10)
    ax3.axis('off')

    def draw_layer(ax, x, y, w, h, label, color, details=''):
        box = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                              boxstyle="round,pad=0.15",
                              facecolor=color, edgecolor='white', linewidth=2, alpha=0.85)
        ax.add_patch(box)
        ax.text(x, y + 0.2 if details else y, label, ha='center', va='center',
                fontsize=11, color='white', fontweight='bold')
        if details:
            ax.text(x, y - 0.25, details, ha='center', va='center',
                    fontsize=8, color='white', alpha=0.8)

    # 层次结构 (自下而上)
    draw_layer(ax3, 5, 8, 8, 1.2, 'User Space', '#4c72b0',
               'open() / read() / write() / mkdir()')

    draw_layer(ax3, 5, 6, 8, 1.2, 'VFS Layer', '#55a868',
               'path resolution → inode lookup')

    draw_layer(ax3, 5, 4, 8, 1.2, 'MinFS Core', '#f5a623',
               'inode management + block allocation')

    # 底层: 磁盘
    sub_blocks = ['SB', 'IBmap', 'DBmap', 'Inodes', 'Data', '...', 'Data']
    for i, label in enumerate(sub_blocks):
        x = 1 + i * 1.3
        color = '#c44e52' if i < 1 else '#8172b2' if i < 3 else '#2ca02c'
        if label == 'Inodes':
            color = '#8172b2'
        elif label == 'Data' or label == '...':
            color = '#2ca02c'
        draw_layer(ax3, x, 2, 1.1, 0.8, label, color)

    draw_layer(ax3, 5, 0.5, 9, 0.6, 'Block Device (64 x 256B = 16KB)', '#666')

    # 箭头
    for y_from, y_to in [(7.4, 6.6), (5.4, 4.6), (3.4, 2.6), (2.6, 0.8)]:
        ax3.annotate('', xy=(5, y_to), xytext=(5, y_from),
                     arrowprops=dict(arrowstyle='->', color='#888', lw=2.5))

    # 侧面标注
    annotations = [
        (9.5, 8, 'fd = open(path, mode)\nfs.read(fd, size)\nfs.write(fd, data)', '#4c72b0'),
        (9.5, 6, 'VFS resolves /dir/file\n→ inode number', '#55a868'),
        (9.5, 4, 'Alloc blocks via bitmap\nRead/write via inode', '#f5a623'),
        (9.5, 2, 'Direct block pointers\n256 bytes per block', '#666'),
    ]
    for x, y, text, color in annotations:
        ax3.text(x, y, text, ha='left', va='center', fontsize=9,
                 color=color, fontfamily='monospace',
                 bbox=dict(boxstyle='round,pad=0.3', facecolor='white',
                           edgecolor=color, alpha=0.9))

    ax3.set_title('MinFS Architecture Overview', fontsize=16, fontweight='bold', pad=15)
    fig3.tight_layout()
    fig3.savefig(os.path.join(OUT_DIR, 'viz_architecture.png'), dpi=150)

    print("Saved: viz_layout.png, viz_inodes.png, viz_architecture.png")


if __name__ == '__main__':
    main()
