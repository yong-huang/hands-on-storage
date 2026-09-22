"""
一致性哈希数据分布 — Consistent Hashing

哈希环上的数据分布：key 与虚拟节点（vnode）同环排序，
key 归顺时针遇到的第一个 vnode 所有。节点增删只让相邻弧段易主，
其余 key 原地不动——对比 hash % N 取模的"全体重排"，迁移量从 ~75% 降到 ~1/N。

核心概念:
- 哈希环: hash(key) 与 hash(node#vnode_i) 映到同一 [0, 2^32) 环上
- 虚拟节点: 每物理节点撒 V 个 vnode（默认 100），把环切细以抹平负载不均
- 归属规则: key 顺时针遇到的第一个 vnode 即其物理节点（bisect 二分查找）
- 迁移统计: 节点增删前后对全部 key 重算归属，统计需要移动的比例
- 对照组: hash(key) % N 取模——同一个哈希函数，换一种映射方式
  节点数 3→4 时约 75% 的 key 换主，这正是分布式存储要避免的全量重排

用法: python3 consistent_hash.py   # 跑一遍演示剧本，打印分布与迁移对比报告
"""

import bisect
import hashlib
from dataclasses import dataclass, field

N_KEYS = 10_000   # 演示用的块 key 数量
VNODES = 100      # 每物理节点的虚拟节点数


def _hash(s: str) -> int:
    """MD5 截断为 32 位整数——key 与 vnode 共用同一哈希空间。"""
    return int(hashlib.md5(s.encode()).hexdigest()[:8], 16)


class ConsistentHash:
    """哈希环：每物理节点 V 个 vnode，key 归顺时针首个 vnode。"""

    def __init__(self, nodes: list[str] | None = None, vnodes: int = VNODES):
        self.vnodes = vnodes
        self.nodes: set[str] = set()
        self.ring: dict[int, str] = {}      # vnode 哈希值 -> 物理节点
        self._sorted: list[int] = []        # 环上哈希值的有序表（bisect 用）
        for n in nodes or []:
            self.add_node(n)

    # -- 环维护 --------------------------------------------------
    def _add_vnodes(self, node: str) -> None:
        for i in range(self.vnodes):
            self.ring[_hash(f"{node}#vnode-{i}")] = node
        self._sorted = sorted(self.ring)

    def _drop_vnodes(self, node: str) -> None:
        for i in range(self.vnodes):
            self.ring.pop(_hash(f"{node}#vnode-{i}"), None)
        self._sorted = sorted(self.ring)

    def add_node(self, node: str) -> None:
        """节点上线：撒 V 个 vnode 上环，只接管相邻弧段。"""
        if node not in self.nodes:
            self.nodes.add(node)
            self._add_vnodes(node)

    def remove_node(self, node: str) -> None:
        """节点下线：摘掉它的 vnode，弧段被顺时针后继接管。"""
        if node in self.nodes:
            self.nodes.discard(node)
            self._drop_vnodes(node)

    # -- 归属查找 ------------------------------------------------
    def get_node(self, key: str) -> str | None:
        """key 顺时针遇到的第一个 vnode 的物理节点；空环返回 None。"""
        if not self.ring:
            return None
        h = _hash(key)
        idx = bisect.bisect_right(self._sorted, h)
        if idx == len(self._sorted):   # 绕回环起点
            idx = 0
        return self.ring[self._sorted[idx]]

    def vnode_positions(self) -> dict[str, list[float]]:
        """各物理节点的 vnode 落点（归一化到 [0,1)，供可视化）。"""
        pos: dict[str, list[float]] = {n: [] for n in self.nodes}
        for h, node in self.ring.items():
            pos[node].append(h / 2**32)
        for lst in pos.values():
            lst.sort()
        return pos


def build_assignment(ring: ConsistentHash, keys: list[str]) -> dict[str, str]:
    """对全部 key 重算归属——节点增删前后各跑一次，对比得迁移集合。"""
    return {k: ring.get_node(k) for k in keys}


def modulo_assignment(keys: list[str], n: int) -> dict[str, str]:
    """对照组：hash % N 取模。节点按编号 0..N-1 命名（node-0 等）。"""
    return {k: f"node-{_hash(k) % n}" for k in keys}


def migration_stats(old: dict[str, str], new: dict[str, str]) -> tuple[int, int, float]:
    """返回 (迁移块数, 总块数, 迁移率)。"""
    moved = sum(1 for k in old if old[k] != new[k])
    return moved, len(old), moved / len(old)


