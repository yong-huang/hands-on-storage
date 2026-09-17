"""07_bfs_dfs —— 目录树遍历：BFS 与 DFS 的对比实现与性质验证

教学目标：同一棵目录树，队列驱动的 BFS（层序）与栈驱动的 DFS（深度优先）
给出的访问顺序完全不同——find 命令的 -depth、拷贝目录时的层优先/深优先，
本质都是这两个算法的选择。

运行：python bfs_dfs.py        # 内置演示：构建固定树 -> 两种遍历 -> 打印顺序
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

random.seed(42)  # 树的结构固定，顺序可复现


@dataclass
class Node:
    """目录树节点：目录有 children，文件是叶子"""
    name: str
    is_dir: bool = False
    children: list["Node"] = field(default_factory=list)

    def __repr__(self) -> str:
        return ("d:" if self.is_dir else "f:") + self.name


def build_random_tree(depth_max: int = 4, fanout: tuple[int, int] = (1, 3)) -> Node:
    """构建一棵固定的随机目录树：根为目录，文件只出现在叶子层"""
    counter = {"dir": 0, "file": 0}

    def grow(name: str, depth: int) -> Node:
        if depth == depth_max or (depth > 0 and random.random() < 0.3):
            counter["file"] += 1
            return Node(f"file{counter['file']}.txt")
        counter["dir"] += 1
        node = Node(f"dir{counter['dir']}", is_dir=True)
        for _ in range(random.randint(*fanout)):
            node.children.append(grow(f"{node.name}", depth + 1))
        return node

    return grow("root", 0)


def bfs(root: Node) -> list[Node]:
    """广度优先（层序）：队列 FIFO——先入队的先展开，天然按层推进"""
    order, queue = [], deque([root])
    while queue:
        node = queue.popleft()          # 队列头出队：这就是"层"的来源
        order.append(node)
        queue.extend(node.children)     # 子节点进队尾
    return order


def dfs(root: Node, pre_order: bool = True) -> list[Node]:
    """深度优先：栈 LIFO——反转 children 入栈让首个孩子先出栈"""
    order, stack = [], [root]
    while stack:
        node = stack.pop()              # 栈顶弹栈：一头扎到底
        order.append(node)
        if pre_order:
            stack.extend(reversed(node.children))
    return order


def level_of(root: Node, target: Node) -> int:
    """节点在树中的深度（根为 0），用于验证 BFS 的分层性质"""
    if root is target:
        return 0
    for child in root.children:
        d = level_of(child, target)
        if d >= 0:
            return d + 1
    return -1


def demo() -> dict:
    root = build_random_tree()
    b_order, d_order = bfs(root), dfs(root)

    print("=" * 56)
    print(f"目录树规模：{len(b_order)} 个节点（含根目录）")
    print("\n--- BFS 层序（队列）前 12 个 ---")
    print("  " + " -> ".join(n.name for n in b_order[:12]) + " ...")
    print("\n--- DFS 先序（栈）前 12 个 ---")
    print("  " + " -> ".join(n.name for n in d_order[:12]) + " ...")

    # 分层性质：BFS 序列的 level 序列单调不减
    levels = [level_of(root, n) for n in b_order]
    monotonic = all(a <= b for a, b in zip(levels, levels[1:]))
    print(f"\n[BFS 性质] level 序列单调不减: {monotonic}")
    print(f"[DFS 性质] 首条路径一步到底: "
          f"{d_order[0].name} -> {d_order[1].name} -> ...（沿最左链下潜）")
    print(f"[共性] 两者访问的节点集合相同: {set(map(id, b_order)) == set(map(id, d_order))}")
    return {"root": root, "bfs": b_order, "dfs": d_order}


if __name__ == "__main__":
    demo()
