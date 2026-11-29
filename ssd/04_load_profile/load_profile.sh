#!/usr/bin/env bash
# load_profile.sh —— 实验 04 主演示脚本：介质级负载画像
#
#   ./load_profile.sh apply    演示剧本：带宽矩阵 -> 读写不对称 -> 并行收益 -> 画像结论
#   ./load_profile.sh observe  独立可视化：带宽矩阵 + QD 收益曲线
#   ./load_profile.sh verify   断言：不对称 / 并行收益 / 随机读不罚时 / 顺序写比 / 矩阵自洽
#   ./load_profile.sh clean    清理运行缓存
#   ./load_profile.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：带宽矩阵 -> 读写不对称 -> 并行收益 -> 画像结论"
    "$PY" load_profile.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：带宽矩阵 / QD 收益曲线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/load_profile.png"
}

do_verify() {
    need_env
    step "verify" "断言：读写不对称、并行收益、随机读不罚时——介质画像分毫不差"
    "$PY" - <<'EOF'
from load_profile import (ParallelMedia, profile, make_workload,
                          run_demo, LOAD_KINDS, CHANNELS,
                          T_READ, T_PROG, T_ERASE)

passed = 0

# 1) 读写不对称断言：随机写 QD1 有效带宽 < 顺序读 QD1 的 5%
m1 = profile(ParallelMedia(), qd=1)
ratio = m1["rand_write"] / m1["seq_read"]
assert ratio < 0.05, ratio
passed += 1
print(f"[PASS] 读写不对称: 随机写 QD1 = 顺序读的 {ratio:.1%}（< 5%）——"
      f"擦除({T_ERASE})+编程({T_PROG})，代价是读的 {T_ERASE + T_PROG} 倍")

# 2) 并行收益断言：随机写 QD32 ≥ QD1 的 3 倍
m32 = profile(ParallelMedia(), qd=32)
gain_rw = m32["rand_write"] / m1["rand_write"]
assert gain_rw >= 3, gain_rw
passed += 1
print(f"[PASS] 并行收益: 随机写 QD32/QD1 = {gain_rw:.1f}x（≥ 3x，逼近 {CHANNELS} 通道上限）")

# 3) 随机读不罚时断言：随机读 ≈ 顺序读（NAND 无机械寻道）
rr_ratio = m1["rand_read"] / m1["seq_read"]
assert abs(rr_ratio - 1) < 0.05, rr_ratio
passed += 1
print(f"[PASS] 随机读不罚时: 随机读 = 顺序读的 {rr_ratio:.1%}（±5% 内）——"
      "介质级无寻道惩罚")

# 4) 顺序写比断言：顺序写 ≈ 顺序读 ÷ 10（编程时延 10 倍的直接后果）
sw_ratio = m1["seq_write"] / m1["seq_read"]
assert 0.08 < sw_ratio < 0.12, sw_ratio
passed += 1
print(f"[PASS] 顺序写比: 顺序写 = 顺序读的 {sw_ratio:.1%}（≈ 1/{T_PROG // T_READ}，"
      "编程时延模型直接换算）")

# 5) 矩阵自洽断言：QD1 各负载带宽与时延常数精确对齐（4KB/单位 = 4.000 KB）
assert abs(m1["seq_read"] - 4.0) < 1e-6
expect_sw = m1["seq_read"] * (T_READ / T_PROG)
assert abs(m1["seq_write"] - expect_sw) < 1e-6
passed += 1
print(f"[PASS] 矩阵自洽: 顺序读 {m1['seq_read']:.3f} = 4KB/单位；"
      f"顺序写 {m1['seq_write']:.3f} = 读 × {T_READ}/{T_PROG}，逐位对齐")

# 6) 剧本对账：run_demo 的矩阵与独立 profile 结果一致
demo = run_demo(verbose=False)
assert demo["qd1"] == m1 and demo["qd32"] == m32
passed += 1
print("[PASS] 剧本对账: 演示剧本矩阵与独立测量完全一致（同 seed 同口径）")

print(f"{passed}/6 断言通过 —— 随机写是唯一短板，翻译它就是 FTL 的出发点")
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
