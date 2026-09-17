"""viz.py —— 13_global_namespace 独立可视化：全局树到后端的路由"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import global_namespace as gn

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, ax = plt.subplots(figsize=(12, 5.2))
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 10)
    ax.axis("off")

    # 全局树
    tree = [("/", 6, 9.0), ("/s3", 3.4, 7.2), ("/warehouse", 6, 7.2),
            ("/tmp", 8.6, 7.2), ("/s3/data", 3.4, 5.6)]
    for name, x, y in tree:
        c = "#a5d8ff" if name == "/" else "#d0bfff"
        ax.text(x, y, name, ha="center", va="center", fontsize=9.5,
                bbox=dict(boxstyle="round,pad=0.45", fc=c, ec="#495057"))
    edges = [("/", "/s3"), ("/", "/warehouse"), ("/", "/tmp"),
             ("/s3", "/s3/data")]
    for a, b in edges:
        xa, ya = next((x, y) for n, x, y in tree if n == a)
        xb, yb = next((x, y) for n, x, y in tree if n == b)
        ax.plot([xa, xb], [ya - 0.28, yb + 0.28], color="#adb5bd", lw=1.2)

    # 后端
    backends = [(1.8, 2.6, "local-ssd\n(tmp)", "#b2f2bb"),
                (5.2, 2.6, "bucket-a (s3)\ndata/2026/09/*", "#ffe066"),
                (8.8, 2.6, "warehouse (hdfs)\nuser/*", "#fcc2d7")]
    for x, y, t, c in backends:
        ax.text(x, y, t, ha="center", va="center", fontsize=8.5,
                bbox=dict(boxstyle="round,pad=0.5", fc=c, ec="#495057"))
    routes = [("/s3/data", 5.2, "#e8590c", "longest-prefix"),
              ("/warehouse", 8.8, "#e8590c", "mount route"),
              ("/tmp", 1.8, "#2f9e44", "fallback mount")]
    for name, bx, color, label in routes:
        xa, ya = next((x, y) for n, x, y in tree if n == name)
        ax.plot([xa, bx], [ya - 0.3, 3.3], color=color, lw=1.6,
                linestyle="--")
    ax.text(6, 0.8, "every path resolves to exactly one backend "
            "(longest prefix wins)", ha="center", fontsize=9,
            color="#57606a")
    ax.set_title("unified namespace: one tree, many backends", fontsize=12)

    out = os.path.join(OUT_DIR, "viz_namespace.png")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
