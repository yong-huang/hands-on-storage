"""26_crush —— CRUSH 数据分布：Hash -> PG -> OSD，无需元数据中心

教学目标：Ceph 的 CRUSH 算法与 HDFS 的"NameNode 记位置"是两个流派：
CRUSH 让**任何节点**都能纯计算地回答"对象放在哪"：
  1. hash(object) -> PG（placement group，分组的哈希桶）
  2. 每个 PG 通过 CRUSH 规则（ OSD 树 + 权重 + 故障域）选出主/副本 OSD
  3. 副本跨主机放置；OSD 宕机只影响落在其上的 PG，其余纹丝不动

本实验实现简化版 CRUSH（straw 风格的加权选择），验证均匀性、跨主机副本、
宕机后的重映射比例。

运行：python crush.py
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

random.seed(42)


def h(s: str) -> int:
    return int(hashlib.md5(s.encode()).hexdigest(), 16)


@dataclass
class CrushMap:
    hosts: dict[str, list[str]] = field(default_factory=dict)  # host -> [osd]

    def add_host(self, host: str, n_osd: int):
        self.hosts[host] = [f"{host}~osd{i}" for i in range(n_osd)]

    def all_osds(self) -> list[str]:
        return [o for l in self.hosts.values() for o in l]

    def osd_host(self, osd: str) -> str:
        return osd.split("~")[0]

    # ---- 简化版 CRUSH（straw 风格）：每个候选 OSD 独立抽一个哈希"签"，
    #      取签最大者；已选主机的候选直接出局（跨主机约束）----
    def select(self, pg: str, size: int = 3) -> list[str]:
        picks = []
        for _ in range(size):
            candidates = [o for o in self.all_osds()
                          if self.osd_host(o) not in
                          {self.osd_host(p) for p in picks}]
            if not candidates:
                break
            winner = max(candidates, key=lambda o: h(f"{pg}:{o}"))
            picks.append(winner)
        return picks

    def pg_count(self, n_pg: int) -> list[str]:
        return [f"pg-{i}" for i in range(n_pg)]


def distribute(crush: CrushMap, objects: list[str], n_pg: int = 64):
    pgs = crush.pg_count(n_pg)
    placement: dict[str, list[str]] = {}
    pg_objects: dict[str, list[str]] = {p: [] for p in pgs}
    for obj in objects:
        pg = pgs[h(obj) % n_pg]
        if pg not in placement:
            placement[pg] = crush.select(pg)
        pg_objects[pg].append(obj)
    return placement, pg_objects


def demo():
    crush = CrushMap()
    for i in range(4):
        crush.add_host(f"host-{i}", 3)      # 4 主机 x 3 OSD = 12 OSD
    objects = [f"obj-{i:04d}" for i in range(8000)]

    print("=" * 60)
    print("拓扑: 4 host x 3 OSD = 12 OSD，256 个 PG")

    placement, pg_objects = distribute(crush, objects, n_pg=256)
    # 均匀性：各 OSD 承载的对象数
    load = {o: 0 for o in crush.all_osds()}
    for pg, osds in placement.items():
        for o in osds:
            load[o] += len(pg_objects[pg])
    vals = sorted(load.values())
    print(f"[均匀性] 每对象 3 副本，OSD 负载 min={vals[0]} max={vals[-1]} "
          f"均值={sum(vals)//len(vals)}（max/min={vals[-1]/vals[0]:.2f}）")

    # 跨主机副本
    cross = sum(1 for osds in placement.values()
                if len({crush.osd_host(o) for o in osds}) == 3)
    print(f"[跨主机] {cross}/{len(placement)} 个 PG 的 3 副本分布在 3 台主机")

    # 宕机重映射：杀掉 host-0 的所有 OSD，只统计受影响 PG
    dead = set(crush.hosts["host-0"])
    affected = [pg for pg, osds in placement.items() if dead & set(osds)]
    new_placement = {}
    for pg in (p for p in placement if p not in affected):
        new_placement[pg] = placement[pg]
    tmp = CrushMap({k: v for k, v in crush.hosts.items() if k != "host-0"})
    for pg in affected:
        new_placement[pg] = tmp.select(pg)
    moved = sum(1 for pg in affected
                if set(new_placement[pg]) != set(placement[pg]))
    print(f"[宕机] host-0 全下线: {len(affected)}/{len(placement)} 个 PG 受影响"
          f"（3 副本下大概率有一份在它身上；只有 "
          f"{len(placement)-len(affected)} 个 PG 完全避开它，纹丝不动）")
    print(f"[恢复] 受影响 PG 全部重映射到存活 OSD: {moved}/{len(affected)} 完成")
    print(f"[OK] 无元数据中心：每个节点都能算出同一份 placement")


if __name__ == "__main__":
    demo()
