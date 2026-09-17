"""viz.py —— 20_lease_lock 独立可视化：锁的持有时间线与 fencing"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import lease_lock as ll

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(2, 1, figsize=(12, 5.6), sharex=True)

    # --- 上图：锁的持有时间线（虚拟时钟）---
    ax = axes[0]
    clock = ll.Clock()
    lock = ll.LeaseLock(ttl=10, clock=clock)
    spans = []            # (holder, start, end, token)
    ok, t = lock.acquire("A")
    spans.append(("A", 0, 0, t))
    for tick in range(1, 22):
        clock.advance(1)
        if lock.holder == "A" and lock.expires_at - clock.now <= 3:
            lock.renew("A", t)
        if tick == 13:
            lock.acquire("B")
        holder = lock.holder or "free"
        if spans[-1][0] == holder:
            spans[-1] = (holder, spans[-1][1], tick, spans[-1][3])
        else:
            spans.append((holder, tick, tick, lock.token))
    colors = {"A": "#74c0fc", "B": "#ffc9c9", "free": "#e9ecef"}
    for holder, s, e, tok in spans:
        if e <= s:
            continue
        ax.barh(0, e - s, left=s, height=0.5, color=colors[holder],
                edgecolor="#495057")
        if holder != "free":
            ax.text((s + e) / 2, 0, f"{holder}\n(token={tok})",
                    ha="center", va="center", fontsize=8)
    ax.set_yticks([0])
    ax.set_yticklabels(["lock"])
    ax.axvline(10, color="#e03131", lw=1.2, linestyle="--")
    ax.text(10.2, 0.42, "A pauses > TTL", color="#e03131", fontsize=8)
    ax.set_title("lease lock timeline: expiry hands the lock over",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 下图：fencing 拒绝旧令牌 ---
    ax = axes[1]
    store = ll.FencedStorage()
    writes = [(2, "B write #1", True), (3, "B write #2", True),
              (1, "A stale write", False), (2, "A replayed", False)]
    ys = []
    for i, (tok, label, _) in enumerate(writes):
        ok = store.write(tok, "k", label)
        ax.barh(i, 1, left=0, height=0.55,
                color="#8ce99a" if ok else "#ffa8a8", edgecolor="#495057")
        ax.text(0.5, i, f"token={tok}  {label} -> "
                f"{'ACCEPT' if ok else 'REJECT'}",
                ha="center", va="center", fontsize=8.5)
    ax.set_yticks([])
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    ax.set_title("fenced storage: writes with stale tokens are rejected",
                 fontsize=11)
    ax.spines[["top", "right", "bottom", "left"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_lock.png")
    fig.suptitle("lease lock: expiry, renewal, and fencing tokens",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
