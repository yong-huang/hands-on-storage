"""
空间回收（UNMAP/TRIM） · 独立可视化 — 复用演示剧本的卷状态出图

产出（output/）:
- before_after.png  回收前后映射网格对比：已映射 / 空闲，标注占用与碎片率
- frag_curve.png    散布删除全程：物理占用与碎片率双轴曲线 + 整段删除对照线

用法: python3 viz.py   （或 ./space_reclaim.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from space_reclaim import run_demo, SIZE

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

MAPPED, FREE = '#3b6fb6', '#e6e6e6'


def draw_grid(ax, mapped: set[int], title: str):
    """一行 64 格的 LBA 映射图：蓝=已映射，灰=空闲。"""
    grid = np.zeros((1, SIZE))
    for a in range(SIZE):
        grid[0][a] = 0 if a in mapped else 1
    ax.imshow(grid, cmap=matplotlib.colors.ListedColormap([MAPPED, FREE]),
              aspect='auto', interpolation='nearest')
    ax.set_yticks([])
    ax.set_xticks(range(0, SIZE, 8))
    ax.set_xlabel('LBA', fontsize=9)
    ax.set_title(title, fontsize=11, fontweight='bold', pad=8)
    ax.set_xticks(np.arange(-0.5, SIZE, 1), minor=True)
    ax.grid(which='minor', color='white', linewidth=0.5, alpha=0.6)
    ax.tick_params(which='minor', size=0)


def generate_before_after(res):
    """回收前后对比：写 40 块 -> 散布 unmap 16 块。"""
    before = set(range(40))
    victims = {o.lba for o in res.scatter_ops}
    after = before - victims

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12.5, 4.6))
    draw_grid(ax1, before,
              f'回收前：写入 0..39 —— 占用 {res.usage_before} 块，'
              f'空闲 24 块只有 1 段（碎片率 0.042）')
    draw_grid(ax2, after | set(range(40, SIZE)),
              f'回收后：散布 unmap 16 块 —— 占用 {res.usage_after} 块，'
              f'空闲 40 块切成 {res.scatter_free_runs} 段（碎片率 {res.frag_scatter:.3f}）')
    for lba in sorted(victims):
        ax2.text(lba, 0, '×', ha='center', va='center', fontsize=7,
                 color='#c0392b')

    fig.suptitle('UNMAP 前后对比 —— 同样是删 16 块，散布删除把空闲空间切成 12 段',
                 fontsize=13, fontweight='bold')
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'before_after.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_frag_curve(res):
    """散布删除 16 步：占用下降、碎片率上升；整段删除对照线。"""
    fig, ax1 = plt.subplots(figsize=(12.5, 5.0))

    ops = res.scatter_ops
    xs = [0] + [o.op for o in ops]
    usage = [res.usage_before] + [o.usage for o in ops]
    frag = [0.042] + [o.frag for o in ops]

    ax1.plot(xs, usage, 'o-', color='#3b6fb6', lw=2, ms=4.5,
             label='物理占用（块）')
    ax1.set_xlabel('散布删除操作序号（每次 unmap 1 个已写 LBA）', fontsize=10)
    ax1.set_ylabel('物理占用（块）', fontsize=10, color='#3b6fb6')
    ax1.set_ylim(20, 44)
    ax1.tick_params(axis='y', labelcolor='#3b6fb6')
    ax1.grid(alpha=0.3)
    ax1.spines[['top']].set_visible(False)

    ax2 = ax1.twinx()
    ax2.plot(xs, frag, 's-', color='#c0392b', lw=2, ms=4.5,
             label='碎片率 = 空闲区数 / 空闲块数')
    ax2.axhline(res.frag_seq, color='#f59a23', ls='--', lw=1.8)
    ax2.text(8.2, res.frag_seq + 0.008,
             f'整段删除 unmap_range(0,16) 的碎片率 {res.frag_seq:.3f}'
             f'（同样回收 16 块）', fontsize=9.5, color='#b9770e')
    ax2.set_ylabel('碎片率', fontsize=10, color='#c0392b')
    ax2.set_ylim(0, 0.34)
    ax2.tick_params(axis='y', labelcolor='#c0392b')
    ax2.spines[['top']].set_visible(False)

    ax1.annotate(f'占用 40 -> {res.usage_after}', xy=(16, res.usage_after),
                 xytext=(10.5, 41.5), fontsize=9.5, color='#3b6fb6',
                 arrowprops=dict(arrowstyle='->', color='#3b6fb6', lw=1.1))
    ax2.annotate(f'碎片率 -> {res.frag_scatter:.3f}',
                 xy=(16, res.frag_scatter), xytext=(9.5, 0.318),
                 fontsize=9.5, color='#c0392b',
                 arrowprops=dict(arrowstyle='->', color='#c0392b', lw=1.1))

    lines = ax1.get_lines()[:1] + ax2.get_lines()[:2]
    ax1.legend(lines, [l.get_label() for l in lines], loc='center right',
               fontsize=9, framealpha=0.9)
    ax1.set_title('删除过程中的占用与碎片率 —— 占用减半的同时，空闲空间被切碎',
                  fontsize=13, fontweight='bold')

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'frag_curve.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    result = run_demo(verbose=False)
    generate_before_after(result)
    generate_frag_curve(result)
