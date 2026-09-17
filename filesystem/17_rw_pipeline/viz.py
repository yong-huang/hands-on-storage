"""viz.py —— 17_rw_pipeline 独立可视化：写流水线时间线与读路径"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import rw_pipeline as rp

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))

    # --- 左图：写流水线的 Gantt（每跳传输区间）---
    ax = axes[0]
    lats = [64/12.0, 64/30.0, 64/30.0]
    rows = ["client->dn-a1", "dn-a1->dn-b1", "dn-b1->dn-c1"]
    for i, sec in enumerate(lats):
        y = len(rows) - i
        ax.barh(y, sec, left=sum(lats[:i]), height=0.52,
                color=["#a5d8ff", "#d0bfff", "#fcc2d7"][i],
                edgecolor="#495057")
        ax.text(sum(lats[:i]) + sec / 2, y, f"{sec:.2f}s", ha="center",
                va="center", fontsize=9)
    total = sum(lats)
    ax.axvline(total, color="#e03131", lw=1.4, linestyle="--")
    ax.text(total + 0.1, 0.55, f"ack\n{total:.2f}s", color="#e03131",
            fontsize=9)
    ax.set_yticks(range(1, len(rows) + 1))
    ax.set_yticklabels(rows[::-1], fontsize=9)
    ax.set_xlabel("time (s)")
    ax.set_title("pipeline write: each hop forwards as it receives",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 右图：读路径距离对比 + 三种写模式 ---
    ax = axes[1]
    dns = [rp.DataNode("dn-a1", "rack-a", link=54.0),
           rp.DataNode("dn-b1", "rack-b", link=30.0),
           rp.DataNode("dn-c1", "rack-c", link=30.0)]
    pw = rp.pipeline_write(dns, 64)
    sw = rp.star_serial(dns, 64)
    sp = rp.star_parallel(dns, 64)
    modes = ["pipeline", "star serial", "star parallel"]
    vals = [pw["time"], sw["time"], sp["time"]]
    bars = ax.bar(modes, vals, color=["#8ce99a", "#ffa8a8", "#ffe066"],
                  edgecolor="#495057")
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.8,
                f"{b.get_height():.2f}s", ha="center", fontsize=9)
    ax.set_ylabel("write time for 64MB x3 replicas (s)")
    ax.set_title("write modes: pipeline overlaps waiting", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_pipeline.png")
    fig.suptitle("write pipeline vs star; read from nearest replica",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
