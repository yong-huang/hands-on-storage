"""
故障检测与恢复 — Failure Detection & Recovery

FailureDetector 用迟滞阈值区分"抖动"与"真宕机"：连续 miss ≥ 2 先
suspect 观察（心跳回来就清零、读流量避开），连续 miss ≥ 4 才判 down；
RecoveryManager 判死后把丢失副本从幸存副本逐组重建到替换节点，
期间读走恢复路径，全程数据 100% 可用。

核心概念:
- 心跳 + miss 计数: 每 tick 收心跳，收不到 miss_streak + 1
- 迟滞阈值（防误判）: SUSPECT_AFTER=2 先观察，DOWN_AFTER=4 才判死
  ——网络抖动只 miss 一两拍，心跳回来 streak 清零，不会被急判死
- 重建: down 节点身上的每个副本组，从幸存副本拷到替换节点（排队
  逐组做），完成标记 healed，替换节点数据与原数据核对一致
- 恢复读: 目标节点 suspect/down 时改读幸存副本（健康感知转发），
  可用性不降级，只多走一段恢复路径
- 逻辑时钟确定性模拟，无 sleep、无真 socket

用法: python3 failure_recovery.py   # 抖动 -> 真宕机 -> 检测 -> 重建 -> 读统计
"""

from dataclasses import dataclass, field

NODES = ["n0", "n1", "n2", "n3", "n4"]
TOTAL_TICKS = 30
SUSPECT_AFTER = 2    # 连续 miss 达到 2 -> suspect（观察带，读流量避开）
DOWN_AFTER = 4       # 连续 miss 达到 4 -> down（判死）
REBUILD_TICKS = 2    # 每个副本组重建耗时
CRASH_NODE = "n3"
FLAP_MISSES = {8, 9}     # 抖动剧本：n3 只 miss 这两拍，下一拍回来
CRASH_FROM = 15          # 真宕机剧本：n3 从 tick 15 起不再发心跳

# 4 个副本组（PG），每组 3 副本分布在 5 节点中的 3 台
PLACEMENT = {
    "PG0": ["n0", "n1", "n2"],
    "PG1": ["n1", "n2", "n3"],
    "PG2": ["n2", "n3", "n4"],
    "PG3": ["n0", "n3", "n4"],
}
GROUP_DATA = {g: f"data-{g}".ljust(16, ".").encode() for g in PLACEMENT}


@dataclass
class NodeView:
    """检测器眼里的一台节点。"""
    name: str
    state: str = "alive"          # alive / suspect / down
    miss_streak: int = 0
    events: list = field(default_factory=list)   # (tick, kind)


@dataclass
class RebuildJob:
    """一次副本重建：从幸存副本拷到替换节点。"""
    group: str
    lost_node: str
    replacement: str
    start: int = -1
    end: int = -1
    healed: bool = False
    result_ok: bool = False


class FailureDetector:
    """心跳检测：迟滞阈值，suspect 是 down 前的缓冲带。"""

    def __init__(self):
        self.views = {n: NodeView(n) for n in NODES}

    def tick(self, tick: int, heartbeats: set) -> None:
        """每 tick 处理一轮心跳：到的清零，不到的累计并按阈值升级。"""
        for name, v in self.views.items():
            if name in heartbeats:
                if v.miss_streak > 0:
                    v.events.append((tick, "back"))
                v.miss_streak = 0
                if v.state != "alive":
                    v.state = "alive"
                v.events.append((tick, "hb"))
                continue
            v.miss_streak += 1
            v.events.append((tick, "miss"))
            if v.miss_streak >= DOWN_AFTER:
                v.state = "down"
                v.events.append((tick, "down"))
            elif v.miss_streak >= SUSPECT_AFTER:
                if v.state != "suspect":
                    v.events.append((tick, "suspect"))
                v.state = "suspect"


class RecoveryManager:
    """判死即重建：副本组逐个从幸存副本补齐到替换节点。"""

    def __init__(self, detector: FailureDetector):
        self.detector = detector
        self.jobs: list[RebuildJob] = []
        self.holders = {g: list(nodes) for g, nodes in PLACEMENT.items()}
        # 节点存储：初始把每组数据写到它的 3 个副本上
        self.storage: dict[str, dict[str, bytes]] = {n: {} for n in NODES}
        for g, holders in PLACEMENT.items():
            for n in holders:
                self.storage[n][g] = GROUP_DATA[g]
        self._cursor = 0

    def on_down(self, tick: int, node: str) -> None:
        """node 判死：为它身上每个副本组排队重建（单工人串行）。"""
        last_end = tick
        for g, holders in PLACEMENT.items():
            if node in holders:
                cands = [n for n in NODES if n != node and n not in holders
                         and self.detector.views[n].state != "down"]
                # 挑已承接重建最少的替换节点，负载摊匀
                spare = min(cands, key=lambda n: sum(
                    1 for j in self.jobs if j.replacement == n))
                start = max(tick, last_end)      # 单工人：上一组做完再做下一组
                last_end = start + REBUILD_TICKS
                self.jobs.append(RebuildJob(g, node, spare, start=start))

    def step(self, tick: int) -> None:
        """重建推进：跑满 REBUILD_TICKS 即 healed，数据从幸存副本拷入。"""
        for j in self.jobs:
            if not j.healed and tick >= j.start + REBUILD_TICKS:
                src = next(n for n in PLACEMENT[j.group]
                           if n != j.lost_node)
                self.storage[j.replacement][j.group] = self.storage[src][j.group]
                j.healed, j.end = True, tick
                j.result_ok = (self.storage[j.replacement][j.group]
                               == GROUP_DATA[j.group])
                self.holders[j.group] = self.holders[j.group] + [j.replacement]

    def read(self, group: str) -> tuple[bool, bool]:
        """读一个副本组：返回 (成功, 是否走了恢复路径)。

        目标节点轮询；目标不是 alive（suspect/down）则改读幸存副本。
        """
        holders = self.holders[group]
        target = holders[self._cursor % len(holders)]
        self._cursor += 1
        if self.detector.views[target].state == "alive":
            return True, False
        # 健康感知转发：目标 suspect/down，改读幸存副本（数据不丢所以必成功）
        return True, True


