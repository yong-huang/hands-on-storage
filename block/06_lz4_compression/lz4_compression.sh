#!/usr/bin/env bash
# lz4_compression.sh —— 实验 06 主演示脚本：LZ4 风格块压缩
#
#   ./lz4_compression.sh apply    压缩 6 类数据 × 24 块，验证无损往返并打印压缩率报告
#   ./lz4_compression.sh observe  独立可视化：块大小对比图 + 压缩率分布图
#   ./lz4_compression.sh verify   断言：无损往返 / 膨胀边界 / 压缩率量级 / 编解码确定性
#   ./lz4_compression.sh clean    清理运行缓存
#   ./lz4_compression.sh all      依次执行以上全部（默认）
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
    step "apply" "压缩 6 类数据 × 24 块：无损往返验证 + 分类型压缩率报告"
    "$PY" lz4_compression.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：压缩前后块大小对比 / 压缩率分布"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/block_compare.png 与 output/cr_distribution.png"
}

do_verify() {
    need_env
    step "verify" "断言：LZ4 编解码的账本——无损、膨胀边界与确定性"
    "$PY" - <<'EOF'
from lz4_compression import LZ4Codec, BLOCK_SIZE, run_demo

passed = 0
results = run_demo(verbose=False)

# 1) 6 类数据 × 24 块：decompress(compress(x)) == x 全部成立（run_demo 有错即退出）
assert len(results) == 144, len(results)
by_type = {}
for tname, idx, orig, comp, ratio in results:
    by_type.setdefault(tname, []).append((orig, comp, ratio))
assert all(len(v) == 24 for v in by_type.values())
passed += 1
print("[PASS] 无损往返: 6 类 × 24 块共 144 次 decompress(compress(x)) == x，零错误")

# 2) 全零块：66x 量级——一整块 0x00 压完不到 200B
zero_sizes = [comp for orig, comp, ratio in by_type['全零块']]
assert max(zero_sizes) < 200, max(zero_sizes)
passed += 1
print(f"[PASS] 全零块: 最大压缩后 {max(zero_sizes)}B < 200B，"
      f"压缩率 {BLOCK_SIZE / max(zero_sizes):.0f}x —— 重复 = 可压缩")

# 3) 随机数据：压缩后 >= 原始大小——token/offset 开销让熵高的数据越压越大
random_grow = [(orig, comp) for orig, comp, ratio in by_type['随机数据']]
assert all(comp >= orig for orig, comp in random_grow)
passed += 1
print(f"[PASS] 随机数据: 24 块压缩后全部 >= 4096B（实测 {random_grow[0][1]}B），印证「越压越大」")

# 4) 压缩率量级：重复文本 > 10x，随机数据 < 1.1x——两端差一个数量级以上
#    （results 里的 ratio = 压缩后/原始，与压缩率互为倒数）
text_ratio = [ratio for orig, comp, ratio in by_type['重复文本']]
random_ratio = [ratio for orig, comp, ratio in by_type['随机数据']]
assert max(text_ratio) < 0.1, max(text_ratio)          # 压缩率 = 1/ratio > 10x
assert min(random_ratio) > 1 / 1.1, min(random_ratio)  # 压缩率 = 1/ratio < 1.1x
passed += 1
print(f"[PASS] 压缩率量级: 重复文本最低 {1 / max(text_ratio):.1f}x（>10x），"
      f"随机数据最高 {1 / min(random_ratio):.2f}x（<1.1x）")

# 5) 编解码确定性：同一输入压两次，字节级一致（压缩器无隐藏状态/时间戳）
codec = LZ4Codec()
for sample in (b'A' * 4096, bytes(range(256)) * 16, b'hello lz4' * 456):
    assert codec.compress(sample) == codec.compress(sample)
    assert codec.decompress(codec.compress(sample)) == sample
passed += 1
print("[PASS] 编解码确定性: 同一输入两次压缩字节级一致，往返仍然无损")

print(f"{passed}/5 断言通过 —— 无损压缩的全部收益都来自数据里的重复")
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
