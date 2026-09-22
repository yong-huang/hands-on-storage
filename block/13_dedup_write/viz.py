"""
去重写入路径 · 独立可视化 — 复用演示剧本的写入决策出图

产出（output/）:
- dedup_flow.png  写路径决策示意：命中/未命中流程 + 三档数据集逐块决策条带
- hit_rate.png    三种重复率下的命中率与空间节省柱状对比

用法: python3 viz.py   （或 ./dedup_write.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from dedup_write import run_demo, CHUNK_SIZE

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

C_HIT, C_MISS = '#f59a23', '#3b6fb6'


def _draw_flow(ax):
    """上半幅：写路径的命中/未命中决策流程示意。"""
    y_main, y_branch = 0.62, 0.22
    bw = 0.16

    def box(x, y, label, color):
        ax.add_patch(FancyBboxPatch((x, y), bw, 0.16,
                                    boxstyle='round,pad=0.008', fc=color,
                                    ec='#7a8aa0', lw=1.1))
        ax.text(x + bw / 2, y + 0.08, label, ha='center', va='center',
                fontsize=10)

    box(0.02, y_main, '写请求', '#eaf1f8')
    box(0.21, y_main, '4KB 定长切块', '#eaf1f8')
    box(0.40, y_main, '算 SHA-256 指纹', '#eaf1f8')
    box(0.59, y_main, '查指纹索引', '#eaf1f8')
    box(0.80, y_branch + 0.24, '命中：引用 +1', '#fdeee0')
    box(0.80, y_branch - 0.24, '未命中：存储+登记', '#e8f1e8')
    for x in (0.18, 0.37, 0.56):                      # 主路径箭头
        ax.add_patch(FancyArrowPatch((x, y_main + 0.08),
                                     (x + 0.03, y_main + 0.08),
                                     arrowstyle='-|>', color='#555', lw=1.4))
    ax.add_patch(FancyArrowPatch((0.75, y_main + 0.09),
                                 (0.80, y_branch + 0.40),
                                 arrowstyle='-|>', color=C_HIT, lw=1.6))
    ax.add_patch(FancyArrowPatch((0.75, y_main + 0.07),
                                 (0.80, y_branch - 0.08),
                                 arrowstyle='-|>', color=C_MISS, lw=1.6))
    ax.text(0.752, 0.56, '指纹在册', fontsize=9, color=C_HIT)
    ax.text(0.752, 0.20, '指纹不在册', fontsize=9, color=C_MISS)
    ax.add_patch(FancyArrowPatch((0.96, y_branch + 0.32),
                                 (0.995, y_main + 0.10),
                                 arrowstyle='-|>', color='#888', lw=1.2,
                                 ls=':'))
    ax.text(0.935, 0.46, '返回物理位置\n读路径不变', fontsize=8.5, color='#666')
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis('off')


def generate_dedup_flow(state):
    """图 1：决策流程示意（上）+ 三档数据集逐块命中/未命中条带（下）。"""
    fig = plt.figure(figsize=(13, 7.2))
    gs = fig.add_gridspec(2, 1, height_ratios=[1.0, 1.15], hspace=0.24,
                          left=0.10, right=0.965, top=0.93, bottom=0.10)

    ax0 = fig.add_subplot(gs[0])
    _draw_flow(ax0)

    ax1 = fig.add_subplot(gs[1])
    max_n = max(len(r.decisions) for r in state.reports)
    matrix = np.full((len(state.reports), max_n), np.nan)
    for i, r in enumerate(state.reports):
        matrix[i, :len(r.decisions)] = r.decisions
    cmap = ListedColormap([C_MISS, C_HIT])
    cmap.set_bad('#ffffff')
    ax1.imshow(matrix, cmap=cmap, aspect='auto', interpolation='nearest',
               vmin=0, vmax=1)
    for i, r in enumerate(state.reports):
        ax1.text(len(r.decisions) + 3, i,
                 f"命中 {r.stats.hits}/{r.stats.logical_chunks}"
                 f"（{r.stats.hit_rate:.1%}）", va='center', fontsize=10,
                 color='#444')
    ax1.set_yticks(range(len(state.reports)))
    ax1.set_yticklabels([f"{r.name}\n目标重复率 {r.dup_target:.0%}"
                         for r in state.reports], fontsize=10)
    ax1.set_xticks(np.arange(0, max_n + 1, 40))
    ax1.set_xlabel('逻辑块序号（每格一个 4KB 块）', fontsize=10)
    ax1.set_title('写路径决策全景 — 重复率越高，橙色（命中引用）越密', fontsize=12,
                  fontweight='bold', loc='left')
    for spine in ax1.spines.values():
        spine.set_visible(False)

    handles = [plt.Rectangle((0, 0), 1, 1, fc=C_MISS),
               plt.Rectangle((0, 0), 1, 1, fc=C_HIT)]
    ax1.legend(handles, ['未命中：存储新块 + 登记指纹（一次 4KB 物理写）',
                         '命中：指纹在册，引用 +1（零物理写）'],
               loc='lower center', bbox_to_anchor=(0.42, -0.42), fontsize=9.5,
               ncols=1)
    fig.suptitle('去重写入路径 — 命中即引用，未命中才落盘', fontsize=14.5,
                 fontweight='bold')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'dedup_flow.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_hit_rate(state):
    """图 2：三种重复率下的命中率与空间节省（两者相等：4KB 定长无损去重）。"""
    names = [r.name for r in state.reports]
    hit = [r.stats.hit_rate * 100 for r in state.reports]
    save = [r.stats.space_saving * 100 for r in state.reports]
    x = np.arange(len(names))
    w = 0.36

    fig, ax = plt.subplots(figsize=(12.5, 6))
    fig.subplots_adjust(left=0.08, right=0.97, top=0.87, bottom=0.16)
    b1 = ax.bar(x - w / 2, hit, w, color=C_HIT, label='命中率', zorder=3)
    b2 = ax.bar(x + w / 2, save, w, color='#1e8449', label='空间节省', zorder=3)
    for i, r in enumerate(state.reports):
        s = r.stats
        ax.text(x[i] - w / 2, hit[i] + 1.6, f'{hit[i]:.1f}%', ha='center',
                fontsize=10.5, fontweight='bold', color='#9c6308')
        ax.text(x[i] + w / 2, save[i] + 1.6, f'{save[i]:.1f}%', ha='center',
                fontsize=10.5, fontweight='bold', color='#1e8449')
        ax.text(x[i], -8.5,
                f'{s.logical_chunks} 块 -> {s.physical_chunks} 块\n'
                f'({s.logical_bytes // 1024}KB -> '
                f'{s.physical_chunks * CHUNK_SIZE // 1024}KB)',
                ha='center', fontsize=9.5, color='#444')

    ax.set_xticks(x)
    ax.set_xticklabels([f"{n}\n目标重复率 {t:.0%}" for n, t in
                        zip(names, [r.dup_target for r in state.reports])],
                       fontsize=10.5)
    ax.set_ylim(0, 100)
    ax.set_ylabel('百分比 (%)', fontsize=10)
    ax.set_title('命中率与空间节省 — 与数据集重复率同步爬升（合计 600 块 -> 292 块，省 51.3%）',
                 fontsize=13.5, fontweight='bold')
    ax.grid(alpha=0.3, axis='y')
    ax.legend(loc='upper left', fontsize=10.5)
    ax.text(0.985, 0.30,
            '4KB 定长无损去重里两者恒等：\n每命中一块，就恰好少写一块 4KB\n'
            '（若加压缩，节省才会高于命中率）',
            transform=ax.transAxes, ha='right', fontsize=9.5, color='#444',
            bbox=dict(boxstyle='round,pad=0.5', fc='#f7f9fc', ec='#b8c4d4'))
    fig.text(0.5, 0.045,
             '低 6.7% / 中 52.0% / 高 87.3%：去重的收益完全由数据的重复结构决定',
             ha='center', fontsize=10, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'hit_rate.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    st = run_demo(verbose=False)
    generate_dedup_flow(st)
    generate_hit_rate(st)
