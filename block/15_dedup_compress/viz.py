"""
去重压缩协同 · 独立可视化 — 复用演示剧本的三策略状态出图

产出（output/）:
- saving_breakdown.png   节省分解：去重/压缩各自贡献的堆叠柱
- strategy_compare.png   三策略总占用对比（KB + 节省率）

用法: python3 viz.py   （或 ./dedup_compress.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from dedup_compress import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

COLORS = {'dedup': '#27ae60', 'compress': '#2980b9', 'stored': '#e67e22'}


def generate_breakdown_viz(state):
    """节省分解：每种策略一根堆叠柱（去重节省 + 压缩节省 + 实际落盘）"""
    names = [r.name for r in state.results]
    dedup = np.array([r.stats.dedup_savings for r in state.results]) / 1024
    comp = np.array([r.stats.compress_savings for r in state.results]) / 1024
    stored = np.array([r.stats.stored_bytes for r in state.results]) / 1024
    raw = state.results[0].stats.raw_bytes / 1024

    fig, ax = plt.subplots(figsize=(11, 6))
    x = np.arange(len(names))
    ax.bar(x, dedup, width=0.52, color=COLORS['dedup'],
           label='去重节省（命中块免存储）')
    ax.bar(x, comp, width=0.52, bottom=dedup, color=COLORS['compress'],
           label='压缩节省（未命中块压小）')
    ax.bar(x, stored, width=0.52, bottom=dedup + comp, color=COLORS['stored'],
           label='实际落盘')
    ax.axhline(raw, color='#c0392b', ls='--', lw=1.4)
    ax.text(len(names) - 0.45, raw + 12, f'原始 {raw:.0f}KB',
            color='#c0392b', fontsize=10, ha='right')

    for i in range(len(names)):
        ax.text(x[i], dedup[i] / 2, f'{dedup[i]:.0f}K', ha='center',
                va='center', fontsize=9, color='white', fontweight='bold')
        if comp[i] > 40:
            ax.text(x[i], dedup[i] + comp[i] / 2, f'{comp[i]:.0f}K',
                    ha='center', va='center', fontsize=9, color='white',
                    fontweight='bold')
        ax.text(x[i], dedup[i] + comp[i] + stored[i] / 2,
                f'{stored[i]:.0f}K', ha='center', va='center',
                fontsize=9, color='white', fontweight='bold')
        total_saving = dedup[i] + comp[i]
        ax.text(x[i], -42, f'节省 {total_saving / raw:.1%}',
                ha='center', fontsize=10, fontweight='bold', color='#333')

    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=11)
    ax.set_ylabel('空间（KB）')
    ax.set_title('节省分解：去重与压缩各自贡献多少（堆叠 = 原始总量）',
                 fontsize=13, fontweight='bold')
    ax.legend(fontsize=9, loc='upper left')
    ax.set_ylim(-70, raw * 1.12)
    ax.grid(axis='y', alpha=0.3, ls='--')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'saving_breakdown.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_compare_viz(state):
    """三策略总占用对比 + 联合策略的闸门证据（压缩调用 vs 未命中）"""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.4))

    # ---- 左：总占用对比 ----
    names = [r.name for r in state.results]
    stored_kb = [r.stats.stored_bytes / 1024 for r in state.results]
    bars = ax1.bar(names, stored_kb, width=0.5,
                   color=['#95a5a6', '#8e7cc3', '#27ae60'])
    for b, kb, r in zip(bars, stored_kb, state.results):
        ax1.text(b.get_x() + b.get_width() / 2, kb + 12,
                 f'{kb:.0f}KB\n(-{(1 - kb * 1024 / r.stats.raw_bytes):.1%})',
                 ha='center', fontsize=10, fontweight='bold')
    ax1.set_ylabel('落盘字节 (KB)')
    ax1.set_title(f'① 三策略总占用：联合 {stored_kb[2]:.0f}KB 最小'
                  f'（原始 640KB）', fontsize=12, fontweight='bold')
    ax1.set_ylim(0, max(stored_kb) * 1.30)
    ax1.grid(axis='y', alpha=0.3, ls='--')

    # ---- 右：闸门证据——压缩调用次数 == 未命中块数 ----
    joint = state.results[2].stats
    only_comp = state.results[1].stats
    labels = ['仅压缩', '先去重再压缩']
    calls = [only_comp.compress_calls, joint.compress_calls]
    misses = [only_comp.misses, joint.misses]
    hits = [only_comp.hits, joint.hits]
    x = np.arange(2)
    ax2.bar(x, misses, width=0.5, color='#e67e22', label='未命中块（应被压缩）')
    ax2.bar(x, hits, width=0.5, bottom=misses, color='#27ae60',
            label='命中块（短路，0 次压缩）')
    for i in range(2):
        ax2.plot([x[i] - 0.28, x[i] + 0.28], [calls[i], calls[i]],
                 color='#c0392b', lw=2.2)
        ax2.annotate(f'压缩调用 {calls[i]} 次', (x[i] + 0.28, calls[i]),
                     fontsize=9, color='#c0392b', va='center')
        ax2.text(x[i], misses[i] + hits[i] + 3,
                 f'命中 {hits[i]}', ha='center', fontsize=9,
                 color='#1e8449', fontweight='bold')
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=11)
    ax2.set_ylabel('块数')
    ax2.set_title('② 闸门证据：红线（压缩调用）贴住橙色顶（未命中数）',
                  fontsize=12, fontweight='bold')
    ax2.legend(fontsize=9, loc='upper right')
    ax2.set_ylim(0, 190)
    ax2.grid(axis='y', alpha=0.3, ls='--')

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'strategy_compare.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    st = run_demo(verbose=False)
    generate_breakdown_viz(st)
    generate_compare_viz(st)
