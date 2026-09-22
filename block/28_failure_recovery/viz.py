"""
故障检测与恢复 · 独立可视化 — 复用演示剧本的检测与重建状态出图

产出（output/）:
- detection_timeline.png  心跳/miss/超时/suspect/down 的节点时间线
- rebuild_gantt.png       重建各副本组的甘特图 + 每 tick 恢复读次数

用法: python3 viz.py   （或 ./failure_recovery.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from failure_recovery import (NODES, TOTAL_TICKS, CRASH_NODE, PLACEMENT,
                              SUSPECT_AFTER, DOWN_AFTER, REBUILD_TICKS,
                              run_demo)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

STATE_COLOR = {'alive': '#2ecc71', 'suspect': '#f59a23', 'down': '#e74c3c'}


def node_segments(v):
    """把事件流折叠成 [(start, end, state)] 分段。"""
    segs, state, start = [], 'alive', 0
    for tick, kind in v.events:
        if kind in ('suspect', 'down') and state != kind:
            segs.append((start, tick, state))
            state, start = kind, tick
        elif kind == 'back' and state != 'alive':
            segs.append((start, tick, state))
            state, start = 'alive', tick
    segs.append((start, TOTAL_TICKS, state))
    return segs


def generate_timeline(detector):
    """心跳到/miss/超时/suspect/down 时间线。"""
    fig, ax = plt.subplots(figsize=(14, 6.2))
    for row, name in enumerate(NODES):
        v = detector.views[name]
        for start, end, st in node_segments(v):
            ax.barh(row, end - start, left=start, height=0.62,
                    color=STATE_COLOR[st], alpha=0.30 if st == 'alive' else 0.85,
                    edgecolor='white')
        for tick, kind in v.events:
            if kind == 'hb':
                ax.plot(tick, row, 'o', color='#1e8449', ms=3.5)
            elif kind == 'miss':
                ax.plot(tick, row, 'x', color='#c0392b', ms=7, mew=2)
        if name == CRASH_NODE:
            # down 事件每 tick 都会记一条，取第一次出现的才是判死时刻
            down_at = next(t for t, k in v.events if k == 'down')
            for tick, kind in v.events:
                if kind == 'suspect':
                    ax.annotate(f'suspect@{tick}', xy=(tick, row - 0.40),
                                fontsize=8, color='#b8860b', ha='center')
                elif kind == 'down':
                    ax.annotate(f'down@{down_at}（延迟 {down_at - 15}）',
                                xy=(down_at, row - 0.40), fontsize=8,
                                color='#c0392b', ha='center')
                    break

    ax.axvspan(8, 10, color='#f59a23', alpha=0.10)
    ax.text(9, 4.72, '抖动窗口（miss 2 拍即回）', ha='center', fontsize=8,
            color='#b8860b')
    ax.axvline(15, color='#c0392b', ls='--', lw=1.2)
    ax.text(15.3, 4.72, '真宕机 tick 15', fontsize=8, color='#c0392b')

    handles = [plt.Line2D([], [], color=c, lw=8, alpha=0.6, label=l)
               for c, l in [('#2ecc71', 'alive（心跳正常）'),
                            ('#f59a23', 'suspect（观察带，读避开）'),
                            ('#e74c3c', 'down（判死，触发重建）')]]
    handles.append(plt.Line2D([], [], color='#c0392b', marker='x', ls='',
                              label='miss（未收到心跳）'))
    ax.legend(handles=handles, loc='lower right', fontsize=8.5, ncol=2)
    ax.set_yticks(range(len(NODES)))
    ax.set_yticklabels(NODES, fontsize=10)
    ax.set_ylim(len(NODES) - 0.5 + 0.55, -0.55)   # 倒序 + 底部留白放窗口标注
    ax.set_xlim(-0.5, TOTAL_TICKS - 0.5)
    ax.set_xticks(range(0, TOTAL_TICKS, 2))
    ax.set_xlabel('逻辑时钟（tick）', fontsize=10)
    ax.grid(axis='x', alpha=0.25)
    ax.set_title(f'故障检测时间线：迟滞阈值防误判（连续 {SUSPECT_AFTER} miss '
                 f'→ suspect，连续 {DOWN_AFTER} miss 才 down）',
                 fontsize=12.5, fontweight='bold')
    fig.subplots_adjust(left=0.06, right=0.98, top=0.92, bottom=0.10)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'detection_timeline.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_gantt(mgr, reads):
    """重建甘特图 + 每 tick 恢复读次数。"""
    jobs = sorted(mgr.jobs, key=lambda j: j.start)
    down = reads["down_tick"]
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(14, 7.8),
                                  gridspec_kw={'height_ratios': [3, 2],
                                               'hspace': 0.42})
    for row, j in enumerate(jobs):
        ax.barh(row, j.end - j.start, left=j.start, height=0.5,
                color='#3b6fb6', alpha=0.9, edgecolor='white')
        ax.text(j.start + 0.15, row, f"{j.group}: {j.lost_node} → {j.replacement}",
                va='center', fontsize=9, color='white', fontweight='bold')
        ax.plot(j.end, row, 'D', color='#1e8449', ms=7, zorder=3)
        ax.text(j.end + 0.35, row, f'healed（一致={j.result_ok}）',
                va='center', fontsize=8.5, color='#1e8449')
    ax.axvline(down, color='#c0392b', ls='--', lw=1.2)
    ax.text(down - 0.3, len(jobs) - 0.42, f'down 判死 tick {down}',
            ha='right', fontsize=8.5, color='#c0392b')
    ax.set_yticks(range(len(jobs)))
    ax.set_yticklabels([j.group for j in jobs], fontsize=10)
    ax.invert_yaxis()
    ax.set_xlim(down - 2, TOTAL_TICKS)
    ax.set_xticks(range(down - 2, TOTAL_TICKS, 2))
    ax.grid(axis='x', alpha=0.3)
    ax.set_xlabel('逻辑时钟（tick）', fontsize=10)
    ax.set_title(f'重建甘特图：判死 tick {down} 即排程，单工人串行每组 '
                 f'{REBUILD_TICKS} tick，{len(jobs)} 组到 tick '
                 f'{max(j.end for j in jobs)} 全部 healed',
                 fontsize=12, fontweight='bold')

    # 每 tick 恢复读次数：目标 suspect/down 时读被转发到幸存副本
    per_tick = np.array(reads["per_tick"])
    ax2.bar(range(TOTAL_TICKS), per_tick, color='#e67e22', alpha=0.88)
    ax2.axvspan(reads["crash_tick"], down, color='#f59a23', alpha=0.15)
    ax2.text((reads["crash_tick"] + down) / 2, per_tick.max() + 0.12,
             'suspect 观察带', ha='center', fontsize=8, color='#b8860b')
    ax2.set_xlim(-0.5, TOTAL_TICKS - 0.5)
    ax2.set_xticks(range(0, TOTAL_TICKS, 2))
    ax2.set_ylim(0, per_tick.max() + 0.55)
    ax2.grid(axis='y', alpha=0.3)
    ax2.set_xlabel('逻辑时钟（tick）', fontsize=10)
    ax2.set_ylabel('恢复读次数', fontsize=10)
    ax2.set_title('每 tick 恢复读次数：tick 16 起 n3 suspect/down，读转发到幸存副本'
                  f'（全程 {reads["recovery"]} 次，可用性不降级）',
                  fontsize=10.5)

    summary = (f"全程读统计：总读 {reads['total']} 次"
               f"（{len(PLACEMENT)} 组 × {TOTAL_TICKS} tick），成功 {reads['ok']} 次 = "
               f"{reads['ok'] / reads['total']:.0%}；恢复读 {reads['recovery']} 次"
               f"（n3 suspect/down 期间改读幸存副本）")
    fig.text(0.5, 0.015, summary, ha='center', fontsize=10, color='#333',
             bbox=dict(boxstyle='round,pad=0.5', fc='#eaf2f8', ec='#3b6fb6'))
    fig.subplots_adjust(left=0.07, right=0.98, top=0.93, bottom=0.13)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'rebuild_gantt.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    detector, mgr, reads = run_demo(verbose=False)
    generate_timeline(detector)
    generate_gantt(mgr, reads)
