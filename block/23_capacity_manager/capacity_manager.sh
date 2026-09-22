#!/usr/bin/env bash
# capacity_manager.sh —— 实验 23 主演示脚本：容量告警与自动扩展
#
#   ./capacity_manager.sh apply    演示剧本：12 周期写入负载 -> 告警时间线 + 扩容账单
#   ./capacity_manager.sh observe  独立可视化：使用率趋势 + 告警事件时间线
#   ./capacity_manager.sh verify   断言：不漏报 / 不误报 / 扩容回落 / 事件有序 / 账实一致
#   ./capacity_manager.sh clean    清理运行缓存
#   ./capacity_manager.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：12 周期写入负载 -> 水位线判警 -> 两次自动扩容 -> 账单"
    "$PY" capacity_manager.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：使用率趋势（水位线+扩容标记）/ 告警事件时间线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/usage_trend.png 与 output/alert_timeline.png"
}

do_verify() {
    need_env
    step "verify" "断言：水位计的纪律——不漏报、不误报、扩容必回落、账实相符"
    "$PY" - <<'EOF'
from capacity_manager import (CapacityManager, WARN, CRITICAL, EPS,
                              INIT_CAPACITY, run_demo)

passed = 0
mgr = run_demo(verbose=False)

# 1) 不漏报：独立重算 12 周期的边沿越线，与管理器产出的事件逐条对齐
expect = []
cap, used, prev = INIT_CAPACITY, 0, 0.0
for t in range(1, 13):
    used += 50
    usage = used / cap
    for level, th in (("WARN", WARN), ("CRITICAL", CRITICAL)):
        if prev < th - EPS and usage >= th - EPS:
            expect.append((t, level))
            if level == "CRITICAL":
                cap += round(cap * 0.20)
    prev = usage
actual = [(e.period, e.level) for e in mgr.events]
assert actual == expect, (actual, expect)
passed += 1
print(f"[PASS] 不漏报: 独立重算越线 {len(expect)} 次 {expect} 与事件时间线完全一致")

# 2) 不误报：未越线的周期（1-6、8、10、12）一个事件都没有
fired_periods = {e.period for e in mgr.events}
assert fired_periods == {7, 9, 11}, fired_periods
assert len(mgr.history) == 12 and all(
    not s.events for s in mgr.history if s.period not in fired_periods)
passed += 1
print(f"[PASS] 不误报: 其余 {12 - len(fired_periods)} 个周期使用率未越线，零告警")

# 3) 扩容回落：每次 CRITICAL 扩容后，使用率必须稀释到 CRITICAL 线以下
for g in mgr.grows:
    assert g.usage_after < CRITICAL, g
assert mgr.grows[0].usage_after == 0.75 and abs(mgr.grows[1].usage_after - 550 / 720) < 1e-12
passed += 1
print(f"[PASS] 扩容回落: 90.0% -> {mgr.grows[0].usage_after:.1%}，"
      f"91.7% -> {mgr.grows[1].usage_after:.1%}，均在 85% 线下")

# 4) 事件按周期严格有序：WARN 先于第一次 CRITICAL，周期单调递增
periods = [e.period for e in mgr.events]
assert periods == sorted(periods) and len(set(periods)) == len(periods)
assert mgr.events[0].level == "WARN" and mgr.events[1].level == "CRITICAL"
passed += 1
print(f"[PASS] 事件有序: 周期序列 {periods} 严格递增，WARN 领先 CRITICAL")

# 5) 扩容次数与历史一致：每次 CRITICAL 恰好对应一条扩容记录，成本账实相符
critical_events = [e for e in mgr.events if e.level == "CRITICAL"]
assert len(critical_events) == len(mgr.grows) == 2
assert mgr.capacity == 720 and mgr.capacity - INIT_CAPACITY == sum(g.added_blocks for g in mgr.grows)
total_cost = sum(g.cost for g in mgr.grows)
assert abs(total_cost - 22.0) < 1e-9
passed += 1
print(f"[PASS] 账实一致: 2 次 CRITICAL = 2 条扩容记录，容量 500 -> 720，"
      f"成本累计 {total_cost:.1f} 单位")

# 6) 语义对账：事件里记录的容量/使用率是越线时刻（扩容前）的现场值
e2 = mgr.events[1]
assert e2.capacity == 500 and abs(e2.usage - 0.9) < 1e-12
e3 = mgr.events[2]
assert e3.capacity == 600 and abs(e3.usage - 550 / 600) < 1e-12
passed += 1
print("[PASS] 现场保真: 事件记录越线时刻快照（容量 500->600->720 演进可追溯）")

print(f"{passed}/6 断言通过 —— 水位线是池的神经，越线必警、扩容必账")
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
