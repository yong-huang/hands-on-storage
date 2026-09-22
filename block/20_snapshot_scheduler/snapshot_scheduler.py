"""
快照调度与生命周期管理 — Snapshot Scheduler

项目 20：实验 19 的一致性组解决了"跨卷同一时刻"的快照，但快照本身会
无限累积——每个都咬着一口独占空间。本项目实现 SnapshotScheduler：
按策略表（hourly 保留 24 个 / daily 保留 7 个 / weekly 保留 4 个）自动
到点创建快照、自动清理超出保留数的过期快照。

核心概念:
- 策略表: 每个策略有触发周期（every_hours）、相位（phase）与保留条数（keep）
- 逻辑时钟: tick(t) 逐小时推进，t 到某策略窗口就创建，创建后清理该策略
  超出 keep 的最旧快照（引用释放，独占空间回收）
- 独占空间: 快照增量链模型——首个快照是全量（BASE_MB），后续快照独占
  "距上一快照的数据变化量"（churn），过期即回收这部分
- RPO: 相邻两个保留快照的最大间隔。分档看——hourly 档 RPO=1h，
  但整体 RPO 由最粗的保留档决定（本仿真为 daily 的 24h）

用法: python3 snapshot_scheduler.py   # 72 小时逐小时 tick，打印时间线与空间曲线
"""

import random
from dataclasses import dataclass, field

# ---------- 策略表：触发周期 / 相位 / 保留条数 ----------
POLICIES: dict[str, "Policy"] = {}


@dataclass
class Policy:
    """一条快照策略：每 every_hours 小时触发一次（对齐 phase 相位），保留 keep 个。"""
    name: str
    every_hours: int
    keep: int
    phase: int = 0  # 触发相位：t 满足 (t - phase) % every_hours == 0 时到点


POLICIES["hourly"] = Policy("hourly", every_hours=1, keep=24, phase=1)
POLICIES["daily"] = Policy("daily", every_hours=24, keep=7, phase=0)
POLICIES["weekly"] = Policy("weekly", every_hours=168, keep=4, phase=1)

BASE_MB = 96.0      # 首个快照为全量拷贝的基底大小（MB）
SIM_HOURS = 72      # 仿真时长（逻辑小时）
CHURN_SEED = 20     # 数据变化量的随机种子（保证每次运行一致）


def churn_at(hour: int, rng: random.Random) -> float:
    """第 hour 小时的数据变化量（MB）。昼夜模型：工作时间变化大，夜间变化小。"""
    if 9 <= hour % 24 <= 18:
        return rng.uniform(8.0, 18.0)   # 白班：业务高峰，churn 大
    return rng.uniform(2.0, 5.0)        # 夜间：低峰，churn 小


@dataclass
class Snapshot:
    """一个快照：归属策略、创建时刻与独占空间（增量链上只属于自己的增量）。"""
    sid: int
    policy: str
    hour: int
    delta_mb: float  # 独占空间；过期删除时正好回收这么多


@dataclass
class TickRecord:
    """一小时的调度记录：创建/过期事件、各策略保留数、空间占用与 RPO。"""
    hour: int
    created: list[str] = field(default_factory=list)   # 如 "hourly+12.3MB"
    expired: list[str] = field(default_factory=list)   # 如 "hourly-4.1MB"
    counts: dict[str, int] = field(default_factory=dict)
    total_mb: float = 0.0            # 本 tick 清理后的空间占用
    mb_after_create: float = 0.0     # 创建后、清理前的占用（画锯齿的上涨沿）
    rpo_hourly: float = 0.0   # hourly 档内相邻保留快照的最大间隔
    rpo_all: float = 0.0      # 全部保留快照的相邻最大间隔


@dataclass
class SnapshotRecord:
    """快照的一生（供时间线图使用）：创建时刻、独占空间、过期时刻（None=仍保留）。"""
    sid: int
    policy: str
    hour: int
    delta_mb: float
    expire_hour: int | None = None


@dataclass
class SimResult:
    """72 小时仿真的整体结果（viz.py / verify 复用同一份状态）。"""
    records: list[TickRecord]
    snapshots: list[SnapshotRecord]          # 全部快照的一生（含已过期）
    live: dict[str, list[Snapshot]]          # 结束时各策略仍保留的快照
    total_created: int
    total_expired: int
    reclaimed_mb: float                      # 清理累计释放的独占空间
    final_mb: float
    peak_mb: float


