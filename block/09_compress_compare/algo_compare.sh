#!/usr/bin/env bash
# algo_compare.sh —— 实验 09 主演示脚本：压缩算法对比（Pareto 前沿）
#
#   ./algo_compare.sh apply    实测：4MB×3 数据集 × 6 算法 -> 压缩率/吞吐对比表
#   ./algo_compare.sh observe  独立可视化：Pareto 前沿散点 + 算法平均对比
#   ./algo_compare.sh verify   断言（512KB 缩小数据集）：round-trip / 随机不可压 / 快阵营 / 前沿互不支配
#   ./algo_compare.sh clean    清理运行缓存
#   ./algo_compare.sh all      依次执行以上全部（默认）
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
    step "apply" "实测：4MB × 3 类数据集 × 6 算法，best-of-3 计时（约 30~60 秒）"
    "$PY" algo_compare.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：Pareto 前沿散点 / 算法平均对比（静默重跑测量，约 1 分钟）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/pareto_frontier.png"
}

do_verify() {
    need_env
    step "verify" "断言（512KB 缩小数据集自测）：往返零错、随机压不动、快阵营真快、前沿无支配"
    "$PY" - <<'EOF'
import algo_compare as ac

# 缩小数据集到 512KB：断言只验语义，不必等 4MB 全量测量
ac.DATA_SIZE = 512 * 1024
datasets = [('文本', ac.make_text()), ('JSON 日志', ac.make_log()),
            ('随机数据', ac.make_random())]

passed = 0
points = []          # (dataset, alg, ratio, tput)
errors = 0
for dname, data in datasets:
    for alg, _, fn in ac.ALGOS:
        comp = fn(data)
        back = ac.DECOMPRESSORS[alg](comp)
        if back != data:
            errors += 1
        tput, ratio = ac.benchmark(data, fn)
        points.append((dname, alg, ratio, tput))

# 1) round-trip：6 种算法 × 3 类数据，18 次压缩解压全部字节级还原
assert errors == 0, f"round-trip 错误 {errors} 个"
passed += 1
print("[PASS] round-trip: 6 算法 × 3 数据集 = 18 次往返，全部字节级还原")

# 2) 随机数据压不动：所有算法压缩率 ≈ 1.0（match finder 直接放弃）
rand = {alg: r for d, alg, r, _ in points if d == '随机数据'}
assert all(0.95 <= r <= 1.10 for r in rand.values()), rand
passed += 1
print(f"[PASS] 随机不可压: 6 算法压缩率全部落在 {min(rand.values()):.2f}~"
      f"{max(rand.values()):.2f}（≈1.0，越压越花钱）")

# 3) 快阵营确实快：同为 JSON 日志，LZ4 吞吐必须显著高于 GZIP-9
tputs = {(d, alg): t for d, alg, _, t in points}
lz4_t, gzip9_t = tputs[('JSON 日志', 'LZ4')], tputs[('JSON 日志', 'GZIP-9')]
assert lz4_t > gzip9_t, (lz4_t, gzip9_t)
passed += 1
print(f"[PASS] 快阵营: JSON 数据上 LZ4 {lz4_t:.0f} MB/s > GZIP-9 {gzip9_t:.0f} MB/s"
      f"（{lz4_t / gzip9_t:.0f} 倍）")

# 4) Pareto 前沿：非空，且前沿上任何点都不被前沿内其他点支配
front = ac.pareto_frontier(points)
assert front, "前沿为空"
for p in front:
    for q in front:
        if q is p:
            continue
        dominated = q[2] >= p[2] and q[3] >= p[3] and (q[2] > p[2] or q[3] > p[3])
        assert not dominated, (p, q)
passed += 1
print(f"[PASS] Pareto 前沿: {len(front)} 个点两两互不支配"
      f"（{', '.join(f'{p[0]}·{p[1]}' for p in front)}）")

print(f"{passed}/4 断言通过 —— 不存在全能压缩算法，选型就是在前沿上挑工作点")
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
