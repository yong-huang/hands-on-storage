"""viz.py —— 18_raft 独立可视化：各节点角色时间线"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import raft as rf

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)

ROLE_COLOR = {"follower": "#d3f9d8", "candidate": "#ffe066",
              "leader": "#74c0fc"}


def main():
    c = rf.RaftCluster()
    rf.run_until(lambda: c.leader is not None, c)
    rf.run_until(lambda: c.nodes[c.leader].commit_index >= 2, c)
    old = c.leader
    c.nodes[old].role = "follower"
    c.nodes[old].timeout = 10**9
    c.leader = None
    rf.run_until(lambda: c.leader is not None and c.leader != old, c)

    fig, ax = plt.subplots(figsize=(12, 4.6))
    for n in c.nodes:
        hist = n.role_history + [(c.tick, n.role)]
        for (t0, role), (t1, _) in zip(hist, hist[1:]):
            ax.barh(n.nid, t1 - t0, left=t0, height=0.6,
                    color=ROLE_COLOR[role], edgecolor="#495057", lw=0.5)
            if t1 - t0 > 4:
                ax.text(t0 + (t1 - t0) / 2, n.nid, role[0].upper(),
                        ha="center", va="center", fontsize=8)
    ax.set_yticks(range(rf.N_NODES))
    ax.set_yticklabels([f"node-{i}" for i in range(rf.N_NODES)], fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel("tick")
    handles = [plt.Rectangle((0, 0), 1, 1, fc=c, ec="#495057")
               for c in ROLE_COLOR.values()]
    ax.legend(handles, ROLE_COLOR.keys(), fontsize=9, loc="upper right")
    ax.set_title("Raft roles over time (seed 42): election -> replication "
                 "-> failover -> re-election", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_roles.png")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
