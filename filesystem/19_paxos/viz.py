"""viz.py —— 19_paxos 独立可视化：两阶段消息流与竞争结果"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import paxos as px

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))

    # --- 左图：两阶段消息流 ---
    ax = axes[0]
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0, 10)
    rows = [
        (1.2, 8.6, "Proposer", "#ffd8a8"),
        (1.2, 4.8, "Acceptor x5", "#a5d8ff"),
        (1.2, 1.2, "chosen (majority)", "#d3f9d8"),
    ]
    for x, y, t, c in rows:
        ax.text(x, y, t, ha="center", va="center", fontsize=9.5,
                bbox=dict(boxstyle="round,pad=0.45", fc=c, ec="#495057"))
    steps = [(3.4, 8.6, "Prepare(n)"), (6.4, 8.6, "Accept(n, v)"),
             (6.4, 4.8, "check n >= promised"), (3.4, 4.8, "Promise(n, acc)"),
             (9.4, 4.8, "Accepted"), (9.4, 1.2, "MAJORITY -> CHOSEN"),
             (9.4, 8.6, "Phase 1 -> Phase 2")]
    for x, y, t in steps:
        ax.text(x, y, t, ha="center", va="center", fontsize=8.5,
                bbox=dict(boxstyle="round,pad=0.38", fc="#f8f9fa",
                          ec="#868e96", lw=0.8))
    arrows = [((2.3, 8.6), (2.6, 8.6)), ((4.3, 8.6), (4.6, 8.6)),
              ((2.3, 4.8), (2.6, 4.8)), ((5.5, 8.3), (3.9, 5.3)),
              ((7.3, 8.6), (7.6, 8.6)), ((8.3, 8.3), (9.2, 5.3)),
              ((7.3, 4.8), (8.3, 4.8)), ((10.2, 4.3), (10.2, 1.8))]
    for (x0, y0), (x1, y1) in arrows:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="->", color="#495057", lw=1.1))
    ax.text(6, 0.15, "numbers must grow monotonically; smaller n gets "
            "rejected", ha="center", fontsize=8.5, color="#e03131")
    ax.set_title("two phases of a single Paxos instance", fontsize=11)

    # --- 右图：竞争实例的统计（50 次随机错峰）---
    ax = axes[1]
    import random
    outcomes = {"A": 0, "B": 0}
    winner_by_pid = {0: 0, 1: 0}
    for i in range(50):
        random.seed(i)
        st = {0: random.randrange(0, 6), 1: random.randrange(0, 6)}
        value, _ = px.run_round([px.Proposer(0, "A"), px.Proposer(1, "B")],
                                [px.Acceptor() for _ in range(5)], st)
        if value is not None:
            outcomes[value] += 1
    bars = ax.bar(["value 'A' chosen", "value 'B' chosen"],
                  [outcomes["A"], outcomes["B"]],
                  color=["#74c0fc", "#fcc2d7"], edgecolor="#495057")
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.4,
                str(int(b.get_height())), ha="center", fontsize=11,
                fontweight="bold")
    ax.set_ylabel("out of 50 dueling instances")
    ax.set_ylim(0, 60)
    ax.set_title("safety: exactly ONE value wins each instance\n"
                 "(which one depends on timing)", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_paxos.png")
    fig.suptitle("Paxos: two phases, dueling proposers, one chosen value",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
