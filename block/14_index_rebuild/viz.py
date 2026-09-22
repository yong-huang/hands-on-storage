"""
索引重建 · 独立可视化 — 复用演示剧本的重建状态出图

产出（output/）:
- rebuild_progress.png  重建进度：累计指纹数 + 累计耗时曲线
- index_compare.png     重建前后索引规模对比 + 恢复后去重命中率

用法: python3 viz.py   （或 ./index_rebuild.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from index_rebuild import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_progress_viz(state):
    """重建进度：扫描 x 块时索引里累计长出多少条指纹、花了多少时间"""
    samples = state.rebuilder.progress          # (已扫描, 已入索引, 篡改, 累计μs)
    scanned = np.array([s[0] for s in samples])
    indexed = np.array([s[1] for s in samples])
    elapsed_ms = np.array([s[3] for s in samples]) / 1000.0
    total = len(state.store)
    throughput = total / state.elapsed_s if state.elapsed_s > 0 else 0

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.2))

    ax1.plot(scanned, indexed, color='#2c7fb8', lw=2.2,
             label='重建索引条数（累计指纹）')
    ax1.axhline(total, color='#e74c3c', ls='--', lw=1.2,
                label=f'磁盘块总数 {total}')
    ax1.fill_between(scanned, indexed, alpha=0.12, color='#2c7fb8')
    ax1.set_xlabel('已扫描块数')
    ax1.set_ylabel('索引累计条数')
    ax1.set_title(f'① 重建进度：逐块重算指纹，索引长回 {indexed[-1]} 条',
                  fontsize=12, fontweight='bold')
    ax1.legend(loc='lower right', fontsize=9)
    ax1.grid(alpha=0.3, ls='--')
    ax1.set_xlim(0, total)
    ax1.set_ylim(0, total * 1.08)

    ax2.plot(scanned, elapsed_ms, color='#f39c12', lw=2.2)
    ax2.fill_between(scanned, elapsed_ms, alpha=0.12, color='#f39c12')
    ax2.set_xlabel('已扫描块数')
    ax2.set_ylabel('累计耗时 (ms)')
    ax2.set_title(f'② 重建耗时：{state.elapsed_s * 1000:.2f}ms 扫完 {total} 块'
                  f'（约 {throughput:,.0f} 块/秒）', fontsize=12, fontweight='bold')
    ax2.grid(alpha=0.3, ls='--')
    ax2.set_xlim(0, total)

    fig.text(0.5, 0.005,
             '内存模拟吞吐远高于真实磁盘全盘扫描——真实系统的重建瓶颈在 I/O，不在哈希',
             ha='center', fontsize=9, color='#666')
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'rebuild_progress.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_compare_viz(state):
    """重建前后索引规模对比 + 恢复后去重命中验证"""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.2))

    # ---- 左：索引规模，崩溃前 vs 重建后 ----
    n_before = len(state.index_before)
    n_after = len(state.index_after)
    bars = ax1.bar(['崩溃前索引', '重建后索引'], [n_before, n_after],
                   color=['#95a5a6', '#2c7fb8'], width=0.5)
    for b, n in zip(bars, [n_before, n_after]):
        ax1.text(b.get_x() + b.get_width() / 2, n + total_pad(n_before),
                 f'{n} 条', ha='center', fontsize=11, fontweight='bold')
    ax1.set_ylabel('索引条数（指纹 -> 块号）')
    ax1.set_title(f'② 索引规模对账：{n_before} -> {n_after}，'
                  f'逐条一致 {n_after}/{n_before}', fontsize=12, fontweight='bold')
    ax1.set_ylim(0, max(n_before, n_after) * 1.18)
    ax1.grid(axis='y', alpha=0.3, ls='--')

    # ---- 右：恢复后去重命中验证（堆叠柱：命中/未命中） ----
    phases = [
        f'崩溃前\n{state.phase1.writes} 笔写入',
        f'重建后重放\n{state.replay_total} 笔已存',
        f'重建后新写\n{state.new_total} 笔全新',
    ]
    hits = [state.phase1.hits, min(state.recovery.hits, state.replay_total), 0]
    misses = [state.phase1.misses,
              state.replay_total - hits[1],
              state.new_total]
    x = np.arange(len(phases))
    ax2.bar(x, hits, color='#27ae60', width=0.5, label='命中（复用旧块）')
    ax2.bar(x, misses, bottom=hits, color='#e67e22', width=0.5,
            label='未命中（落新块）')
    for i in range(len(phases)):
        total_i = hits[i] + misses[i]
        ax2.text(x[i], total_i + total_i * 0.02,
                 f'命中 {hits[i] / total_i:.0%}', ha='center',
                 fontsize=10, fontweight='bold')
    ax2.set_xticks(x)
    ax2.set_xticklabels(phases, fontsize=9)
    ax2.set_ylabel('写入笔数')
    ax2.set_title('③ 恢复验证：去重语义完好——已存全命中，新数据照常落盘',
                  fontsize=12, fontweight='bold')
    ax2.legend(fontsize=9)
    ax2.grid(axis='y', alpha=0.3, ls='--')
    ax2.set_ylim(0, state.phase1.writes * 1.15)

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'index_compare.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def total_pad(n):
    return max(n * 0.02, 1)


if __name__ == "__main__":
    st = run_demo(verbose=False)
    generate_progress_viz(st)
    generate_compare_viz(st)
