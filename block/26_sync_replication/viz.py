"""
同步复制协议 · 独立可视化 — 复用演示剧本的复制组状态出图

产出（output/）:
- replica_timeline.png  写请求 -> 副本 ack 的时序甘特（同步复制全链路）
- replica_state.png     副本状态随时间：alive / failed / syncing

用法: python3 viz.py   （或 ./sync_replication.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from sync_replication import ReplicaState, run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

STATE_COLOR = {ReplicaState.ALIVE: '#2ecc71', ReplicaState.SYNCING: '#f59a23',
               ReplicaState.FAILED: '#e74c3c'}


def generate_timeline(group):
    """写请求 -> primary -> 副本 ack 的时序甘特。"""
    records = [r for r in group.records if not r.rejected]
    fig, ax = plt.subplots(figsize=(14, 7.2))
    names = ['replica2', 'replica1', 'primary', 'client']   # 自下而上
    ymap = {n: i for i, n in enumerate(names)}

    # 降级窗口底色
    for w in group.degraded_windows:
        end = w['end'] if w['end'] is not None else group.clock
        ax.axvspan(w['start'], end, color='#e74c3c', alpha=0.07)
        ax.text((w['start'] + end) / 2, 3.62, '降级窗口（2/3 副本）',
                ha='center', fontsize=8.5, color='#c0392b')

    for rec in records:
        y = ymap['client'] + 0.0
        # 客户端发起 -> primary 本地写完成（发出即同步等 ack）
        ax.plot([rec.issued_at, rec.issued_at], [ymap['client'], ymap['primary']],
                color='#bbb', lw=0.6, zorder=1)
        # primary -> 各副本 的复制与 ack（并行两支）
        for name, ack_at in sorted(rec.acks.items()):
            ax.plot([rec.issued_at, ack_at], [ymap['primary'], ymap[name]],
                    color='#3b6fb6', lw=1.6, zorder=2)
            ax.plot([ack_at, ack_at], [ymap[name], ymap['primary']],
                    color='#2ecc71', lw=1.0, ls='--', zorder=2)
            ax.plot(ack_at, ymap[name], 'o', color='#2ecc71',
                    ms=5 if not rec.degraded else 4, zorder=3)
        # 全部 ack 齐 -> 返回客户端
        ax.plot([rec.done_at, rec.done_at], [ymap['primary'], ymap['client']],
                color='#e67e22', lw=1.8, zorder=2)
        ax.plot(rec.done_at, ymap['client'], 'D', color='#e67e22', ms=5, zorder=3)

    handles = [
        plt.Line2D([], [], color='#3b6fb6', lw=1.6, label='primary → 副本 复制写'),
        plt.Line2D([], [], color='#2ecc71', lw=1.2, ls='--', marker='o',
                   label='副本 ack（全部到齐才返回）'),
        plt.Line2D([], [], color='#e67e22', lw=1.8, marker='D',
                   label='写完成返回 client'),
    ]
    ax.legend(handles=handles, loc='upper left', fontsize=8.5, framealpha=0.92)
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels(names, fontsize=10)
    ax.set_xlabel('逻辑时钟（tick）', fontsize=10)
    ax.set_xlim(-1, group.clock + 3)
    ax.set_ylim(-0.6, 3.9)
    ax.grid(axis='x', alpha=0.3)
    ax.set_title('同步复制时序：write() 等 replica1+replica2 全部 ack 才返回'
                 '（write 0-9 正常，10-14 降级）', fontsize=12.5, fontweight='bold')

    fig.subplots_adjust(left=0.07, right=0.98, top=0.92, bottom=0.09)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'replica_timeline.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_states(group):
    """副本状态随时间的分段条带图。"""
    nodes = ['primary', 'replica1', 'replica2']
    fig, ax = plt.subplots(figsize=(14, 4.6))

    # 状态变迁日志 -> 每节点分段区间
    for i, name in enumerate(nodes):
        segs = [(0, ReplicaState.ALIVE)]
        for tick, who, st in group.state_log:
            if who == name:
                segs.append((tick, st))
        for j, (start, st) in enumerate(segs):
            end = segs[j + 1][0] if j + 1 < len(segs) else group.clock
            if end <= start and not (j == len(segs) - 1):
                continue
            ax.barh(i, max(end - start, 0.35), left=start, height=0.52,
                    color=STATE_COLOR[st], alpha=0.9, edgecolor='white')
            if end - start > 6:
                ax.text((start + end) / 2, i, st.value, ha='center',
                        va='center', fontsize=8.5, color='white',
                        fontweight='bold')

    for w in group.degraded_windows:
        end = w['end'] if w['end'] is not None else group.clock
        ax.axvspan(w['start'], end, color='#e74c3c', alpha=0.07)

    resync = group.resync_log[-1] if group.resync_log else None
    if resync:
        ax.annotate(f"resync 补齐 {resync['fixed']} 条\n"
                    f"tick {resync['start']}→{resync['end']}",
                    xy=(resync['end'], 1), xytext=(resync['end'] + 1.5, 0.28),
                    fontsize=8.5, color='#7d6608',
                    arrowprops=dict(arrowstyle='->', color='#7d6608'))

    handles = [plt.Rectangle((0, 0), 1, 1, fc=STATE_COLOR[s])
               for s in (ReplicaState.ALIVE, ReplicaState.SYNCING,
                         ReplicaState.FAILED)]
    ax.legend(handles, ['alive', 'syncing（差量补齐中）', 'failed'],
              loc='upper right', fontsize=8.5, ncol=3)
    ax.set_yticks(range(len(nodes)))
    ax.set_yticklabels(nodes, fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel('逻辑时钟（tick）', fontsize=10)
    ax.set_xlim(-1, group.clock + 8)
    ax.grid(axis='x', alpha=0.3)
    ax.set_title('副本状态机随时间：kill → failed → revive → syncing → resync → alive'
                 '（降级写入仅发生在 2/3 多数派窗口）',
                 fontsize=12.5, fontweight='bold')
    fig.subplots_adjust(left=0.07, right=0.98, top=0.88, bottom=0.14)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'replica_state.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    group = run_demo(verbose=False)
    generate_timeline(group)
    generate_states(group)
