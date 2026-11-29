"""
垃圾回收 v1 · 独立可视化 — 空闲页锯齿与受害者画像

产出（output/）:
- gc_v1.png  空闲页随写入量的锯齿曲线（GC 触发即回填）+ 受害者无效页分布

用法: python3 viz.py   （或 ./gc_v1.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from gc_v1 import FtlGC, FtlV1NoGC, NandCore, run_workload, FtlFull, \
    GC_BLOCKS, PAGES_PER_BLOCK, WATERMARK, NUM_LBA, NUM_WRITES

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization():
    ftl, min_free, expected = run_workload()

    # 复跑一遍记录空闲页轨迹（同 seed 同轨迹）
    chip = NandCore(GC_BLOCKS)
    ftl2 = FtlGC(chip, NUM_LBA)
    import random
    rng = random.Random(42)
    free_curve = []
    gc_marks = []
    prev_events = 0
    for i in range(NUM_WRITES):
        ftl2.write(i % NUM_LBA if i < NUM_LBA else rng.randrange(NUM_LBA), b'x')
        free_curve.append(ftl2.free_pages())
        if ftl2.gc_events > prev_events:
            gc_marks.append(i + 1)
            prev_events = ftl2.gc_events

    victim_invalid = [g["invalid"] for g in ftl.gc_log]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('垃圾回收 v1 — 空闲页锯齿与受害者画像', fontsize=15,
                 fontweight=600)

    # 左图：空闲页锯齿（跌破水位触发 GC，瞬间回填一个块）
    ax1.plot(range(1, NUM_WRITES + 1), free_curve, color='#5c8ac5',
             linewidth=1.4, label='空闲页数')
    ax1.axhline(WATERMARK, color='#c62828', linestyle='--', linewidth=1.3)
    ax1.text(NUM_WRITES * 0.72, WATERMARK + 16,
             f'水位 = {WATERMARK} 页（跌破即触发 GC）',
             color='#c62828', fontsize=9)
    for m in gc_marks:
        ax1.axvline(m, color='#ef6c00', alpha=0.25, linewidth=0.8)
    ax1.set_title(f'2000 次随机写：空闲页锯齿（橙色竖线 = GC 触发，'
                  f'共 {ftl2.gc_events} 次）', fontsize=11, fontweight=600)
    ax1.set_xlabel('写入次数', fontsize=9)
    ax1.set_ylabel('空闲物理页数', fontsize=9)
    ax1.set_ylim(0, GC_BLOCKS * PAGES_PER_BLOCK)
    ax1.legend(fontsize=9, loc='upper right')
    ax1.grid(alpha=0.3)
    ax1.text(0.02, 0.30, '每次 GC 擦掉一个块，空闲页瞬间回填 64——\n'
             '这就是"永不写满"的机制', transform=ax1.transAxes, va='top',
             fontsize=9, color='#555')

    # 右图：受害者块的无效页分布（贪心的战利品）
    ax2.hist(victim_invalid, bins=12, color='#ef6c00', alpha=0.85,
             edgecolor='white')
    ax2.axvline(np.mean(victim_invalid), color='#c62828', linestyle='--',
                linewidth=1.5)
    ax2.text(np.mean(victim_invalid) + 0.6, ax2.get_ylim()[1] * 0.86,
             f'平均 {np.mean(victim_invalid):.1f} 页无效/块',
             color='#c62828', fontsize=10)
    ax2.set_title('每次 GC 受害者的无效页数（贪心挑最多的）', fontsize=11,
                  fontweight=600)
    ax2.set_xlabel('受害者块内的无效页数', fontsize=9)
    ax2.set_ylabel('GC 事件数', fontsize=9)
    ax2.grid(axis='y', alpha=0.3)
    ax2.text(0.01, 0.60, '无效页越多，搬移越少——贪心策略让每次回收\n'
             '的搬运代价接近最小', transform=ax2.transAxes, va='top',
             fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'gc_v1.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out, min_free


if __name__ == '__main__':
    out, _ = generate_visualization()
    print(f"图已写入: {out}")
