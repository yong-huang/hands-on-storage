"""
一致性组 · 独立可视化 — 复用演示剧本的时间线与对账数据出图

产出（output/）:
- cg_timeline.png       两卷操作与快照点到达 commit point 的逻辑时序
- crash_consistency.png 组恢复 vs 单卷恢复的跨卷总量对比柱

用法: python3 viz.py   （或 ./consistency_group.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from consistency_group import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

LANE = {'A': 2.0, 'B': 1.0, 'CG': 0.0}
LANE_COLOR = {'A': '#3b6fb6', 'B': '#2e8b57', 'CG': '#8e44ad'}


def generate_timeline_viz(st):
    fig, ax = plt.subplots(figsize=(13, 5.2))
    for name, y in LANE.items():
        ax.axhline(y, color='#e3e8ec', lw=6, zorder=0)
        ax.text(-0.35, y, {'A': '卷 A（扣款方）', 'B': '卷 B（收款方）',
                           'CG': '一致性组'}[name],
                ha='right', va='center', fontsize=10.5, color=LANE_COLOR[name])

    for tick, kind, who, detail in st.timeline:
        y = LANE[who] if who in LANE else LANE['CG']
        if kind == 'write':
            ax.plot(tick, y, 'o', ms=9, color='#e67e22', zorder=3)
            ax.annotate(detail, (tick, y), xytext=(tick, y + 0.3), ha='center',
                        fontsize=8.5, color='#b3541e')
        elif kind == 'solo':
            ax.plot(tick, y, '^', ms=11, color='#f39c12', zorder=3)
            ax.annotate(detail, (tick, y), xytext=(tick, y - 0.34), ha='center',
                        fontsize=8, color='#b7950b')
        elif kind == 'group':
            for yy in LANE.values():
                ax.axvline(tick, ymin=0.06, ymax=0.94, color='#8e44ad',
                           lw=1.8, ls='-', alpha=0.55, zorder=1)
            ax.plot(tick, y, 'D', ms=10, color='#8e44ad', zorder=4)
            ax.annotate(detail + '（同一原子点）', (tick, y),
                        xytext=(tick + 0.12, y + 0.22), fontsize=9,
                        color='#6c3483', fontweight='bold')
        elif kind == 'restore':
            ax.plot(tick, y, 's', ms=9,
                    color='#27ae60' if who == 'CG' else '#c0392b', zorder=3)
            ax.annotate(detail, (tick, y), xytext=(tick, y + 0.3), ha='center',
                        fontsize=8.5, color='#333')

    for tick, txt in [(4, '转账完成 总量1100'), (5, '组快照 commit_seq=3'),
                      (8, '单卷恢复后 总量1000')]:
        ax.text(tick, 2.85, txt, ha='center', fontsize=8.5, color='#555')
    ax.set_xlim(-2.6, 9.0)
    ax.set_ylim(-0.6, 3.1)
    ax.set_xticks(range(0, 9))
    ax.set_xlabel('逻辑时间 tick（演示用逻辑时钟，无需真实线程）')
    ax.set_yticks([])
    ax.set_title('一致性组时序：组快照把两卷钉在同一个 commit point',
                 fontsize=13.5, fontweight='bold')
    ax.legend(handles=[
        Patch(facecolor='#e67e22', label='写操作（转账/脏写）'),
        Patch(facecolor='#f39c12', label='单卷快照（seq 各自递增）'),
        Patch(facecolor='#8e44ad', label='组快照（两卷同一 seq）'),
        Patch(facecolor='#27ae60', label='组恢复（守恒）'),
        Patch(facecolor='#c0392b', label='单卷恢复（丢钱）')],
        loc='lower right', fontsize=8.5, ncol=2, frameon=True)
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'cg_timeline.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_totals_viz(st):
    labels = list(st.totals.keys())
    values = [st.totals[k] for k in labels]
    colors = ['#95a5a6', '#3b6fb6', '#e67e22', '#27ae60', '#c0392b']

    fig, ax = plt.subplots(figsize=(10.5, 5.6))
    bars = ax.bar(labels, values, width=0.58, color=colors[:len(labels)])
    for bar, v in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, v + 14, str(v),
                ha='center', fontsize=11.5, fontweight='bold')
    ax.axhline(st.totals['初始'], color='#7f8c8d', ls='--', lw=1.2)
    ax.text(len(labels) - 0.42, st.totals['初始'] + 8,
            f"初始总量 {st.totals['初始']}（守恒基准）",
            ha='right', fontsize=9, color='#7f8c8d')
    bad = st.totals['单卷恢复']
    bad_idx = labels.index('单卷恢复')
    ax.annotate(f"-{st.solo_freed}（钱凭空消失）", (bad_idx, bad),
                xytext=(bad_idx - 0.05, bad - 130),
                ha='center', fontsize=10, color='#c0392b',
                arrowprops=dict(arrowstyle='->', color='#c0392b'))
    ax.set_ylabel('跨卷总量（A + B）')
    ax.set_ylim(min(values) - 190, max(values) + 130)
    ax.set_title('崩溃一致性对照：组恢复守恒 vs 单卷恢复丢钱', fontsize=13.5,
                 fontweight='bold')
    ax.grid(axis='y', alpha=0.25, ls='--')
    ax.set_axisbelow(True)
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'crash_consistency.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    state = run_demo(verbose=False)
    generate_timeline_viz(state)
    generate_totals_viz(state)
