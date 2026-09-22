"""
纠删码（EC）· 独立可视化 — 复用演示剧本的编码状态出图

产出（output/）:
- stripe_layout.png   K+M 条带布局：数据块/校验块分色
- recovery_path.png   某次丢失组合的恢复路径：幸存片 -> 消元 -> 还原片

用法: python3 viz.py   （或 ./erasure_code.sh observe）
"""

import hashlib
import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle

from erasure_code import K, M, BLOCK_SIZE, run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

D_COLOR, P_COLOR = '#3b6fb6', '#f59a23'


def sha16(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:8]


def generate_stripe(state):
    """K+M 条带布局：数据块/校验块分色。"""
    fig, ax = plt.subplots(figsize=(13, 5.2))
    ax.axis('off')
    ax.set_xlim(0, 100)
    ax.set_ylim(-4, 46)

    ax.text(50, 43, f'EC({K},{M}) 条带布局：{K} 数据块 + {M} 校验块 = '
                    f'{K + M} 片（256B 数据 -> 384B 分片，冗余 50%）',
            ha='center', fontsize=13, fontweight='bold')

    for i, s in enumerate(state.shards):
        x = 3 + i * 16
        color = D_COLOR if i < K else P_COLOR
        ax.add_patch(Rectangle((x, 20), 13.2, 16, fc=color, ec='#333', lw=1.2,
                               alpha=0.92))
        kind = '数据块' if i < K else '校验块'
        tag = f'D{i}' if i < K else f'P{i - K}'
        ax.text(x + 6.6, 33.2, f'{tag} · {kind}', ha='center', color='white',
                fontsize=10.5, fontweight='bold')
        ax.text(x + 6.6, 28.6, f'{BLOCK_SIZE}B', ha='center', color='white',
                fontsize=9)
        ax.text(x + 6.6, 24.6, f'sha16 {sha16(s)}', ha='center', color='white',
                fontsize=7.2)
        ax.text(x + 6.6, 16.5, f'分片{i}', ha='center', fontsize=9, color='#333')
        head = s[:10].decode('latin1').replace('\x00', '·')
        ax.text(x + 6.6, 12.8, repr(head), ha='center', fontsize=6.4,
                color='#666')

    # 原始数据入口
    ax.add_patch(Rectangle((30, 0), 40, 6, fc='#2c3e50', ec='#333', lw=1.2))
    ax.text(50, 3, f'原始数据 {K * BLOCK_SIZE}B（4 × 64B）',
            ha='center', va='center', color='white', fontsize=10.5)
    for i in range(K):
        ax.add_patch(FancyArrowPatch((50, 6), (3 + i * 16 + 6.6, 19.4),
                                     arrowstyle='-|>', mutation_scale=12,
                                     color='#888', lw=1.1,
                                     connectionstyle='arc3,rad=0.12'))
    for i in (4, 5):
        ax.add_patch(FancyArrowPatch((50, 6), (3 + i * 16 + 6.6, 19.4),
                                     arrowstyle='-|>', mutation_scale=12,
                                     color='#b8860b', lw=1.1, ls='--',
                                     connectionstyle='arc3,rad=0.22'))
    ax.text(86.5, 12.5, 'GF(2^8) 矩阵乘\n算出校验块', ha='center', fontsize=8.5,
            color='#b8860b')
    ax.text(50, -3, '校验块 P_j = XOR_i( C[j][i] × D_i )，Cauchy 矩阵'
                    '（本原多项式 0x11D）',
            ha='center', fontsize=9.5, color='#555')
    fig.subplots_adjust(left=0.01, right=0.99, top=0.97, bottom=0.05)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'stripe_layout.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_recovery(state):
    """恢复路径：幸存 4 片 -> 高斯消元 -> 还原丢失片。"""
    lost = state.sample_lost
    survivors = [i for i in range(K + M) if i not in lost]
    fig, ax = plt.subplots(figsize=(13, 6.4))
    ax.axis('off')
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 58)
    ax.text(50, 55, f'一次恢复的完整路径：丢 {lost} 片 -> 幸存 {survivors} '
                    f'-> GF 高斯消元 -> 还原',
            ha='center', fontsize=13, fontweight='bold')

    def shard_box(i, x, y, mode):
        color = D_COLOR if i < K else P_COLOR
        tag = f'D{i}' if i < K else f'P{i - K}'
        if mode == 'lost':
            ax.add_patch(Rectangle((x, y), 11, 8, fc='#e6e6e6', ec='#c0392b',
                                   lw=1.6, ls='--'))
            ax.text(x + 5.5, y + 4, f'{tag}\n已丢失', ha='center', va='center',
                    color='#c0392b', fontsize=8.5)
        else:
            ax.add_patch(Rectangle((x, y), 11, 8, fc=color, ec='#333',
                                   lw=1.1, alpha=0.92))
            ax.text(x + 5.5, y + 4, f'{tag}\n{sha16(state.shards[i])}',
                    ha='center', va='center', color='white', fontsize=8)

    ax.text(9, 46, '① 6 片分布存储', ha='center', fontsize=11,
            fontweight='bold', color='#333')
    for i in range(K + M):
        shard_box(i, 3.5 + (i % 3) * 12.5, 33 - (i // 3) * 11,
                  'lost' if i in lost else 'ok')

    ax.text(38, 46, '② 幸存 4 片 = 4 个方程', ha='center', fontsize=11,
            fontweight='bold', color='#333')
    for j, i in enumerate(survivors):
        shard_box(i, 31 + (j % 2) * 12.5, 38 - (j // 2) * 11, 'ok')
    ax.text(43.5, 23.5, '幸存片的编码矩阵行\n组成可逆 4×4（Cauchy 保证）',
            ha='center', fontsize=8.5, color='#555')

    ax.add_patch(FancyArrowPatch((30, 27), (56, 27), arrowstyle='-|>',
                                 mutation_scale=20, color='#c0392b', lw=2))
    ax.text(43, 30.2, '高斯消元', ha='center', fontsize=10.5,
            color='#c0392b', fontweight='bold')

    ax.text(80, 46, '③ 还原丢失片', ha='center', fontsize=11,
            fontweight='bold', color='#1e8449')
    for j, i in enumerate(sorted(lost)):
        ax.add_patch(Rectangle((70, 34 - j * 12), 11, 8, fc='#2ecc71',
                               ec='#333', lw=1.2))
        tag = f'D{i}' if i < K else f'P{i - K}'
        match = state.rebuilt[i] == state.shards[i]
        ax.text(75.5, 38 - j * 12, f'{tag} 已还原\n一致={match}',
                ha='center', va='center', color='white', fontsize=8)
    ax.add_patch(FancyArrowPatch((56, 27), (69, 27), arrowstyle='-|>',
                                 mutation_scale=20, color='#1e8449', lw=2))
    ax.text(62.5, 30.2, '重编码', ha='center', fontsize=10, color='#1e8449')

    ax.text(50, 3, f'丢失 {len(lost)} 片只需读 {len(survivors)} 幸存片；'
                   f'丢 3 片则无解（幸存 < k=4）—— C(6,2)=15 种组合'
                   f'已逐一验证 {state.combos_ok}/15',
            ha='center', fontsize=9.5, color='#555')
    fig.subplots_adjust(left=0.01, right=0.99, top=0.97, bottom=0.02)
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'recovery_path.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    state = run_demo(verbose=False)
    generate_stripe(state)
    generate_recovery(state)
