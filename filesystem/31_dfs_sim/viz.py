"""viz.py —— 31_dfs_sim 独立可视化：集群拓扑与副本分布"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import dfs_sim as ds

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    cluster = ds.DFSCluster({"rack-a": ["n0", "n1"], "rack-b": ["n2", "n3"],
                             "rack-c": ["n4"]})
    cluster.elect()
    for i in range(200):
        cluster.write(f"file-{i:03d}.dat", f"payload-{i}")
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))

    # --- 左图：拓扑与主节点 ---
    ax = axes[0]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    racks = {"rack-a": 2.2, "rack-b": 6.0, "rack-c": 9.8}
    for rack, x in racks.items():
        ax.add_patch(plt.Rectangle((x - 1.5, 3.4), 3.0, 4.6,
                                   fc="#f8f9fa", ec="#adb5bd", lw=1.5))
        ax.text(x, 8.4, rack, ha="center", fontsize=10, color="#495057")
    pos = {"n0": (2.2, 6.6), "n1": (2.2, 4.6), "n2": (6.0, 6.6),
           "n3": (6.0, 4.6), "n4": (9.8, 5.6)}
    for name, (x, y) in pos.items():
        primary = name == cluster.primary
        ax.text(x, y, name + ("\nPRIMARY" if primary else ""),
                ha="center", va="center", fontsize=8.5,
                bbox=dict(boxstyle="round,pad=0.45",
                          fc="#ffd8a8" if primary else "#d3f9d8",
                          ec="#e8590c" if primary else "#495057",
                          lw=1.6 if primary else 0.8))
    ax.annotate("", xy=(2.2, 8.9), xytext=(2.2, 8.0),
                arrowprops=dict(arrowstyle="->", color="#e8590c", lw=1.4))
    ax.text(2.2, 9.3, "epoch=1 leader", ha="center", fontsize=8.5,
            color="#e8590c")
    ax.set_title("cluster topology: 3 racks, 5 nodes", fontsize=11)

    # --- 右图：每节点承载的文件副本数 ---
    ax = axes[1]
    counts = {n: sum(1 for ns in cluster.namespace.values() if n in ns)
              for n in cluster.nodes}
    colors = ["#ffd8a8" if n == cluster.primary else "#a5d8ff"
              for n in counts]
    ax.bar(counts.keys(), counts.values(), color=colors,
           edgecolor="#495057")
    ideal = 200 * 3 / 5
    ax.axhline(ideal, color="#e03131", lw=1.2, linestyle="--")
    ax.text(4.1, ideal + 3, f"ideal {ideal:.0f}", color="#e03131",
            fontsize=8, ha="right")
    ax.set_ylabel("file replicas hosted (of 200 files x3)")
    ax.set_title("placement load per node (hash + rack constraint)",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_cluster.png")
    fig.suptitle("final assembly: namespace + hashing + placement + "
                 "leader election", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
