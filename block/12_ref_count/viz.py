"""
引用计数管理 · 独立可视化 — 复用演示剧本的账本状态出图

产出（output/）:
- ref_curve.png    关键物理块的引用计数阶梯曲线（共享 -> COW -> 归零回收）
- sharing_map.png  LBA -> PBA 共享关系示意（幕一共享 / 幕二分离）

用法: python3 viz.py   （或 ./ref_count.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle

from ref_count import run_demo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_ref_curve(vol):
    """图 1：共享明星块（PBA 0/1/2）的引用计数阶梯曲线。"""
    snaps = vol.snapshots                      # 每步后的 {PBA: ref}
    steps = list(range(1, len(snaps) + 1))
    stars = [pba for pba in (0, 1, 2)
             if any(pba in s and s[pba] > 0 for s in snaps)]
    colors = ['#c0392b', '#3b6fb6', '#1e8449']

    fig, ax = plt.subplots(figsize=(13, 6))
    fig.subplots_adjust(left=0.07, right=0.97, top=0.88, bottom=0.14)
    for pba, color in zip(stars, colors):
        ys = [s.get(pba, 0) for s in snaps]
        ax.step([0] + steps, [0] + ys, where='post', lw=2.4, color=color,
                label=f'PBA {pba}（老块，被共享过）', zorder=3)
        for x, y in zip(steps, ys):            # 每步标数值
            if pba == stars[0]:
                ax.annotate(f'{y}', (x, y), textcoords='offset points',
                            xytext=(0, 8), ha='center', fontsize=8.5,
                            color=color)

    # 事件标注：共享 / COW / 回收
    for ev in vol.events:
        if ev.op == 'share':
            ax.annotate('共享 +1', (ev.step, snaps[ev.step - 1][ev.pba]),
                        textcoords='offset points', xytext=(-16, 14),
                        fontsize=8.5, color='#8e44ad')
    for pba in vol.refmgr.reclaimed:           # 回收点：归零那一步
        death = next((ev.step for ev in vol.events
                      if ev.pba_old == pba and ev.op in ('rewrite', 'cow')
                      and ev.note.endswith('已回收')), None)
        if death:
            ax.plot(death, 0, 'X', ms=13, color='#c0392b', zorder=5)
            ax.annotate(f'PBA {pba} 回收', (death, 0),
                        textcoords='offset points', xytext=(6, 10),
                        fontsize=9, color='#c0392b', fontweight='bold')

    # COW 分裂区间底色：重写发生处
    for ev in vol.events:
        if ev.op == 'cow':
            ax.axvspan(ev.step - 0.5, ev.step + 0.5, color='#f59a23', alpha=0.10)

    ax.set_xlim(0, len(steps) + 0.6)
    ax.set_ylim(-0.35, 3.6)
    ax.set_xticks(steps)
    ax.set_yticks([0, 1, 2, 3])
    ax.set_xlabel('操作步（1~6 写入形成共享，7~12 逐个重写）', fontsize=10)
    ax.set_ylabel('引用计数 ref', fontsize=10)
    ax.set_title('引用计数阶梯 — 共享爬升、COW 分裂下行、归零回收', fontsize=14,
                 fontweight='bold')
    ax.grid(alpha=0.3)
    ax.legend(loc='upper right', fontsize=9.5)
    ax.text(0.012, 0.95, '橙色底 = COW 分裂步\n× = ref 归零回收',
            transform=ax.transAxes, fontsize=9, color='#444', va='top',
            bbox=dict(boxstyle='round,pad=0.4', fc='#f7f9fc', ec='#b8c4d4'))
    fig.text(0.5, 0.03,
             'PBA 0：3 个 LBA 共写内容 A 爬到 ref=3，重写者逐个 COW 分裂，3->2->1->0 触发回收',
             ha='center', fontsize=10, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'ref_curve.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def _lba_map_at(vol, step: int) -> dict[int, int]:
    """重放事件序列，还原第 step 步后的 LBA->PBA 映射。"""
    return {ev.lba: ev.pba for ev in vol.events[:step]}


def _draw_map(ax, vol, step: int, title: str):
    """在一个坐标轴上画 LBA 列 -> PBA 列的映射关系。"""
    mapping = _lba_map_at(vol, step)
    refs = vol.snapshots[step - 1]
    pbas = sorted({p for p in mapping.values()} |
                  {p for p, r in refs.items() if p in refs and r > 0} |
                  set(vol.refmgr.reclaimed))
    y_lba = {l: 9 - i * 1.4 for i, l in enumerate(sorted(mapping))}
    y_pba = {p: 9.4 - i * 1.55 for i, p in enumerate(pbas)}

    for l, y in y_lba.items():
        ax.add_patch(Rectangle((-3.1, y - 0.42), 2.0, 0.84, fc='#eaf1f8',
                               ec='#3b6fb6', lw=1.2))
        ax.text(-2.1, y, f'LBA {l}', ha='center', va='center', fontsize=10)
    for p, y in y_pba.items():
        dead = refs.get(p, 0) == 0
        data = vol.store.get(p, b'?')[:1].decode(errors='replace')
        label = f'PBA {p}' + ('' if dead else f'  ref={refs[p]}')
        ax.add_patch(Rectangle((1.1, y - 0.46), 3.4, 0.92,
                               fc='#f2f2f2' if dead else '#fdeee0',
                               ec='#b0b0b0' if dead else '#c0392b',
                               lw=1.2, ls=':' if dead else '-'))
        ax.text(2.8, y, label + (f'（{data}，已回收）' if dead else f'（{data}）'),
                ha='center', va='center', fontsize=9.5,
                color='#888' if dead else '#7b3f00')
    for l, p in mapping.items():
        dead = refs.get(p, 0) == 0
        ax.add_patch(FancyArrowPatch((-1.0, y_lba[l]), (1.1, y_pba[p]),
                                     arrowstyle='-', lw=1.1,
                                     color='#bbb' if dead else '#3b6fb6',
                                     ls=':' if dead else '-', zorder=1))
    ax.set_xlim(-3.6, 5.2)
    ax.set_ylim(min(list(y_pba.values()) + list(y_lba.values())) - 1.1, 10.4)
    ax.axis('off')
    ax.set_title(title, fontsize=12, fontweight='bold')


def generate_sharing_map(vol):
    """图 2：LBA->PBA 共享关系（左：幕一共享；右：幕二分离）。"""
    fig, axes = plt.subplots(1, 2, figsize=(13, 7))
    fig.subplots_adjust(left=0.03, right=0.97, top=0.86, bottom=0.05, wspace=0.10)
    _draw_map(axes[0], vol, step=6,
              title='幕一（步 1-6）：6 个 LBA -> 3 个 PBA，重复内容共享')
    _draw_map(axes[1], vol, step=len(vol.events),
              title='幕二（步 7-12）：逐个重写 -> 各拿各的，老块归零回收')
    fig.suptitle('LBA → PBA 共享关系 — 共享形成与 COW 分裂前后对比',
                 fontsize=14.5, fontweight='bold', y=0.97)
    fig.text(0.5, 0.015,
             '蓝线 = 引用；虚线灰块 = ref=0 已回收（指纹同步摘除）；ref 就是"几个人在用这块"的账',
             ha='center', fontsize=10, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'sharing_map.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    v = run_demo(verbose=False)
    generate_ref_curve(v)
    generate_sharing_map(v)
