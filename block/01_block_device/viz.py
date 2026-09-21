"""
块设备模拟器 · 独立可视化 — 复用演示剧本的设备状态出图

产出（output/）:
- block_device.png  块分配地图 + I/O 访问/读/写热力图 + 设备摘要

用法: python3 viz.py   （或 ./block_device.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Rectangle

from block_device import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization(dev):
    n = dev.num_blocks
    cols = 50
    rows = (n + cols - 1) // cols

    def to_grid(arr, fill=0.0):
        g = np.full((rows, cols), fill)
        for i in range(min(len(arr), n)):
            r, c = divmod(i, cols)
            g[r][c] = arr[i]
        return g

    state_arr = np.zeros(n)
    write_arr = np.zeros(n)
    read_arr = np.zeros(n)
    for i, m in enumerate(dev.meta):
        state_arr[i] = m.state.value
        write_arr[i] = m.write_count
        read_arr[i] = m.read_count

    state_grid = to_grid(state_arr, fill=np.nan)
    write_grid = to_grid(write_arr)
    read_grid = to_grid(read_arr)
    access_grid = to_grid(write_arr + read_arr)

    fig = plt.figure(figsize=(18, 9))
    gs = fig.add_gridspec(2, 3, height_ratios=[1, 1], width_ratios=[1, 1, 0.72],
                          hspace=0.42, wspace=0.30,
                          left=0.055, right=0.965, top=0.90, bottom=0.11)
    fig.suptitle('块设备模拟器 — 块状态与 I/O 分布', fontsize=15, fontweight='bold')

    axes = {
        'alloc': fig.add_subplot(gs[0, 0]),
        'access': fig.add_subplot(gs[0, 1]),
        'write': fig.add_subplot(gs[1, 0]),
        'read': fig.add_subplot(gs[1, 1]),
        'stats': fig.add_subplot(gs[:, 2]),
    }

    def style_map(ax, title, xlabel, ylabel):
        ax.set_xticks(np.arange(-0.5, cols, 1), minor=True)
        ax.set_yticks(np.arange(-0.5, rows, 1), minor=True)
        ax.grid(which='minor', color='white', linewidth=0.4, alpha=0.45)
        ax.tick_params(which='minor', size=0, width=0)
        ax.set_xticks(np.arange(0, cols, 10))
        ax.set_yticks(np.arange(0, rows, 10))
        ax.set_title(title, fontsize=11, fontweight='bold')
        ax.set_xlabel(xlabel, fontsize=9)
        ax.set_ylabel(ylabel, fontsize=9)

    # ---- 1) Block Allocation Map（块分配状态图）----
    ax = axes['alloc']
    cmap_state = ListedColormap(['#e6e6e6', '#3b6fb6', '#f59a23'])
    norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5], cmap_state.N)
    im = ax.imshow(state_grid, cmap=cmap_state, norm=norm,
                   aspect='equal', interpolation='nearest')
    style_map(ax, '块分配状态图 (FREE/WRITTEN/DIRTY)', '块编号（列）', '行')

    ax.add_patch(Rectangle((-0.5, -0.5), 10, 1, fill=False,
                           edgecolor='#c0392b', lw=1.4))
    ax.text(4.5, -2.4, '顺序写入区 0-9', color='#c0392b', fontsize=8,
            ha='center')

    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cb.set_ticks([0, 1, 2])
    cb.set_ticklabels(['FREE', 'WRITTEN', 'DIRTY'])
    cb.ax.tick_params(labelsize=8)

    # ---- 2) I/O Access Frequency（访问频率热力图）----
    ax = axes['access']
    vmax = max(access_grid.max(), 1)
    im = ax.imshow(access_grid, cmap='YlOrRd', aspect='equal',
                   interpolation='nearest', vmin=0, vmax=vmax)
    style_map(ax, 'I/O 访问频率', '块编号（列）', '行')
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cb.ax.tick_params(labelsize=8)

    # ---- 3) Write Count（写入次数）----
    ax = axes['write']
    im = ax.imshow(write_grid, cmap='Purples', aspect='equal',
                   interpolation='nearest', vmin=0, vmax=max(write_grid.max(), 1))
    style_map(ax, '写入次数', '块编号（列）', '行')
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cb.ax.tick_params(labelsize=8)

    # ---- 4) Read Count（读取次数）----
    ax = axes['read']
    im = ax.imshow(read_grid, cmap='Oranges', aspect='equal',
                   interpolation='nearest', vmin=0, vmax=max(read_grid.max(), 1))
    style_map(ax, '读取次数', '块编号（列）', '行')
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cb.ax.tick_params(labelsize=8)

    # ---- 5) 设备摘要 ----
    ax = axes['stats']
    ax.axis('off')
    s = dev.stats()
    rows_text = [
        ('title', '设备摘要'),
        ('info', f"容量 {dev.total_size // 1024 // 1024}MB "
                 f"({dev.block_size // 1024}KB × {n} 块)"),
        ('gap', ''),
        ('kv', '已用空间', f"{s['used_pct']:.1f}%  ({s['used_bytes'] // 1024}KB)"),
        ('kv', 'FREE / WRITTEN / DIRTY',
         f"{s['free_blocks']} / {s['written_blocks']} / {s['dirty_blocks']}"),
        ('gap', ''),
        ('kv', '总写入', f"{s['total_writes']} 次"),
        ('kv', '总读取', f"{s['total_reads']} 次"),
        ('kv', '最多访问', f"{int(access_grid.max()):.0f} 次/块"),
        ('gap', ''),
        ('kv', '稀疏存储块', f"{len(dev._storage)} 个"),
        ('gap', ''),
        ('note', '· 块 7/8 已释放 → FREE'),
        ('note', '· DIRTY = 写入后未 flush'),
        ('note', '· 读取仅命中已写块 0/3/5'),
    ]
    y = 0.98
    for row in rows_text:
        if row[0] == 'title':
            ax.text(0.02, y, row[1], transform=ax.transAxes,
                    fontsize=13, fontweight='bold')
        elif row[0] == 'note':
            ax.text(0.02, y, row[1], transform=ax.transAxes,
                    fontsize=8, color='#777')
        elif row[0] == 'kv':
            ax.text(0.02, y, f"{row[1]}：{row[2]}", transform=ax.transAxes,
                    fontsize=10)
        y -= 0.088

    fig.text(0.48, 0.02,
             '顺序写入集中在块 0-9（红框），随机写入散布全盘 · 颜色越深 = 次数越多',
             ha='center', fontsize=9, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'block_device.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    dev = run_demo(verbose=False)
    generate_visualization(dev)
