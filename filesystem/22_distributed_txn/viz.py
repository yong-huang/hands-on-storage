"""viz.py —— 22_distributed_txn 独立可视化：2PC 阻塞 vs Saga 补偿"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import distributed_txn as tx

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))

    # --- 左图：2PC 时序（commit 阶段失败 -> IN-DOUBT）---
    ax = axes[0]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    lanes = [("coord", 1.8), ("A", 5.0), ("B", 7.6), ("C", 10.2)]
    for name, x in lanes:
        c = "#ffd8a8" if name == "coord" else "#a5d8ff"
        ax.text(x, 9.3, name, ha="center", fontsize=9.5,
                bbox=dict(boxstyle="round,pad=0.4", fc=c, ec="#495057"))
        ax.plot([x, x], [2.0, 8.9], color="#dee2e6", lw=1.4)
    msgs = [(8.6, "coord", "A", "prepare", "#495057"),
            (8.0, "coord", "B", "prepare", "#495057"),
            (7.4, "coord", "C", "prepare", "#495057"),
            (6.8, "A", "coord", "YES", "#2f9e44"),
            (6.2, "B", "coord", "YES", "#2f9e44"),
            (5.6, "C", "coord", "YES", "#2f9e44"),
            (5.0, "coord", "A", "commit", "#1971c2"),
            (4.4, "coord", "B", "commit", "#1971c2"),
            (3.8, "coord", "C", "commit -> FAIL", "#e03131"),
            (3.0, "coord", "coord", "IN-DOUBT: A/B committed, C lost",
             "#e03131")]
    for y, src, dst, label, color in msgs:
        xs = dict(lanes)
        if src == "coord" and dst == "coord":
            ax.text(1.8, y, label, ha="center", fontsize=8, color=color,
                    bbox=dict(boxstyle="round,pad=0.35", fc="#fff0f0",
                              ec=color))
            continue
        x0, x1 = xs[src], xs[dst]
        ax.annotate("", xy=(x1, y), xytext=(x0, y),
                    arrowprops=dict(arrowstyle="->", color=color, lw=1.2))
        ax.text((x0 + x1) / 2, y + 0.15, label, ha="center", fontsize=7.5,
                color=color)
    ax.set_title("2PC: commit-phase failure leaves A/B committed, C missing",
                 fontsize=10.5)

    # --- 右图：Saga 逆序补偿 ---
    ax = axes[1]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    steps_y = [8.6, 7.2, 5.8, 4.4, 3.0]
    labels = [("debit(A) OK", "#8ce99a"), ("credit(B) OK", "#8ce99a"),
              ("log(C) FAIL", "#ffa8a8"),
              ("compensate: credit-back(A)", "#ffe066"),
              ("compensate: debit-back(B)", "#ffe066")]
    for y, (t, c) in zip(steps_y, labels):
        ax.text(6, y, t, ha="center", va="center", fontsize=9.5,
                bbox=dict(boxstyle="round,pad=0.5", fc=c, ec="#495057"))
    for y0, y1 in zip(steps_y, steps_y[1:]):
        ax.annotate("", xy=(6, y1 + 0.42), xytext=(6, y0 - 0.42),
                    arrowprops=dict(arrowstyle="->", color="#495057", lw=1.2))
    ax.text(6, 1.9, "forward: local txn per step", ha="center", fontsize=8.5,
            color="#2f9e44")
    ax.text(6, 1.15, "backward: semantic compensation", ha="center",
            fontsize=8.5, color="#e8590c")
    ax.text(6, 0.4, "no locks held across steps -> never blocks",
            ha="center", fontsize=9, color="#57606a")
    ax.set_title("Saga: failure triggers reverse compensation", fontsize=10.5)

    out = os.path.join(OUT_DIR, "viz_txn.png")
    fig.suptitle("2PC atomicity vs Saga eventual consistency",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
