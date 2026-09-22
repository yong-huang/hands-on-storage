#!/usr/bin/env bash
# snapshot_scheduler.sh —— 实验 20 主演示脚本：快照调度与生命周期管理
#
#   ./snapshot_scheduler.sh apply    仿真：72 小时逐小时 tick，创建/过期时间线 + 空间占用
#   ./snapshot_scheduler.sh observe  独立可视化：快照时间线 + 空间锯齿曲线
#   ./snapshot_scheduler.sh verify   断言：保留上限 / 过期清理 / RPO / 空间对账
#   ./snapshot_scheduler.sh clean    清理运行缓存
#   ./snapshot_scheduler.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
PY="$ROOT/.venv/bin/python"

step() { echo; echo "=====> [$1] $2"; }

need_env() {
    [ -x "$PY" ] || { echo "缺 Python 环境：先运行 bash $ROOT/scripts/load_resources.sh" >&2; exit 1; }
}

do_apply() {
    need_env
    step "apply" "仿真：72 小时逐小时 tick，hourly/daily/weekly 三策略的创建、过期与空间"
    "$PY" snapshot_scheduler.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：快照时间线 / 空间锯齿曲线（静默重跑仿真）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/snapshot_timeline.png 与 output/space_sawtooth.png"
}

do_verify() {
    need_env
    step "verify" "断言：保留上限、过期清理、RPO 与空间对账分毫不差"
    "$PY" - <<'EOF'
from snapshot_scheduler import (POLICIES, run_demo, SnapshotScheduler)

passed = 0
res = run_demo(verbose=False)

# 1) 保留上限：72 个 tick 的每一刻，各策略保留数都不越 keep（24/7/4）
for r in res.records:
    for name, pol in POLICIES.items():
        assert r.counts[name] <= pol.keep, (r.hour, name, r.counts)
passed += 1
print("[PASS] 保留上限: 72 个 tick 全程 hourly<=24 / daily<=7 / weekly<=4")

# 2) 过期清理：结束时没有超期快照——hourly 恰好是最近 24 小时创建的那批
live_hours = sorted(s.hour for s in res.live['hourly'])
assert live_hours == list(range(49, 73)), live_hours
assert res.total_created == res.total_expired + sum(len(s) for s in res.live.values())
passed += 1
print(f"[PASS] 过期清理: 结束保留 hourly {len(res.live['hourly'])} / "
      f"daily {len(res.live['daily'])} / weekly {len(res.live['weekly'])} 个，"
      f"创建 {res.total_created} = 存活 + 已清 {res.total_expired}")

# 3) RPO：hourly 档相邻保留快照最大间隔 1h；整体 RPO 24h 由 daily 档决定
assert res.records[-1].rpo_hourly <= 1, res.records[-1].rpo_hourly
assert res.records[-1].rpo_all == 24, res.records[-1].rpo_all
passed += 1
print(f"[PASS] RPO: hourly 档 {res.records[-1].rpo_hourly:.0f}h <= 1h；"
      f"整体 {res.records[-1].rpo_all:.0f}h（daily 粒度决定旧数据恢复点）")

# 4) 空间对账：清理回收 > 0，且回收/占用两条账各自与增量之和分毫不差
assert res.reclaimed_mb > 0
expired_sum = sum(s.delta_mb for s in res.snapshots if s.expire_hour is not None)
live_sum = sum(s.delta_mb for snaps in res.live.values() for s in snaps)
assert abs(res.reclaimed_mb - expired_sum) < 1e-9
assert abs(res.final_mb - live_sum) < 1e-9
passed += 1
print(f"[PASS] 空间对账: 清理回收 {res.reclaimed_mb:.1f}MB = Σ过期增量；"
      f"结束占用 {res.final_mb:.1f}MB = Σ保留增量")

# 5) 生命周期：首个快照是全量（96MB），在 t=25 被 hourly 档挤出并全额回收
first = res.snapshots[0]
assert first.policy == 'hourly' and first.hour == 1 and first.delta_mb == 96.0
assert first.expire_hour == 25, first.expire_hour
passed += 1
print("[PASS] 生命周期: 全量快照 t=1 创建 -> t=25 超出保留数 -> 一次性回收 96MB")

print(f"{passed}/5 断言通过 —— 快照的生命周期由策略表决定：到点创建、超额过期、回收空间")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__（output/ 下的图保留供 README 引用）"
    rm -rf __pycache__
    echo "清理完成"
}

main() {
    local target="${1:-all}"
    case "${target}" in
        apply) do_apply ;; observe) do_observe ;; verify) do_verify ;; clean) do_clean ;;
        all) do_apply; do_observe; do_verify; do_clean ;;
        *) echo "可用: apply | observe | verify | clean | all" >&2; exit 1 ;;
    esac
}
main "$@"
