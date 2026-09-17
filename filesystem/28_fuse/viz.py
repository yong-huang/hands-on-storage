"""viz.py —— 28_fuse 独立可视化：FUSE 调度往返"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, ax = plt.subplots(figsize=(12.5, 5))
    ax.axis("off"); ax.set_xlim(0, 14); ax.set_ylim(0, 10)

    lanes = [("用户进程\n(ls / cat)", 1.8, "#ffd8a8"),
             ("内核 VFS", 5.4, "#a5d8ff"),
             ("/dev/fuse", 8.2, "#d0bfff"),
             ("用户态 FS 进程\n(FuseFS 回调)", 11.9, "#d3f9d8")]
    for name, x, c in lanes:
        ax.text(x, 9.2, name, ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.45", fc=c, ec="#495057"))
        ax.plot([x, x], [1.6, 8.6], color="#dee2e6", lw=1.4)
    msgs = [
        (8.4, 1.8, 5.4, "cat /docs/a.txt", "#495057"),
        (7.6, 5.4, 5.4, "VFS 查 dentry/inode", "#868e96"),
        (6.8, 5.4, 8.2, "FUSE_GETATTR", "#e8590c"),
        (6.0, 8.2, 11.9, "getattr('/docs/a.txt')", "#2f9e44"),
        (5.2, 11.9, 8.2, "返回 st_mode/st_size", "#2f9e44"),
        (4.4, 8.2, 5.4, "FUSE 回复", "#e8590c"),
        (3.6, 5.4, 8.2, "FUSE_READ", "#e8590c"),
        (2.8, 8.2, 11.9, "read(path, size, off)", "#2f9e44"),
        (2.0, 11.9, 1.8, "文件内容直达进程", "#1971c2"),
    ]
    for y, x0, x1, label, color in msgs:
        if x0 == x1:
            ax.text(x0, y, label, ha="center", fontsize=7.5, color=color,
                    bbox=dict(boxstyle="round,pad=0.3", fc="#fff", ec=color))
            continue
        ax.annotate("", xy=(x1, y), xytext=(x0, y),
                    arrowprops=dict(arrowstyle="->", color=color, lw=1.3))
        ax.text((x0 + x1) / 2, y + 0.22, label, ha="center", fontsize=7.8,
                color=color)
    ax.text(7, 0.7, "every VFS op crosses the kernel boundary twice — "
            "that's the FUSE tax", ha="center", fontsize=9,
            color="#57606a")
    ax.set_title("FUSE: the kernel forwards VFS calls to a user-space "
                 "filesystem", fontsize=12)

    out = os.path.join(OUT_DIR, "viz_fuse.png")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
