#!/usr/bin/env bash
# gc_v2.sh —— 实验 08 主演示脚本：受害者策略对照（负结果即结论）
#
#   ./gc_v2.sh apply    演示剧本：三个场景的策略对照，量化"cb 优势的前提"
#   ./gc_v2.sh observe  独立可视化：三场景搬移量对比
#   ./gc_v2.sh verify   断言：正确性 / 守恒 / 三个场景的量化对照全部可复现
#   ./gc_v2.sh clean    清理运行缓存
#   ./gc_v2.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：三个场景的策略对照，量化'cb 优势的前提'"
    "$PY" gc_v2.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：三场景搬移量对比"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/gc_v2.png"
}

do_verify() {
    need_env
    step "verify" "断言：正确性、守恒、三个场景的量化对照——负结果可复现"
    "$PY" - <<'EOF'
from gc_v2 import run_mixed, run_uniform, run_pool, run_demo, NUM_WRITES

passed = 0

# 1) 正确性断言：两种策略在同负载下数据完全一致（策略只影响"挑谁"）
g, g_ok, g_n = run_mixed("greedy")
c, c_ok, _ = run_mixed("cost_benefit")
assert g_ok == c_ok == g_n == 155
passed += 1
print(f"[PASS] 正确性: 冷热负载下贪心与成本收益各 {g_ok}/{g_n} LBA 读回最新版本——"
      "策略只影响搬谁，不影响对错")

# 2) 守恒断言：两种策略的物理账本都过 check_invariant
g.check_invariant()
c.check_invariant()
passed += 1
print("[PASS] 守恒: 两种策略的物理页 = 有效 ∪ 无效 且不相交，账本互不污染")

# 3) 场景①断言：冷热负载混合放置下 cb 更贵（负结果量化，比值 > 1）
ms_g, ms_c = g.stats()["gc_copied"], c.stats()["gc_copied"]
r1 = ms_c / ms_g
assert r1 > 1.0, r1
passed += 1
print(f"[PASS] 场景①负结果: 冷热负载混合放置下 cb 搬移 {ms_c} = 贪心 {ms_g} 的 "
      f"{r1:.2f} 倍——age 因子在线性日志里反而更贵")

# 4) 场景②断言：均匀负载 age 因子成毒药（比值 > 2）
ug = run_uniform("greedy").stats()["gc_copied"]
uc = run_uniform("cost_benefit").stats()["gc_copied"]
r2 = uc / ug
assert r2 > 2, r2
passed += 1
print(f"[PASS] 场景②毒药: 均匀负载下 cb 搬移 {uc} = 贪心 {ug} 的 {r2:.1f} 倍——"
      "无热点时 age 评分失去信息量")

# 5) 场景③断言：软分区池满即清是灾难级（比值 > 5）
pg = run_pool("greedy").stats()["gc_copied"]
pc = run_pool("cost_benefit").stats()["gc_copied"]
r3 = pc / pg
assert r3 > 5, r3
passed += 1
print(f"[PASS] 场景③灾难: 池满即清触发下 cb 搬移 {pc} = 贪心 {pg} 的 {r3:.1f} 倍——"
      "age 把高有效密度块排进清理队列")

# 6) 剧本对账：演示返回的全部六本账与独立测量一致
demo = run_demo(verbose=False)
assert demo["mixed_greedy"]["gc_copied"] == ms_g
assert demo["mixed_cb"]["gc_copied"] == ms_c
assert demo["uniform_greedy"]["gc_copied"] == ug
assert demo["uniform_cb"]["gc_copied"] == uc
assert demo["pool_greedy"]["gc_copied"] == pg
assert demo["pool_cb"]["gc_copied"] == pc
passed += 1
print("[PASS] 剧本对账: 三场景 × 两策略共 6 本搬移账，演示与独立测量逐项一致")

print(f"{passed}/6 断言通过 —— 策略没有银弹：先量负载与布局，再选受害者策略")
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