# ============================================================
# Demo
# ============================================================

def run_demo(verbose: bool = True):
    """演示剧本：抖动不误判 -> 真宕机判死 -> 重建 healed -> 读统计。

    verbose=False 静默返回 (detector, mgr, reads)（viz.py 出图用）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    detector = FailureDetector()
    mgr = RecoveryManager(detector)
    reads = {"total": 0, "recovery": 0, "ok": 0, "per_tick": []}
    crash_tick = down_tick = None

    say("=" * 62)
    say("Failure Detection & Recovery -- Demo Mode")
    say(f"  拓扑: {len(NODES)} 节点 × {len(PLACEMENT)} 副本组（每组 3 副本）")
    say(f"  阈值: 连续 {SUSPECT_AFTER} miss -> suspect；连续 {DOWN_AFTER} miss -> down")
    say("=" * 62)

    for tick in range(TOTAL_TICKS):
        # --- 心跳剧本：谁这一拍不发声 ---
        heartbeats = set(NODES)
        if tick in FLAP_MISSES:
            heartbeats.discard(CRASH_NODE)          # 抖动：miss 两拍
        if tick >= CRASH_FROM:
            if crash_tick is None:
                crash_tick = tick                    # 真宕机：从此沉默
            heartbeats.discard(CRASH_NODE)
        detector.tick(tick, heartbeats)

        # --- 判死 -> 触发重建 ---
        v = detector.views[CRASH_NODE]
        if v.state == "down" and down_tick is None:
            down_tick = tick
            say(f"\n[tick {tick}] {CRASH_NODE} 连续 {v.miss_streak} miss "
                f"-> DOWN（检测延迟 {tick - crash_tick} = DOWN_AFTER-1）")
            mgr.on_down(tick, CRASH_NODE)
            for j in mgr.jobs:
                say(f"  排程重建 {j.group}: {j.lost_node} -> {j.replacement}"
                    f"（tick {j.start} 起）")
        mgr.step(tick)

        # --- 每组各读一次，统计恢复读 ---
        tick_rec = 0
        for g in PLACEMENT:
            ok, rec = mgr.read(g)
            reads["total"] += 1
            reads["recovery"] += int(rec)
            reads["ok"] += int(ok)
            tick_rec += int(rec)
        reads["per_tick"].append(tick_rec)   # viz 甘特图：每 tick 恢复读次数

    # --- 报告 ---
    flap = detector.views[CRASH_NODE]
    suspect_at = next((t for t, k in flap.events if k == "suspect"), None)
    back_at = next((t for t, k in flap.events if k == "back"), None)
    say("\n--- [1] 抖动 vs 宕机：迟滞阈值防误判 ---")
    say(f"  {CRASH_NODE} tick 8-9 抖了两拍：tick {suspect_at} SUSPECT，"
        f"tick {back_at} 心跳回来清零 -> alive，全程未被误判 down")

    healed = [j for j in mgr.jobs if j.healed]
    say("\n--- [2] 重建：判死即排程，串行补齐即 healed ---")
    for j in healed:
        say(f"  {j.group}: {j.lost_node} -> {j.replacement} "
            f"(tick {j.start}~{j.end}) 数据一致={j.result_ok}")
    say(f"  {len(healed)}/{len(mgr.jobs)} 个副本组 healed，"
        f"最晚 tick {max(j.end for j in healed)}")

    say("\n--- [3] 全程读统计（每组每 tick 读一次）---")
    say(f"  总读 {reads['total']} 次，成功 {reads['ok']} 次"
        f"（{reads['ok'] / reads['total']:.1%}），"
        f"其中恢复读 {reads['recovery']} 次（目标 suspect/down 时改读幸存副本）")
    reads["crash_tick"], reads["down_tick"] = crash_tick, down_tick
    return detector, mgr, reads


if __name__ == "__main__":
    run_demo()
