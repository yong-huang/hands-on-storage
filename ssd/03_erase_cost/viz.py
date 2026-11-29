"""
擦除先行的代价 · 独立可视化 — 策略对比与垃圾堆积曲线

产出（output/）:
- erase_cost.png  三种更新策略的数据保全对比 + 陈旧页随写入量的堆积曲线

用法: python3 viz.py   （或 ./erase_cost.sh observe）
"""

import os
import random

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from erase_cost import (RawNand, LogFTL, EraseBeforeWriteError,
                        run_demo, PAGE_SIZE, PAGES_PER_BLOCK, NUM_LBA)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle('擦除先行的代价 — 更新策略对比与垃圾堆积', fontsize=15,
                 fontweight=600)

    # 左图：三种"更新 1 页"策略的数据保全对比
    # 策略 1：直接覆写 → 被拒，目标页仍是旧版（0 页成功更新）
    # 策略 2：整块擦除再重写 → 1 页更新成功，但同块 63 页全毁（写前 4 页场景损失 3 邻页）
    # 策略 3：异地更新 → 1 页更新成功，邻居全须全尾
    labels = ['直接覆写\n（被约束拒绝）', '整块擦除重写\n（邻居陪葬）', '异地更新\n（FTL 映射）']
    updated = [0, 1, 1]          # 成功更新的页数
    destroyed = [0, 3, 0]        # 被毁掉的邻页数（演示场景：块内 4 页）
    x = range(3)
    b1 = ax1.bar(x, updated, width=0.5, color='#2e7d32', label='成功更新的页')
    b2 = ax1.bar(x, destroyed, width=0.5, bottom=updated, color='#c62828',
                 label='被毁掉的邻页')
    totals = [a + b for a, b in zip(updated, destroyed)]
    for xi, t in zip(x, totals):
        ax1.text(xi, t + 0.08, f'保全 {updated[xi]}/4', ha='center',
                 fontsize=10, fontweight=600)
    ax1.set_title('更新 1 页的三种策略：数据保全对比', fontsize=11,
                  fontweight=600)
    ax1.set_xticks(list(x), labels, fontsize=9)
    ax1.set_ylim(0, 4.6)
    ax1.set_ylabel('页数', fontsize=9)
    ax1.legend(fontsize=9)
    ax1.grid(axis='y', alpha=0.3)
    ax1.text(0.03, 0.96, '只有异地更新能既更新又保全\n——它的代价在右图',
             transform=ax1.transAxes, ha='left', va='top', fontsize=9,
             color='#555')

    # 右图：陈旧页随写入量堆积（垃圾堆积曲线）
    nand = RawNand()
    ftl = LogFTL(nand)
    rng = random.Random(42)
    xs, stales = [], []
    for i in range(1000):
        lba = rng.randrange(NUM_LBA)
        ftl.write(lba, f"LBA{lba:02d} 第 {i + 1} 次写入".encode())
        if (i + 1) % 20 == 0:
            xs.append(i + 1)
            stales.append(len(ftl.stale))
    ax2.plot(xs, stales, color='#ef6c00', linewidth=2.2)
    ax2.axhline(len(ftl.stale), color='#c62828', linestyle='--', linewidth=1.2)
    ax2.text(20, len(ftl.stale) + 28, f'终态 {len(ftl.stale)} 页（垃圾）',
             color='#c62828', fontsize=10, va='bottom')
    ax2.axhline(NUM_LBA, color='#2e7d32', linestyle='--', linewidth=1.2)
    ax2.text(620, NUM_LBA + 22, f'有效页恒为 {NUM_LBA}',
             color='#2e7d32', fontsize=10, va='bottom')
    ax2.set_title('1000 次随机写：陈旧页堆积曲线', fontsize=11, fontweight=600)
    ax2.set_xlabel('写入次数', fontsize=9)
    ax2.set_ylabel('陈旧页数', fontsize=9)
    ax2.set_xlim(0, 1180)
    ax2.grid(alpha=0.3)
    ax2.text(0.42, 0.16, '写得多≠占得多：有效页恒为 32，其余全是垃圾\n不回收，下一次擦除就要拖着近千页搬家',
             transform=ax2.transAxes, fontsize=9, color='#555')

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(OUT_DIR, 'erase_cost.png')
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


if __name__ == '__main__':
    run_demo(verbose=False)   # 保持与 apply 同源
    out = generate_visualization()
    print(f"图已写入: {out}")
