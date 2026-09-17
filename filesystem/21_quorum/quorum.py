"""21_quorum —— Quorum 读写：N/W/R 的交集保证

教学目标：N 副本、写 W 份、读 R 份。当 W + R > N 时，读集合与最新写集合
必有交集——客户端总能读到"最新版本"。本实验用版本号单调递增的存储节点，
穷举 (N, W, R) 组合下的读写交错，验证：
  - R + W > N：任何交错都读不到旧值（强一致读）
  - R + W <= N：构造出"读到旧值"的交错（没有免费的一致性）

运行：python quorum.py
"""
from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field

random.seed(42)


@dataclass
class Node:
    nid: int
    store: dict[str, tuple[int, str]] = field(default_factory=dict)  # key -> (ver, val)

    def write(self, key: str, ver: int, val: str) -> None:
        cur = self.store.get(key, (0, ""))
        if ver >= cur[0]:                      # 节点只接受不回退的版本
            self.store[key] = (ver, val)

    def read(self, key: str) -> tuple[int, str]:
        return self.store.get(key, (0, ""))


def write_quorum(nodes: list[Node], ids: set[int], key: str, ver: int,
                 val: str) -> bool:
    for i in ids:
        nodes[i].write(key, ver, val)
    return True


def read_quorum(nodes: list[Node], ids: set[int], key: str) -> tuple[int, str]:
    """读 R 份，返回版本最大的（读修复留给写路径）"""
    best = (0, "")
    for i in ids:
        v = nodes[i].read(key)
        if v[0] > best[0]:
            best = v
    return best


def can_read_stale(n: int, w: int, r: int, trials: int = 400) -> bool:
    """随机交错下，是否存在'写后读不到最新'的案例"""
    stale_seen = False
    for t in range(trials):
        nodes = [Node(i) for i in range(n)]
        ver = 1
        w_ids = set(random.sample(range(n), w))
        write_quorum(nodes, w_ids, "k", ver, "new")
        r_ids = set(random.sample(range(n), r))
        got_ver, _ = read_quorum(nodes, r_ids, "k")
        if got_ver < ver:
            stale_seen = True
            break
    return stale_seen


def guaranteed_fresh(n: int, w: int, r: int) -> bool:
    """数学判定：W + R > N 则读写集合必相交"""
    return w + r > n


def demo():
    print("=" * 64)
    print(f"{'(N,W,R)':>9} | {'W+R>N':>5} | {'模拟结论':<22} | 匹配")
    print("-" * 64)
    for n, w, r in [(5, 3, 3), (5, 3, 2), (5, 2, 3), (5, 1, 5),
                    (3, 2, 2), (3, 1, 1), (5, 4, 2)]:
        theory = guaranteed_fresh(n, w, r)
        stale = can_read_stale(n, w, r)
        sim_fresh = not stale
        ok = "✓" if theory == sim_fresh else "✗"
        note = "读必新" if sim_fresh else "可读旧值(有交错)"
        print(f"({n},{w},{r})   | {str(theory):>5} | {note:<22} | {ok}")

    print("\n[演示] (5,3,2) 下构造一个读旧值交错：")
    nodes = [Node(i) for i in range(5)]
    w_ids = {0, 1, 2}                     # 写 {0,1,2}
    write_quorum(nodes, w_ids, "k", 2, "new")
    r_ids = {3, 4}                        # 读 {3,4}——与写集合完全不相交
    ver, val = read_quorum(nodes, r_ids, "k")
    print(f"  写 {sorted(w_ids)} (v=2)，读 {sorted(r_ids)} -> "
          f"读到 v={ver} ({val!r})  交集 |{sorted(w_ids)}∩{sorted(r_ids)}|=0")
    print("  W+R=5=N：交集可以为空 -> 旧值漏出")


if __name__ == "__main__":
    demo()
