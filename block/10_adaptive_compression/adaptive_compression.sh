#!/usr/bin/env bash
# adaptive_compression.sh —— 实验 10 主演示脚本：压缩感知自适应策略
#
#   ./adaptive_compression.sh apply    仿真：60 周期 6 段负载，逐周期档位 + 统计
#   ./adaptive_compression.sh observe  独立可视化：档位状态机 + 指标时序曲线
#   ./adaptive_compression.sh verify   断言：决策规则 / 迟滞 / 平滑 / 节省量 / 分段合理性
#   ./adaptive_compression.sh clean    清理运行缓存
#   ./adaptive_compression.sh all      依次执行以上全部（默认）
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
    step "apply" "仿真：每周期 64MB × 60 周期，6 段负载下的档位决策与统计"
    "$PY" adaptive_compression.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：档位状态机 / 负载与写盘曲线（静默重跑仿真）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/state_machine.png 与 output/adaptive_curve.png"
}

do_verify() {
    need_env
    step "verify" "断言：策略的骨架——决策规则、迟滞防抖与节省量分毫不差"
    "$PY" - <<'EOF'
from adaptive_compression import (choose_target, AdaptiveCompressor,
                                  simulate, N_LEVEL)

passed = 0

# 1) 纯决策规则：CPU 优先保命，IO 越堵压越狠
assert choose_target(cpu=0.9, io=0.3) == 0    # CPU > 0.8 → 不压
assert choose_target(cpu=0.3, io=0.85) == 3   # IO ≥ 0.7 → ZSTD-19
assert choose_target(cpu=0.3, io=0.5) == 2    # IO ≥ 0.4 → ZSTD-1
assert choose_target(cpu=0.3, io=0.3) == 1    # 平稳 → LZ4
passed += 1
print("[PASS] 决策规则: cpu>0.8→L0 / io≥0.7→L3 / io≥0.4→L2 / 平稳→L1")

# 2) 迟滞：从 L1 连续喂"目标 L3"，必须爬 2 个周期才到 3，不能跳档
comp = AdaptiveCompressor()
assert comp.step(0.3, 0.85) == 2, "第 1 周期只允许到 L2"
assert comp.step(0.3, 0.85) == 3, "第 2 周期才到 L3"
passed += 1
print("[PASS] 迟滞: L1 -> L3 必须经过 L2，2 个周期爬满，禁止跳档")

# 3) 平滑性：整个仿真里相邻周期档位变化 ≤ 1（阈值边界不抖毛刺）
hist, _, _, _ = simulate(verbose=False)
levels = hist[:, 2].astype(int)
assert all(abs(b - a) <= 1 for a, b in zip(levels, levels[1:]))
passed += 1
print(f"[PASS] 平滑性: 60 周期 {len(levels) - 1} 次相邻转移全部 ≤ 1 档")

# 4) 节省量：写盘总量 < 无压缩基线的 40%（实测节省约 66.5%）
_, raw_per_tick, avg_cpu, total_bytes = simulate(verbose=False)
baseline = raw_per_tick * 60
assert total_bytes < baseline * 0.40, total_bytes / baseline
passed += 1
print(f"[PASS] 节省量: 写盘 {total_bytes / 1024 // 1024:.0f}MB / 基线 "
      f"{baseline / 1024 // 1024:.0f}MB，节省 "
      f"{1 - total_bytes / baseline:.1%}（平均 CPU 开销 {avg_cpu:.2f}）")

# 5) 分段合理性：CPU 尖峰段主动降档，IO 瓶颈段积极爬档
spike = levels[15:25].mean()      # 周期 15-24：CPU 0.90
bottleneck = levels[25:35].mean() # 周期 25-34：IO 0.85
assert spike < bottleneck, (spike, bottleneck)
passed += 1
print(f"[PASS] 分段合理: CPU 尖峰段均档 {spike:.1f} < IO 瓶颈段均档 "
      f"{bottleneck:.1f}（缺 CPU 降档、缺 IO 爬档）")

print(f"{passed}/5 断言通过 —— 自适应 = CPU 硬约束 + IO 压力换档 + 迟滞防抖")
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
