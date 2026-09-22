"""
容量告警与自动扩展 — Capacity Manager

Thin Provisioning 把"分配"推迟到了写入时刻，代价是池可能在用户无感知时被写满。
容量管理器就是池上的水位计：每周期采样使用率，与水位线（WARN=70%、
CRITICAL=85%）比较，越线即产生告警事件；CRITICAL 级别触发自动扩容
（池容量 +20%），并把扩容历史与成本累计成账单。

核心概念:
- 水位线（watermark）：WARN 提前预警、CRITICAL 触发动作，两级防线
- 边沿触发（edge-trigger）：只在"从线下穿到线上"那一刻告警一次，
  不逐周期重复轰炸——使用率不回落到线下就不会再次触发
- 自动扩容（auto-grow）：CRITICAL 后池容量 +20%，使用率被稀释回落
- 扩容账单：扩的不是免费空气，每块都有成本，历史 + 成本要可追溯

用法: python3 capacity_manager.py   # 跑 12 周期负载剧本，打印事件时间线与扩容账单
"""

from dataclasses import dataclass, field

BLOCK_SIZE = 4096        # 4KB per block
INIT_CAPACITY = 500      # 初始池容量（块）
WARN = 0.70              # WARN 水位线：70%
CRITICAL = 0.85          # CRITICAL 水位线：85%
GROWTH = 0.20            # 每次扩容：池容量 +20%
COST_PER_BLOCK = 0.1     # 扩容成本（单位/块），用于累计账单
EPS = 1e-9               # 浮点比较容差：350/500 == 0.7 这类边界必须稳定判线


@dataclass
class AlertEvent:
    """一次越线告警：level 为 WARN / CRITICAL，usage 为越线时刻采样值。"""
    period: int
    level: str
    usage: float
    capacity: int           # 越线时的池容量（扩容前）
    detail: str = ""


@dataclass
class GrowRecord:
    """一次自动扩容的历史记录：容量变化、稀释后使用率与本次成本。"""
    period: int
    added_blocks: int
    capacity_before: int
    capacity_after: int
    usage_after: float      # 扩容后使用率（应回落到 CRITICAL 线以下）
    cost: float


@dataclass
class PeriodSample:
    """一个监控周期的采样快照，供趋势图与对账使用。"""
    period: int
    written: int            # 本周期写入块数
    used: int               # 累计已用块数
    capacity: int           # 采样时容量（扩容前）
    usage: float            # 采样使用率（越线判定口径）
    usage_after: float      # 若本周期扩容，扩容后的期末使用率
    events: list = field(default_factory=list)


class CapacityManager:
    """池容量水位监控器：采样 -> 判线 -> 告警 -> CRITICAL 自动扩容。"""

    def __init__(self, init_capacity: int = INIT_CAPACITY,
                 warn: float = WARN, critical: float = CRITICAL,
                 growth: float = GROWTH, cost_per_block: float = COST_PER_BLOCK):
        self.capacity = init_capacity
        self.warn = warn
        self.critical = critical
        self.growth = growth
        self.cost_per_block = cost_per_block
        self.used = 0
        self.prev_usage = 0.0    # 上一周期观测到的使用率（边沿触发基准）
        self.events: list[AlertEvent] = []
        self.grows: list[GrowRecord] = []
        self.history: list[PeriodSample] = []

    @property
    def usage(self) -> float:
        return self.used / self.capacity

    def _grow(self, period: int) -> GrowRecord:
        """CRITICAL 触发的自动扩容：容量 +20%，记账不赊账。"""
        added = round(self.capacity * self.growth)
        before = self.capacity
        self.capacity += added
        rec = GrowRecord(period, added, before, self.capacity,
                         self.usage, added * self.cost_per_block)
        self.grows.append(rec)
        return rec

    def on_period(self, period: int, written_blocks: int) -> list[AlertEvent]:
        """一个监控周期：负载写入 -> 采样 -> 两级判线（边沿触发）-> 扩容。"""
        self.used += written_blocks
        usage = self.used / self.capacity
        fired: list[AlertEvent] = []

        # 两级判线：仅当"上一周期在线下、本周期到线上"才算越过（边沿触发）
        for level, threshold in (("WARN", self.warn), ("CRITICAL", self.critical)):
            if self.prev_usage < threshold - EPS and usage >= threshold - EPS:
                fired.append(AlertEvent(
                    period, level, usage, self.capacity,
                    f"使用率 {usage:.1%} 越过 {level} 线 {threshold:.0%}"))

        # CRITICAL 触发自动扩容，稀释使用率
        grew = any(e.level == "CRITICAL" for e in fired)
        if grew:
            self._grow(period)

        self.history.append(PeriodSample(period, written_blocks, self.used,
                                         self.capacity, usage, self.usage, list(fired)))
        if grew:
            self.history[-1].usage_after = self.grows[-1].usage_after
        self.prev_usage = self.usage   # 记录最新观测（扩容后口径），供下周期判边沿
        for e in fired:
            self.events.append(e)
        return fired


