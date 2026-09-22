"""
快照调度与生命周期管理 · 独立可视化 — 复用 72 小时仿真状态出图

产出（output/）:
- snapshot_timeline.png  快照时间线：三策略分行，创建/过期标记与保留窗口
- space_sawtooth.png     空间占用锯齿曲线：每 tick 涨（创建）-清（过期）-涨

用法: python3 viz.py   （或 ./snapshot_scheduler.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from snapshot_scheduler import run_demo, POLICIES, SIM_HOURS

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

COLORS = {'hourly': '#3b6fb6', 'daily': '#f59a23', 'weekly': '#7d3c98'}


def generate_timeline(res):
    """快照时间线：每个快照一条 横线段（创建 -> 过期/仿真结束）。"""
    fig, ax = plt.subplots(figsize=(12.5, 5.2))
    rows = {p: i for i, p in enumerate(POLICIES)}          # hourly=0 daily=1 weekly=2

    for s in res.snapshots:
        y = rows[s.policy] + (0.30 if s.expire_hour is None else -0.30)
        end = SIM_HOURS if s.expire_hour is None else s.expire_hour
        live_style = s.expire_hour is None
        ax.plot([s.hour, end], [y, y], color=COLORS[s.policy],
                lw=2.6 if live_style else 1.4,
                alpha=0.95 if live_style else 0.45, zorder=2)
        ax.plot(s.hour, y, 'o', color=COLORS[s.policy], ms=4.5 if live_style else 3.5,
                zorder=3)
        if not live_style:
            ax.plot(end, y, 'x', color='#c0392b', ms=6, mew=1.6, zorder=4)

    # 全量快照（hourly#1，独占 96MB）过期事件的标注
    full = next(s for s in res.snapshots if s.delta_mb > 90)
    ax.annotate(f"全量快照过期\n一次性回收 {full.delta_mb:.0f}MB",
                xy=(full.expire_hour, rows['hourly'] - 0.30),
                xytext=(33, rows['hourly'] - 0.02), fontsize=9.5, color='#c0392b',
                arrowprops=dict(arrowstyle='->', color='#c0392b', lw=1.2))

    for p, i in rows.items():
        pol = POLICIES[p]
        kept = len(res.live[p])
        ax.text(-1.5, i, f"{p}\n保留 {pol.keep} 个", ha='right', va='center',
                fontsize=10, color=COLORS[p], fontweight='bold')
        ax.text(SIM_HOURS + 1.2, i, f"结束保留 {kept} 个", va='center',
                fontsize=9, color='#555')

    ax.set_xlim(-16, SIM_HOURS + 14)
    ax.set_ylim(-0.75, len(rows) - 0.25)
    ax.set_yticks([])
    ax.set_xticks(range(0, SIM_HOURS + 1, 12))
    ax.set_xlabel('逻辑时钟（小时）', fontsize=10)
    ax.set_title(f'快照时间线 —— {res.total_created} 创建 / {res.total_expired} 过期'
                 f'（● 创建    × 过期    粗线=仿真结束仍保留）',
                 fontsize=13, fontweight='bold')
    ax.grid(axis='x', alpha=0.3)
    ax.spines[['left', 'right', 'top']].set_visible(False)

    fig.text(0.5, 0.015,
             '线段长度 = 保留窗口：hourly 24h、daily/weekly 在 72h 内未到过期线'
             '（7×24h / 4×168h 窗口更长）', ha='center', fontsize=9, color='#444')
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'snapshot_timeline.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_sawtooth(res):
    """空间占用锯齿曲线：每个 tick 两段——上涨沿（创建）与清理沿（过期）。"""
    fig, ax = plt.subplots(figsize=(12.5, 5.2))

    xs, ys = [0.0], [0.0]
    for r in res.records:                 # 一小时内先涨后清：锯齿的两个沿
        xs += [r.hour - 0.45, r.hour]
        ys += [r.mb_after_create, r.total_mb]
    ax.plot(xs, ys, color='#3b6fb6', lw=1.4, zorder=3)
    ax.fill_between(xs, 0, ys, color='#3b6fb6', alpha=0.10)

    # 工作时段底纹：churn 大 -> 上涨沿高
    for d in range(3):
        ax.axvspan(d * 24 + 9, d * 24 + 18.99, color='#f59a23', alpha=0.08, zorder=1)
    ax.text(14, 302, '工作时段（churn 大）', ha='center', fontsize=8.5, color='#b9770e')

    # 三个整点事件标注
    r25 = res.records[24]
    ax.annotate(f"t=25 全量快照过期：清理沿 -{r25.mb_after_create - r25.total_mb:.0f}MB",
                xy=(25, r25.total_mb), xytext=(31, 262), fontsize=9.5, color='#c0392b',
                arrowprops=dict(arrowstyle='->', color='#c0392b', lw=1.2))
    peak = max(res.records, key=lambda r: r.mb_after_create)
    ax.annotate(f"峰值 {peak.mb_after_create:.0f}MB（t={peak.hour} 创建后）",
                xy=(peak.hour - 0.45, peak.mb_after_create), xytext=(40, 292),
                fontsize=9.5, color='#333',
                arrowprops=dict(arrowstyle='->', color='#555', lw=1.1))
    ax.annotate(f"结束 {res.final_mb:.0f}MB", xy=(72, res.final_mb),
                xytext=(64, 148), fontsize=9.5, color='#333',
                arrowprops=dict(arrowstyle='->', color='#555', lw=1.1))

    ax.set_xlim(0, 73)
    ax.set_ylim(0, 315)
    ax.set_xlabel('逻辑时钟（小时）', fontsize=10)
    ax.set_ylabel('快照占用空间（MB）', fontsize=10)
    ax.set_title('空间占用锯齿曲线 —— 每 tick 涨（新快照落盘）- 清（过期回收）- 涨',
                 fontsize=13, fontweight='bold')
    ax.grid(alpha=0.3)
    ax.spines[['right', 'top']].set_visible(False)
    ax.text(0.99, 0.04,
            f"累计回收 {res.reclaimed_mb:.0f}MB / 结束仍占 {res.final_mb:.0f}MB",
            transform=ax.transAxes, ha='right', fontsize=9.5, color='#555')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'space_sawtooth.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    result = run_demo(verbose=False)
    generate_timeline(result)
    generate_sawtooth(result)
