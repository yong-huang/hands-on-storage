"""viz.py —— 09_links 独立可视化：引用计数与悬空演示"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import links as lk

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))

    # --- 左图：硬链接卸名的 nlink 生命周期 ---
    ax = axes[0]
    root = lk.FS("rootfs")
    f = root.touch("/a.txt", "payload")
    root.link("/a.txt", "/b.txt")
    root.link("/a.txt", "/c.txt")
    stages, labels = [3], ["3 names\n(a,b,c)"]
    root.unlink("/a.txt")
    stages.append(2); labels.append("2 names\n(b,c)")
    root.unlink("/b.txt")
    stages.append(1); labels.append("1 name\n(c)")
    alive = [True, True, True]
    root.unlink("/c.txt")
    stages.append(0); labels.append("0 names\nFREED")
    alive.append(False)
    colors = ["#8ce99a" if a else "#ffa8a8" for a in alive]
    bars = ax.bar(range(4), stages, color=colors, edgecolor="#495057")
    for i, (b, s) in enumerate(zip(bars, stages)):
        ax.text(b.get_x() + b.get_width() / 2, s + 0.06, str(s),
                ha="center", fontsize=11, fontweight="bold")
    ax.set_xticks(range(4)); ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("inode nlink count")
    ax.set_ylim(0, 3.6)
    ax.set_title("hardlink = nlink accounting (unlink until 0)", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 右图：软链的解析与悬空 ---
    ax = axes[1]
    ax.axis("off")
    ax.set_xlim(0, 10); ax.set_ylim(0, 10)
    boxes = [(2.5, 8.3, "/alias.txt (symlink inode)", "#ffd8a8"),
             (7.0, 8.3, "content: '/data.txt'", "#ffe066"),
             (7.0, 5.6, "/data.txt inode", "#b2f2bb"),
             (7.0, 2.9, "DELETED (dangling)", "#ffa8a8"),
             (2.5, 5.6, "resolve()", "#d0bfff")]
    for x, y, t, c in boxes:
        ax.text(x, y, t, ha="center", va="center", fontsize=8.5,
                bbox=dict(boxstyle="round,pad=0.45", fc=c, ec="#495057"))
    ax.annotate("read path string", xy=(6.3, 8.3), xytext=(3.6, 8.3),
                arrowprops=dict(arrowstyle="->", color="#495057"))
    ax.annotate("", xy=(7.0, 6.5), xytext=(7.0, 7.7),
                arrowprops=dict(arrowstyle="->", color="#2f9e44", lw=1.6))
    ax.text(7.25, 7.05, "target alive: OK", fontsize=8, color="#2f9e44")
    ax.annotate("", xy=(7.0, 3.8), xytext=(7.0, 5.0),
                arrowprops=dict(arrowstyle="->", color="#e03131", lw=1.6))
    ax.text(7.25, 4.35, "unlink target: dangling", fontsize=8, color="#e03131")
    ax.set_title("symlink = path string inode (can dangle)", fontsize=11)

    out = os.path.join(OUT_DIR, "viz_links.png")
    fig.suptitle("Links: hardlink counts references, symlink stores a path",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
