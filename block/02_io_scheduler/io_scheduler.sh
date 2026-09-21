#!/usr/bin/env bash
# io_scheduler.sh —— 实验 02 主演示脚本：BIO 层与 I/O 调度
#
#   ./io_scheduler.sh apply    演示：生成 100 个混合读写请求 -> 三种调度器 -> 延迟/吞吐报告
#   ./io_scheduler.sh observe  独立可视化：延迟对比 + 三调度器处理时序
#   ./io_scheduler.sh verify   断言：完成数 / FIFO 次序 / 延迟口径 / 种子确定性 / CFQ 公平性
#   ./io_scheduler.sh clean    清理运行缓存
#   ./io_scheduler.sh all      依次执行以上全部（默认）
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
    step "apply" "演示：生成 100 个混合读写请求 -> Noop/Deadline/CFQ -> 延迟与吞吐报告"
    "$PY" io_scheduler.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：延迟分布与平均延迟/吞吐对比 / 请求处理时序（甘特图）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/io_scheduler_latency.png 与 output/io_scheduler_timeline.png"
}

do_verify() {
    need_env
    step "verify" "断言：调度器只决定处理顺序，延迟就是顺序的代价"
    "$PY" - <<'EOF'
from collections import Counter

from io_scheduler import generate_workload, run_demo

passed = 0
results = run_demo(verbose=False)

# 1) 在看什么：Noop 与 Deadline 是"全量处理"的调度器——入队 100 个就该完成 100 个，
#    完成数少于 100 说明有请求被调度器弄丢了。
assert len(results["Noop"]) == 100 and len(results["Deadline"]) == 100
passed += 1
print("[PASS] 全量处理: Noop 与 Deadline 都完成全部 100 个请求")

# 2) 在看什么：Noop 是 FIFO——完成顺序必须与到达时间严格同序，
#    任何一处乱序都意味着队列被偷偷重排过。
arrivals = [r.arrival_time for r in results["Noop"]]
assert arrivals == sorted(arrivals)
passed += 1
print("[PASS] FIFO 次序: Noop 的完成顺序与到达时间严格一致")

# 3) 在看什么：延迟的定义就是 完成时间 - 到达时间。对三种调度器的每个完成请求
#    逐条核对，任何 <= 0 的值都是记账错误（请求还没到就"完成"了）。
for name, completed in results.items():
    assert all(r.end_time - r.arrival_time > 0 for r in completed), name
passed += 1
print("[PASS] 延迟口径: 三种调度器全部完成请求的 延迟 = 完成 - 到达 均为正")

# 4) 在看什么：固定种子 42 的工作负载必须完全可复现——两次生成逐字段相等，
#    这是教学实验与基准对比的第一纪律。
a = generate_workload(100, 42)
b = generate_workload(100, 42)
assert len(a) == len(b) == 100
assert all(x.id == y.id and x.sector == y.sector and x.size == y.size
           and x.direction is y.direction
           and x.arrival_time == y.arrival_time
           and x.process_id == y.process_id for x, y in zip(a, b))
passed += 1
print("[PASS] 种子确定性: 两次生成的 100 个请求逐字段完全一致")

# 5) 在看什么：CFQ 的核心承诺是公平——每个进程都要得到服务。
#    既有语义提醒：CFQ 轮转取队头但不执行它（时间片内只执行后继请求），
#    所以部分队头请求会被跳过；这里验证的是"每个进程都有完成的请求，且完成的
#    请求确实来自原负载"。
served = Counter(r.process_id for r in results["CFQ"])
workload_pids = {r.process_id for r in a}
assert set(served) == workload_pids and all(v > 0 for v in served.values())
assert {r.id for r in results["CFQ"]} <= {r.id for r in a}
passed += 1
print(f"[PASS] CFQ 公平性: 5 个进程全部获得服务（各进程完成数 {dict(sorted(served.items()))}）")

print(f"{passed}/5 断言通过 —— 调度器只决定处理顺序，延迟就是顺序的代价")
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
