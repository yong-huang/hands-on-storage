"""14_consistent_hash —— 一致性哈希：节点增删只迁移 1/N

教学目标：键 -> 节点 的映射，朴素取模 `hash(key) % N` 在 N 变化时几乎全部
失效；一致性哈希把键和节点都摆到一个环上，键顺时针找最近节点——节点增删
只影响相邻弧段，迁移量约 1/N。虚拟节点（vnode）解决负载倾斜。

运行：python consistent_hash.py
"""
from __future__ import annotations

import bisect
import hashlib
import random
import zlib


def _hash(s: str) -> int:
    return zlib.crc32(s.encode()) & 0xFFFFFFFF


class HashRing:
    """一致性哈希环：虚拟节点 + 二分查找顺时针寻址"""

    def __init__(self, nodes: list[str], vnodes: int = 100):
        self.vnodes = vnodes
        self.ring: list[tuple[int, str]] = []      # (hash, node)
        self.sorted_keys: list[int] = []
        for n in nodes:
            self.add_node(n)

    def add_node(self, node: str) -> None:
        for i in range(self.vnodes):
            h = _hash(f"{node}#vn{i}")
            self.ring.append((h, node))
        self.ring.sort()
        self.sorted_keys = [h for h, _ in self.ring]

    def remove_node(self, node: str) -> None:
        self.ring = [(h, n) for h, n in self.ring if n != node]
        self.sorted_keys = [h for h, _ in self.ring]

    def get_node(self, key: str) -> str:
        h = _hash(key)
        i = bisect.bisect_right(self.sorted_keys, h) % len(self.ring)
        return self.ring[i][1]

    def nodes(self) -> list[str]:
        return sorted({n for _, n in self.ring})


def migration_ratio(before: dict[str, str], after: dict[str, str]) -> float:
    moved = sum(1 for k, v in before.items() if after[k] != v)
    return moved / len(before)


def demo():
    random.seed(42)
    keys = [f"key-{i}" for i in range(1000)]
    placement = {k: _hash(k) for k in keys}        # 键的哈希值（确定性）

    print("=" * 60)
    print("[对比实验] 1000 个键，3 -> 4 节点")

    # ---- 朴素取模 ----
    def modulo_place(key: str, n: int) -> str:
        return f"node-{_hash(key) % n}"

    mod_before = {k: modulo_place(k, 3) for k in keys}
    mod_after = {k: modulo_place(k, 4) for k in keys}
    mod_ratio = migration_ratio(mod_before, mod_after)
    print(f"取模哈希:      迁移 {mod_ratio:.1%}（几乎全部重排）")

    # ---- 一致性哈希 ----
    ring = HashRing(["node-0", "node-1", "node-2"])
    ch_before = {k: ring.get_node(k) for k in keys}
    ring.add_node("node-3")
    ch_after = {k: ring.get_node(k) for k in keys}
    ch_ratio = migration_ratio(ch_before, ch_after)
    owners = {n: sum(1 for v in ch_after.values() if v == n)
              for n in ring.nodes()}
    print(f"一致性哈希:    迁移 {ch_ratio:.1%}（理论值约 1/(3+1)=25%）")
    print(f"              4 节点负载: {owners}")

    # 删除一个节点
    ring.remove_node("node-1")
    ch_del = {k: ring.get_node(k) for k in keys}
    del_ratio = migration_ratio(ch_after, ch_del)
    print(f"删除 node-1:   迁移 {del_ratio:.1%}（只有它的弧段要搬家）")

    # 虚拟节点 vs 物理单点
    plain = HashRing(["a", "b", "c"], vnodes=1)
    counts = {n: 0 for n in "abc"}
    for i in range(3000):
        counts[plain.get_node(f"k{i}")] += 1
    print(f"1 vnode 负载: {counts}（倾斜可达数倍）")
    vnode = HashRing(["a", "b", "c"], vnodes=200)
    counts = {n: 0 for n in "abc"}
    for i in range(3000):
        counts[vnode.get_node(f"k{i}")] += 1
    print(f"200 vnode 负载: {counts}（样本小时仍有波动，vnode 越多越平）")


if __name__ == "__main__":
    demo()
