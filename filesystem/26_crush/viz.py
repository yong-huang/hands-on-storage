"""viz.py —— 26_crush 独立可视化：OSD 负载分布与宕机重映射"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import crush as cr

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))

    crush = cr.CrushMap()
    for i in range(4):
        crush.add_host(f"host-{i}", 3)
    objects = [f"obj-{i:04d}" for i in range(8000)]
    placement, pg_objects = cr.distribute(crush, objects, n_pg=256)

    # --- 左图：OSD 负载柱状图 ---
    ax = axes[0]
    load = {o: 0 for o in crush.all_osds()}
    for pg, osds in placement.items():
        for o in osds:
            load[o] += len(pg_objects[pg])
    names = list(load)
    vals = [load[n] for n in names]
    colors = {0: "#74c0fc", 1: "#8ce99a", 2: "#ffd8a8", 3: "#fcc2d7"}
    ax.bar(names, vals, color=[colors[int(n[5])] if n[5].isdigit() else colors[0] for n in names],
            edgecolor="#495057")
    ax.axhline(sum(vals) / len(vals), color="#e03131", lw=1.2,
               linestyle="--")
    ax.text(11.4, sum(vals) / len(vals) + 40, "ideal",
            color="#e03131", fontsize=8, ha="right")
    ax.set_ylabel("objects hosted (x3 replicas)")
    ax.tick_params(axis="x", rotation=45, labelsize=7)
    ax.set_title("OSD load across 4 hosts (256 PG, straw-style)",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    # --- 右图：宕机重映射 ---
    ax = axes[1]
    dead = set(crush.hosts["host-0"])
    affected = [pg for pg, osds in placement.items() if dead & set(osds)]
    untouched = len(placement) - len(affected)
    bars = ax.bar(["untouched", "remapped"],
                  [untouched, len(affected)],
                  color=["#8ce99a", "#ffe066"], edgecolor="#495057")
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 4,
                str(int(b.get_height())), ha="center", fontsize=11)
    ax.set_ylabel("PGs (of 256)")
    ax.set_title("host-0 dies: PGs with a replica there are remapped",
                 fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

    out = os.path.join(OUT_DIR, "viz_crush.png")
    fig.suptitle("CRUSH: computed placement, no metadata server",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
