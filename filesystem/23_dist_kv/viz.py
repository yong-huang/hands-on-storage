"""viz.py —— 23_dist_kv 独立可视化：路由与分片分布"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from dist_kv import Client

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))
    ports = {"node-0": 7301, "node-1": 7302, "node-2": 7303}
    client = Client(ports)
    keys = [f"user:{i}" for i in range(300)]

    # --- 左图：key 空间的分片分布 ---
    ax = axes[0]
    owners = [client.owner(k) for k in keys]
    counts = {n: owners.count(n) for n in ports}
    bars = ax.bar(counts.keys(), counts.values(),
                  color=["#74c0fc", "#8ce99a", "#ffd8a8"],
                  edgecolor="#495057")
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 2,
                str(int(b.get_height())), ha="center", fontsize=10)
    ax.axhline(100, color="#e03131", lw=1.2, linestyle="--")
    ax.text(2.35, 103, "ideal 100/node", color="#e03131", fontsize=8)
    ax.set_ylabel("keys owned (of 300)")
    ax.set_title("key space split across 3 TCP nodes (100 vnodes each)",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 右图：客户端路由示意 ---
    ax = axes[1]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    ax.text(2, 8.6, "client", ha="center", fontsize=10,
            bbox=dict(boxstyle="round,pad=0.45", fc="#ffd8a8",
                      ec="#495057"))
    ax.text(2, 6.6, "hash(key) ->\nbisect on ring", ha="center", fontsize=8,
            bbox=dict(boxstyle="round,pad=0.4", fc="#f8f9fa",
                      ec="#868e96"))
    node_pos = {n: (9, 8.4 - i * 2.6) for i, n in enumerate(ports)}
    for n, (x, y) in node_pos.items():
        ax.text(x, y, f"{n}\n:{ports[n]}", ha="center", va="center",
                fontsize=9, bbox=dict(boxstyle="round,pad=0.5",
                                      fc="#d3f9d8", ec="#495057"))
    ax.annotate("", xy=(4.2, 7.2), xytext=(3.0, 8.3),
                arrowprops=dict(arrowstyle="->", color="#495057", lw=1.2))
    ax.text(6, 4.9, "SET user:42 -> node-?", ha="center", fontsize=9,
            color="#57606a")
    for n, (x, y) in node_pos.items():
        ax.plot([7.0, x - 1.2], [4.6, y], color="#adb5bd", lw=0.9,
                linestyle=":")
    ax.text(6, 1.2, "only the owner gets the request;\n"
            "TCP round trip, line protocol", ha="center", fontsize=8.5,
            color="#57606a")
    ax.set_title("client-side consistent-hash routing", fontsize=11)

    out = os.path.join(OUT_DIR, "viz_distkv.png")
    fig.suptitle("distributed KV: hashing decides, TCP delivers",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
