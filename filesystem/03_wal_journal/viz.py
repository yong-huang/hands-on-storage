"""WAL 日志可视化：事务时间线 + 崩溃恢复流程 + 数据一致性状态"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
import numpy as np

from wal_journal import Journal, TransactionStatus

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


def run_scenario():
    """构建一个丰富的 WAL 场景"""
    journal = Journal()

    # Txn 1: 完成
    t1 = journal.begin()
    journal.write(t1, 0, "hello")
    journal.write(t1, 1, "world")
    journal.commit(t1)

    # Txn 2: 完成
    t2 = journal.begin()
    journal.write(t2, 2, "data_A")
    journal.write(t2, 3, "data_B")
    journal.commit(t2)

    # Txn 3: 写入中但未提交
    t3 = journal.begin()
    journal.write(t3, 4, "temp_X")
    journal.write(t3, 5, "temp_Y")

    # Txn 4: 已提交
    t4 = journal.begin()
    journal.write(t4, 6, "safe_1")
    journal.commit(t4)

    # 保存崩溃前日志
    log_before = [r for r in journal.logs]

    # 崩溃 + 恢复
    journal.simulate_crash()
    recovered = journal.recover()
    log_after = [r for r in journal.logs]

    return journal, log_before, log_after


def main():
    journal, log_before, log_after = run_scenario()

    # ---- Fig 1: 崩溃前事务时间线 ----
    fig1, ax1 = plt.subplots(figsize=(16, 6))
    ax1.set_xlim(-0.5, len(log_before) - 0.5)
    ax1.set_ylim(-1.5, 4.5)
    ax1.axis('off')

    # 按事务分组
    txn_records = {}
    for rec in log_before:
        txn_records.setdefault(rec.transaction_id, []).append(rec)

    txn_ids = list(txn_records.keys())
    colors = {'committed': '#55a868', 'active': '#f5a623', 'aborted': '#c44e52'}
    op_colors = {'begin': '#4c72b0', 'write': '#8172b2', 'commit': '#55a868', 'rollback': '#c44e52'}
    op_icons = {'begin': '▶', 'write': '✎', 'commit': '✓', 'rollback': '✗'}

    y_positions = {txn_ids[i]: i for i in range(len(txn_ids))}
    x_pos = 0

    for txn_id in txn_ids:
        records = txn_records[txn_id]
        y = y_positions[txn_id]

        # 事务背景条
        ax1.add_patch(mpatches.FancyBboxPatch(
            (x_pos - 0.3, y - 0.35), len(records) * 1.2 + 0.6, 0.7,
            boxstyle="round,pad=0.05", facecolor='#f0f4f8', edgecolor='#ddd'))

        # 事务标签
        status = records[-1].status
        color = colors.get(status.value, '#999')
        ax1.text(-0.3, y, f'T{txn_id[-2:]}', fontsize=10, fontweight='bold',
                 color=color, ha='right', va='center')

        for rec in records:
            op = rec.operation
            op_color = op_colors.get(op, '#888')
            circle = plt.Circle((x_pos, y), 0.3, facecolor=op_color, edgecolor='white',
                                linewidth=1.5, zorder=5)
            ax1.add_patch(circle)
            ax1.text(x_pos, y, op_icons.get(op, '?'), ha='center', va='center',
                     fontsize=9, color='white', fontweight='bold', zorder=6)

            # 操作标签
            detail = ''
            if op == 'write':
                detail = f'B{rec.block_id}'
            ax1.text(x_pos, y - 0.65, detail, ha='center', va='top', fontsize=7,
                     color='gray')

            x_pos += 1.2

        x_pos += 0.8  # 事务间距

    # 图例
    legend_items = []
    for op, color in op_colors.items():
        legend_items.append(plt.Circle((0, 0), 0.3, facecolor=color))
    legend_labels = list(op_colors.keys())
    ax1.legend(legend_items, legend_labels, loc='upper right', ncol=4,
               fontsize=10, title='Operations', title_fontsize=11,
               framealpha=0.9)

    ax1.set_title('WAL Transaction Timeline (Before Crash)', fontsize=15,
                 fontweight='bold', pad=15)
    fig1.tight_layout()
    fig1.savefig(os.path.join(OUT_DIR, 'viz_before_crash.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 2: 崩溃恢复流程图 ----
    fig2, ax2 = plt.subplots(figsize=(16, 8))
    ax2.set_xlim(-1, 10)
    ax2.set_ylim(-1, 8)
    ax2.axis('off')

    def draw_box(ax, x, y, w, h, text, color, text_color='white', fontsize=10):
        box = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1",
                              facecolor=color, edgecolor='white', linewidth=2)
        ax.add_patch(box)
        ax.text(x + w / 2, y + h / 2, text, ha='center', va='center',
                fontsize=fontsize, color=text_color, fontweight='bold')

    # 流程节点
    draw_box(ax2, 0.5, 7, 2.5, 0.8, 'CRASH\nSystem Failure', '#c44e52', fontsize=11)

    ax2.annotate('', xy=(5, 7.4), xytext=(3, 7),
                 arrowprops=dict(arrowstyle='->', color='#666', lw=2))
    draw_box(ax2, 3.8, 7, 2.5, 0.8, 'Phase 1: Analysis\nScan WAL log', '#4c72b0', fontsize=10)

    ax2.annotate('', xy=(8.5, 7.4), xytext=(6.3, 7),
                 arrowprops=dict(arrowstyle='->', color='#666', lw=2))
    draw_box(ax2, 7.2, 7, 2.5, 0.8, 'Phase 2: Redo\nReplay committed', '#55a868', fontsize=10)

    # Undo 阶段
    ax2.annotate('', xy=(5, 5.5), xytext=(8.5, 7),
                 arrowprops=dict(arrowstyle='->', color='#666', lw=2))
    draw_box(ax2, 3.8, 5.5, 2.5, 0.8, 'Phase 3: Undo\nRollback active', '#f5a623', fontsize=10)

    ax2.annotate('', xy=(1.75, 5.5), xytext=(3.8, 5.9),
                 arrowprops=dict(arrowstyle='->', color='#666', lw=2))
    draw_box(ax2, 0.5, 5.5, 2.5, 0.8, 'RECOVERY\nComplete', '#55a868', fontsize=11)

    # 事务判定区
    ax2.add_patch(mpatches.FancyBboxPatch(
        (0.5, 2.5), 9.2, 2.2, boxstyle="round,pad=0.15",
        facecolor='#fafafa', edgecolor='#ddd', linewidth=1.5))
    ax2.text(5.1, 4.5, 'Transaction Classification', ha='center',
             fontsize=12, fontweight='bold', color='#333')

    # 分类结果
    txn_info = []
    for rec in log_before:
        tid = rec.transaction_id
        status = rec.status
        if not any(t[0] == tid for t in txn_info):
            txn_info.append((tid, status))

    y_tx = 3.8
    for tid, status in txn_info:
        color = colors.get(status.value, '#999')
        label = f'T{tid[-2:]}: {status.value.upper()}'
        if status == TransactionStatus.COMMITTED:
            action = '→ REDO'
        elif status == TransactionStatus.ACTIVE:
            action = '→ UNDO'
        else:
            action = '→ SKIP'

        draw_box(ax2, 1, y_tx, 2, 0.6, label, color, fontsize=9)
        ax2.text(3.3, y_tx + 0.3, action, va='center', fontsize=10,
                 fontweight='bold', color=color)
        y_tx -= 0.8

    # 最终数据状态
    ax2.add_patch(mpatches.FancyBboxPatch(
        (7.5, 2.5), 2.2, 2.2, boxstyle="round,pad=0.15",
        facecolor='#f0faf0', edgecolor='#55a868', linewidth=2))
    status = journal.get_status()
    ax2.text(8.6, 4.3, 'Status', ha='center', fontsize=10, fontweight='bold', color='#55a868')
    ax2.text(8.6, 3.6, f'Committed: {status.get("committed", 0)}', ha='center', fontsize=9)
    ax2.text(8.6, 3.1, f'Active: {status.get("active", 0)}', ha='center', fontsize=9)
    ax2.text(8.6, 2.6, f'Aborted: {status.get("aborted", 0)}', ha='center', fontsize=9)

    ax2.set_title('WAL Crash Recovery Flow', fontsize=15, fontweight='bold', pad=15)
    fig2.tight_layout()
    fig2.savefig(os.path.join(OUT_DIR, 'viz_recovery.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 3: 数据块一致性状态 ----
    fig3, ax3 = plt.subplots(figsize=(16, 5))
    ax3.set_xlim(-0.5, 9.5)
    ax3.set_ylim(-1.5, 2.5)
    ax3.axis('off')

    # 收集每个块的最终状态
    block_data = {}
    for rec in log_after:
        if rec.operation == 'write' and rec.block_id is not None:
            block_data[rec.block_id] = {
                'data': rec.new_data,
                'txn_id': rec.transaction_id,
                'status': rec.status,
            }

    # 画数据块
    n_blocks = max(block_data.keys()) + 1 if block_data else 7
    for bid in range(n_blocks):
        info = block_data.get(bid)
        x = bid * 1.1

        if info:
            color = colors.get(info['status'].value, '#999')
            face = color
            data_text = info['data']
            status_text = info['status'].value
        else:
            face = '#eeeeee'
            data_text = '---'
            status_text = 'empty'

        box = FancyBboxPatch((x - 0.4, 0.2), 0.8, 1.2, boxstyle="round,pad=0.08",
                              facecolor=face, edgecolor='white', linewidth=2, alpha=0.85)
        ax3.add_patch(box)

        ax3.text(x, 0.8, f'B{bid}', ha='center', va='center', fontsize=9,
                 color='white', fontweight='bold')
        ax3.text(x, -0.1, data_text, ha='center', va='center', fontsize=8, color='#333')
        ax3.text(x, -0.7, status_text, ha='center', va='center', fontsize=7,
                 color=color, fontweight='bold')

    # 图例
    legend_patches = [
        mpatches.Patch(color='#55a868', label='Committed (safe)'),
        mpatches.Patch(color='#f5a623', label='Active (undone)'),
        mpatches.Patch(color='#c44e52', label='Aborted (undone)'),
        mpatches.Patch(color='#eeeeee', label='Empty'),
    ]
    ax3.legend(handles=legend_patches, loc='upper right', fontsize=10, framealpha=0.9)

    ax3.set_title('Data Block Consistency After Recovery', fontsize=15,
                 fontweight='bold', pad=15)
    fig3.tight_layout()
    fig3.savefig(os.path.join(OUT_DIR, 'viz_consistency.png'), dpi=150)

    print("Saved: viz_before_crash.png, viz_recovery.png, viz_consistency.png")


if __name__ == '__main__':
    main()
