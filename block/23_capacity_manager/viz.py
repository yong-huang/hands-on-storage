"""
容量告警与自动扩展 · 独立可视化 — 复用演示剧本的监控状态出图

产出（output/）:
- usage_trend.png     使用率趋势：两条水位线 + 告警/扩容标记
- alert_timeline.png  告警事件时间线：WARN / CRITICAL / GROW 分色

用法: python3 viz.py   （或 ./capacity_manager.sh observe）
"""

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from capacity_manager import run_demo, WARN, CRITICAL

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def generate_visualization(mgr):
    """图 1：使用率趋势（曲线 + 两条水位线 + 告警/扩容标记）。"""
    hist = mgr.history
    periods = [s.period for s in hist]
    usage = [s.usage * 100 for s in hist]          # 采样口径（越线判定值）

    fig, ax = plt.subplots(figsize=(13, 6))
    fig.subplots_adjust(left=0.08, right=0.97, top=0.88, bottom=0.13)
    ax.plot(periods, usage, '-o', color='#3b6fb6', lw=2, ms=5,
            label='采样使用率（越线判定口径）', zorder=3)
    ax.axhline(WARN * 100, color='#f39c12', ls='--', lw=1.6,
               label=f'WARN 水位线 {WARN:.0%}')
    ax.axhline(CRITICAL * 100, color='#c0392b', ls='--', lw=1.6,
               label=f'CRITICAL 水位线 {CRITICAL:.0%}')
    ax.axhspan(CRITICAL * 100, 100, color='#c0392b', alpha=0.06)

    for e in mgr.events:
        y = e.usage * 100
        if e.level == 'WARN':
            ax.plot(e.period, y, '^', color='#f39c12', ms=12, zorder=4)
            ax.annotate(f'WARN {y:.0f}%', (e.period, y), textcoords='offset points',
                        xytext=(-10, 12), color='#b9770e', fontsize=10, fontweight='bold')
        else:
            ax.plot(e.period, y, 'X', color='#c0392b', ms=11, zorder=4)
            ax.annotate(f'CRITICAL {y:.1f}%', (e.period, y), textcoords='offset points',
                        xytext=(-34, 10), color='#c0392b', fontsize=10, fontweight='bold')

    # 扩容瞬间：使用率被稀释回落（绿箭头从采样值降到期末值）
    for g in mgr.grows:
        y0 = mgr.history[g.period - 1].usage * 100
        y1 = g.usage_after * 100
        ax.annotate('', (g.period, y1), (g.period, y0),
                    arrowprops=dict(arrowstyle='-|>', color='#1e8449', lw=2.2))
        ax.text(g.period + 0.15, (y0 + y1) / 2,
                f'扩容 +{g.added_blocks} 块\n{y0:.0f}% -> {y1:.0f}%',
                color='#1e8449', fontsize=10, va='center')

    ax.set_xticks(periods)
    ax.set_ylim(0, 100)
    ax.set_xlabel('逻辑周期', fontsize=10)
    ax.set_ylabel('池使用率 (%)', fontsize=10)
    ax.set_title('容量水位监控 — 使用率趋势与自动扩容稀释', fontsize=14, fontweight='bold')
    ax.grid(alpha=0.3)
    ax.legend(loc='lower right', fontsize=10)
    fig.text(0.5, 0.03,
             '边沿触发：从线下穿到线上才告警一次 · CRITICAL 后自动扩容 +20% 把使用率稀释回 85% 以下',
             ha='center', fontsize=10, color='#444')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'usage_trend.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


def generate_alert_timeline(mgr):
    """图 2：告警事件时间线（WARN / CRITICAL / GROW 分色三条泳道）。"""
    fig, ax = plt.subplots(figsize=(12, 4.6))
    fig.subplots_adjust(left=0.06, right=0.97, top=0.86, bottom=0.22)
    lanes = [('WARN', 2, '#f39c12'), ('CRITICAL', 1, '#c0392b'),
             ('GROW（扩容）', 0, '#1e8449')]
    for label, y, color in lanes:
        ax.axhline(y, color=color, alpha=0.25, lw=6)
        ax.text(0.2, y + 0.17, label, color=color, fontsize=12, fontweight='bold')

    for e in mgr.events:
        y = 2 if e.level == 'WARN' else 1
        ax.plot(e.period, y, 'o' if y == 2 else 'X',
                color='#f39c12' if y == 2 else '#c0392b', ms=13, zorder=4)
        ax.annotate(f'p{e.period} {e.usage:.1%}', (e.period, y),
                    textcoords='offset points', xytext=(0, -32),
                    ha='center', fontsize=10)
    for g in mgr.grows:
        ax.plot(g.period, 0, '^', color='#1e8449', ms=13, zorder=4)
        ax.annotate(f'p{g.period} +{g.added_blocks} 块 / {g.cost:.0f} 单位',
                    (g.period, 0), textcoords='offset points', xytext=(0, -32),
                    ha='center', fontsize=10, color='#1e8449')

    ax.set_xlim(0, 13.6)
    ax.set_ylim(-1.05, 2.75)
    ax.set_xticks([s.period for s in mgr.history])
    ax.set_yticks([])
    ax.set_xlabel('逻辑周期', fontsize=10)
    ax.set_title(f'告警事件时间线：{len(mgr.events)} 次告警 / {len(mgr.grows)} 次扩容',
                 fontsize=13, fontweight='bold')
    ax.grid(alpha=0.25, axis='x')

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, 'alert_timeline.png')
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    mgr = run_demo(verbose=False)
    generate_visualization(mgr)
    generate_alert_timeline(mgr)
