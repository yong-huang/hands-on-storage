"""viz.py —— 30_io_bench 独立可视化：IOPS/吞吐 矩阵对比"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from io_bench import bench_read, BLOCKS, make_file, FILE_MB
import tempfile

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fd, path = tempfile.mkstemp(prefix="io_viz_", suffix=".bin")
    os.close(fd)
    make_file(path)
    try:
        seq = [bench_read(path, b, random_io=False, seconds=1.2)
               for b in BLOCKS]
        rnd = [bench_read(path, b, random_io=True, seconds=1.2)
               for b in BLOCKS]
    finally:
        os.unlink(path)

    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.4))
    labels = [f"{b//1024}KB" for b in BLOCKS]
    x = range(len(BLOCKS))

    ax = axes[0]
    ax.bar([i - 0.18 for i in x], [r["iops"] for r in seq], width=0.36,
           label="sequential", color="#74c0fc", edgecolor="#495057")
    ax.bar([i + 0.18 for i in x], [r["iops"] for r in rnd], width=0.36,
           label="random", color="#ffa8a8", edgecolor="#495057")
    ax.set_yscale("log")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_ylabel("IOPS (log)")
    ax.set_title("IOPS: smaller blocks buy more ops", fontsize=11)
    ax.legend(fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)

    ax = axes[1]
    ax.bar([i - 0.18 for i in x], [r["mbps"] for r in seq], width=0.36,
           label="sequential", color="#8ce99a", edgecolor="#495057")
    ax.bar([i + 0.18 for i in x], [r["mbps"] for r in rnd], width=0.36,
           label="random", color="#ffe066", edgecolor="#495057")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_ylabel("throughput MB/s")
    ax.set_title("throughput: bigger blocks move more bytes", fontsize=11)
    ax.legend(fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)

    fig.suptitle(f"disk I/O matrix ({FILE_MB}MB file, page cache included)",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    out = os.path.join(OUT_DIR, "viz_iobench.png")
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
