"""viz.py —— 27_dashboard 独立可视化：四联屏仪表板"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import dashboard as db

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    sim = db.ClusterSim().run()
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 7.5))

    # 1) 节点状态热力图
    ax = axes[0][0]
    names = sorted(sim.node_status)
    mat = [sim.node_status[n] for n in names]
    im = ax.imshow(mat, aspect="auto", cmap="RdYlGn_r", vmin=0, vmax=2,
                   interpolation="nearest")
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels(names, fontsize=8)
    ax.set_xlabel("sample tick")
    ax.set_title("node status heatmap (0 ok / 1 suspect / 2 down)",
                 fontsize=10)

    # 2) 容量利用率
    ax = axes[0][1]
    items = sorted(sim.usage.items())
    colors = ["#ffa8a8" if u > 0.9 else "#8ce99a" for _, u in items]
    ax.bar([n for n, _ in items], [u * 100 for _, u in items],
           color=colors, edgecolor="#495057")
    ax.axhline(90, color="#e03131", lw=1.2, linestyle="--")
    ax.text(0.02, 91, "alert 90%", color="#e03131", fontsize=8)
    ax.set_ylabel("usage %")
    ax.set_title("capacity per node", fontsize=10)

    # 3) QPS 时间线
    ax = axes[1][0]
    ax.plot(sim.qps, color="#1971c2", lw=1.4)
    ax.fill_between(range(len(sim.qps)), sim.qps, alpha=0.15,
                    color="#1971c2")
    ax.axvline(38, color="#e03131", lw=1.1, linestyle="--")
    ax.text(39, max(sim.qps) * 0.95, "node-5 down\n(-15% qps)",
            fontsize=8, color="#e03131")
    ax.set_ylabel("qps")
    ax.set_xlabel("tick")
    ax.set_title("throughput over time", fontsize=10)

    # 4) 延迟分布
    ax = axes[1][1]
    ax.hist(sim.latencies, bins=60, color="#a5d8ff",
            edgecolor="#495057", lw=0.4)
    p50 = db.percentile(sim.latencies, 0.5)
    p99 = db.percentile(sim.latencies, 0.99)
    ax.axvline(p50, color="#2f9e44", lw=1.5)
    ax.axvline(p99, color="#e03131", lw=1.5)
    ax.text(p50, ax.get_ylim()[1] * 0.92, f"P50 {p50:.0f}ms", fontsize=8,
            ha="right", color="#2f9e44")
    ax.text(p99, ax.get_ylim()[1] * 0.92, f"P99 {p99:.0f}ms", fontsize=8,
            color="#e03131")
    ax.set_xlabel("latency (ms)")
    ax.set_ylabel("count")
    ax.set_title("latency distribution: the tail is the story", fontsize=10)

    fig.suptitle("storage dashboard: status / capacity / throughput / "
                 "latency", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out = os.path.join(OUT_DIR, "viz_dashboard.png")
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
