"""viz.py —— 14_consistent_hash 独立可视化：哈希环与迁移对比"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from consistent_hash import HashRing, _hash

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def draw_ring(ax, ring: HashRing, title: str):
    colors = {"node-0": "#74c0fc", "node-1": "#8ce99a",
              "node-2": "#ffd8a8", "node-3": "#fcc2d7"}
    import numpy as np
    theta = np.linspace(0, 2 * np.pi, 400)
    ax.plot(np.cos(theta), np.sin(theta), color="#dee2e6", lw=2)
    seen = set()
    for h, node in ring.ring:
        if node in seen:
            continue
        seen.add(node)
        a = 2 * np.pi * (h / 2**32)
        x, y = np.cos(a), np.sin(a)
        ax.scatter([x * 1.06], [y * 1.06], s=260, c=colors[node],
                   edgecolors="#495057", zorder=3)
        ax.text(x * 1.2, y * 1.2, node, ha="center", va="center", fontsize=9)
    # 画 24 个样本键的落点与指向
    for i in range(24):
        kh = _hash(f"sample-{i}") / 2**32
        a = 2 * np.pi * kh
        x, y = np.cos(a), np.sin(a)
        ax.scatter([x * 0.9], [y * 0.9], s=14, c="#868e96", zorder=2)
        # 顺时针找 owner（bisect 同逻辑，直接算）
        owner = ring.get_node(f"sample-{i}")
        ax.plot([x * 0.9, x * 1.05], [y * 0.9, y * 1.05], color=colors[owner],
                lw=0.9, alpha=0.75)
    ax.set_xlim(-1.45, 1.45)
    ax.set_ylim(-1.45, 1.45)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(title, fontsize=11)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.4))

    ring3 = HashRing(["node-0", "node-1", "node-2"])
    draw_ring(axes[0], ring3, "3 nodes on the ring (100 vnodes each)")

    ring4 = HashRing(["node-0", "node-1", "node-2"])
    ring4.add_node("node-3")
    draw_ring(axes[1], ring4, "add node-3: only the neighboring arc moves")

    keys = [f"key-{i}" for i in range(1000)]
    b3 = {k: ring3.get_node(k) for k in keys}
    b4 = {k: ring4.get_node(k) for k in keys}
    moved = sum(1 for k in keys if b3[k] != b4[k]) / len(keys)
    fig.suptitle(f"consistent hashing: adding a node moves {moved:.1%} "
                 f"of keys (theory ~25%)", fontsize=13, fontweight="bold")

    out = os.path.join(OUT_DIR, "viz_ring.png")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
