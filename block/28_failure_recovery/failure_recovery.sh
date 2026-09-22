#!/usr/bin/env bash
# failure_recovery.sh —— 实验 28 主演示脚本：故障检测与恢复
#
#   ./failure_recovery.sh apply    演示剧本：抖动不误判 -> 真宕机判死 -> 重建 -> 读统计
#   ./failure_recovery.sh observe  独立可视化：检测时间线 + 重建甘特图
#   ./failure_recovery.sh verify   断言：迟滞防误判 / 检测延迟 / 重建一致 / 恢复读
#   ./failure_recovery.sh clean    清理运行缓存
#   ./failure_recovery.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：n3 抖动 2 拍不误判 -> tick 15 真宕机 -> tick 18 判死 -> 重建 -> 读统计"
    "$PY" failure_recovery.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：检测时间线 / 重建甘特图（静默重跑剧本）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/detection_timeline.png 与 output/rebuild_gantt.png"
}

do_verify() {
    need_env
    step "verify" "断言：迟滞防误判、判死即重建、读永远可达"
    "$PY" - <<'EOF'
from failure_recovery import (CRASH_NODE, DOWN_AFTER, GROUP_DATA, PLACEMENT,
                              SUSPECT_AFTER, TOTAL_TICKS, run_demo)

passed = 0
detector, mgr, reads = run_demo(verbose=False)
v = detector.views[CRASH_NODE]
suspects = [t for t, k in v.events if k == "suspect"]
backs = [t for t, k in v.events if k == "back"]
downs = [t for t, k in v.events if k == "down"]   # down 后每 tick 追加，取首条

# 1) 抖动防误判：tick 8-9 连续 miss 2 拍只升到 suspect，tick 10 心跳回来清零，从未误判 down
assert 9 in suspects and 10 in backs, (suspects, backs)
assert all(t > 10 for t in downs), "抖动窗口内不得判死"
passed += 1
print("[PASS] 迟滞防误判: n3 抖动 2 拍只到 suspect（tick 9），tick 10 心跳回来"
      "streak 清零回 alive，全程零误判 down")

# 2) 检测延迟符合阈值配置：tick 15 宕机，suspect 在 +2，down 在 +4（各差 1 拍计数）
assert reads["crash_tick"] == 15
assert suspects[-1] == 15 + SUSPECT_AFTER - 1, suspects
assert downs[0] == 15 + DOWN_AFTER - 1, downs
passed += 1
print(f"[PASS] 检测延迟: tick 15 宕机 -> tick {suspects[-1]} suspect"
      f"（连续 {SUSPECT_AFTER} miss）-> tick {downs[0]} down"
      f"（连续 {DOWN_AFTER} miss，延迟 {downs[0] - 15} = DOWN_AFTER-1）")

# 3) 判死触发重建：身上带 n3 的 3 个副本组全部排程，串行做完 healed，替换是组外新位置
assert len(mgr.jobs) == 3, "只有含 n3 的 PG1/PG2/PG3 需要重建"
assert all(j.healed and j.result_ok for j in mgr.jobs)
assert all(j.replacement != CRASH_NODE and j.replacement not in PLACEMENT[j.group]
           for j in mgr.jobs)
passed += 1
print("[PASS] 判死即重建: PG1/PG2/PG3 串行补齐到 n0/n1/n2，"
      f"最晚 tick {max(j.end for j in mgr.jobs)} 全部 healed")

# 4) 重建后新位置数据与原数据逐字节一致
assert all(mgr.storage[j.replacement][j.group] == GROUP_DATA[j.group]
           for j in mgr.jobs)
passed += 1
print("[PASS] 数据一致: 3 个替换节点上的重建副本与原数据逐字节一致")

# 5) 读路径全程 100% 可用：恢复读只出现在 suspect/down 之后，把坏节点上的读接走
assert reads["ok"] == reads["total"] == len(PLACEMENT) * TOTAL_TICKS
assert reads["recovery"] == sum(reads["per_tick"]) > 0
assert sum(reads["per_tick"][:suspects[-1]]) == 0, "suspect 之前不应有恢复读"
passed += 1
print(f"[PASS] 恢复读兜底: {reads['total']} 次读 100% 成功，恢复读 "
      f"{reads['recovery']} 次全部发生在 tick {suspects[-1]}（suspect）之后")

print(f"{passed}/5 断言通过 —— 抖动不误判、宕机必判死、判死即重建、读永远可达")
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
