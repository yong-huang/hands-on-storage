"""viz.py —— 29_io_trace 独立可视化：操作矩阵热力图"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    matrix_path = os.path.join(OUT_DIR, "trace_matrix.txt")
    with open(matrix_path) as fh:
        lines = [l.strip() for l in fh if l.strip()]
    files, ops = lines[0].split(","), lines[1].split(",")
    mat = np.array([[int(v) for v in l.split(",")] for l in lines[2:]])

    fig, ax = plt.subplots(figsize=(9, 4.2))
    im = ax.imshow(mat, cmap="YlOrRd", aspect="auto")
    ax.set_xticks(range(len(ops)))
    ax.set_xticklabels(ops, fontsize=10)
    ax.set_yticks(range(len(files)))
    ax.set_yticklabels([f.split("_")[-1] for f in files], fontsize=9)
    for i in range(len(files)):
        for j in range(len(ops)):
            ax.text(j, i, str(mat[i][j]), ha="center", va="center",
                    fontsize=10, fontweight="bold",
                    color="white" if mat[i][j] > mat.max() / 2 else "#333")
    ax.set_title("I/O operation heatmap: file x operation (audit hook)",
                 fontsize=11)
    fig.colorbar(im, ax=ax, label="open() calls")
    fig.tight_layout()
    out = os.path.join(OUT_DIR, "viz_trace.png")
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
