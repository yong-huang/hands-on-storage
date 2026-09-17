"""viz.py —— 21_quorum 独立可视化：W+R>N 的交集保证"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def draw_set_circle(ax, cx, cy, r, label, ids, color):
    import numpy as np
    th = np.linspace(0, 2 * np.pi, 200)
    ax.plot(cx + r * np.cos(th), cy + r * np.sin(th), color=color, lw=2)
    ax.text(cx, cy + r + 0.3, label, ha="center", fontsize=10,
            color=color, fontweight="bold")


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5))

    # --- 左图：(5,3,3) 读写集合必相交 ---
    ax = axes[0]
    ax.set_xlim(-3.2, 3.2); ax.set_ylim(-2.4, 2.8)
    ax.set_aspect("equal"); ax.axis("off")
    import numpy as np
    w_c, r_c, rad = (-0.85, 0), (0.85, 0), 1.7
    th = np.linspace(0, 2 * np.pi, 200)
    ax.plot(w_c[0] + rad * np.cos(th), w_c[1] + rad * np.sin(th),
            color="#1971c2", lw=2.2)
    ax.plot(r_c[0] + rad * np.cos(th), r_c[1] + rad * np.sin(th),
            color="#2f9e44", lw=2.2)
    # 5 个节点位置，标注归属
    pos = {0: (-1.9, 0), 1: (-0.6, 1.15), 2: (0, 0), 3: (0.6, -1.15),
           4: (1.9, 0)}
    for nid, (x, y) in pos.items():
        in_w = nid in {0, 1, 2}
        in_r = nid in {0, 3, 4}
        c = "#1971c2" if in_w and not in_r else ("#2f9e44" if in_r and not in_w
                                                 else "#e8590c")
        ax.scatter([x], [y], s=700, c=[c], alpha=0.85, edgecolors="#495057",
                   zorder=3)
        ax.text(x, y, str(nid), ha="center", va="center", color="white",
                fontsize=11, zorder=4, fontweight="bold")
    ax.text(w_c[0] - 1.2, -2.2, "W=3 写集合", color="#1971c2", fontsize=10)
    ax.text(r_c[0] + 0.5, -2.2, "R=3 读集合", color="#2f9e44", fontsize=10)
    ax.text(0, 2.3, "(5,3,3): 交集 >= W+R-N = 1", ha="center", fontsize=11,
            fontweight="bold")
    ax.set_title("W + R > N: read set always meets latest write set",
                 fontsize=11)

    # --- 右图：模拟验证矩阵 ---
    ax = axes[1]
    from quorum import can_read_stale, guaranteed_fresh
    combos = [(5, 3, 3), (5, 3, 2), (5, 2, 3), (5, 1, 5), (3, 2, 2),
              (3, 1, 1), (5, 4, 2), (4, 2, 2)]
    labels = [f"({n},{w},{r})" for n, w, r in combos]
    fresh = [not can_read_stale(n, w, r) for n, w, r in combos]
    theory = [guaranteed_fresh(n, w, r) for n, w, r in combos]
    colors = ["#8ce99a" if f else "#ffa8a8" for f in fresh]
    bars = ax.bar(labels, [1] * len(combos), color=colors,
                  edgecolor="#495057")
    for b, f, t in zip(bars, fresh, theory):
        ax.text(b.get_x() + b.get_width() / 2, 0.5,
                "fresh" if f else "stale", ha="center", va="center",
                fontsize=8.5, rotation=90, fontweight="bold")
        ax.text(b.get_x() + b.get_width() / 2, 1.06,
                "✓" if f == t else "✗", ha="center", fontsize=9)
    ax.set_ylim(0, 1.2)
    ax.set_yticks([])
    ax.set_title("simulation matches the math (400 random interleavings "
                 "each)", fontsize=10)
    ax.spines[["top", "right", "left"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_quorum.png")
    fig.suptitle("quorum reads: W + R > N buys you freshness",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
