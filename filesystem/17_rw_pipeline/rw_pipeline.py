"""17_rw_pipeline —— GFS 式流水线写与最近副本读

教学目标：三副本怎么高效写、就近读？关键资源是**客户端上行链路**：
星型模式每个字节都要从客户端发 3 遍；流水线（client -> dn1 -> dn2 -> dn3）
只在客户端链路上跑 1 遍，其余字节走 DataNode 之间更宽的内部链路。
读路径则按距离排序，就近副本读。

本实验用"单进程内模拟网络"（按链路带宽折算传输时间）做对照实验。

运行：python rw_pipeline.py
"""
from __future__ import annotations

from dataclasses import dataclass

CLIENT_UPLINK = 12.0        # 客户端上行带宽 MB/s（最稀缺的资源）


@dataclass
class DataNode:
    name: str
    rack: str
    link: float                  # 该节点入口链路带宽 MB/s


def transfer_mb_time(data_mb: float, mbps: float) -> float:
    """按带宽折算传输时间（秒）"""
    return data_mb / mbps


def pipeline_write(nodes: list[DataNode], data_mb: float) -> dict:
    """链式流水线：client 上行只发 1 份，DataNode 边收边转发"""
    t = transfer_mb_time(data_mb, CLIENT_UPLINK)  # 首跳走客户端上行
    hops = [f"client->{nodes[0].name}"]
    prev = nodes[0].name
    for n in nodes[1:]:                          # 之后各跳走内部链路
        t += transfer_mb_time(data_mb, n.link)
        hops.append(f"{prev}->{n.name}")
        prev = n.name
    return {"mode": "pipeline", "time": t, "hops": hops,
            "acks": [n.name for n in nodes]}


def star_serial(nodes: list[DataNode], data_mb: float) -> dict:
    """星型串行：客户端逐份上传 3 副本——上行链路跑 3 遍数据"""
    t = 3 * transfer_mb_time(data_mb, CLIENT_UPLINK)
    return {"mode": "star-serial", "time": t,
            "acks": [n.name for n in nodes]}


def star_parallel(nodes: list[DataNode], data_mb: float) -> dict:
    """星型并发：客户端同时上传 3 份——上行链路被 3 份均分"""
    t = 3 * transfer_mb_time(data_mb, CLIENT_UPLINK)   # 上行饱和，总时长相同
    return {"mode": "star-parallel", "time": t,
            "acks": [n.name for n in nodes]}


def read(nearest: DataNode, far: DataNode) -> dict:
    """读路径对比：最近副本 vs 最远副本（跨机架）"""
    return {"nearest": (nearest.name, nearest.link),
            "farthest": (far.name, far.link)}


def demo():
    dns = [
        DataNode("dn-a1", "rack-a", link=54.0),   # 与客户端同机架，链路快
        DataNode("dn-b1", "rack-b", link=30.0),   # 跨机架内部链路更宽
        DataNode("dn-c1", "rack-c", link=30.0),
    ]
    print("=" * 60)
    print(f"拓扑: client 上行 {CLIENT_UPLINK:.0f}MB/s | "
          f"dn-a1(54, 同机架) dn-b1(30) dn-c1(30) MB/s")

    pw = pipeline_write(dns, 64)
    ss = star_serial(dns, 64)
    sp = star_parallel(dns, 64)
    print(f"\n[写] 流水线   {' -> '.join(pw['hops'])}: {pw['time']:5.2f}s"
          f"  acks={pw['acks']}")
    print(f"[写] 星型串行 (上行跑 3 遍数据):   {ss['time']:5.2f}s")
    print(f"[写] 星型并发 (上行被 3 份均分):   {sp['time']:5.2f}s")
    print(f"[结论] 流水线 vs 星型: {ss['time']/pw['time']:.2f}x ——"
          f" 客户端上行只跑 1 遍数据")

    rd = read(dns[0], dns[2])
    t_near = 64 / rd['nearest'][1]
    t_far = 64 / rd['farthest'][1]
    print(f"\n[读] 最近副本 {rd['nearest'][0]}: {t_near:.2f}s | "
          f"最远 {rd['farthest'][0]}: {t_far:.2f}s "
          f"（最近副本快 {t_far/t_near:.1f}x）")
    print("[OK] 写省客户端上行，读省跨机架带宽——流水线 + 就近读")


if __name__ == "__main__":
    demo()
