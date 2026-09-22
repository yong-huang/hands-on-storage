"""
一致性组快照 — Consistency Group Snapshot

实验 18 的克隆再好也只是单卷视角。真实业务是跨卷的：一笔转账 = 卷 A
扣 100 + 卷 B 加 100，如果两卷各拍各的快照（时间点不同），崩溃后各回
各的点，100 块钱就凭空消失了。一致性组（Consistency Group）用**一个
全局单调递增的 commit_seq** 给组内所有卷打上同一个原子点：要么都是
转账前，要么都是转账后——这就是崩溃一致性（crash consistency）。

核心概念:
- commit_seq: 全局时钟发出的组号，同一次组快照的所有卷 seq 相同；
  不同时刻的快照 seq 严格递增——seq 相同 = 同一原子点
- snapshot_group / restore_group: 组内所有卷一起拍、一起回
- 元数据成本: 组快照 = 各卷独立拷页之和，每卷成本与单卷快照同阶 O(页数)
- 反例教材: 只给单卷打快照，恢复后跨卷总量不守恒——钱凭空消失

用法: python3 consistency_group.py   # 跑一遍转账演示剧本，打印对账报告
"""

from dataclasses import dataclass, field


class CommitClock:
    """全局单调递增的逻辑时钟：每取一次号 seq += 1，绝不重复。"""

    def __init__(self) -> None:
        self._seq = 0

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    @property
    def current(self) -> int:
        return self._seq


@dataclass
class SnapMeta:
    """一个卷的快照元数据：名字、commit_seq、页拷贝、元数据操作数。"""
    name: str
    commit_seq: int
    pages: dict            # account -> balance（打快照那一刻的整页拷贝）
    meta_ops: int          # 元数据操作数 = 拷贝的条目数


class Volume:
    """账本卷：data 存各账户余额，可独立快照/恢复。"""

    def __init__(self, name: str, data: dict[str, int]):
        self.name = name
        self.data = dict(data)
        self.snapshots: dict[str, SnapMeta] = {}
        self.history: list[tuple] = []    # (tick, "write", account, delta)

    def write(self, account: str, delta: int, tick: int | None = None) -> None:
        self.data[account] = self.data.get(account, 0) + delta
        if tick is not None:
            self.history.append((tick, "write", account, delta))

    def total(self) -> int:
        return sum(self.data.values())

    def snapshot(self, name: str, commit_seq: int) -> SnapMeta:
        """单卷快照：整页拷贝，元数据操作数 = 条目数（与组内单卷相同）。"""
        meta = SnapMeta(name, commit_seq, dict(self.data), meta_ops=len(self.data))
        self.snapshots[name] = meta
        return meta

    def restore(self, name: str) -> int:
        """恢复到指定快照：页拷贝整体回写，快照本身保持可重复恢复。"""
        self.data = dict(self.snapshots[name].pages)
        return self.total()

    def total_at(self, name: str) -> int:
        return sum(self.snapshots[name].pages.values())


class ConsistencyGroup:
    """一致性组：一个全局 commit_seq 钉住组内所有卷的同一原子点。"""

    def __init__(self, name: str, clock: CommitClock):
        self.name = name
        self.clock = clock
        self.vols: list[Volume] = []
        self.snap_seqs: dict[str, int] = {}   # 组快照名 -> commit_seq

    def register(self, vol: Volume) -> None:
        self.vols.append(vol)

    def snapshot_group(self, name: str) -> int:
        """组快照：所有卷共用同一个 commit_seq（同一原子点）。"""
        seq = self.clock.next_seq()
        for vol in self.vols:
            vol.snapshot(name, seq)
        self.snap_seqs[name] = seq
        return seq

    def restore_group(self, name: str) -> dict[str, int]:
        """组恢复：所有卷一起回到该 commit_seq 的页面。"""
        if name not in self.snap_seqs:
            raise KeyError(f"组快照 {name} 不存在")
        return {vol.name: vol.restore(name) for vol in self.vols}


