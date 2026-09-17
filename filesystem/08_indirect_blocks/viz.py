"""viz.py —— 08_indirect_blocks 独立可视化：多级指针树 + 容量对比"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import indirect_blocks as ib

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    # --- 左图：一棵已写满 direct + 部分一级/二级的指针树 ---
    import random
    random.seed(42)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5),
                             gridspec_kw={"width_ratios": [1.3, 1]})

    ax = axes[0]
    ax.annotate("", xy=(0, 0))
    inode_xy = (0.5, 0.92)
    ax.scatter(*inode_xy, s=4200, c="#ffd6a5", edgecolors="#e8590c", zorder=3)
    ax.text(*inode_xy, "inode", ha="center", va="center", fontsize=9,
            fontweight="bold")
    rows = [
        ("direct[0..3]", 4, 0.72, "#b2f2bb"),
        ("一级间接块", 1 + 8, 0.52, "#a5d8ff"),      # 1 块 + 8 个数据块
        ("二级间接块", 1 + 4 + 4 * 4, 0.30, "#d0bfff"),
        ("三级间接块", 1 + 2 + 2 * 2 + 2 * 2 * 2, 0.10, "#fcc2d7"),
    ]
    xs = {"direct[0..3]": 0.18, "一级间接块": 0.42, "二级间接块": 0.66,
          "三级间接块": 0.88}
    for label, count, y, color in rows:
        x = xs[label]
        ax.plot([0.5, x], [0.88, y + 0.05], color="#adb5bd", lw=1.1,
                zorder=1)
        ax.scatter(x, y, s=1500, c=color, edgecolors="#495057", zorder=3)
        ax.text(x, y, {"direct[0..3]": "direct[0..3]", "一级间接块": "L1 indirection","二级间接块": "L2 indirection", "三级间接块": "L3 indirection"}[label], ha="center", va="center", fontsize=7)
        for i in range(min(count, 14)):
            ax.scatter(x + (i - min(count, 14) / 2) * 0.012, y - 0.07,
                       s=46, c="#f1f3f5", edgecolors="#868e96", lw=0.5,
                       zorder=2)
        ax.text(x, y - 0.13, f"{count} blocks", ha="center", fontsize=7,
                color="#495057")
    ax.set_xlim(0, 1)
    ax.set_ylim(-0.05, 1)
    ax.axis("off")
    ax.set_title("inode multi-level pointer tree (dots = data blocks)", fontsize=11)

    # --- 右图：各层容量贡献（对数轴）---
    ax = axes[1]
    levels = ["direct[4]", "L1\n+64", "L2\n+4096", "L3\n+262144"]
    caps = [4, 64, 64**2, 64**3]
    bars = ax.bar(levels, caps, color=["#b2f2bb", "#a5d8ff", "#d0bfff",
                                       "#fcc2d7"], edgecolor="#495057")
    ax.set_yscale("log")
    for b, c in zip(bars, caps):
        ax.text(b.get_x() + b.get_width() / 2, c * 1.3, f"{c} blocks",
                ha="center", fontsize=9)
    ax.set_ylabel("addressable blocks (log)")
    ax.set_title(f"capacity per level (256B block / 4B pointer)\n"
                 f"total {ib.MAX_BLOCKS * 256 / 1024 / 1024:.0f} MB",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_pointer_tree.png")
    fig.suptitle("Indirect blocks: 3 extra pointers, 6 orders of magnitude",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
