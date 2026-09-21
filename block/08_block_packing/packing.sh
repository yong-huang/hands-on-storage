#!/usr/bin/env bash
# packing.sh —— 实验 08 主演示脚本：压缩块打包
#
#   ./packing.sh apply    演示剧本：220 个混合块压缩打包 -> 解包验证 -> 统计
#   ./packing.sh observe  独立可视化：打包布局 + 索引表/单卷结构
#   ./packing.sh verify   断言：解包零错误 / 索引记账 / 卷约束 / 空间节省 / 封存时序
#   ./packing.sh clean    清理运行缓存
#   ./packing.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：220 个混合块压缩 -> 顺序首适配装箱 -> 解包验证 -> 统计"
    "$PY" packing.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：打包布局 / 索引表与单卷结构"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/packing_layout.png 与 output/index_structure.png"
}

do_verify() {
    need_env
    step "verify" "断言：压缩块的账本——解包零错误、索引记账与封存时序分毫不差"
    "$PY" - <<'EOF'
from packing import Packer, make_block, run_demo, PHYSICAL_SIZE, SLOT_META

passed = 0
packer = run_demo(verbose=False)
containers = packer.containers

# 1) 完整往返：220 块全部按索引解包，字节级还原原始数据
errors = sum(1 for i in range(220) if packer.unpack(i) != make_block(i))
assert errors == 0, f"解包错误 {errors} 个"
passed += 1
print("[PASS] 完整往返: 220 块解包全部与原始数据一致，0 错误")

# 2) 索引账本：每个逻辑块一条索引，每条 8B（blk_id 2B + offset 4B + len 2B）
assert len(packer.index) == 220
assert packer.slot_cost == 220 * SLOT_META, packer.slot_cost
passed += 1
print(f"[PASS] 索引账本: 220 条索引 × {SLOT_META}B = {packer.slot_cost}B 元数据开销")

# 3) 物理约束：封存后的每卷负载都不超过 32KB（装箱时拒绝超限）
assert all(len(c['data']) <= PHYSICAL_SIZE for c in containers)
passed += 1
print(f"[PASS] 物理约束: {len(containers)} 卷负载全部 ≤ {PHYSICAL_SIZE // 1024}KB")

# 4) 空间收益：220×4KB 压缩打包后节省超过 70%
raw_total = sum(len(make_block(i)) for i in range(220))
payload_total = sum(len(c['data']) for c in containers)
saving = 1 - payload_total / raw_total
assert saving > 0.70, saving
passed += 1
print(f"[PASS] 空间收益: {raw_total / 1024:.0f}KB -> {payload_total / 1024:.0f}KB，"
      f"节省 {saving:.1%}")

# 5) 封存时序：index 记录的卷号 == 该块实际所在卷（抽验每卷首尾两块）
for ci, c in enumerate(containers):
    for blk_id, _, _ in (c['slots'][0], c['slots'][-1]):
        assert packer.index[blk_id][0] == ci, (blk_id, ci, packer.index[blk_id])
passed += 1
print(f"[PASS] 封存时序: 先封存再开新卷，抽验 {len(containers)} 卷 × 2 块卷号全部一致")

print(f"{passed}/5 断言通过 —— 打包是压缩的配套组件：碎块归拢进大卷，索引 8B 定位")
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
