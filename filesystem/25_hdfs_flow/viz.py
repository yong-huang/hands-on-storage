"""viz.py —— 25_hdfs_flow 独立可视化：写流水线时序与块副本分布"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import hdfs_flow as hf

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))

    # --- 左图：写路径时序 ---
    ax = axes[0]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    nodes = [("Client", 1.8, 9.2), ("NameNode", 6.0, 9.2),
             ("dn-a1", 2.4, 5.8), ("dn-b1", 6.0, 5.8), ("dn-c1", 9.6, 5.8)]
    for name, x, y in nodes:
        c = "#ffd8a8" if name in ("Client", "NameNode") else "#a5d8ff"
        ax.text(x, y, name, ha="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.42", fc=c, ec="#495057"))
    seq = [(4.0, 1.8, 6.0, "1 allocate(blk)"),
           (3.4, 6.0, 1.8, "2 locations"),
           (2.8, 1.8, 2.4, "3 write blk-i"),
           (2.2, 2.4, 6.0, "forward"),
           (1.6, 6.0, 9.6, "forward"),
           (1.0, 1.8, 1.8, "4 ack -> next block")]
    for y, x0, x1, label in seq:
        if x0 == x1:
            ax.text(x0, y, label, ha="center", fontsize=7.5,
                    bbox=dict(boxstyle="round,pad=0.3", fc="#fff0f0",
                              ec="#e03131"))
            continue
        ax.annotate("", xy=(x1, y), xytext=(x0, y),
                    arrowprops=dict(arrowstyle="->", color="#495057", lw=1.1))
        ax.text((x0 + x1) / 2, y + 0.18, label, ha="center", fontsize=7.5,
                color="#57606a")
    ax.set_title("write path: per-block pipeline through 3 replicas",
                 fontsize=11)

    # --- 右图：块副本分布矩阵 ---
    ax = axes[1]
    dns = ["dn-a1", "dn-b1", "dn-b2", "dn-c1"]
    nn = hf.NameNode()
    for name, rack in [("dn-a1", "rack-a"), ("dn-b1", "rack-b"),
                       ("dn-b2", "rack-b"), ("dn-c1", "rack-c")]:
        nn.dns[name] = hf.DataNode(name, rack)
    client = hf.Client("c", "rack-a", nn)
    client.write("f.log", "x" * 350)
    mat = [[1 if dn in nn.placement[blk] else 0
            for dn in dns] for blk in client.written["f.log"]]
    ax.imshow(mat, cmap="Greens", aspect="auto", vmin=0, vmax=1.4)
    ax.set_xticks(range(len(dns)))
    ax.set_xticklabels(dns, fontsize=9, rotation=15)
    ax.set_yticks(range(len(mat)))
    ax.set_yticklabels(client.written["f.log"], fontsize=8)
    for i in range(len(mat)):
        for j in range(len(dns)):
            ax.text(j, i, "R" if mat[i][j] else "", ha="center",
                    va="center", fontsize=9, color="#2b8a3e")
    ax.set_title("block replicas: every row has 3 R's (rack-aware)",
                 fontsize=10.5)

    out = os.path.join(OUT_DIR, "viz_hdfs.png")
    fig.suptitle("HDFS flow: name once, replicate three, read nearest",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
