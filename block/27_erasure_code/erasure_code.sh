#!/usr/bin/env bash
# erasure_code.sh —— 实验 27 主演示脚本：纠删码（EC）核心实现
#
#   ./erasure_code.sh apply    演示剧本：编码 6 片 -> 丢 2 片 -> 恢复 -> 15 组合全验
#   ./erasure_code.sh observe  独立可视化：条带布局 + 恢复路径
#   ./erasure_code.sh verify   断言：GF 运算律 / roundtrip / 全组合恢复 / 丢 3 拒解
#   ./erasure_code.sh clean    清理运行缓存
#   ./erasure_code.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：编码 6 片 -> 随机丢 2 片 -> 恢复 -> C(6,2)=15 组合全验"
    "$PY" erasure_code.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：条带布局 / 恢复路径（静默重跑剧本）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/stripe_layout.png 与 output/recovery_path.png"
}

do_verify() {
    need_env
    step "verify" "断言：GF(2^8) 运算律与纠删能力分毫不差"
    "$PY" - <<'EOF'
import itertools
import random
from erasure_code import (gf_add, gf_mul, gf_div, K, M, BLOCK_SIZE,
                          ErasureCode, run_demo)

passed = 0
random.seed(42)

# 1) GF 运算律抽查：交换律 / 结合律 / 分配律（加法即 XOR）
for _ in range(200):
    a, b, c = random.randrange(256), random.randrange(256), random.randrange(256)
    assert gf_mul(a, b) == gf_mul(b, a)
    assert gf_mul(a, gf_mul(b, c)) == gf_mul(gf_mul(a, b), c)
    assert gf_mul(a, gf_add(b, c)) == gf_add(gf_mul(a, b), gf_mul(a, c))
passed += 1
print("[PASS] GF(2^8) 运算律: 200 组抽查，交换律/结合律/分配律全部成立")

# 2) 除法与逆元：mul(a, div(b, a)) == b
for _ in range(200):
    a = random.randrange(1, 256)
    b = random.randrange(256)
    assert gf_mul(a, gf_div(b, a)) == b
passed += 1
print("[PASS] GF 除法: mul(a, div(b, a)) == b，200 组抽查全部还原")

# 3) 无丢失 roundtrip：decode(encode(x)) == x（数据片系统性保留）
ec = ErasureCode(K, M)
state = run_demo(verbose=False)
assert state.shards[:K] == state.data_blocks
passed += 1
print("[PASS] roundtrip: 无丢失时前 K 片 == 原数据，逐字节一致")

# 4) 全组合：C(6,2)=15 种丢 2 片组合逐一恢复，全部一致
ok = 0
for lost in itertools.combinations(range(K + M), 2):
    pres = {i: s for i, s in enumerate(state.shards) if i not in lost}
    got = ec.recover(pres, list(lost))
    ok += all(got[j] == state.shards[i] for j, i in enumerate(lost))
assert ok == 15, ok
# Cauchy 性质根源：任意 4 行子矩阵都满秩（15 种取法抽查）
full = all(ec.submatrix_invertible(list(rows))
           for rows in itertools.combinations(range(K + M), K))
assert full
passed += 1
print(f"[PASS] 纠删能力: C(6,2)=15 种丢 2 组合全部恢复一致；"
      f"15 个 4 行子矩阵全部可逆（Cauchy）")

# 5) 丢 3 片：幸存 < k，明确抛 ValueError 而不是给出坏数据
try:
    ec.recover({i: state.shards[i] for i in range(3)}, [3, 4, 5])
    raise AssertionError("丢 3 片应当被拒绝")
except ValueError as e:
    assert "不可恢复" in str(e)
passed += 1
print(f"[PASS] 超限拒绝: 幸存 3 片 < k=4 -> ValueError『不可恢复』"
      f"（丢 3 > m=2）")

print(f"{passed}/5 断言通过 —— 50% 冗余的 EC(4,2) 硬扛任意 2 片丢失")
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
