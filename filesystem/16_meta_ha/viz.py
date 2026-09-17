"""viz.py —— 16_meta_ha 独立可视化：接管时间线"""
import os
import time
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import meta_ha as mh

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    cluster = mh.Cluster()
    primary = mh.MetaNode("meta", "primary", cluster)
    backup = mh.MetaNode("meta", "backup", cluster)
    primary.start(); backup.start()
    t_start = time.monotonic()
    time.sleep(0.25)
    primary.stop_flag = True
    primary.join(timeout=0.5)
    with cluster.lock:
        cluster.primary_alive = False
    backup.join(timeout=2.0)
    t_kill = None
    events = [(name, t - t_start, ep) for name, t, ep in cluster.history]
    # 找到第一次续约缺失点作为 kill 时刻（最后一次 renew 之后）
    renews = [t for name, t, ep in events if name == "renew"]
    t_kill = renews[-1] + mh.HEARTBEAT if renews else 0
    takeover = next((t for name, t, ep in events if name == "takeover"), None)

    fig, ax = plt.subplots(figsize=(11, 4))
    ax.axvspan(0, t_kill, color="#d3f9d8", alpha=0.6)
    ax.axvspan(t_kill, events[-1][1] + 0.05, color="#ffe3e3", alpha=0.6)
    ax.plot(renews, [1] * len(renews), "o", color="#2f9e44", ms=6,
            label="primary lease renew")
    if takeover:
        ax.axvline(t_kill, color="#e03131", lw=1.6, linestyle="--")
        ax.text(t_kill + 0.005, 1.28, "primary killed", color="#e03131",
                fontsize=9)
        ax.axvline(takeover, color="#1971c2", lw=1.6)
        ax.text(takeover + 0.004, 0.72,
                f"backup takes over (RTO {1000*(takeover-t_kill):.0f}ms)",
                color="#1971c2", fontsize=9)
    ax.set_yticks([0.75, 1.25])
    ax.set_yticklabels(["backup", "primary"], fontsize=10)
    ax.set_xlabel("time (s, monotonic)")
    ax.set_ylim(0.5, 1.5)
    ax.legend(loc="center left", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title("lease expiry drives the takeover: epoch bumped, old "
                 "primary fenced", fontsize=11)

    out = os.path.join(OUT_DIR, "viz_takeover.png")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
