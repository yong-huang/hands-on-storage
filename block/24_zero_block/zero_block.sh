#!/usr/bin/env bash
# zero_block.sh —— 实验 24 主演示脚本：零块检测与未映射优化
#
#   ./zero_block.sh apply    演示剧本：稀疏场景构造 -> 零块路径写入 -> 两种策略对比
#   ./zero_block.sh observe  独立可视化：零块分布网格 + 空间节省对比
#   ./zero_block.sh verify   断言：判定正确 / 零误判 / 零块不占物理 / 读全零 / 节省口径
#   ./zero_block.sh clean    清理运行缓存
#   ./zero_block.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：构造稀疏场景（掺零 30%~60%）-> 零块未映射 -> 物理占用对比"
    "$PY" zero_block.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：零块分布网格 / 检测 vs 不检测物理占用"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/zero_map.png 与 output/saving.png"
}

do_verify() {
    need_env
    step "verify" "断言：零块的纪律——判得准、不占盘、读得回、账对得上"
    "$PY" - <<'EOF'
from zero_block import (BLOCK_SIZE, ZERO_BLOCK, ZeroBlockDetector,
                        ZeroAwareStore, build_dataset, run_demo)

passed = 0
detector = ZeroBlockDetector()

# 1) 全零块判定正确（各类长度）：空、1 字节、半块、整块；两种口径结论一致
#    （指纹口径面向整块——写路径先 pad 到块大小，故对 pad 后的块比对）
for z in (b'', b'\x00', b'\x00' * 2048, ZERO_BLOCK):
    assert detector.is_zero(z), z
    assert detector.is_zero_fingerprint(z.ljust(BLOCK_SIZE, b'\x00')), z
passed += 1
print("[PASS] 判定正确: 空/1B/2KB/4KB 全零块均判零，any() 与指纹口径一致")

# 2) 非零块零误判：首/尾/中间带非零字节都判非零；数据集 64 个非零块无一冤枉
for nz in (b'\x01', b'\x00' * 4095 + b'\x01', b'\x01' + b'\x00' * 4095,
           b'\x00' * 2048 + b'\xff' + b'\x00' * 2047):
    assert not detector.is_zero(nz), nz
scene = run_demo(verbose=False)
truth = {s.index: s.is_zero for s in scene.dataset}
assert all(detector.is_zero(s.data) == s.is_zero for s in scene.dataset)
assert sum(truth.values()) == 56
passed += 1
print("[PASS] 零误判: 4 类非零块全判非零；120 块数据集与 ground truth 完全一致")

# 3) 写零块不分配物理块：物理占用 0 字节，覆盖写零还释放旧数据
store = ZeroAwareStore()
assert store.write_block(0, b'\x00' * BLOCK_SIZE) is False
assert 0 not in store._physical and store.stats.physical_blocks == 0
assert store.physical_bytes == 0
store.write_block(0, b'x' * BLOCK_SIZE)          # 先写非零
assert store.write_block(0, ZERO_BLOCK) is False  # 再覆盖写零
assert 0 not in store._physical and store.physical_bytes == 0
passed += 1
print("[PASS] 零块不落盘: 物理占用 0 字节；覆盖写零释放旧物理块")

# 4) 读零块路径返回全零：未映射补零，语义与非零块无差别
assert store.read_block(7) == ZERO_BLOCK          # 从未写过的块
assert store.read_block(0) == ZERO_BLOCK          # 覆盖写零后的块
passed += 1
print("[PASS] 读零返回全零: 未映射路径补全零，上层感知不到缺块")

# 5) 节省口径分毫不差：saved_bytes == 零块数 × 块大小；本场景 56 x 4096
st = scene.store.stats
assert st.zero_blocks == 56 and st.saved_bytes == 56 * BLOCK_SIZE
assert st.physical_blocks == 64 and st.total_blocks == 120
passed += 1
print(f"[PASS] 节省口径: saved_bytes = 56 x 4096 = {st.saved_bytes} B（224KB），不多报一字节")

# 6) 检测 vs 不检测：同一数据集物理占用 256KB 对 480KB，省 46.7%
assert scene.store.physical_bytes == 64 * BLOCK_SIZE
naive = 120 * BLOCK_SIZE
assert scene.store.physical_bytes == naive - st.saved_bytes
assert st.saved_bytes / naive == scene.zero_ratio
passed += 1
print(f"[PASS] 策略对比: 不检测 {naive // 1024}KB vs 检测 {scene.store.physical_bytes // 1024}KB，"
      f"节省 {st.saved_bytes / naive:.1%}")

print(f"{passed}/6 断言通过 —— 零块不配拥有物理块：判得准才省得下")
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
