"""VFS 虚拟文件系统可视化：目录树结构 + 节点类型统计 + Inode 共享关系"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch
import numpy as np

from vfs import VFS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


def build_demo_fs():
    """构建一个丰富的演示文件系统"""
    vfs = VFS()

    # 目录 (VFS root 已自动创建)
    vfs.mkdir("/home")
    vfs.mkdir("/home/alice")
    vfs.mkdir("/home/bob")
    vfs.mkdir("/etc")
    vfs.mkdir("/etc/nginx")
    vfs.mkdir("/var")
    vfs.mkdir("/var/log")
    vfs.mkdir("/tmp")
    vfs.mkdir("/proc")

    # 文件
    vfs.touch("/home/alice/readme.txt", "rw-r--r--")
    vfs.touch("/home/alice/project.py", "rwx------")
    vfs.touch("/home/bob/notes.md", "rw-r--r--")
    vfs.touch("/etc/hosts", "rw-r--r--")
    vfs.touch("/etc/nginx/nginx.conf", "rw-r-----")
    vfs.touch("/var/log/syslog", "rw-r-----")

    # 符号链接
    vfs.ln("/var/log/syslog", "/home/alice/logs", symbolic=True)
    vfs.ln("/etc/nginx/nginx.conf", "/home/bob/nginx.conf", symbolic=True)

    # 硬链接 (共享 inode)
    vfs.ln("/home/alice/readme.txt", "/tmp/readme_copy", symbolic=False)

    # 挂载
    vfs.mkdir("/mnt")
    vfs.mkdir("/mnt/usb")
    vfs.mkdir("/home/alice/usb_drive")
    vfs.mount("/mnt/usb", "/home/alice/usb_drive")

    return vfs


def collect_tree(root, path="", depth=0):
    """递归收集目录树结构"""
    nodes = []
    name = root.name
    cur_path = f"{path}/{name}" if path != "/" else "/"

    inode = root.inode
    node_type = inode.type
    is_symlink = root.is_symlink
    is_mount = root.is_mount

    nodes.append({
        'name': name,
        'path': cur_path,
        'depth': depth,
        'type': node_type,
        'is_symlink': is_symlink,
        'is_mount': is_mount,
        'inode_id': inode.inode_id,
        'permissions': inode.permissions,
        'symlink_target': root.symlink_target,
    })

    # Sort: dirs first, then files
    children = sorted(root.children.values(), key=lambda c: (c.inode.type != 'dir', c.name))
    for child in children:
        nodes.extend(collect_tree(child, cur_path, depth + 1))

    return nodes


def main():
    vfs = build_demo_fs()
    root = vfs._resolve_path("/")
    tree = collect_tree(root)

    # 统计
    type_counts = {}
    for n in tree:
        key = 'symlink' if n['is_symlink'] else ('mount' if n['is_mount'] else n['type'])
        type_counts[key] = type_counts.get(key, 0) + 1

    # ---- Fig 1: 目录树结构 ----
    fig1, ax1 = plt.subplots(figsize=(16, 10))
    ax1.set_xlim(-1, 12)
    ax1.set_ylim(-len(tree) + 1, 2)
    ax1.axis('off')

    # 颜色和图标映射
    type_config = {
        'dir': {'color': '#4c72b0', 'icon': '[DIR]', 'marker': 's'},
        'file': {'color': '#55a868', 'icon': '[FILE]', 'marker': 'o'},
        'symlink': {'color': '#f5a623', 'icon': '[SYM]', 'marker': 'D'},
        'mount': {'color': '#bd10e0', 'icon': '[MNT]', 'marker': '^'},
    }

    y_pos = 1
    depth_x_offsets = {0: 0}

    for i, node in enumerate(tree):
        d = node['depth']
        if d not in depth_x_offsets:
            depth_x_offsets[d] = depth_x_offsets.get(d - 1, 0)

        x = d * 1.5
        key = 'symlink' if node['is_symlink'] else ('mount' if node['is_mount'] else node['type'])
        cfg = type_config.get(key, type_config['file'])

        # 画连线到父节点
        if d > 0:
            parent_y = y_pos + 1.3
            ax1.plot([x - 0.2, x - 0.05, x - 0.05], [parent_y, parent_y, y_pos],
                     color='#cccccc', linewidth=0.8, zorder=0)

        # 画节点
        bbox = FancyBboxPatch((x - 0.05, y_pos - 0.35), 7.5, 0.7,
                              boxstyle="round,pad=0.05",
                              facecolor=cfg['color'], edgecolor='white',
                              linewidth=0.5, alpha=0.15, zorder=1)
        ax1.add_patch(bbox)

        # 名称
        indent = '  ' * d
        label = f"{cfg['icon']} {node['name']}"
        if node['is_symlink'] and node['symlink_target']:
            label += f"  → {node['symlink_target']}"
        ax1.text(x + 0.1, y_pos, label, fontsize=9, fontfamily='monospace',
                 color=cfg['color'], fontweight='bold', va='center', zorder=2)

        # 权限标注
        ax1.text(x + 7.0, y_pos, node['permissions'], fontsize=7,
                 color='gray', va='center', ha='left', fontfamily='monospace', zorder=2)

        y_pos -= 1.3

    # 图例
    legend_patches = [mpatches.Patch(color=v['color'], alpha=0.5, label=f"{v['icon']} {k}")
                      for k, v in type_config.items() if k in type_counts]
    ax1.legend(handles=legend_patches, loc='lower right', fontsize=10, framealpha=0.9)

    ax1.set_title('VFS Directory Tree', fontsize=16, pad=15, fontweight='bold')
    fig1.tight_layout()
    fig1.savefig(os.path.join(OUT_DIR, 'viz_tree.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 2: 节点类型统计 + Inode 共享 ----
    fig2, (ax2a, ax2b) = plt.subplots(1, 2, figsize=(14, 6))

    # 左: 类型分布饼图
    labels = list(type_counts.keys())
    sizes = list(type_counts.values())
    colors = [type_config[k]['color'] for k in labels]
    explode = [0.05] * len(labels)

    wedges, texts, autotexts = ax2a.pie(sizes, explode=explode, labels=labels,
                                         colors=colors, autopct='%1.0f%%',
                                         shadow=False, startangle=90,
                                         textprops={'fontsize': 10})
    for at in autotexts:
        at.set_color('white')
        at.set_fontweight('bold')
    ax2a.set_title('Node Type Distribution', fontsize=13, fontweight='bold')

    # 右: Inode 引用计数 (检测硬链接)
    inode_refs = {}
    for node in tree:
        iid = node['inode_id']
        inode_refs[iid] = inode_refs.get(iid, 0) + 1

    shared = sum(1 for v in inode_refs.values() if v > 1)
    unique = sum(1 for v in inode_refs.values() if v == 1)

    bar_data = {'Unique (ref=1)': unique, 'Shared (ref>1)': shared}
    bars = ax2b.bar(bar_data.keys(), bar_data.values(), color=['#55a868', '#f5a623'],
                     edgecolor='white', width=0.5)
    ax2b.set_ylabel('Inode Count')
    ax2b.set_title('Inode Sharing (Hard Links)', fontsize=13, fontweight='bold')
    ax2b.grid(axis='y', alpha=0.3)
    for bar, val in zip(bars, bar_data.values()):
        ax2b.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.2,
                  str(val), ha='center', fontsize=12, fontweight='bold')

    fig2.tight_layout()
    fig2.savefig(os.path.join(OUT_DIR, 'viz_stats.png'), dpi=150)

    print("Saved: viz_tree.png, viz_stats.png")


if __name__ == '__main__':
    main()
