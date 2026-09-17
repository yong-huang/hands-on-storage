#!/usr/bin/env bash
# disk_block_manager.sh —— 实验 02 主演示脚本：位图分配与三种适应策略
#
#   ./disk_block_manager.sh apply    三策略各跑 30 分配 + 40% 释放 + 10 再分配，出热力图
#   ./disk_block_manager.sh observe  独立可视化：三策略对比热力图 / 指标 / 时间线
#   ./disk_block_manager.sh verify   断言：同一布局下 First/Best/Worst 各挑各的区间
#   ./disk_block_manager.sh clean    清理运行缓存
#   ./disk_block_manager.sh all      依次执行以上全部（默认）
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
    step "apply" "全策略模拟：30 分配 + 40% 释放 + 10 再分配（种子 42，结果可复现）"
    echo 1 | MPLBACKEND=Agg "$PY" disk_block_manager.py   # 管道喂 1：选自动模拟模式
    echo "单策略热力图与碎片对比图已写到 output/"
}

do_observe() {
    need_env
    step "observe" "三策略并排对比：热力图（布局形状）/ 指标 / 分配-释放时间线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "对比图已写到 output/viz_heatmaps.png、viz_metrics.png、viz_timeline.png"
}

do_verify() {
    need_env
    step "verify" "断言：空洞 [2..5][10..20][30..32] 上请求 3 块，三种策略各挑各的"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import numpy as np, random
random.seed(42); np.random.seed(42)
from disk_block_manager import DiskBlockManager

def make(strategy: str) -> DiskBlockManager:
    m = DiskBlockManager(64, strategy)
    m.bitmap[:] = 1                      # 摆好已知空洞布局
    m.bitmap[2:6] = 0                    # 4 块
    m.bitmap[10:21] = 0                  # 11 块
    m.bitmap[30:33] = 0                  # 3 块
    return m

ff = make('first_fit').allocate(3)
bf = make('best_fit').allocate(3)
wf = make('worst_fit').allocate(3)

passed = 0
assert ff == [2, 3, 4], f"First Fit 应选第一个放得下的 [2,3,4]，实际 {ff}"
passed += 1
print(f"[PASS] First Fit -> {ff}（第一个放得下的区间）")
assert bf == [30, 31, 32], f"Best Fit 应选最小的放得下的 [30,31,32]，实际 {bf}"
passed += 1
print(f"[PASS] Best Fit  -> {bf}（最小的放得下的区间）")
assert wf == [10, 11, 12], f"Worst Fit 应选最大的 [10,11,12]，实际 {wf}"
passed += 1
print(f"[PASS] Worst Fit -> {wf}（最大的区间）")

m = make('best_fit')
assert abs(m.get_fragmentation_score() - 3 / 18) < 1e-9
passed += 1
print(f"[PASS] 碎片化评分 = 区间数/空闲块数 = 3/18 = {m.get_fragmentation_score():.3f}")

assert make('best_fit').allocate(12) is None
passed += 1
print("[PASS] 请求 12 块（> 最长空洞 11）→ 分配失败：总空闲够但不连续")
print(f"{passed}/5 断言通过 —— 位图、三策略、评分、连续性约束全部符合预期")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__（output/ 下的图是种子确定的产物，保留供 README 引用）"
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
