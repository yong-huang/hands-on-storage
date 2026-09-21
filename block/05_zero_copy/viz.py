"""
零拷贝数据路径 · 独立可视化 — 复用两条路径的测量结果出图

产出（output/）:
- data_path.png     数据路径对比图（传统 read/write vs mmap）
- perf_compare.png  吞吐与 CPU 占用对比柱状图

用法: python3 viz.py   （或 ./zero_copy.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from zero_copy import make_test_file, run_all

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def box(ax, x, y, w, h, fc, ec='#333', lw=1.4):
    ax.add_patch(Rectangle((x, y), w, h, facecolor=fc, edgecolor=ec, lw=lw))


def flow_row(ax, labels, copy_gaps, main_color, y):
    """画一行数据流方框；copy_gaps 是需要标注'拷贝'的间隔下标。"""
    n = len(labels)
    bw = 2.35
    gap = (14.5 - n * bw) / (n - 1)
    x0 = 0.25
    centers = []
    for i, lab in enumerate(labels):
        cx = x0 + i * (bw + gap)
        centers.append(cx)
        fc = main_color if i in (0, n - 1) else '#c8e6c9'
        box(ax, cx, y, bw, 1.5, fc)
        ax.text(cx + bw / 2, y + 0.75, lab, ha='center', va='center',
                fontsize=9.5, fontweight='bold', color='#333')
    for i in range(n - 1):
        ax.annotate('', xy=(centers[i + 1] - 0.05, y + 0.75),
                    xytext=(centers[i] + bw + 0.05, y + 0.75),
                    arrowprops=dict(arrowstyle='-|>', lw=1.8, color='#555'))
        if i in copy_gaps:
            ax.text((centers[i] + centers[i + 1]) / 2, y + 1.55, 'copy',
                    ha='center', fontsize=9, color='#c62828', fontweight='bold')


def viz_path():
    """数据路径对比图：传统 vs mmap（近零拷贝）。"""
    fig, ax = plt.subplots(figsize=(15, 7.2))
    ax.set_xlim(0, 15)
    ax.set_ylim(0, 8.6)
    ax.axis('off')
    ax.set_title('数据路径对比：数据在 磁盘 ↔ 内核 ↔ 用户态 之间走了几趟？',
                 fontsize=14, fontweight='bold', pad=18)

    ax.text(0.25, 7.55, '传统路径 read/write —— 数据进出用户态，2 次拷贝',
            fontsize=11, fontweight='bold', color='#c62828')
    flow_row(ax,
             ['源文件', '内核缓冲\n(page cache)', '用户缓冲', '内核缓冲\n(page cache)',
              '目标文件'],
             copy_gaps=[1, 2], main_color='#ffd6d6', y=5.35)
    ax.text(14.9, 6.35, '2 次拷贝 / 2×N 次系统调用', ha='right', fontsize=9.5,
            color='#c62828', fontweight='bold')

    ax.text(0.25, 4.2, 'mmap 路径 —— 用户缓冲直接映射 page cache，1 次拷贝',
            fontsize=11, fontweight='bold', color='#2e7d32')
    flow_row(ax,
             ['源文件', 'page cache\n(通过 mmap 直接映射)', '内核\n(一次大 write)',
              '目标文件'],
             copy_gaps=[2], main_color='#c8e6c9', y=2.0)
    ax.text(14.9, 3.0, '1 次拷贝 / 2 次系统调用', ha='right', fontsize=9.5,
            color='#2e7d32', fontweight='bold')

    ax.text(0.25, 0.35,
            '传统路径里"内核→用户"这次拷贝最贵（要逐字节 memcpy 到用户地址空间）；'
            'mmap 让用户直接读 page cache，把这趟省掉',
            fontsize=9.5, color='#666')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'data_path.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def viz_perf(results: list[dict]):
    """吞吐与 CPU 占用对比柱状图。"""
    names = [r["path"] for r in results]
    colors = ['#c62828', '#2e7d32']
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.8))

    mib = [r["mibps"] for r in results]
    bars = ax1.bar(names, mib, color=colors, edgecolor='#333', width=0.45)
    for b, v in zip(bars, mib):
        ax1.text(b.get_x() + b.get_width() / 2, v + 8, f'{v:.0f}',
                 ha='center', fontsize=12, fontweight='bold')
    ax1.set_title('吞吐量（越大越好）', fontsize=13, fontweight='bold', pad=12)
    ax1.set_ylabel('吞吐 (MB/s)', fontsize=11)
    ax1.tick_params(axis='x', labelsize=10)
    ax1.set_ylim(0, max(mib) * 1.22)
    for i, r in enumerate(results):
        ax1.text(i, -max(mib) * 0.15, f'{r["copies"]} 拷贝\n'
                                      f'{r["syscalls"]} 系统调用',
                 ha='center', fontsize=9.5, color='#555')

    user = [r["user_pct"] for r in results]
    syst = [r["cpu_pct"] - r["user_pct"] for r in results]
    b1 = ax2.bar(names, user, color='#ef9a9a', edgecolor='#333', width=0.45,
                 label='用户态 CPU')
    b2 = ax2.bar(names, syst, bottom=user, color='#ffcc80',
                 edgecolor='#333', width=0.45, label='系统态 CPU')
    for i, (u, s) in enumerate(zip(user, syst)):
        ax2.text(i, u + s + 0.5, f'{u + s:.0f}%', ha='center', fontsize=12,
                 fontweight='bold')
    ax2.set_title('CPU 占用（越小越好，重点看用户态）', fontsize=13,
                  fontweight='bold', pad=12)
    ax2.set_ylabel('CPU 占用 (%)', fontsize=11)
    ax2.tick_params(axis='x', labelsize=10)
    ax2.legend(fontsize=9)
    ax2.text(0.01, -0.13, '用户态 CPU 几乎全来自逐字节拷贝；mmap 把它压到接近 0',
             transform=ax2.transAxes, fontsize=9.5, color='#333')

    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'perf_compare.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    make_test_file()
    results = run_all()
    viz_path()
    viz_perf(results)
