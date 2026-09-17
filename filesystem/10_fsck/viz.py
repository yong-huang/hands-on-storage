"""viz.py —— 10_fsck 独立可视化：修复前后的账本状态"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import fsck as f

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))

    # --- 左图：三类错误的发现与修复 ---
    ax = axes[0]
    errs = ["E1 nlink\nmismatch", "E2 block\ndouble-ref", "E3 orphan\ninode"]
    before = [1, 1, 1]
    dirty = f.build_dirty_fs()
    found = f.fsck(dirty, fix=False)
    after = [0, 0, 0]  # 修复后（见下方真实扫描计数）
    fixed = f.fsck(dirty, fix=True)
    kinds = [sum("E1" in x for x in found), sum("E2" in x for x in found),
             sum("E3" in x for x in found)]
    kinds_after = [sum("E1" in x for x in fixed), sum("E2" in x for x in fixed),
                   sum("E3" in x for x in fixed)]
    x = range(3)
    ax.bar([i - 0.18 for i in x], kinds, width=0.36, label="before fix",
           color="#ffa8a8", edgecolor="#495057")
    ax.bar([i + 0.18 for i in x], kinds_after, width=0.36, label="after fix",
           color="#8ce99a", edgecolor="#495057")
    ax.set_xticks(list(x)); ax.set_xticklabels(errs, fontsize=9)
    ax.set_ylabel("issue count")
    ax.set_title("fsck findings before / after repair", fontsize=11)
    ax.legend(fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 右图：块表对账示意（双重引用 -> 拆分）---
    ax = axes[1]
    ax.set_xlim(0, 10); ax.set_ylim(0, 10)
    ax.axis("off")
    items = [(1.2, 8.6, "inode#4: {14}", "#ffd8a8"),
             (1.2, 6.6, "inode#5: {14,15}", "#ffd8a8"),
             (5.4, 7.6, "block #14 claimed twice", "#ffa8a8"),
             (5.4, 4.4, "fix: inode#5 -> copy to #16", "#8ce99a"),
             (1.2, 3.0, "inode#6 orphan (blk 16)", "#d0bfff"),
             (5.4, 1.4, "fix: relink /lost+found/ino6", "#8ce99a")]
    for x_, y_, t, c in items:
        ax.text(x_, y_, t, fontsize=9,
                bbox=dict(boxstyle="round,pad=0.4", fc=c, ec="#495057"))
    ax.annotate("", xy=(4.6, 7.6), xytext=(3.4, 7.0),
                arrowprops=dict(arrowstyle="->", color="#e03131"))
    ax.annotate("", xy=(4.6, 5.4), xytext=(3.4, 6.2),
                arrowprops=dict(arrowstyle="->", color="#2f9e44"))
    ax.set_title("two ledgers must agree on every block", fontsize=11)

    out = os.path.join(OUT_DIR, "viz_fsck.png")
    fig.suptitle("fsck: reconcile dentries / inodes / blocks", fontsize=13,
                 fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
