"""15_replica_placement —— 副本放置：跨机架的三副本与补齐

教学目标：3 副本不是"随便找 3 台"——HDFS 的经典策略：
  第 1 副本：写方本机（或随机）
  第 2 副本：另一个机架
  第 3 副本：与第 2 同机架的另一台节点
本实验实现该策略 + 故障后的补齐（从存活副本重复制），并验证：
每个文件 3 副本、跨机架分布、杀掉一整台机架后数据仍存活。

运行：python replica_placement.py
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

random.seed(42)


@dataclass
class Node:
    name: str
    rack: str
    alive: bool = True


class Cluster:
    """节点按机架组织；放置策略：本机架 1 + 其他机架 2"""

    def __init__(self, topology: dict[str, list[str]]):
        self.nodes = {n: Node(n, r)
                      for r, ns in topology.items() for n in ns}
        self.replicas: dict[str, set[str]] = {}      # file -> {node names}

    # ---- 放置策略 ----
    def place(self, file: str, writer_rack: str) -> set[str]:
        live = [n for n in self.nodes.values() if n.alive]
        local = [n for n in live if n.rack == writer_rack]
        remote = [n for n in live if n.rack != writer_rack]
        if not local or len({n.rack for n in remote}) < 1:
            raise RuntimeError("not enough live racks")
        picks = {random.choice(local).name}                      # 副本 1：写方机架
        rack2 = random.choice(list({n.rack for n in remote}))
        r2 = [n for n in remote if n.rack == rack2]
        picks.add(random.choice(r2).name)                        # 副本 2：远机架
        if len(r2) > 1:
            rest = [n for n in r2 if n.name not in picks]
            picks.add(random.choice(rest).name)                  # 副本 3：同机架另一台
        else:
            picks.add(random.choice(
                [n for n in remote if n.name not in picks]).name)
        self.replicas[file] = picks
        return picks

    # ---- 故障与补齐 ----
    def kill_node(self, node: str) -> list[str]:
        self.nodes[node].alive = False
        return sorted(f for f, ns in self.replicas.items() if node in ns)

    def heal(self) -> dict:
        """从存活副本为受损文件补齐 3 副本"""
        report = {"repaired": 0, "lost": []}
        live = [n for n in self.nodes.values() if n.alive]
        for file, ns in self.replicas.items():
            ns = {n for n in ns if self.nodes[n].alive}
            while len(ns) < 3:
                candidates = [n.name for n in live if n.name not in ns]
                if not candidates:
                    report["lost"].append(file)
                    break
                ns.add(random.choice(candidates))
            self.replicas[file] = ns
            report["repaired"] += 1
        return report

    # ---- 检查器 ----
    def files_on_racks(self, file: str) -> set[str]:
        return {self.nodes[n].rack for n in self.replicas[file]}

    def healthy_files(self) -> int:
        return sum(1 for ns in self.replicas.values()
                   if any(self.nodes[n].alive for n in ns))


def demo():
    cluster = Cluster({
        "rack-a": ["dn-a1", "dn-a2"],
        "rack-b": ["dn-b1", "dn-b2"],
        "rack-c": ["dn-c1", "dn-c2"],
    })
    print("=" * 56)
    print("拓扑: rack-a/b/c，每机架 2 台 DataNode")

    for i in range(6):
        f = f"block-{i}.log"
        picks = cluster.place(f, writer_rack="rack-a")
        print(f"place {f:<16} -> {sorted(picks)}  "
              f"racks={sorted(cluster.files_on_racks(f))}")

    files = list(cluster.replicas)
    cross = sum(1 for f in files if len(cluster.files_on_racks(f)) >= 2)
    print(f"\n[策略性质] {cross}/{len(files)} 个文件副本跨 >=2 机架")

    # 杀掉整台机架
    victims = []
    for n in ("dn-a1", "dn-a2"):
        victims += cluster.kill_node(n)
    print(f"kill rack-a 两台节点: 影响 {len(set(victims))}/{len(files)} 个文件")
    rep = cluster.heal()
    print(f"补齐: 修复 {rep['repaired']} 个文件，丢失 {rep['lost']}")
    print(f"幸存文件: {cluster.healthy_files()}/{len(files)}"
          f"（整机架没了，数据一个不丢——这就是机架感知的意义）")
    repaired_sample = files[0]
    print(f"例: {repaired_sample} 现在放在 "
          f"{sorted(cluster.replicas[repaired_sample])}")


if __name__ == "__main__":
    demo()
