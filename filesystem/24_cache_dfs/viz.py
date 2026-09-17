"""viz.py —— 24_cache_dfs 独立可视化：命中率演化与三层路径"""
import os
import pathlib
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import cache_dfs as cd

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def hit_rate_series(pattern: str, window: int = 50):
    random.seed(42)
    ufs = cd.UFS()
    w = cd.Worker("worker-1", capacity=30, ufs=ufs)
    series = []
    hits = 0
    for i in range(2000):
        if pattern == "uniform":
            blk = f"blk-{random.randrange(100)}"
        else:
            blk = (f"blk-{random.randrange(20)}"
                   if random.random() < 0.8
                   else f"blk-{20 + random.randrange(80)}")
        before = w.hits
        w.read(blk)
        hits += w.hits - before
        if (i + 1) % window == 0:
            series.append(hits / window)
            hits = 0
    return series


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))

    # --- 左图：命中率随访问序号演化 ---
    ax = axes[0]
    ax.plot(hit_rate_series("uniform"), label="uniform reads",
            color="#1971c2")
    ax.plot(hit_rate_series("hotspot"), label="80/20 hotspot",
            color="#e8590c")
    ax.set_xlabel("access batches (x50 reads)")
    ax.set_ylabel("cache hit rate in window")
    ax.legend(fontsize=9)
    ax.set_title("hit rate over time (capacity 30 / ufs 100)", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 右图：三层读路径 ---
    ax = axes[1]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    boxes = [(2.2, 8.8, "Client", "#ffd8a8"),
             (6.0, 8.8, "Master: block location", "#d0bfff"),
             (6.0, 5.6, "Worker cache (LRU 30)", "#a5d8ff"),
             (10.0, 2.8, "UFS: source of truth", "#d3f9d8")]
    for x, y, t, c in boxes:
        ax.text(x, y, t, ha="center", va="center", fontsize=8.5,
                bbox=dict(boxstyle="round,pad=0.45", fc=c, ec="#495057"))
    ax.annotate("", xy=(5.1, 8.8), xytext=(3.2, 8.8),
                arrowprops=dict(arrowstyle="->", color="#495057"))
    ax.annotate("", xy=(6.0, 6.3), xytext=(6.0, 8.3),
                arrowprops=dict(arrowstyle="->", color="#2f9e44", lw=1.6))
    ax.text(6.25, 7.3, "hit 0.1ms", fontsize=8, color="#2f9e44")
    ax.annotate("", xy=(9.4, 3.3), xytext=(7.1, 5.3),
                arrowprops=dict(arrowstyle="->", color="#e03131", lw=1.6))
    ax.text(8.9, 4.6, "miss 10ms + fill", fontsize=8, color="#e03131")
    ax.text(6, 0.9, "read path: master route -> worker hit?\n"
            "miss loads from UFS and fills LRU", ha="center", fontsize=8.5,
            color="#57606a")
    ax.set_title("alluxio-style three layers", fontsize=11)

    out = os.path.join(OUT_DIR, "viz_cache.png")
    fig.suptitle("cache layer: hits are cheap, misses pay the toll",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