@dataclass
class DemoState:
    """演示剧本的最终状态——viz.py 复用它出图。"""
    keys: list[str]
    ring3: ConsistentHash                      # 3 节点环
    ring4: ConsistentHash                      # 加第 4 节点后的环
    assign3: dict[str, str] = field(repr=False, default_factory=dict)
    assign4: dict[str, str] = field(repr=False, default_factory=dict)
    assign_rm: dict[str, str] = field(repr=False, default_factory=dict)
    vnode4_pos: dict[str, list[float]] = field(default_factory=dict)  # 4 节点环 vnode 落点（删 node-B 前）
    removed_node: str = ""
    ch_add: tuple[int, int, float] = (0, 0, 0.0)   # 加节点: 一致性哈希迁移
    mod_add: tuple[int, int, float] = (0, 0, 0.0)  # 加节点: 取模迁移
    ch_rm: tuple[int, int, float] = (0, 0, 0.0)    # 删节点: 一致性哈希迁移
    mod_rm: tuple[int, int, float] = (0, 0, 0.0)   # 删节点: 取模迁移
    shares: dict[str, float] = field(default_factory=dict)  # 3 节点负载占比
    load_ratio: float = 1.0                    # 最大/最小负载比


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：3 节点分布 -> 加第 4 节点看迁移 -> 删节点验证 -> 负载占比。

    返回剧本终态（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    keys = [f"blk-{i:05d}" for i in range(N_KEYS)]
    nodes3 = ["node-A", "node-B", "node-C"]

    # 1) 3 节点建环，10000 个块 key 落环
    say("=" * 62)
    say("Consistent Hashing -- Demo Mode")
    say(f"  keys: {N_KEYS} 个块 key | 节点: {nodes3} | vnode/节点: {VNODES}")
    say("=" * 62)
    ring3 = ConsistentHash(nodes3, VNODES)
    assign3 = build_assignment(ring3, keys)
    shares = {n: 0.0 for n in nodes3}
    for owner in assign3.values():
        shares[owner] += 1
    shares = {n: c / N_KEYS for n, c in shares.items()}
    say("\n--- [1] 3 节点负载占比（vnode=100 把环切细） ---")
    for n, s in shares.items():
        bar = "#" * int(s * 50)
        say(f"  {n}  {s:6.1%}  {bar}")
    ratio = max(shares.values()) / min(shares.values())
    say(f"  最大/最小负载比: {ratio:.2f}x（理论 1.00x，vnode 抹平到 {ratio:.2f}x）")

    # 2) 加第 4 节点：一致性哈希 vs hash % N 的迁移率
    say("\n--- [2] 加第 4 节点 node-D：谁的 key 需要搬家？ ---")
    ring4 = ConsistentHash(nodes3, VNODES)
    ring4.add_node("node-D")
    vnode4_pos = ring4.vnode_positions()   # 删节点前的 4 节点环快照（供可视化）
    assign4 = build_assignment(ring4, keys)
    ch_add = migration_stats(assign3, assign4)
    mod_add = migration_stats(modulo_assignment(keys, 3), modulo_assignment(keys, 4))
    say(f"  一致性哈希: 迁移 {ch_add[0]:5d} / {ch_add[1]} = {ch_add[2]:.1%}"
        f"   （理论 ~1/4 = 25%，只有 node-D 的相邻弧段易主）")
    say(f"  hash % N : 迁移 {mod_add[0]:5d} / {mod_add[1]} = {mod_add[2]:.1%}"
        f"   （换模几乎全体重排）")

    # 3) 删节点：只迁被删节点的 key
    say("\n--- [3] 从 4 节点环删掉 node-B：其余 key 原地不动 ---")
    removed = "node-B"
    before = dict(assign4)
    ring4.remove_node(removed)
    assign_rm = build_assignment(ring4, keys)
    ch_rm = migration_stats(before, assign_rm)
    stale = [k for k, v in assign_rm.items() if v == removed]
    other_moved = sum(1 for k in keys
                      if before[k] != removed and before[k] != assign_rm[k])
    say(f"  迁移 {ch_rm[0]:5d} / {ch_rm[1]} = {ch_rm[2]:.1%}"
        f"（应≈node-B 的负载占比）| 残留指向被删节点: {len(stale)} 个"
        f" | 未受影响 key 被误迁: {other_moved} 个")
    mod_rm = migration_stats(modulo_assignment(keys, 4), modulo_assignment(keys, 3))

    # 4) 对比总表
    say("\n--- [4] 迁移率对比总表（同一批 10000 个块 key） ---")
    say(f"  {'场景':<10}{'hash % N':>12}{'一致性哈希':>12}{'节省':>10}")
    say(f"  {'加 1 节点':<10}{mod_add[2]:>11.1%}{ch_add[2]:>11.1%}"
        f"{(mod_add[2] - ch_add[2]):>10.1%}")
    say(f"  {'删 1 节点':<10}{mod_rm[2]:>11.1%}{ch_rm[2]:>11.1%}"
        f"{(mod_rm[2] - ch_rm[2]):>10.1%}")
    say("\n  口径诚实: 迁移率=归属发生变化的 key 比例；哈希环确定性映射，")
    say("  不含数据拷贝耗时；理论值加节点 ~N/(N+1) 保持不动、删节点只动 1/N。")

    return DemoState(
        keys=keys, ring3=ring3, ring4=ring4,
        assign3=assign3, assign4=assign4, assign_rm=assign_rm,
        vnode4_pos=vnode4_pos,
        removed_node=removed, ch_add=ch_add, mod_add=mod_add,
        ch_rm=ch_rm, mod_rm=mod_rm, shares=shares, load_ratio=ratio,
    )


if __name__ == "__main__":
    run_demo()
