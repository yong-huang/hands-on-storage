"""
零块检测与未映射优化 · 独立可视化 — 复用稀疏场景的检测状态出图

产出（output/）:
- zero_map.png  数据集零块分布网格图（零 / 非零，按区域分行）
- saving.png    检测 vs 不检测的物理占用对比 + 各区域节省贡献

用法: python3 viz.py   （或 ./zero_block.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from zero_block import REGIONS, run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_zero_map(scene):
    """图 1：零块分布网格——每个区域一行，零块浅灰、非零块蓝色。"""
    n = len(scene.dataset)
    cols = max(r.blocks for r in REGIONS)
    rows = len(REGIONS)
    grid = np.full((rows, cols), np.nan)
    region_stats = []
    for r, region in enumerate(REGIONS):
        slots = [s for s in scene.dataset if s.region == region.name]
        zeros = 0
        for c, slot in enumerate(slots):
            grid[r][c] = 0.0 if slot.is_zero else 1.0
            zeros += slot.is_zero
        region_stats.append((region.name, zeros, len(slots)))

    fig, ax = plt.subplots(figsize=(14.5, 4.6))
    fig.subplots_adjust(left=0.16, right=0.97, top=0.84, bottom=0.16)
    cmap = plt.matplotlib.colors.ListedColormap(['#dfe5ec', '#3b6fb6'])
    ax.imshow(grid, cmap=cmap, vmin=-0.5, vmax=1.5, aspect='auto',
              interpolation='nearest')

    ax.set_xticks(np.arange(-0.5, cols, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, rows, 1), minor=True)
    ax.grid(which='minor', color='white', linewidth=0.5, alpha=0.6)
    ax.tick_params(which='minor', size=0, width=0)
    ax.set_xticks(np.arange(0, cols, 10))
    ax.set_xticklabels([str(i) for i in range(0, cols, 10)])
    ax.set_yticks(np.arange(rows))
    ax.set_yticklabels([name for name, _, _ in region_stats], fontsize=11)
    ax.set_xlabel('区域内块编号', fontsize=10)
    ax.set_title(f'稀疏数据集零块分布（{n} 块中 {scene.zero_blocks} 块全零，'
                 f'占 {scene.zero_ratio:.1%}）', fontsize=13, fontweight='bold')

    for r, (name, zeros, total) in enumerate(region_stats):
        ax.text(cols - 0.4 + cols * 0.02, r, f'{zeros}/{total} 零',
                va='center', fontsize=10, color='#444')

    legend = [Patch(facecolor='#dfe5ec', edgecolor='#aaa', label='全零块（记未映射，0 字节）'),
              Patch(facecolor='#3b6fb6', label='非零块（正常分配落盘）')]
    ax.legend(handles=legend, loc='upper center', bbox_to_anchor=(0.5, -0.18),
              ncol=2, fontsize=10, frameon=False)

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'zero_map.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_saving(scene):
    """图 2：检测 vs 不检测物理占用对比 + 各区域节省贡献。"""
    st = scene.store.stats
    naive_kb = st.total_blocks * 4           # 4096B -> 4KB per block
    smart_kb = scene.store.physical_bytes // 1024

    region_saved = []
    for region in REGIONS:
        z = sum(1 for s in scene.dataset if s.region == region.name and s.is_zero)
        region_saved.append((region.name, z * 4))   # KB

    fig = plt.figure(figsize=(13.5, 5.6))
    gs = fig.add_gridspec(1, 2, width_ratios=[1, 1.15], wspace=0.28,
                          left=0.07, right=0.965, top=0.84, bottom=0.15)
    fig.suptitle(f'零块检测的空间节省：{naive_kb}KB -> {smart_kb}KB，'
                 f'省下 {st.saved_bytes // 1024}KB（{st.saved_bytes / (st.total_blocks * 4096):.1%}）',
                 fontsize=14, fontweight='bold')

    # ---- 左：两种写入策略的物理占用 ----
    ax = fig.add_subplot(gs[0, 0])
    bars = ax.bar(['不检测\n（全部落盘）', '检测\n（零块未映射）'],
                  [naive_kb, smart_kb], width=0.52,
                  color=['#95a5a6', '#1e8449'])
    for b, v in zip(bars, [naive_kb, smart_kb]):
        ax.text(b.get_x() + b.get_width() / 2, v + 6, f'{v}KB',
                ha='center', fontsize=11, fontweight='bold')
    ax.annotate('', xy=(1, smart_kb + 30), xytext=(1, naive_kb),
                arrowprops=dict(arrowstyle='<->', color='#c0392b', lw=1.6))
    ax.text(1.28, (naive_kb + smart_kb) / 2,
            f'节省 {st.saved_bytes // 1024}KB\n= {st.zero_blocks} 块 × 4KB',
            color='#c0392b', fontsize=10, va='center')
    ax.set_ylabel('物理占用 (KB)', fontsize=10)
    ax.set_ylim(0, naive_kb * 1.18)
    ax.set_title('同一份数据的两种写入策略', fontsize=12, fontweight='bold')
    ax.grid(alpha=0.3, axis='y')

    # ---- 右：各区域的节省贡献 ----
    ax2 = fig.add_subplot(gs[0, 1])
    names = [n for n, _ in region_saved][::-1]
    vals = [v for _, v in region_saved][::-1]
    bars2 = ax2.barh(names, vals, color='#f39c12', height=0.5)
    for b, v in zip(bars2, vals):
        ax2.text(v + 1.5, b.get_y() + b.get_height() / 2, f'{v}KB',
                 va='center', fontsize=10, fontweight='bold')
    ax2.set_xlim(0, max(vals) * 1.22)
    ax2.set_xlabel('节省的物理空间 (KB)', fontsize=10)
    ax2.set_title('节省贡献按区域拆解（掺零率越高贡献越大）',
                  fontsize=12, fontweight='bold')
    ax2.grid(alpha=0.3, axis='x')

    fig.text(0.5, 0.03,
             '零块遍地都是的地方：VM 镜像 · 新建 LUN · 数据库空闲页 —— 检测成本是每块一趟扫描，收益是 0 字节物理占用',
             ha='center', fontsize=9.5, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'saving.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    scene = run_demo(verbose=False)
    generate_zero_map(scene)
    generate_saving(scene)
