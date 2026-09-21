"""
压缩块打包 · 独立可视化 — 复用演示剧本的打包状态出图

产出（output/）:
- packing_layout.png   打包布局：220 块压进 7 个 32KB 物理卷
- index_structure.png  索引表 + 单卷结构（索引区/槽位/空闲）

用法: python3 viz.py   （或 ./packing.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from packing import run_demo, make_block, BLOCK_SIZE, PHYSICAL_SIZE, SLOT_META

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

TYPE_COLORS = {0: '#2ecc71', 1: '#3498db', 2: '#e74c3c'}
TYPE_NAMES = {0: '文本(可压缩)', 1: 'JSON日志(中)', 2: '随机(不可压缩)'}


def _slot_type(blk_id):
    return 0 if blk_id % 5 < 3 else (1 if blk_id % 5 == 3 else 2)


def generate_layout_viz(packer, ratio):
    fig, ax = plt.subplots(figsize=(15, max(5, len(packer.containers) * 0.9 + 2)))
    nc = len(packer.containers)

    for ci, c in enumerate(packer.containers):
        slots = c['slots']
        payload = len(c['data'])
        # 索引区（头部，示意元数据）
        ax.broken_barh([(0, SLOT_META * len(slots))], (ci, 0.82),
                       facecolors='#95a5a6', edgecolor='white')
        # 数据槽位
        for blk_id, off, sz in slots:
            ax.broken_barh([(off, sz)], (ci, 0.82),
                           facecolors=TYPE_COLORS[_slot_type(blk_id)],
                           edgecolor='white')
            if sz >= 120:
                ax.text(off + sz / 2, ci + 0.41, str(blk_id), ha='center',
                        va='center', fontsize=6, color='white')
            else:
                ax.text(off + sz + 6, ci + 0.41, str(blk_id), ha='left',
                        va='center', fontsize=6, color='#333')
        # 剩余空闲
        free = PHYSICAL_SIZE - payload
        if free > 0:
            ax.broken_barh([(payload, free)], (ci, 0.82),
                           facecolors='#ecf0f1', edgecolor='#bdc3c7', hatch='//')

    ax.set_xlim(0, PHYSICAL_SIZE)
    ax.set_ylim(-0.6, nc + 0.2)
    ax.set_yticks(range(nc))
    ax.set_yticklabels([f'卷 #{ci}' for ci in range(nc)])
    ax.set_xticks(np.arange(0, PHYSICAL_SIZE + 1, 2048))
    ax.set_xticklabels([f'{x // 1024}K' for x in np.arange(0, PHYSICAL_SIZE + 1, 2048)])
    ax.set_xlabel('物理卷内偏移 (KB)')
    ax.set_ylabel('物理卷')
    ax.set_title(f'① 打包布局（{nc} 卷 × {PHYSICAL_SIZE // 1024}KB，'
                 f'压缩率 {ratio:.2f}x）', fontsize=13, fontweight='bold')

    ax.legend(handles=[Patch(facecolor='#95a5a6', label='索引区(元数据)'),
                       Patch(facecolor='#2ecc71', label='文本'),
                       Patch(facecolor='#3498db', label='JSON 日志'),
                       Patch(facecolor='#e74c3c', label='随机'),
                       Patch(facecolor='#ecf0f1', hatch='//',
                             label='空闲')],
              loc='lower right', fontsize=9, ncol=5)
    ax.grid(axis='x', alpha=0.25, ls='--')
    fig.tight_layout()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'packing_layout.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_index_viz(packer):
    fig = plt.figure(figsize=(15, 7))
    gs = fig.add_gridspec(1, 2, width_ratios=[1, 1.1], wspace=0.25)

    # 左：索引表（抽样展示前 12 个逻辑块 → 卷/偏移/长度）
    ax = fig.add_subplot(gs[0])
    ax.axis('off')
    sample = sorted(packer.index.items())[:12]
    rows = [[i, blk, cidx, off, sz,
             f"{sz / BLOCK_SIZE * 100:.0f}%"]
            for i, (blk, (cidx, off, sz)) in enumerate(sample)]
    cols = ['#', '逻辑块ID', '物理卷', '偏移(B)', '长度(B)', '占4KB']
    tbl = ax.table(cellText=rows, colLabels=cols, loc='upper center',
                   colWidths=[0.06, 0.16, 0.13, 0.16, 0.14, 0.13])
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9)
    tbl.scale(1, 1.5)
    ax.text(0.0, -0.02, '（共 %d 条索引，此处抽样 12 条）' % len(packer.index),
            transform=ax.transAxes, fontsize=8, color='#888')
    ax.set_title('② 逻辑块 → 物理卷索引表', fontsize=13, fontweight='bold')

    # 右：单个物理卷 + 索引字段示意
    ax = fig.add_subplot(gs[1])
    c = packer.containers[0]
    slots = sorted(c['slots'], key=lambda s: s[1])
    payload = len(c['data'])

    ax.broken_barh([(0, SLOT_META * len(slots))], (0, 0.8),
                   facecolors='#95a5a6', edgecolor='white')
    ax.text(SLOT_META * len(slots) / 2, 0.4, '索引区\n(每个槽 8B)',
            ha='center', va='center', fontsize=8, color='white')
    for blk_id, off, sz in slots[:8]:
        ax.broken_barh([(off, sz)], (0, 0.8), facecolors=TYPE_COLORS[_slot_type(blk_id)],
                       edgecolor='white')
        ax.text(off + sz / 2, 0.4, str(blk_id), ha='center', va='center',
                fontsize=7, color='white')
    free = PHYSICAL_SIZE - payload
    if free > 0:
        ax.broken_barh([(payload, free)], (0, 0.8), facecolors='#ecf0f1',
                       edgecolor='#bdc3c7', hatch='//')
    ax.set_xlim(0, PHYSICAL_SIZE)
    ax.set_ylim(-3.2, 2)
    ax.set_xticks(np.arange(0, PHYSICAL_SIZE + 1, 4096))
    ax.set_xticklabels([f'{x // 1024}K' for x in np.arange(0, PHYSICAL_SIZE + 1, 4096)])
    ax.set_xlabel('卷 #0 内偏移')
    ax.set_yticks([])
    ax.set_title('信号卷 #0 结构（槽 1-8 示意）', fontsize=13, fontweight='bold')
    ax.text(0.01, -0.8,
            f'索引记录字段：\n  blk_id(2B) | offset(4B) | length(2B) = {SLOT_META}B\n'
            f'  卷 #0 共 {len(slots)} 槽，负载 {payload / 1024:.1f}KB，'
            f'空闲 {(PHYSICAL_SIZE - payload) / 1024:.1f}KB',
            transform=ax.transAxes, fontsize=9, va='top',
            bbox=dict(boxstyle='round,pad=0.5', fc='#f4f6f7', ec='#95a5a6'))

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'index_structure.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    packer = run_demo(verbose=False)
    # 统计数字从 packer 状态重算（与 run_demo 的报告口径一致）
    n_blocks = len(packer.index)
    raw_total = sum(len(make_block(i)) for i in range(n_blocks))
    payload_total = sum(len(c['data']) for c in packer.containers)
    ratio = raw_total / payload_total
    generate_layout_viz(packer, ratio)
    generate_index_viz(packer)
