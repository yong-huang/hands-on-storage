"""25_hdfs_flow —— HDFS 读写全流程：分块、流水线、就近读

教学目标：把实验 15（副本放置）与 17（流水线）拼成完整写路径，加上
HDFS 的读路径——一次 write() 与 read() 里，Client/NameNode/DataNode
各干了什么：
  写：Client 向 NameNode 申请块位置 -> 逐块流水线写 3 副本 -> ack 后回报
  读：NameNode 返回每块副本列表（按距离排序）-> Client 逐块就近读、按序拼装

运行：python hdfs_flow.py
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

random.seed(42)

BLOCK_SIZE = 100          # 每块 100 "字节"（教学单位）
REPLICATION = 3


@dataclass
class DataNode:
    name: str
    rack: str
    blocks: dict[str, str] = field(default_factory=dict)

    def store(self, blk: str, data: str) -> None:
        self.blocks[blk] = data


@dataclass
class NameNode:
    """块位置元数据：blk -> [DataNode 名单（按距离排序）]"""
    dns: dict[str, DataNode] = field(default_factory=dict)
    placement: dict[str, list[str]] = field(default_factory=dict)

    def allocate(self, blk: str, writer_rack: str) -> list[str]:
        """机架感知放置：写方机架 1 副本 + 远机架 2 副本（实验 15 策略）"""
        live = [d for d in self.dns.values()]
        local = [d.name for d in live if d.rack == writer_rack]
        remote_racks = sorted({d.rack for d in live} - {writer_rack})
        r1 = [d.name for d in live if d.rack == remote_racks[0]]
        r2 = [d.name for d in live if d.rack == remote_racks[1]]
        picks = [random.choice(local), random.choice(r1), random.choice(r2)]
        # 读顺序按距离：同机架在前
        picks.sort(key=lambda nm: 0 if self.dns[nm].rack == writer_rack else 1)
        self.placement[blk] = picks
        return picks

    def get_block_locations(self, blk: str) -> list[str]:
        return self.placement.get(blk, [])


class Client:
    def __init__(self, name: str, rack: str, nn: NameNode):
        self.name, self.rack, self.nn = name, rack, nn
        self.written: dict[str, list[str]] = {}   # file -> [blk ids]

    # ---- 写：分块 + 逐块流水线 ----
    def write(self, file: str, data: str) -> int:
        blocks = [data[i:i + BLOCK_SIZE]
                  for i in range(0, len(data), BLOCK_SIZE)]
        self.written[file] = []
        for i, chunk in enumerate(blocks):
            blk = f"{file}_blk{i}"
            pipeline = self.nn.allocate(blk, self.rack)
            for dn in pipeline:                    # 流水线写 3 副本
                self.nn.dns[dn].store(blk, chunk)
            self.written[file].append(blk)
        return len(blocks)

    # ---- 读：按块位置列表就近逐块拼装 ----
    def read(self, file: str) -> str:
        out = []
        for blk in self.written[file]:
            for dn in self.nn.get_block_locations(blk):   # 就近优先
                data = self.nn.dns[dn].blocks.get(blk)
                if data is not None:
                    out.append(data)
                    break
            else:
                raise RuntimeError(f"all replicas lost for {blk}")
        return "".join(out)

    # ---- 故障演练：丢一台 DataNode，读仍成功 ----
    def read_after_failure(self, file: str, dead: str) -> str:
        for blk in self.written[file]:
            locs = self.nn.get_block_locations(blk)
            assert dead in locs, "演练目标：每块都应在死节点上有副本"
            self.nn.placement[blk] = [x for x in locs if x != dead]
        return self.read(file)


def demo():
    nn = NameNode()
    for name, rack in [("dn-a1", "rack-a"), ("dn-b1", "rack-b"),
                       ("dn-b2", "rack-b"), ("dn-c1", "rack-c")]:
        nn.dns[name] = DataNode(name, rack)
    client = Client("client-1", "rack-a", nn)

    print("=" * 60)
    data = "".join(str(i % 10) for i in range(350))     # 350B -> 4 块
    n_blocks = client.write("job1.log", data)
    print(f"[写] 350B 分成 {n_blocks} 块，每块 {REPLICATION} 副本：")
    for blk in client.written["job1.log"]:
        print(f"  {blk}: {nn.get_block_locations(blk)}")

    got = client.read("job1.log")
    print(f"[读] 逐块就近拼装: {len(got)}B，内容一致: {got == data}")

    # 块位置的距离排序（读局部性）
    first = client.written["job1.log"][0]
    locs = nn.get_block_locations(first)
    print(f"[读局部性] {first} 的读顺序 {locs}"
          f"（同机架 rack-a 在前）")

    # 杀掉 dn-a1：每块少一份副本，读仍成功
    dead_data = nn.dns["dn-a1"].blocks
    got = client.read_after_failure("job1.log", "dn-a1")
    print(f"[容错] dn-a1 宕机（带走 {len(dead_data)} 个块副本）"
          f"-> 读回一致: {got == data}")
    print(f"[后续] NameNode 会指令补齐副本（实验 15 的 heal）")


if __name__ == "__main__":
    demo()
