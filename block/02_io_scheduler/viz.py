"""
I/O 调度模拟 · 独立可视化 — 复用三种调度器的演示结果出图

产出（output/）:
- io_scheduler_latency.png   延迟分布箱线图 + 平均延迟/吞吐量对比
- io_scheduler_timeline.png  三种调度器的请求处理时序（甘特图）

用法: python3 viz.py   （或 ./io_scheduler.sh observe）
"""

import os
from typing import Dict, List

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from io_scheduler import IORequest, run_demo, Direction

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, 'output')

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB',
                                   'Arial Unicode MS', 'Heiti SC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False


def visualize_latency_comparison(results: Dict[str, List[IORequest]],
                                  filename: str = "io_scheduler_latency.png"):
    """绘制不同调度算法的延迟对比"""
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8))

    # 图 1: 延迟分布箱线图
    data = []
    labels = []
    for name, completed in results.items():
        latencies = [r.latency for r in completed]
        data.append(latencies)
        labels.append(name)

    bp = ax1.boxplot(data, tick_labels=labels, patch_artist=True,
                     boxprops=dict(facecolor="#4C72B0", alpha=0.7),
                     medianprops=dict(color="red", linewidth=2))
    ax1.set_ylabel("延迟 (ms)", fontsize=11)
    ax1.set_title("I/O 延迟分布对比", fontsize=13)
    ax1.grid(True, alpha=0.3, axis="y")

    # 图 2: 平均延迟和吞吐量柱状图
    names = list(results.keys())
    avg_latencies = []
    throughputs = []
    for name, completed in results.items():
        avg_lat = np.mean([r.latency for r in completed])
        avg_latencies.append(avg_lat)
        # 吞吐量 = 请求数 / 总时间
        total_time = max(r.end_time for r in completed)
        throughput = len(completed) / total_time * 1000  # req/s
        throughputs.append(throughput)

    x = np.arange(len(names))
    width = 0.35

    bars1 = ax2.bar(x - width/2, avg_latencies, width, label="平均延迟 (ms)",
                    color="#C44E52", alpha=0.8)
    ax2_twin = ax2.twinx()
    bars2 = ax2_twin.bar(x + width/2, throughputs, width, label="吞吐量 (req/s)",
                         color="#55A868", alpha=0.8)

    ax2.set_xlabel("调度算法", fontsize=11)
    ax2.set_ylabel("平均延迟 (ms)", fontsize=11, color="#C44E52")
    ax2_twin.set_ylabel("吞吐量 (req/s)", fontsize=11, color="#55A868")
    ax2.set_xticks(x)
    ax2.set_xticklabels(names, fontsize=10)
    ax2.set_title("平均延迟与吞吐量对比", fontsize=13)

    # 合并图例
    lines1, labels1 = ax2.get_legend_handles_labels()
    lines2, labels2 = ax2_twin.get_legend_handles_labels()
    ax2.legend(lines1 + lines2, labels1 + labels2, loc="upper right")

    plt.tight_layout()
    path = os.path.join(OUT_DIR, filename)
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  已生成 {path}")


def visualize_timeline(results: Dict[str, List[IORequest]],
                       filename: str = "io_scheduler_timeline.png"):
    """绘制请求处理时序图（甘特图）"""
    fig, axes = plt.subplots(len(results), 1, figsize=(14, 2.5 * len(results)),
                             squeeze=False)

    for idx, (name, completed) in enumerate(results.items()):
        ax = axes[idx][0]
        sorted_reqs = sorted(completed, key=lambda r: r.start_time)

        for req in sorted_reqs:
            color = "#4C72B0" if req.direction == Direction.READ else "#DD8452"
            ax.barh(0, req.end_time - req.start_time, left=req.start_time,
                    height=0.6, color=color, alpha=0.7, edgecolor="#333")

        ax.set_xlim(0, max(r.end_time for r in completed) * 1.05)
        ax.set_ylim(-0.5, 0.5)
        ax.set_yticks([])
        ax.set_title(f"{name} 调度器 - 请求处理时序", fontsize=11, loc="left")
        ax.set_xlabel("时间 (ms)", fontsize=9)

    # 图例
    read_patch = plt.Rectangle((0, 0), 1, 1, facecolor="#4C72B0", label="读请求")
    write_patch = plt.Rectangle((0, 0), 1, 1, facecolor="#DD8452", label="写请求")
    fig.legend(handles=[read_patch, write_patch], ncol=2, fontsize=10,
               loc="lower center", bbox_to_anchor=(0.5, -0.02))

    fig.suptitle("I/O 调度器请求处理时序对比", fontsize=14, y=1.01)
    plt.tight_layout()
    path = os.path.join(OUT_DIR, filename)
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  已生成 {path}")


if __name__ == "__main__":
    results = run_demo(verbose=False)
    visualize_latency_comparison(results)
    visualize_timeline(results)
