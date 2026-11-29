"""
写放大 WAF 计量 · 独立可视化 — WAF 累计曲线与负载分解

产出（output/）:
- waf_meter.png  随机/顺序写的 WAF 累计曲线 + 每 500 写窗口的编程量分解

用法: python3 viz.py   （或 ./waf_meter.sh observe）
"""

import os
import random

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from waf_meter import (WafFtl, NandCore, RAND_BLOCKS, SEQ_BLOCKS,
                       NUM_LBA, NUM_WRITES)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def trace_random():
    """复跑随机写负载，逐笔记录累计 WAF。"""
    ftl = WafFtl(NandCore(RAND_BLOCKS), NUM_LBA)
    rng = random.Random(42)
    xs, wafs = [], []
    for i in range(NUM_WRITES):
        lba = rng.randrange(NUM_LBA)
        ftl.write(lba, f"LBA{lba:03d} {rng.randrange(10**6):06d}".encode())
        if (i + 1) % 25 == 0:
            xs.append(i + 1)
            wafs.append(ftl.waf())
    return xs, wafs, ftl


def trace_sequential():
    ftl = WafFtl(NandCore(SEQ_BLOCKS), NUM_WRITES)
    xs, wafs = [], []
    for i in range(NUM_WRITES):
        ftl.write(i, f"seq {i:05d}".encode())
        if (i + 1) % 25 == 0:
            xs.append(i + 1)
            wafs.append(ftl.waf())
    return xs, wafs


def generate_visualization():
    rx, rw, ftl_r = trace_random()
    sx, sw = trace_sequential()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('写放大 WAF 计量 — 累计曲线与负载分解', fontsize=15,
                 fontweight=600)

    # 左图：两种负载的累计 WAF 曲线
    ax1.plot(rx, rw, color='#c62828', linewidth=2, label='随机写（GC 持续介入）')
    ax1.plot(sx, sw, color='#2e7d32', linewidth=2, label='顺序写（追加，GC 不触发）')
    ax1.axhline(1.0, color='#999', linestyle=':', linewidth=1.2)
    ax1.text(NUM_WRITES * 0.02, 1.06, '理想值 WAF = 1.0', fontsize=9, color='#777')
    ax1.set_title(f'累计 WAF 曲线（终态：随机 {ftl_r.waf():.2f} vs 顺序 1.00）',
                  fontsize=11, fontweight=600)
    ax1.set_xlabel('写入次数', fontsize=9)
    ax1.set_ylabel('累计 WAF', fontsize=9)
    ax1.legend(fontsize=9, loc='upper right')
    ax1.grid(alpha=0.3)
    ax1.text(0.02, 0.96, '随机写的 WAF 随垃圾积累爬升——GC 每搬一页，\n'
             '介质就多写一页"主机并不知道"的数据',
             transform=ax1.transAxes, va='top', fontsize=9, color='#555')

    # 右图：每 500 写窗口的编程量分解（主机 vs GC 搬移）
    ftl2 = WafFtl(NandCore(RAND_BLOCKS), NUM_LBA)
    rng = random.Random(42)
    windows = NUM_WRITES // 500
    host_w = np.zeros(windows)
    gc_w = np.zeros(windows)
    for i in range(NUM_WRITES):
        lba = rng.randrange(NUM_LBA)
        before_gc, before_host = ftl2.gc_pages, ftl2.host_pages
        lba2 = lba
        ftl2.write(lba2, f"LBA{lba2:03d} {rng.randrange(10**6):06d}".encode())
        host_w[i // 500] += 1
        gc_w[i // 500] += ftl2.gc_pages - before_gc
    x = np.arange(windows)
    b1 = ax2.bar(x, host_w, 0.6, color='#5c8ac5', label='主机写入页')
    b2 = ax2.bar(x, gc_w, 0.6, bottom=host_w, color='#ef6c00',
                 label='GC 搬移页（主机不知情）')
    for xi, (h, g) in enumerate(zip(host_w, gc_w)):
        ax2.text(xi, h + g + 15, f'WAF {(h + g) / h:.1f}', ha='center',
                 fontsize=9, fontweight=600)
    ax2.set_title('每 500 写窗口：介质实际编程量分解', fontsize=11,
                  fontweight=600)
    ax2.set_xlabel('写入窗口（每窗 500 次主机写）', fontsize=9)
    ax2.set_ylabel('编程页数', fontsize=9)
    ax2.legend(fontsize=9)
    ax2.grid(axis='y', alpha=0.3)
    ax2.text(0.30, 0.96, '窗口 WAF = (主机 + 搬移) ÷ 主机——\n前段冷启动偏高，后段进入稳态',
             transform=ax2.transAxes, va='top', fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.93])
    out = os.path.join(OUT_DIR, 'waf_meter.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    out = generate_visualization()
    print(f"图已写入: {out}")
