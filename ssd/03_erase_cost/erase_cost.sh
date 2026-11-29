#!/usr/bin/env bash
# erase_cost.sh —— 实验 03 主演示脚本：擦除先行的代价
#
#   ./erase_cost.sh apply    演示剧本：约束拦截 -> 邻居全灭 -> 异地更新 -> 垃圾账本
#   ./erase_cost.sh observe  独立可视化：策略对比 + 陈旧页堆积曲线
#   ./erase_cost.sh verify   断言：约束拦截 / 邻居全灭 / 正确性 / 映射 / 守恒 / 剧本对账
#   ./erase_cost.sh clean    清理运行缓存
#   ./erase_cost.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：约束拦截 -> 邻居全灭 -> 异地更新 1000 写 -> 垃圾账本"
    "$PY" erase_cost.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：策略数据保全对比 / 陈旧页堆积曲线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/erase_cost.png"
}

do_verify() {
    need_env
    step "verify" "断言：约束拦截、邻居全灭、映射正确、账本守恒——FTL 存在的理由分毫不差"
    "$PY" - <<'EOF'
from erase_cost import (RawNand, LogFTL, EraseBeforeWriteError,
                        run_log_workload, run_demo,
                        PAGE_SIZE, PAGES_PER_BLOCK, NUM_LBA, NUM_WRITES)

passed = 0
ERASED = bytes([0xFF]) * PAGE_SIZE

# 1) 约束断言：直接覆写已编程页被 EraseBeforeWriteError 拦截
chip = RawNand(num_blocks=1)
chip.program_page(0, 1, "旧数据".encode())
try:
    chip.program_page(0, 1, "新数据".encode())
    raise AssertionError("原位覆写未被拦截")
except EraseBeforeWriteError:
    passed += 1
print("[PASS] 约束拦截: 原位更新第一步就被擦除先行约束挡下")

# 2) 邻居全灭断言：绕开约束（整块擦除）重写 1 页，同块其余 3 页数据全毁
chip2 = RawNand(num_blocks=1)
for i in (0, 1, 2, 3):
    chip2.program_page(0, i, f"邻居 {i}".encode())
chip2.erase_block(0)
chip2.program_page(0, 1, "新数据".encode())
destroyed = [i for i in (0, 2, 3) if chip2.read_page(0, i) == ERASED]
assert destroyed == [0, 2, 3], destroyed
assert chip2.read_page(0, 1).startswith("新数据".encode())
passed += 1
print(f"[PASS] 邻居全灭: 整块擦除后只重写 1 页，其余 {len(destroyed)}/3 页读回全 0xFF——"
      "更新 4KB 毁掉 256KB")

# 3) 正确性断言：异地更新扛住 1000 次随机写，每个 LBA 读回都是最新版本
ftl, expected = run_log_workload()
ok = sum(ftl.read(l).startswith(expected[l]) for l in expected)
assert ok == len(expected) == NUM_LBA
passed += 1
print(f"[PASS] 正确性: 随机写 {NUM_WRITES} 次后 {ok}/{NUM_LBA} 个 LBA 读回最新版本（100%）")

# 4) 映射断言：每个 LBA 的映射指向的物理页恰好存着最新数据；旧版本全在陈旧集合
for lba, ppa in ftl.map.items():
    assert ftl.nand.read_page(*ppa).startswith(expected[lba])
    assert ppa not in ftl.stale
passed += 1
print(f"[PASS] 映射: {NUM_LBA} 个映射指针全部指向最新版本，无一落进陈旧集合")

# 5) 守恒断言：编程页 = 有效 ∪ 陈旧，不多不少
all_prog = set(ftl.nand._pages.keys())
valid = set(ftl.map.values())
assert all_prog == valid | ftl.stale
assert valid.isdisjoint(ftl.stale)
assert len(all_prog) == NUM_WRITES
assert len(ftl.stale) == NUM_WRITES - NUM_LBA
passed += 1
print(f"[PASS] 守恒: 编程 {len(all_prog)} 页 = 有效 {len(valid)} + 陈旧 {len(ftl.stale)}，"
      f"垃圾占 {len(ftl.stale) / NUM_WRITES:.1%}")

# 6) 剧本对账：演示终态 1000 编程 / 32 有效 / 968 陈旧
ftl2 = run_demo(verbose=False)
assert ftl2.programmed == NUM_WRITES
assert len(ftl2.map) == NUM_LBA
assert len(ftl2.stale) == NUM_WRITES - NUM_LBA
passed += 1
print(f"[PASS] 剧本对账: 编程 {ftl2.programmed} / 有效 {len(ftl2.map)} / "
      f"陈旧 {len(ftl2.stale)}，口径与断言 5 一致")

print(f"{passed}/6 断言通过 —— 原位更新死路一条，异地更新的代价是垃圾")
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
