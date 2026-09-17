"""磁盘块管理器可视化：分配策略对比热力图 + 碎片化分析 + 分配时间线"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.gridspec as gridspec
import numpy as np

from disk_block_manager import DiskBlockManager

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)
STRATEGIES = ['first_fit', 'best_fit', 'worst_fit']
TOTAL_BLOCKS = 256
GRID_SIZE = 16  # 16x16 grid


def simulate(strategy, seed=42):
    """模拟分配/释放操作，返回操作历史和最终状态"""
    rng = np.random.RandomState(seed)
    mgr = DiskBlockManager(total_blocks=TOTAL_BLOCKS, strategy=strategy)

    ops = []  # (action, size_or_blocks)
    # 随机分配
    for _ in range(30):
        size = rng.choice([1, 2, 3, 4, 5, 6, 8, 10, 12, 16], p=[0.15, 0.15, 0.12, 0.12, 0.1, 0.08, 0.08, 0.06, 0.06, 0.08])
        blocks = mgr.allocate(size)
        if blocks:
            ops.append(('alloc', blocks))
        else:
            ops.append(('fail', size))

    # 随机释放约 40%
    all_allocated = []
    for _, v in ops:
        if _ == 'alloc':
            all_allocated.append(v)
    rng.shuffle(all_allocated)
    n_free = int(len(all_allocated) * 0.4)
    for i in range(n_free):
        mgr.free(all_allocated[i])
        ops.append(('free', all_allocated[i]))

    # 再分配一些
    for _ in range(10):
        size = rng.choice([1, 2, 4, 8])
        blocks = mgr.allocate(size)
        if blocks:
            ops.append(('alloc', blocks))

    return mgr, ops


def draw_block_grid(ax, mgr, title):
    """在 ax 上绘制 16x16 热力图"""
    # 构建位图
    bitmap = np.zeros((GRID_SIZE, GRID_SIZE), dtype=int)
    # 颜色分组：每段连续分配用不同色相
    allocated = set()
    # 从 blocks 字段反推
    if hasattr(mgr, 'blocks'):
        for b, v in mgr.blocks.items():
            bitmap[b // GRID_SIZE][b % GRID_SIZE] = 1
            allocated.add(b)

    # 用更丰富的着色：按连续区域着色
    color_map = {}
    current_color = 0
    palette = plt.cm.Set3(np.linspace(0, 1, 20))
    for b in sorted(allocated):
        if b > 0 and (b - 1) in allocated and color_map.get(b - 1) is not None:
            color_map[b] = color_map[b - 1]
        else:
            color_map[b] = current_color
            current_color = (current_color + 1) % 20

    rgba = np.zeros((GRID_SIZE, GRID_SIZE, 4))
    for b in range(TOTAL_BLOCKS):
        r, c = b // GRID_SIZE, b % GRID_SIZE
        if b in allocated:
            ci = color_map[b]
            rgba[r, c] = palette[ci]
        else:
            rgba[r, c] = [0.95, 0.95, 0.95, 1.0]

    ax.imshow(rgba, interpolation='nearest', aspect='equal')

    # 网格线
    for i in range(GRID_SIZE + 1):
        ax.axhline(i - 0.5, color='white', linewidth=0.5)
        ax.axvline(i - 0.5, color='white', linewidth=0.5)

    # 块编号 (稀疏)
    for b in range(TOTAL_BLOCKS):
        r, c = b // GRID_SIZE, b % GRID_SIZE
        if GRID_SIZE <= 16:
            ax.text(c, r, str(b), ha='center', va='center', fontsize=5,
                    color='black' if b not in allocated else 'white', alpha=0.4)

    frag = mgr.get_fragmentation_score()
    used = mgr.get_used_space()
    free = mgr.get_free_space()
    ax.set_title(f'{title}\nUsed: {used}/{TOTAL_BLOCKS} ({used/TOTAL_BLOCKS*100:.0f}%)  '
                 f'Free: {free}  Fragmentation: {frag:.2f}',
                 fontsize=10, fontweight='bold')
    ax.set_xticks([])
    ax.set_yticks([])


def main():
    results = {}
    for strategy in STRATEGIES:
        mgr, ops = simulate(strategy)
        results[strategy] = (mgr, ops)

    # ---- Fig 1: 三种策略热力图对比 ----
    fig1 = plt.figure(figsize=(18, 7))
    gs1 = gridspec.GridSpec(1, 4, width_ratios=[1, 1, 1, 0.05], wspace=0.3)

    for idx, strategy in enumerate(STRATEGIES):
        ax = fig1.add_subplot(gs1[0, idx])
        draw_block_grid(ax, results[strategy][0], strategy.replace('_', ' ').title())

    # 图例
    ax_legend = fig1.add_subplot(gs1[0, 3])
    ax_legend.axis('off')
    legend_patches = [
        mpatches.Patch(facecolor='#f0f0f0', edgecolor='gray', label='Free'),
        mpatches.Patch(facecolor=plt.cm.Set3(0.0), edgecolor='gray', label='Allocated'),
    ]
    ax_legend.legend(handles=legend_patches, loc='center', fontsize=10, title='Block Status')

    fig1.suptitle('Disk Block Allocation Strategies Comparison (256 blocks)',
                  fontsize=15, fontweight='bold', y=1.02)
    fig1.tight_layout()
    fig1.savefig(os.path.join(OUT_DIR, 'viz_heatmaps.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 2: 碎片化 & 利用率指标对比 ----
    fig2, (ax2a, ax2b) = plt.subplots(1, 2, figsize=(14, 6))

    names = [s.replace('_', ' ').title() for s in STRATEGIES]
    frag_scores = [results[s][0].get_fragmentation_score() for s in STRATEGIES]
    used_pct = [results[s][0].get_used_space() / TOTAL_BLOCKS * 100 for s in STRATEGIES]
    colors = ['#4c72b0', '#55a868', '#c44e52']

    bars1 = ax2a.bar(names, frag_scores, color=colors, edgecolor='white', width=0.5)
    ax2a.set_ylabel('Fragmentation Score')
    ax2a.set_title('Fragmentation Score (lower = better)')
    ax2a.grid(axis='y', alpha=0.3)
    for bar, val in zip(bars1, frag_scores):
        ax2a.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.01,
                  f'{val:.3f}', ha='center', fontsize=11, fontweight='bold')

    bars2 = ax2b.bar(names, used_pct, color=colors, edgecolor='white', width=0.5)
    ax2b.set_ylabel('Space Utilization (%)')
    ax2b.set_title('Space Utilization')
    ax2b.set_ylim(0, 100)
    ax2b.grid(axis='y', alpha=0.3)
    for bar, val in zip(bars2, used_pct):
        ax2b.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1,
                  f'{val:.1f}%', ha='center', fontsize=11, fontweight='bold')

    fig2.tight_layout()
    fig2.savefig(os.path.join(OUT_DIR, 'viz_metrics.png'), dpi=150)

    # ---- Fig 3: 分配/释放操作时间线 ----
    fig3, axes3 = plt.subplots(len(STRATEGIES), 1, figsize=(16, 3 * len(STRATEGIES)),
                               sharex=True)

    for idx, strategy in enumerate(STRATEGIES):
        ax = axes3[idx]
        mgr, ops = results[strategy]
        allocated_set = set()

        # 统计每个时间步的已用块数
        usage = [0]
        action_types = []
        for op, val in ops:
            if op == 'alloc':
                usage.append(usage[-1] + len(val))
                action_types.append('alloc')
            elif op == 'free':
                usage.append(usage[-1] - len(val))
                action_types.append('free')
            else:
                usage.append(usage[-1])
                action_types.append('fail')

        steps = list(range(len(usage)))
        # 画使用量折线
        ax.fill_between(steps, usage, alpha=0.15, color=colors[idx])
        ax.plot(steps, usage, '-', color=colors[idx], linewidth=2)

        # 标记分配和释放事件
        for i, (op, val) in enumerate(ops):
            x = i + 1
            if op == 'alloc':
                ax.scatter(x, usage[i + 1], color='#55a868', s=30, zorder=5, marker='^')
            elif op == 'free':
                ax.scatter(x, usage[i + 1], color='#c44e52', s=30, zorder=5, marker='v')

        ax.set_ylabel('Used Blocks')
        ax.set_title(strategy.replace('_', ' ').title(), fontsize=11, fontweight='bold')
        ax.grid(True, alpha=0.2)

    axes3[-1].set_xlabel('Operation Step')
    # 图例
    fig3.legend(handles=[
        plt.Line2D([0], [0], marker='^', color='w', markerfacecolor='#55a868', markersize=10, label='Allocate'),
        plt.Line2D([0], [0], marker='v', color='w', markerfacecolor='#c44e52', markersize=10, label='Free'),
    ], loc='upper right', fontsize=10)

    fig3.suptitle('Allocation/Free Operations Timeline', fontsize=14, fontweight='bold', y=1.01)
    fig3.tight_layout()
    fig3.savefig(os.path.join(OUT_DIR, 'viz_timeline.png'), dpi=150)

    print("Saved: viz_heatmaps.png, viz_metrics.png, viz_timeline.png")


if __name__ == '__main__':
    main()