@dataclass
class DemoState:
    """演示终态 + 时间线，供 viz.py 复用出图。"""
    cg: ConsistencyGroup
    vol_a: Volume
    vol_b: Volume
    timeline: list = field(default_factory=list)   # (tick, kind, vol, detail)
    totals: dict = field(default_factory=dict)     # 关键节点的跨卷总量
    solo_freed: int = 0                            # 单卷恢复丢掉的钱


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：转账 -> 组快照/恢复（守恒）vs 单卷快照/恢复（丢钱）。"""
    def say(msg: str):
        if verbose:
            print(msg)

    clock = CommitClock()
    vol_a = Volume("vol-A", {"alice": 500, "bob": 200})      # 总 700
    vol_b = Volume("vol-b", {"carol": 300, "dave": 100})     # 总 400
    cg = ConsistencyGroup("cg-pay", clock)
    cg.register(vol_a)
    cg.register(vol_b)
    st = DemoState(cg=cg, vol_a=vol_a, vol_b=vol_b)
    timeline, totals = st.timeline, st.totals

    say("=" * 60)
    say("Consistency Group Snapshot -- Demo Mode（转账场景）")
    say("=" * 60)
    say(f"\n--- [0] 初始: A={vol_a.data} (总{vol_a.total()}) | "
        f"B={vol_b.data} (总{vol_b.total()}) | 跨卷总量 {vol_a.total() + vol_b.total()} ---")
    totals["初始"] = vol_a.total() + vol_b.total()

    say("\n--- [1] 转账开始（逻辑时间 tick1-tick4，两卷各拍各的单卷快照）---")
    vol_a.write("alice", -100, tick=1)                 # tick1: A 扣款
    timeline.append((1, "write", "A", "alice -100"))
    m_a = vol_a.snapshot("a_solo", clock.next_seq())   # tick2: A 的单卷快照
    timeline.append((2, "solo", "A", f"a_solo seq={m_a.commit_seq}"))
    m_b = vol_b.snapshot("b_solo", clock.next_seq())   # tick3: B 的单卷快照
    timeline.append((3, "solo", "B", f"b_solo seq={m_b.commit_seq}"))
    vol_b.write("carol", 100, tick=4)                  # tick4: B 入账
    timeline.append((4, "write", "B", "carol +100"))
    say(f"  A 单卷快照 a_solo: commit_seq={m_a.commit_seq}（扣款后 A 总 {vol_a.total()}）")
    say(f"  B 单卷快照 b_solo: commit_seq={m_b.commit_seq}（入账前 B 总 {vol_b.total_at('b_solo')}）")
    say(f"  两个单卷快照 seq 不同 -> 不是同一原子点（转账被拦腰截断）")
    say(f"  转账完成: A={vol_a.data} | B={vol_b.data} | 跨卷总量 {vol_a.total() + vol_b.total()}")
    totals["转账后"] = vol_a.total() + vol_b.total()

    say("\n--- [2] 一致性组快照（一个 commit_seq 钉住两卷）---")
    seq = cg.snapshot_group("payday")
    timeline.append((5, "group", "CG", f"payday seq={seq}"))
    meta_a = vol_a.snapshots["payday"].meta_ops
    meta_group = meta_a + vol_b.snapshots["payday"].meta_ops
    say(f"  commit_seq={seq} 同时落在 A、B 两卷（seq 相同 = 同一原子点）")
    say(f"  元数据操作数: 组快照 {meta_group} 页 = 2 卷 x 每卷 {meta_a} 页"
        f"（每卷成本与单卷快照同阶 O(页数)）")

    say("\n--- [3] 恢复对照实验 ---")
    vol_a.write("alice", 333, tick=6)                  # 脏写制造不一致
    timeline.append((6, "write", "A", "alice +333"))
    dirty = vol_a.total() + vol_b.total()
    say(f"  脏写 A.alice +333 后跨卷总量: {dirty}（<> 初始 {totals['初始']}）")
    totals["脏写后"] = dirty

    say("  (a) restore_group('payday'): 两卷一起回到 seq="
        f"{cg.snap_seqs['payday']}")
    cg.restore_group("payday")
    timeline.append((7, "restore", "CG", "restore_group"))
    good = vol_a.total() + vol_b.total()
    say(f"      A={vol_a.data} | B={vol_b.data} | 跨卷总量 {good} "
        f"{'== 守恒' if good == totals['初始'] else '!= 不守恒'}")
    totals["组恢复"] = good

    say("  (b) 反例: 各卷用各自的单卷快照恢复（seq=1 与 seq=2）")
    vol_a.restore("a_solo")
    vol_b.restore("b_solo")
    timeline.append((8, "restore", "A+B", "solo restores"))
    bad = vol_a.total() + vol_b.total()
    st.solo_freed = totals["初始"] - bad
    say(f"      A={vol_a.data} | B={vol_b.data} | 跨卷总量 {bad} "
        f"<> {totals['初始']}，{st.solo_freed} 块钱凭空消失")
    totals["单卷恢复"] = bad

    return st


if __name__ == "__main__":
    run_demo()
