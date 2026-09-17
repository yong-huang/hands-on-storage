"""viz.py —— 07_bfs_dfs 独立可视化：遍历顺序标注的树形对比图"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import bfs_dfs as bd

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


def layout(root, x0=0.0, x1=1.0, depth=0, pos=None):
    """简单树形布局：叶子均分横轴，父节点取孩子中点"""
    pos = pos if pos is not None else {}
    kids = root.children
    if not kids:
        pos[id(root)] = ((x0 + x1) / 2, -depth)
        return pos
    w = (x1 - x0) / len(kids)
    for i, k in enumerate(kids):
        layout(k, x0 + i * w, x0 + (i + 1) * w, depth + 1, pos)
    xs = [pos[id(k)][0] for k in kids]
    pos[id(root)] = (sum(xs) / len(xs), -depth)
    return pos


def draw(ax, root, order, title):
    pos = layout(root)
    for node in walk(root):
        for c in node.children:
            ax.plot([pos[id(node)][0], pos[id(c)][0]],
                    [pos[id(node)][1], pos[id(c)][1]],
                    color="#c9d1d9", lw=1.2, zorder=1)
    n = len(order)
    for i, node in enumerate(order):
        x, y = pos[id(node)]
        shade = plt.cm.viridis(i / max(n - 1, 1))
        face = "#a5d6ff" if node.is_dir else "#d2f5d2"
        ax.scatter([x], [y], s=620, c=[face], edgecolors=[shade],
                   linewidths=3.0, zorder=2)
        ax.text(x, y, f"{i}", ha="center", va="center", fontsize=7,
                color="#1f2328", zorder=3)
        ax.text(x, y - 0.32, node.name, ha="center", va="top", fontsize=6,
                color="#57606a")
    ax.set_title(title, fontsize=11)
    ax.axis("off")


def walk(root):
    stack, out = [root], []
    while stack:
        n = stack.pop()
        out.append(n)
        stack.extend(n.children)
    return out


def main():
    data = bd.demo()
    root = data["root"]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2))
    draw(axes[0], root, data["bfs"],
         f"BFS 层序（队列）· 共 {len(data['bfs'])} 节点")
    draw(axes[1], root, data["dfs"],
         f"DFS 先序（栈）· 同一棵树")
    fig.suptitle("目录树遍历顺序对比（编号 = 访问次序，色圈深浅 = 先后）",
                 fontsize=13, fontweight="bold")
    out = os.path.join(OUT_DIR, "viz_traversal.png")
    fig.tight_layout()
    fig.savefig(out, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out}")


if __name__ == "__main__":
    main()