def run_demo(verbose: bool = True) -> CapacityManager:
    """演示剧本：12 个周期、每周期写 50 块，推高使用率两次触顶并自动扩容。

    返回跑完剧本的管理器（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    mgr = CapacityManager(INIT_CAPACITY)
    say("=" * 62)
    say("容量告警与自动扩展 -- 演示剧本")
    say(f"  初始池容量: {INIT_CAPACITY} 块 ({INIT_CAPACITY * BLOCK_SIZE // 1024}KB)")
    say(f"  水位线: WARN {WARN:.0%} / CRITICAL {CRITICAL:.0%}，"
        f"扩容步长 +{GROWTH:.0%}，成本 {COST_PER_BLOCK} 单位/块")
    say("=" * 62)
    say("\n--- [1] 逐周期采样（写入负载 50 块/周期 x 12）---")
    say(f"  {'周期':>4} {'写入':>4} {'已用':>5} {'容量':>5} {'使用率':>7}  事件")

    for t in range(1, 13):
        fired = mgr.on_period(t, written_blocks=50)
        s = mgr.history[-1]
        marks = " ".join(f"<{e.level}>" for e in fired)
        grow_note = ""
        if fired and any(e.level == "CRITICAL" for e in fired):
            g = mgr.grows[-1]
            grow_note = f" -> 扩容 +{g.added_blocks} 块, 期末 {s.usage_after:.1%}"
        say(f"  {t:>4} {s.written:>4} {s.used:>5} {s.capacity:>5} "
            f"{s.usage:>7.1%}  {marks}{grow_note}")

    say("\n--- [2] 告警事件时间线 ---")
    for e in mgr.events:
        say(f"  周期 {e.period:>2}  [{e.level:^8}] {e.detail}（池容量 {e.capacity} 块）")

    say("\n--- [3] 扩容账单 ---")
    total = 0.0
    for g in mgr.grows:
        total += g.cost
        say(f"  周期 {g.period}: 容量 {g.capacity_before} -> {g.capacity_after} "
            f"(+{g.added_blocks} 块), 使用率 {mgr.history[g.period - 1].usage:.1%} "
            f"-> {g.usage_after:.1%}, 成本 {g.cost:.1f} 单位")
    say(f"  合计扩容 {len(mgr.grows)} 次 / 新增 "
        f"{mgr.capacity - INIT_CAPACITY} 块 / 累计成本 {total:.1f} 单位")

    s = mgr.history[-1]
    say("\n--- [4] 期末状态 ---")
    say(f"  已用 {mgr.used} 块 / 容量 {mgr.capacity} 块 = 使用率 {mgr.usage:.1%}")
    say(f"  告警 {len(mgr.events)} 次（WARN {sum(1 for e in mgr.events if e.level == 'WARN')}"
        f" / CRITICAL {sum(1 for e in mgr.events if e.level == 'CRITICAL')}），"
        f"扩容 {len(mgr.grows)} 次")
    say(f"  最后一周期末使用率 {s.usage_after:.1%}，仍在 CRITICAL 线下运行")
    return mgr


if __name__ == "__main__":
    run_demo()