class SnapshotScheduler:
    """按策略表自动创建与清理快照的调度器（逻辑时钟驱动）。"""

    def __init__(self, policies: dict[str, Policy] | None = None):
        self.policies = policies or POLICIES
        self.live: dict[str, list[Snapshot]] = {p: [] for p in self.policies}
        self._next_sid = 0
        self._last_snap_hour: int | None = None  # 上一快照（任意策略）的时刻
        self.total_created = 0
        self.total_expired = 0
        self.reclaimed_mb = 0.0

    def _create(self, policy: Policy, t: int, delta_mb: float) -> Snapshot:
        snap = Snapshot(self._next_sid, policy.name, t, delta_mb)
        self._next_sid += 1
        self.live[policy.name].append(snap)
        self.total_created += 1
        return snap

    def _expire_oldest(self, policy: Policy) -> Snapshot | None:
        """清理该策略下超出保留数的最旧快照；释放引用并回收独占空间。"""
        snaps = self.live[policy.name]
        if len(snaps) <= policy.keep:
            return None
        dead = snaps.pop(0)                  # FIFO：最旧的先过期
        self.total_expired += 1
        self.reclaimed_mb += dead.delta_mb   # 独占空间随引用释放而回收
        return dead

    def tick(self, t: int, churn_mb: float) -> tuple[list[Snapshot], list[Snapshot]]:
        """推进逻辑时钟到第 t 小时：先到点创建，再按保留数清理过期。"""
        created, expired = [], []
        # 细粒度策略先到点先建：首个快照（全量 BASE_MB）落在 hourly 档上，
        # 它过期时（t=25）会释放整整 96MB——时间线上最大的一次跳水
        for p in sorted(self.policies.values(), key=lambda p: p.every_hours):
            if (t - p.phase) % p.every_hours != 0:
                continue
            if self._last_snap_hour is None:
                delta = BASE_MB              # 全量：第一个快照背起基底
            else:
                delta = churn_mb             # 增量：只背距上一快照的变化
            created.append(self._create(p, t, delta))
            self._last_snap_hour = t
        for p in self.policies.values():
            while True:
                dead = self._expire_oldest(p)
                if dead is None:
                    break
                expired.append(dead)
        return created, expired

    def _gaps(self, snaps: list[Snapshot]) -> list[float]:
        hours = sorted(s.hour for s in snaps)
        return [b - a for a, b in zip(hours, hours[1:])]

    def rpo(self, policy: str | None = None) -> float:
        """相邻两个保留快照的最大间隔（小时）。policy 限定单档口径。"""
        pool = ([s for s in self.live[policy]] if policy
                else [s for snaps in self.live.values() for s in snaps])
        gaps = self._gaps(pool)
        return max(gaps) if gaps else 0.0

    def total_mb(self) -> float:
        return sum(s.delta_mb for snaps in self.live.values() for s in snaps)


def run_demo(verbose: bool = True, hours: int = SIM_HOURS) -> SimResult:
    """72 小时逐小时 tick 的演示剧本（固定种子，输出每次一致）。

    verbose=False 时静默返回 SimResult（viz.py / verify 复用同一状态）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(CHURN_SEED)
    sched = SnapshotScheduler()
    records: list[TickRecord] = []
    snapshots: list[SnapshotRecord] = []

    say("=" * 64)
    say("Snapshot Scheduler -- Demo Mode")
    say(f"  策略表: " + "  ".join(
        f"{p.name}(每{p.every_hours}h 保留{p.keep})" for p in POLICIES.values()))
    say(f"  仿真 {hours} 小时（逻辑时钟，逐小时 tick），churn 种子 {CHURN_SEED}")
    say("=" * 64)
    say(f"\n  {'t':>3}  {'创建':<22} {'过期':<22} {'保留H/D/W':>10} {'占用MB':>8}")

    for t in range(1, hours + 1):
        churn = churn_at(t, rng)
        created, expired = sched.tick(t, churn)
        for s in created:
            snapshots.append(SnapshotRecord(s.sid, s.policy, s.hour, s.delta_mb))
        rec = TickRecord(hour=t, counts={p: len(s) for p, s in sched.live.items()},
                         total_mb=sched.total_mb(),
                         rpo_hourly=sched.rpo("hourly"), rpo_all=sched.rpo())
        rec.created = [f"{s.policy}+{s.delta_mb:.1f}MB" for s in created]
        rec.expired = [f"{s.policy}-{s.delta_mb:.1f}MB" for s in expired]
        # 上涨沿：本 tick 创建后、清理前的占用（含刚过期者仍占用的空间）
        rec.mb_after_create = rec.total_mb + sum(s.delta_mb for s in expired)
        for s in expired:
            snapshots[s.sid].expire_hour = t
        records.append(rec)
        mark = "  <- 全量快照过期：一次性回收 96MB" if t == 25 else ""
        say(f"  {t:>3}  {','.join(rec.created) or '-':<22} "
            f"{','.join(rec.expired) or '-':<22} "
            f"{rec.counts['hourly']:>3}/{rec.counts['daily']}/"
            f"{rec.counts['weekly']:>2} {rec.total_mb:>8.1f}{mark}")

    result = SimResult(records=records, snapshots=snapshots,
                       live={p: list(s) for p, s in sched.live.items()},
                       total_created=sched.total_created, total_expired=sched.total_expired,
                       reclaimed_mb=sched.reclaimed_mb, final_mb=sched.total_mb(),
                       peak_mb=max(r.mb_after_create for r in records))

    say("\n--- 汇总 ---")
    say(f"  创建 {result.total_created} 个 / 过期清理 {result.total_expired} 个"
        f"（回收独占空间 {result.reclaimed_mb:.1f}MB）")
    say(f"  结束保留: " + "  ".join(
        f"{p} {len(s)}个" for p, s in result.live.items()))
    say(f"  空间: 峰值 {result.peak_mb:.1f}MB -> 结束 {result.final_mb:.1f}MB")
    say(f"  RPO(hourly 档) = {sched.rpo('hourly'):.0f}h"
        f"；RPO(全部保留快照) = {sched.rpo():.0f}h <- 由 daily 档的 24h 粒度决定")
    return result


if __name__ == "__main__":
    run_demo()
