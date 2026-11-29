#!/usr/bin/env bash
# pe_cycles.sh —— 实验 02 主演示脚本：擦写寿命与 P/E 循环计数
#
#   ./pe_cycles.sh apply    演示剧本：常规擦写 -> 热点压测到坏块诞生 -> 隔离性 -> 磨损账本
#   ./pe_cycles.sh observe  独立可视化：全片磨损分布 + 寿命消耗曲线
#   ./pe_cycles.sh verify   断言：寿命计到即坏 / 坏块拦截 / 账本守恒 / 隔离 / 计数封顶 / 剧本对账
#   ./pe_cycles.sh clean    清理运行缓存
#   ./pe_cycles.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：常规擦写 -> 热点压测到坏块诞生 -> 隔离性 -> 磨损账本总览"
    "$PY" pe_cycles.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：全片磨损分布 / 寿命消耗曲线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/pe_cycles.png"
}

do_verify() {
    need_env
    step "verify" "断言：寿命计到即坏、坏块拦截、账本守恒、隔离、计数封顶——磨损的规矩分毫不差"
    "$PY" - <<'EOF'
from pe_cycles import (WornNand, BadBlockError, torture_block, run_demo,
                       ENDURANCE, NUM_BLOCKS)

passed = 0

# 1) 寿命断言：反复擦写恰好 ENDURANCE 次后块报废，计数停在极限、不越界
chip = WornNand(num_blocks=2)
cycles = torture_block(chip, 0)
assert cycles == ENDURANCE, cycles
assert chip.wear[0] == ENDURANCE and 0 in chip.bad
passed += 1
print(f"[PASS] 寿命断言: 块 0 擦写 {cycles:,} 次后报废，计数恰好停在耐久极限 {ENDURANCE:,}")

# 2) 坏块拦截：报废后的块，编程/擦除/读取全部被 BadBlockError 拒绝
rejected_ops = []
for op in ("program", "erase", "read"):
    try:
        if op == "program":
            chip.program_page(0, 0, b"x")
        elif op == "erase":
            chip.erase_block(0)
        else:
            chip.read_page(0, 0)
    except BadBlockError:
        rejected_ops.append(op)
assert rejected_ops == ["program", "erase", "read"], rejected_ops
passed += 1
print("[PASS] 坏块拦截: 报废块的编程/擦除/读取三次尝试全部被 BadBlockError 拒绝")

# 3) 账本守恒：全片磨损计数之和 = 全片擦除总次数，逐块账本与 wear 数组一致
assert sum(chip.wear) == chip.total_erasures
book = chip.ledger()
assert all(book[b]["wear"] == chip.wear[b] for b in range(chip.num_blocks))
passed += 1
print(f"[PASS] 账本守恒: Σ磨损计数 {sum(chip.wear):,} = 全片擦除 {chip.total_erasures:,} 次，"
      "账本与数组逐块一致")

# 4) 隔离性：块 0 报废后，块 1 照常写读、寿命不受牵连
chip.program_page(1, 0, b"alive")
assert chip.read_page(1, 0).startswith(b"alive")
assert chip.remaining_life(1) == ENDURANCE - chip.wear[1]
passed += 1
print(f"[PASS] 隔离性: 块 0 报废后块 1 写读完好，剩余寿命 {chip.remaining_life(1):,} 次不受牵连")

# 5) 计数封顶：remaining_life 不会为负，wear 永不超过耐久极限
assert all(chip.wear[b] <= ENDURANCE for b in range(chip.num_blocks))
assert chip.remaining_life(0) == 0
passed += 1
print(f"[PASS] 计数封顶: 全部块 wear ≤ {ENDURANCE:,}，坏块剩余寿命为 0，不出现负数")

# 6) 剧本对账：8 块各 3 次 P/E + 块 0 压测 = 坏块恰 1 个、账本与口径一致
chip2 = run_demo(verbose=False)
book2 = chip2.ledger()
assert sorted(chip2.bad) == [0]
assert chip2.wear[0] == ENDURANCE
assert all(chip2.wear[b] == 3 for b in range(1, NUM_BLOCKS))
assert chip2.total_erasures == ENDURANCE + 3 * (NUM_BLOCKS - 1)
passed += 1
print(f"[PASS] 剧本对账: 坏块恰 1 个（块 0 @ {ENDURANCE:,}），其余 7 块各 3 次，"
      f"全片 {chip2.total_erasures:,} 次擦除对上账")

print(f"{passed}/6 断言通过 —— NAND 的寿命是擦出来的，账本记着每一笔")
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
