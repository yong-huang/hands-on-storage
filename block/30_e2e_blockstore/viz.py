"""
端到端块存储 · 独立可视化 — 复用演示剧本的整机状态出图

产出（output/）:
- dashboard.png  四联仪表板：空间节省分解 / 三率 / 副本健康 / 写放大
- failover.png   故障注入前后的节点/数据分布状态（正常 -> 故障 -> 补齐）

用法: python3 viz.py   （或 ./e2e_blockstore.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from e2e_blockstore import run_demo, BLOCK_SIZE

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

KB = 1024


def _mb(n: int) -> float:
    return n / KB / KB


def generate_dashboard(st):
    """四联仪表板（取故障演练后的最终账本 m2）。"""
    m = st.m2
    fig, axs = plt.subplots(2, 2, figsize=(14.5, 9))
    fig.suptitle('BlockStore 仪表板 — 522 次写后的整机账本（零块+去重+压缩+三副本）',
                 fontsize=14, fontweight='bold')

    # ---- ① 瀑布图：空间节省分解 ----
    ax = axs[0][0]
    sv = m['saving']
    steps = [('无优化基线', m['naive_bytes'], '#95a5a6'),
             ('零块免存', -sv['zero'], '#2ecc71'),
             ('去重共享', -sv['dedup'], '#3b6fb6'),
             ('压缩瘦身', -sv['compress'], '#9b59b6'),
             ('实际落盘', m['actual_bytes'], '#e67e22')]
    running = 0
    for i, (label, val, color) in enumerate(steps):
        if i in (0, len(steps) - 1):           # 首末两根：从 0 起整根画
            ax.bar(i, _mb(val), color=color, width=0.62)
            ax.text(i, _mb(val) + 0.012, f'{_mb(val):.2f}MB',
                    ha='center', fontsize=10, fontweight='bold')
            running = val
        else:                                  # 中间三根：从当前水位向下挖
            ax.bar(i, _mb(-val), bottom=_mb(running + val), color=color, width=0.62)
            ax.text(i, _mb(running) + 0.012, f'-{_mb(-val):.2f}MB',
                    ha='center', fontsize=10, color=color, fontweight='bold')
            running += val
    assert abs(running - m['actual_bytes']) < BLOCK_SIZE   # 瀑布对账
    ax.set_xticks(range(len(steps)))
    ax.set_xticklabels([s[0] for s in steps], fontsize=9.5)
    ax.set_ylabel('空间 (MB)', fontsize=10)
    ax.set_ylim(0, _mb(m['naive_bytes']) * 1.18)
    ax.set_title(f"① 空间节省分解：合计省 {m['space_saved_pct']:.1%}",
                 fontsize=12, fontweight='bold')
    ax.grid(axis='y', alpha=0.3)

    # ---- ② 三率 ----
    ax = axs[0][1]
    rates = [m['dedup_rate'] * 100, m['zero_rate'] * 100,
             (1 - 1 / m['compress_ratio']) * 100]
    labels = [f"去重率\n{m['dedup_rate']:.1%}",
              f"零块率\n{m['zero_rate']:.1%}",
              f"压缩节省\n(压缩率 {m['compress_ratio']:.2f}x)"]
    bars = ax.bar(labels, rates, color=['#3b6fb6', '#2ecc71', '#9b59b6'], width=0.55)
    for b, r in zip(bars, rates):
        ax.text(b.get_x() + b.get_width() / 2, r + 1, f'{r:.1f}%',
                ha='center', fontsize=11, fontweight='bold')
    ax.set_ylabel('占非零/总写操作 (%)', fontsize=10)
    ax.set_ylim(0, 100)
    ax.set_title('② 去重-零块-压缩 三率', fontsize=12, fontweight='bold')
    ax.grid(axis='y', alpha=0.3)

    # ---- ③ 副本健康：三阶段各节点块数 ----
    ax = axs[1][0]
    phases = list(st.node_chunks.keys())
    x = np.arange(len(phases))
    w = 0.25
    for node in range(3):
        vals = [st.node_chunks[p][node] for p in phases]
        bars = ax.bar(x + (node - 1) * w, vals, w, label=f'node-{node}',
                      color=['#3b6fb6', '#f59a23', '#2e9e63'][node])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.6, str(v),
                    ha='center', fontsize=8)
    ax.axvspan(0.55, 1.45, color='#c0392b', alpha=0.07)
    ax.text(1, 60, f'node-{st.failed_node} 故障\n读走幸存节点', ha='center',
            fontsize=9, color='#c0392b')
    ax.set_xticks(x)
    ax.set_xticklabels(phases, fontsize=10)
    ax.set_ylabel('节点持有物理块数', fontsize=10)
    ax.set_ylim(0, 68)
    ax.set_title('③ 副本健康：故障前后各节点块数', fontsize=12, fontweight='bold')
    ax.legend(fontsize=9, loc='lower right')
    ax.grid(axis='y', alpha=0.3)

    # ---- ④ 写放大 ----
    ax = axs[1][1]
    items = [('逻辑写字节', _mb(m['logical_bytes']), '#95a5a6'),
             ('实际落盘(单副本)', _mb(m['actual_bytes']), '#e67e22'),
             ('3 副本合计', _mb(m['replica_bytes']), '#c0392b')]
    bars = ax.bar([i[0] for i in items], [i[1] for i in items],
                  color=[i[2] for i in items], width=0.5)
    for b, (_, v, _) in zip(bars, items):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.006, f'{v:.3f}MB',
                ha='center', fontsize=10, fontweight='bold')
    ax.set_ylabel('字节 (MB)', fontsize=10)
    ax.set_ylim(0, max(i[1] for i in items) * 1.2)
    ax.set_title(f"④ 写放大 {m['write_amp']:.2f}x（3 副本合计 / 逻辑写）"
                 f"——去重+压缩抵过三份复制", fontsize=12, fontweight='bold')
    ax.grid(axis='y', alpha=0.3)

    fig.subplots_adjust(left=0.06, right=0.98, top=0.90, bottom=0.07,
                        hspace=0.30, wspace=0.22)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'dashboard.png')
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_failover(st):
    """故障演练三时刻：正常 -> node-1 故障 -> heal 补齐。"""
    phases = list(st.node_chunks.items())
    fig, axs = plt.subplots(1, 3, figsize=(15, 5.6))
    fig.suptitle('故障注入演练 — 三副本冗余兜底（fail_node -> 冗余读 -> heal 补齐）',
                 fontsize=14, fontweight='bold')
    node_color = ['#3b6fb6', '#f59a23', '#2e9e63']

    for ax, (title, counts) in zip(axs, phases):
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 10)
        ax.axis('off')
        ax.set_title(title, fontsize=12.5, fontweight='bold')
        failed = (title != '正常' and '补齐' not in title)
        for i, c in enumerate(counts):
            alive = not (failed and i == st.failed_node)
            box_c = node_color[i] if alive else '#7f8c8d'
            ax.text(5, 7.4 - i * 2.6, f'node-{i}   {c} 块',
                    ha='center', va='center', fontsize=12, fontweight='bold',
                    color='white',
                    bbox=dict(boxstyle='round,pad=0.6',
                              fc=box_c, ec='#333' if alive else '#c0392b',
                              lw=1.6 if alive else 2.2,
                              ls='-' if alive else '--'))
            if not alive:
                ax.text(5, 7.4 - i * 2.6, f'node-{i}  故障 ×',
                        ha='center', va='center', fontsize=12, fontweight='bold',
                        color='white', zorder=3)
        if '正常' in title:
            note = '同步 3 副本\n写入即落 3 个节点 dict'
        elif failed:
            note = (f'{st.failover_readable}/64 LBA 读回校验通过\n'
                    f'主副本不可达 -> 自动换幸存节点')
        else:
            note = f'heal 从幸存节点重建 {st.heal_chunks} 块\n三节点重新一致'
        ax.text(5, 0.9, note, ha='center', fontsize=10, color='#444',
                bbox=dict(boxstyle='round,pad=0.45', fc='#fdf2e9', ec='#e67e22'))
        if failed:
            for j in (0, 2):
                ax.annotate('', xy=(4.1, 7.0 - j * 2.6), xytext=(4.1, 4.4),
                            arrowprops=dict(arrowstyle='->', color='#c0392b', lw=1.6))
            ax.text(3.5, 5.6, '读\n重\n路\n由', ha='center', va='center',
                    fontsize=8.5, color='#c0392b')

    fig.subplots_adjust(left=0.02, right=0.98, top=0.86, bottom=0.03, wspace=0.08)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'failover.png')
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    state = run_demo(verbose=False)
    generate_dashboard(state)
    generate_failover(state)
