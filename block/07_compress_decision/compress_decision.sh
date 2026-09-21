#!/usr/bin/env bash
# compress_decision.sh —— 实验 07 主演示脚本：写盘前的压缩决策
#
#   ./compress_decision.sh apply    对 6 类 × 24 块跑两级决策，打印准确率报告
#   ./compress_decision.sh observe  独立可视化：熵值分布图 + 决策树图
#   ./compress_decision.sh verify   断言：熵值标尺 / 粗筛短路 / 决策与真值一致
#   ./compress_decision.sh clean    清理运行缓存
#   ./compress_decision.sh all      依次执行以上全部（默认）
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
    step "apply" "对 6 类数据 × 24 块跑「熵粗筛 + 采样细判」，报告决策准确率"
    "$PY" compress_decision.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：熵值分布与决策 / 两级决策树"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/entropy_distribution.png 与 output/decision_tree.png"
}

do_verify() {
    need_env
    step "verify" "断言：决策引擎的账本——熵值标尺与两级短路"
    "$PY" - <<'EOF'
import random

from compress_decision import (
    GROUND_TRUTH, H_CEIL, TYPES, compressibility_detect,
    run_demo, shannon_entropy,
)

passed = 0
rng = random.Random(2026)

# 1) 熵值标尺的两端：全零块熵近 0，随机块熵近满值 8
assert shannon_entropy(bytes(4096)) < 0.1
assert shannon_entropy(rng.randbytes(4096)) > 7.5
passed += 1
print("[PASS] 熵值标尺: 全零块熵 < 0.1（纯重复），随机块熵 > 7.5（近似均匀随机）")

# 2) 高熵块被粗筛短路：决策为不压，且采样比为 None（一次 zlib 都没跑）
_, h, r, _ = compressibility_detect(rng.randbytes(4096))
assert h > H_CEIL and r is None
passed += 1
print(f"[PASS] 粗筛短路: 熵 {h:.2f} > {H_CEIL} 直接判不压，sample_ratio=None 省下 zlib")

# 3) 中间类型熵落在 4~5 区间：有统计冗余但单靠熵不足以拍板
from compress_decision import gen_log
h_log = shannon_entropy(gen_log(random.Random(2026)))
assert 4.0 < h_log < 5.0, h_log
passed += 1
print(f"[PASS] 中间地带: JSON 日志熵 {h_log:.2f} 落在 4~5——必须靠采样实测兜底")

# 4) 6 类样本各抽 3 块：决策与 GROUND_TRUTH 全一致
mismatch = []
for tname, gen in TYPES:
    for _ in range(3):
        dec, h, r, _ = compressibility_detect(gen(rng))
        if dec != GROUND_TRUTH[tname]:
            mismatch.append((tname, dec, h, r))
assert not mismatch, mismatch
passed += 1
print("[PASS] 决策正确: 6 类样本各 3 块，两级决策与理想答案全部一致")

# 5) 全量对账：144 块决策准确率 100%
results, agree, total = run_demo(verbose=False)
assert (agree, total) == (144, 144), (agree, total)
passed += 1
print(f"[PASS] 全量对账: {agree}/{total} = 100% 决策准确率，无人误进压缩管线")

print(f"{passed}/5 断言通过 —— 先用便宜的熵杀掉高熵块，把贵的压缩只留给值得的")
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
