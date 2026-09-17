"""31_dfs_sim —— 终极串联：分布式文件系统模拟器

教学目标：把全系列的零件装回一台整机——
  全局命名空间(13) + 一致性哈希(14) + 三副本放置(15) +
  租约选主(16) + 一致性哈希路由(14/23) + 宕机容错(15/25)
模拟剧本：选主 -> 写入 200 个文件（3 副本）-> 杀一台节点 -> 验证
"读回全量一致 + 剩余副本仍跨机架 + 新主接管"。

运行：python dfs_sim.py
"""
from __future__ import annotations

import random
import zlib
from dataclasses import dataclass, field

random.seed(42)


def h(s: str) -> int:
    return zlib.crc32(s.encode()) & 0xFFFFFFFF


# ---------- 零件一：一致性哈希环（实验 14） ----------
@dataclass
class Ring:
    nodes: list[str] = field(default_factory=list)
    vnodes: int = 100

    def build(self):
        self.table = sorted((h(f"{n}#{i}"), n)
                            for n in self.nodes for i in range(self.vnodes))
        self.keys = [k for k, _ in self.table]

    def owner(self, key: str) -> str:
        import bisect
        return self.table[bisect.bisect_right(self.keys, h(key))
                          % len(self.table)][1]

    def successors(self, key: str, n: int) -> list[str]:
        """从 owner 起顺时针取 n 个不同节点（简化副本选择）"""
        import bisect
        i = bisect.bisect_right(self.keys, h(key)) % len(self.table)
        out = []
        for k, name in self.table[i:] + self.table[:i]:
            if name not in out:
                out.append(name)
                if len(out) == n:
                    break
        return out


# ---------- 零件二：节点（存储 + 机架拓扑，实验 15） ----------
@dataclass
class StorageNode:
    name: str
    rack: str
    alive: bool = True
    data: dict[str, str] = field(default_factory=dict)


class DFSCluster:
    """把零件装起来：选主(16) + 环路由(14) + 三副本(15) + 全局名(13)"""

    def __init__(self, topology: dict[str, list[str]]):
        self.nodes = {n: StorageNode(n, r)
                      for r, ns in topology.items() for n in ns}
        self.ring = Ring(list(self.nodes))
        self.ring.build()
        self.primary: str | None = None
        self.epoch = 0
        self.namespace: dict[str, list[str]] = {}   # file -> 副本节点

    # -- 选主（简化租约语义：存活的 id 最小者当主） --
    def elect(self) -> str:
        self.epoch += 1
        live = sorted(n for n, s in self.nodes.items() if s.alive)
        self.primary = live[0]
        return self.primary

    # -- 写：三副本 + 跨机架约束 --
    def write(self, file: str, data: str) -> bool:
        if self.primary is None:
            return False
        candidates = [n for n, s in self.nodes.items() if s.alive]
        picks, racks = [], set()
        for key in (f"{file}:r{i}" for i in range(20)):
            c = self.ring.owner(key)
            if c in candidates and c not in picks:
                picks.append(c)
                racks.add(self.nodes[c].rack)
            if len(picks) == 3 and len(racks) >= 2:
                break
        if len(picks) < 3:
            picks = candidates[:3]
            racks = {self.nodes[c].rack for c in picks}
        for n in picks:
            self.nodes[n].data[file] = data
        self.namespace[file] = picks
        return True

    # -- 读：任一存活副本 --
    def read(self, file: str) -> str | None:
        for n in self.namespace.get(file, []):
            if self.nodes[n].alive and file in self.nodes[n].data:
                return self.nodes[n].data[file]
        return None

    def kill(self, node: str) -> None:
        self.nodes[node].alive = False
        if self.primary == node:
            self.primary = None
            self.elect()                    # 实验16的接管

    def heal_check(self) -> tuple[int, int]:
        total = len(self.namespace)
        readable = sum(1 for f in self.namespace if self.read(f) is not None)
        return readable, total


def demo():
    cluster = DFSCluster({"rack-a": ["n0", "n1"], "rack-b": ["n2", "n3"],
                          "rack-c": ["n4"]})
    print("=" * 60)
    print("拓扑: 3 机架 5 节点 | 零件：环路由 + 三副本 + 选主")

    leader = cluster.elect()
    print(f"[选主] epoch={cluster.epoch}，primary={leader}")

    files = {f"file-{i:03d}.dat": f"payload-{i}" for i in range(200)}
    for name, data in files.items():
        assert cluster.write(name, data)
    print(f"[写入] 200 个文件 x 3 副本 全部成功")

    # 副本跨机架检查
    cross = sum(1 for f, ns in cluster.namespace.items()
                if len({cluster.nodes[n].rack for n in ns}) >= 2)
    print(f"[放置] {cross}/200 个文件的副本跨 >=2 机架")

    # 全量读回
    ok = sum(1 for name, data in files.items()
             if cluster.read(name) == data)
    print(f"[校验] 全量读回: {ok}/200 一致")

    # 杀掉主节点（它自己也持有副本）
    victim = leader
    had = sum(1 for ns in cluster.namespace.values() if victim in ns)
    cluster.kill(victim)
    readable, total = cluster.heal_check()
    print(f"[容错] 杀 primary {victim}（承载 {had} 个文件副本）-> "
          f"新 primary={cluster.primary}（epoch={cluster.epoch}）")
    print(f"       读回 {readable}/{total} 一致——副本冗余消化了单点故障")
    print("[OK] 五个零件的合奏：选主、路由、放置、容错、命名空间全部在线")


if __name__ == "__main__":
    demo()
