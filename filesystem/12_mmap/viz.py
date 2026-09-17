"""viz.py —— 12_mmap 独立可视化：两条 I/O 路径与性能对比"""
import os
import pathlib

import mmap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import mmap_lab as ml

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6),
                             gridspec_kw={"width_ratios": [1, 1.15]})
    path = ml.make_temp_file()
    try:
        # --- 右图：实测三种访问方式 ---
        ax = axes[1]
        data = open(path, "rb").read()
        import random, time
        random.seed(42)
        t0 = time.perf_counter()
        with open(path, "rb") as f:
            for off in random.sample(range(0, ml.SIZE - 4096, 4096), 500):
                f.seek(off); f.read(4096)
        t_rw = time.perf_counter() - t0
        t0 = time.perf_counter()
        with open(path, "rb") as f:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                for off in random.sample(range(0, ml.SIZE - 4096, 4096), 500):
                    _ = mm[off]
        t_mm = time.perf_counter() - t0
        t0 = time.perf_counter()
        for off in random.sample(range(0, ml.SIZE - 4096, 4096), 500):
            _ = data[off]
        t_mem = time.perf_counter() - t0
        bars = ax.bar(["seek+read\n(2 syscalls)", "mmap\n(0 syscall)",
                       "memory slice\n(baseline)"],
                      [t_rw * 1000, t_mm * 1000, t_mem * 1000],
                      color=["#ffa8a8", "#a5d8ff", "#d3f9d8"],
                      edgecolor="#495057")
        for b in bars:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.1,
                    f"{b.get_height():.1f}ms", ha="center", fontsize=9)
        ax.set_ylabel("500 random 4KB reads (ms)")
        ax.set_title("measured on this machine (see proportion)", fontsize=11)
        ax.spines[["top", "right"]].set_visible(False)

        # --- 左图：两条路径示意 ---
        ax = axes[0]
        ax.axis("off"); ax.set_xlim(0, 10); ax.set_ylim(0, 10)
        boxes = [
            (2, 8.6, "app buffer", "#ffd8a8"),
            (2, 5.6, "kernel page cache", "#a5d8ff"),
            (2, 2.6, "file on disk", "#d3f9d8"),
            (7.5, 8.6, "mmap view", "#ffd8a8"),
            (7.5, 5.6, "kernel page cache (shared)", "#a5d8ff"),
            (7.5, 2.6, "file on disk", "#d3f9d8"),
        ]
        for x, y, t, c in boxes:
            ax.text(x, y, t, ha="center", va="center", fontsize=8,
                    bbox=dict(boxstyle="round,pad=0.4", fc=c, ec="#495057"))
        ax.annotate("read(): copy", xy=(2, 6.6), xytext=(2, 7.9),
                    arrowprops=dict(arrowstyle="<->", color="#e03131", lw=1.5))
        ax.annotate("write(): copy", xy=(2, 3.6), xytext=(2, 4.9),
                    arrowprops=dict(arrowstyle="<->", color="#e03131", lw=1.5))
        ax.annotate("map: same pages,\nzero copy", xy=(7.5, 6.6),
                    xytext=(7.5, 7.9),
                    arrowprops=dict(arrowstyle="-", color="#1971c2", lw=1.5))
        ax.text(5, 0.7, "left: read/write copies\nright: mmap shares pages",
                ha="center", fontsize=9, color="#57606a")
        ax.set_title("two I/O postures", fontsize=11)
    finally:
        os.unlink(path)

    out = os.path.join(OUT_DIR, "viz_mmap.png")
    fig.suptitle("mmap: files as memory (share pages, skip syscalls)",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
