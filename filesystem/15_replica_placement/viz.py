"""viz.py —— 15_replica_placement 独立可视化：机架感知放置与补齐"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import replica_placement as rp

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def draw_cluster(ax, cluster, title, dead_rack=None):
    racks = {"rack-a": 1.8, "rack-b": 6.0, "rack-c": 10.2}
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 10)
    ax.axis("off")
    for rack, x in racks.items():
        dead = rack == dead_rack
        ax.add_patch(plt.Rectangle((x - 1.35, 3.2), 2.7, 4.6,
                                   fc="#f8f9fa" if not dead else "#fff0f0",
                                   ec="#e03131" if dead else "#adb5bd",
                                   lw=1.6, linestyle="--" if dead else "-"))
        ax.text(x, 8.15, rack + (" (DEAD)" if dead else ""),
                ha="center", fontsize=9.5,
                color="#e03131" if dead else "#495057")
        for i, (name, node) in enumerate(
                sorted(n for n in cluster.nodes.items()
                       if n[1].rack == rack)):
            alive = node.alive
            y = 6.7 - i * 1.7
            ax.text(x, y, name, ha="center", va="center", fontsize=8,
                    bbox=dict(boxstyle="round,pad=0.42",
                              fc="#d3f9d8" if alive else "#ffc9c9",
                              ec="#495057", lw=0.8))
    ax.set_title(title, fontsize=11)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    cluster = rp.Cluster({"rack-a": ["dn-a1", "dn-a2"],
                          "rack-b": ["dn-b1", "dn-b2"],
                          "rack-c": ["dn-c1", "dn-c2"]})
    placed = cluster.place("bigfile.bin", writer_rack="rack-a")
    draw_cluster(axes[0], cluster, "place: 1 on writer rack + 2 on remote rack")
    ax = axes[0]
    xs = {"dn-a1": (1.8, 6.7), "dn-a2": (1.8, 5.0),
          "dn-b1": (6.0, 6.7), "dn-b2": (6.0, 5.0),
          "dn-c1": (10.2, 6.7), "dn-c2": (10.2, 5.0)}
    ax.annotate("writer rack-a", xy=(1.8, 3.5), fontsize=8,
                ha="center", color="#1971c2")
    for n in sorted(placed):
        x, y = xs[n]
        ax.scatter([x + 0.95], [y], s=110, c="#ffd43b",
                   edgecolors="#e8590c", zorder=5, marker="s")
    ax.text(6, 0.8, "yellow squares = 3 replicas of bigfile.bin",
            ha="center", fontsize=9, color="#57606a")

    for n in ("dn-a1", "dn-a2"):
        cluster.kill_node(n)
    cluster.heal()
    draw_cluster(axes[1], cluster, "rack-a dies: heal replicates from survivors",
                 dead_rack="rack-a")
    ax = axes[1]
    for n in sorted(cluster.replicas["bigfile.bin"]):
        x, y = xs[n]
        ax.scatter([x + 0.95], [y], s=110, c="#ffd43b",
                   edgecolors="#e8590c", zorder=5, marker="s")
    ax.text(6, 0.8, "after heal: 3 replicas again, on live nodes only",
            ha="center", fontsize=9, color="#57606a")

    out = os.path.join(OUT_DIR, "viz_placement.png")
    fig.suptitle("rack-aware replica placement (HDFS policy)",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
