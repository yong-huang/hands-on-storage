"""
Thin Provisioning · 独立可视化 — 复用演示剧本的池与卷状态出图

产出（output/）:
- capacity_compare.png  虚拟 vs 物理：容量承诺与实际兑现的对比
- alloc_map.png         分配网格：哪些 LBA 已映射、物理池被谁占着

用法: python3 viz.py   （或 ./thin_provision.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from thin_provision import run_demo, N_VOLUMES, VOLUME_VIRTUAL, POOL_BLOCKS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

VCOLORS = ['#3b6fb6', '#f59a23', '#2e8b57', '#c0392b']


def generate_capacity(stats):
    """虚拟 vs 物理：左图容量承诺（2.5x 超配），右图各卷实际兑现。"""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.0))

    # 左：容量对比——Σ虚拟 160 vs 池物理 64
    bars = ax1.bar(['Σ 虚拟容量\n（承诺）', '物理池容量\n（真实）'],
                   [stats.total_virtual, POOL_BLOCKS],
                   color=['#b0c4de', '#3b6fb6'], width=0.55, edgecolor='#33526e')
    ax1.bar_label(bars, fmt='%d 块', fontsize=11, fontweight='bold', padding=3)
    ax1.axhline(POOL_BLOCKS, color='#c0392b', ls='--', lw=1.3)
    ax1.text(0.5, POOL_BLOCKS + 4, f'超配 {stats.overprovision:.1f}x：'
             f'承诺远超池子，赌的是"没人写满"', ha='center', fontsize=9.5,
             color='#c0392b')
    ax1.set_ylabel('块数', fontsize=10)
    ax1.set_ylim(0, stats.total_virtual * 1.22)
    ax1.set_title('容量承诺 vs 物理池（创建即卖空 2.5 倍）',
                  fontsize=12.5, fontweight='bold')
    ax1.grid(axis='y', alpha=0.3)
    ax1.spines[['right', 'top']].set_visible(False)

    # 右：实际兑现——各卷已映射块数（stack 到池容量 64 上）
    names = list(stats.volumes)
    used = [stats.volumes[n]['used'] for n in names]
    bottom = 0
    for i, (n, u) in enumerate(zip(names, used)):
        ax2.bar([n], [u], bottom=bottom, color=VCOLORS[i], width=0.55,
                edgecolor='white', label=f'{n}：{u} 块')
        ax2.text(0, bottom + u / 2, f'{n}\n{u} 块', ha='center', va='center',
                 fontsize=9, color='white', fontweight='bold')
        bottom += u
    ax2.axhline(POOL_BLOCKS, color='#c0392b', ls='--', lw=1.3)
    ax2.text(0.42, POOL_BLOCKS - 3.5, f'池满（{POOL_BLOCKS} 块）<- overflow 兑现',
             ha='right', fontsize=9.5, color='#c0392b')
    ax2.set_ylabel('物理块数', fontsize=10)
    ax2.set_ylim(0, POOL_BLOCKS * 1.18)
    ax2.set_title(f'实际兑现：写满为止（第 {stats.overflow_op} 个操作触发 overflow）',
                  fontsize=12.5, fontweight='bold')
    ax2.grid(axis='y', alpha=0.3)
    ax2.spines[['right', 'top']].set_visible(False)

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'capacity_compare.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_alloc_map(stats):
    """分配网格：上=各卷 LBA 映射图，下=物理池归属条。"""
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12.5, 5.6),
                                   gridspec_kw={'height_ratios': [N_VOLUMES, 1.4]})
    names = list(stats.volumes)

    # 上：4 行 LBA 网格（0..39），蓝=已映射，灰=未映射（还不占物理空间）
    grid = np.zeros((N_VOLUMES, VOLUME_VIRTUAL))
    for r, n in enumerate(names):
        for lba in stats.volumes[n]['lbas']:
            grid[r][lba] = 1
    ax1.imshow(grid, cmap=matplotlib.colors.ListedColormap(
        ['#e6e6e6', '#3b6fb6']), aspect='auto', interpolation='nearest')
    for r, n in enumerate(names):
        for lba in stats.volumes[n]['lbas']:
            ax1.text(lba, r, 'D', ha='center', va='center', fontsize=6,
                     color='white')
    ax1.set_yticks(range(N_VOLUMES),
                   [f"{n}（虚拟 {VOLUME_VIRTUAL}）" for n in names])
    ax1.set_xticks(range(0, VOLUME_VIRTUAL, 4))
    ax1.set_ylabel('瘦卷', fontsize=10)
    ax1.set_title('LBA 分配网格 —— 灰=未写（物理零占用）  蓝=已写（写时才映射）',
                  fontsize=12.5, fontweight='bold', pad=10)
    ax1.set_xticks(np.arange(-0.5, VOLUME_VIRTUAL, 1), minor=True)
    ax1.set_yticks(np.arange(-0.5, N_VOLUMES, 1), minor=True)
    ax1.grid(which='minor', color='white', linewidth=0.5, alpha=0.6)
    ax1.tick_params(which='minor', size=0)

    # 下：物理池 64 块的归属条（按映射它的卷染色）
    pool_grid = np.full((1, POOL_BLOCKS), np.nan)
    owner = {}
    for i, n in enumerate(names):
        for lba, blk in stats.volumes[n]['mapping'].items():
            owner[blk] = i
    for blk, vi in sorted(owner.items()):
        pool_grid[0][blk] = vi
    cmap = matplotlib.colors.ListedColormap(['#e6e6e6'] + VCOLORS)
    cmap.set_bad('#e6e6e6')
    ax2.imshow(pool_grid, cmap=cmap, vmin=0, vmax=N_VOLUMES,
               aspect='auto', interpolation='nearest')
    for blk in range(POOL_BLOCKS):
        ax2.text(blk, 0, str(blk) if blk % 8 == 0 else '', ha='center',
                 va='center', fontsize=6.5, color='#333')
    ax2.set_yticks([])
    ax2.set_xticks([0, 15, 31, 47, 63])
    ax2.set_xlabel('物理池 64 块（颜色 = 被哪个卷占用，写满即 overflow）', fontsize=10)
    ax2.set_title('物理池归属 —— 64 块全被兑现，虚拟的另外 96 块还只是承诺',
                  fontsize=11, fontweight='bold', pad=8)

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'alloc_map.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    st = run_demo(verbose=False)
    generate_capacity(st)
    generate_alloc_map(st)
