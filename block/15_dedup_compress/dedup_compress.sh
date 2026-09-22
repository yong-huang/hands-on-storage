#!/usr/bin/env bash
# dedup_compress.sh —— 实验 15 主演示脚本：去重与压缩协同
#
#   ./dedup_compress.sh apply    演示剧本：三策略跑同一混合数据集，输出空间对比表
#   ./dedup_compress.sh observe  独立可视化：节省分解堆叠柱 + 三策略占用与闸门证据
#   ./dedup_compress.sh verify   断言：联合最优 / 读回无损 / 压缩调用记账 / 节省吻合
#   ./dedup_compress.sh clean    清理运行缓存
#   ./dedup_compress.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：仅去重 / 仅压缩 / 先去重再压缩，640KB 混合数据集对比"
    "$PY" dedup_compress.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：节省分解堆叠柱 / 三策略总占用与闸门证据"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/saving_breakdown.png 与 output/strategy_compare.png"
}

do_verify() {
    need_env
    step "verify" "断言：去重先于压缩——重复块不值得花 CPU"
    "$PY" - <<'EOF'
from dedup_compress import (DedupCompressPipeline, make_mixed_dataset,
                            sha256_hex, run_demo, CHUNK_SIZE)

passed = 0
state = run_demo(verbose=False)
dedup_only, comp_only, joint = state.results

# 1) 联合策略占用 ≤ 两种单独策略的最小值（协同不劣于单干）
alone_min = min(dedup_only.stats.stored_bytes, comp_only.stats.stored_bytes)
assert joint.stats.stored_bytes <= alone_min
passed += 1
print(f"[PASS] 联合最优: 联合落盘 {joint.stats.stored_bytes:,}B "
      f"≤ 单独策略最小值 {alone_min:,}B")

# 2) 压缩调用次数 == 未命中块数（去重先于压缩的直接证据）
assert joint.stats.compress_calls == joint.stats.misses
assert comp_only.stats.compress_calls == comp_only.stats.chunks
passed += 1
print(f"[PASS] 闸门记账: 联合策略压缩调用 {joint.stats.compress_calls} 次 "
      f"== 未命中 {joint.stats.misses} 块；仅压缩策略 {comp_only.stats.chunks} 块全压")

# 3) 去重节省与重复率吻合：节省字节 = 重复块数 × 块大小
chunks = make_mixed_dataset()
seen = {}
for c in chunks:
    seen[sha256_hex(c)] = seen.get(sha256_hex(c), 0) + 1
dup_chunks = sum(n - 1 for n in seen.values())
expect = dup_chunks * CHUNK_SIZE
assert dedup_only.stats.dedup_savings == expect
assert joint.stats.dedup_savings == expect
passed += 1
print(f"[PASS] 节省吻合: 重复 {dup_chunks} 块，去重节省 "
      f"{dedup_only.stats.dedup_savings:,}B == 重复率口径")

# 4) 读回无损：三种策略解压拼接后与原始数据逐字节一致
dataset = b"".join(chunks)
assert all(r.lossless for r in state.results)
passed += 1
print(f"[PASS] 读回无损: 3 种策略解压读回 {len(dataset):,}B 全部与原始一致")

# 5) 引用计数：命中块 refs > 1，全部块 refs 之和 == 总块数
pipe = DedupCompressPipeline(dedup=True, compress=True)
for c in chunks:
    pipe.write(c)
ref_sum = sum(c.refs for c in pipe.index.values())
assert ref_sum == pipe.stats.chunks
assert any(c.refs > 1 for c in pipe.index.values())
passed += 1
print(f"[PASS] 引用计数: {len(pipe.index)} 个唯一块引用之和 "
      f"{ref_sum} == 总块数 {pipe.stats.chunks}，存在 refs>1 的共享块")

print(f"{passed}/5 断言通过 —— 去重先于压缩：命中短路返回，未命中才轮到 zlib")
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
