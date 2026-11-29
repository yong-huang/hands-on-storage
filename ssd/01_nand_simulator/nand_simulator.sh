#!/usr/bin/env bash
# nand_simulator.sh —— 实验 01 主演示脚本：NAND 芯片模拟器
#
#   ./nand_simulator.sh apply    演示剧本：顺序写 -> 擦除先行被拒 -> 擦除恢复 -> 万次负载统计
#   ./nand_simulator.sh observe  独立可视化：三原语时延不对称 + 次数/耗时占比对比
#   ./nand_simulator.sh verify   断言：擦除先行 / 擦除语义 / 时延比例 / 账本守恒 / 负载对账
#   ./nand_simulator.sh clean    清理运行缓存
#   ./nand_simulator.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：顺序写块 0 -> 擦除先行被拒 -> 擦除恢复 0xFF -> 万次混合负载"
    "$PY" nand_simulator.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：三原语时延不对称（对数轴）/ 次数占比 vs 耗时占比"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/nand_simulator.png"
}

do_verify() {
    need_env
    step "verify" "断言：擦除先行、擦除语义、时延比例、账本守恒、负载对账——NAND 的规矩分毫不差"
    "$PY" - <<'EOF'
from nand_simulator import (NandChip, EraseBeforeWriteError, payload,
                            run_workload, PAGE_SIZE, PAGES_PER_BLOCK,
                            T_READ, T_PROG, T_ERASE, ERASED)

passed = 0
ERASED_PAGE = bytes([ERASED]) * PAGE_SIZE

# 1) 擦除先行：同块不同页可顺序编程（真实 NAND 的填充方式），已编程的页复写被拒
chip = NandChip(num_blocks=2)
chip.program_page(0, 0, payload(0))
chip.program_page(0, 1, payload(1))  # 页 0/1 同块顺序编程——合法
try:
    chip.program_page(0, 0, payload(0))  # 复写已编程页——必须先擦除
    raise AssertionError("已编程页的复写未被拒绝")
except EraseBeforeWriteError:
    passed += 1
print("[PASS] 擦除先行: 同块不同页顺序编程合法，已编程的页复写被 EraseBeforeWriteError 拒绝")
chip2 = NandChip(num_blocks=2)
chip2.program_page(0, 1, payload(1))  # 失败的尝试没污染状态：新芯片同页可正常编程
assert chip2.read_page(0, 1).startswith(payload(1))
print("[PASS] 失败不记账: 被拒的编程没有污染介质状态，新芯片可正常写入")

# 2) 擦除语义：整块 64 页恢复全 0xFF，且其他块数据不受牵连（隔离）
chip2.program_page(1, 0, payload(0))
chip2.erase_block(0)
assert all(chip2.read_page(0, i) == ERASED_PAGE for i in range(PAGES_PER_BLOCK))
assert chip2.read_page(1, 0).startswith(payload(0))
passed += 1
print(f"[PASS] 擦除语义: erase 后该块 {PAGES_PER_BLOCK} 页全部恢复全 1（0xFF），块间互不牵连")

# 3) 万次混合负载：三类操作平均时延严格等于 1 : 10 : 100 模型常数
chip3 = NandChip()
run_workload(chip3)
s = chip3.stats()
assert s["avg_latency"]["read"] == T_READ
assert s["avg_latency"]["program"] == T_PROG
assert s["avg_latency"]["erase"] == T_ERASE
passed += 1
print(f"[PASS] 时延比例: 读/编程/擦除平均时延 = "
      f"{s['avg_latency']['read']:.0f}/{s['avg_latency']['program']:.0f}/"
      f"{s['avg_latency']['erase']:.0f}，严格符合 1:10:100 模型")

# 4) 账本守恒：总时间 = Σ(次数 × 单位时延)，总次数 = 三类之和
expect_time = (s["counts"]["read"] * T_READ
               + s["counts"]["program"] * T_PROG
               + s["counts"]["erase"] * T_ERASE)
assert s["total_time"] == expect_time
assert s["total_ops"] == sum(s["counts"].values())
passed += 1
print(f"[PASS] 账本守恒: {s['total_ops']:,} 次操作 / {s['total_time']:,} 时间单位，"
      "总时间与三类操作记账分毫不差")

# 5) 负载对账：恰好 10,000 次，擦除次数最少却占最多时间（不对称的后果）
assert s["total_ops"] == 10_000
assert 0 < s["counts"]["erase"] < s["counts"]["program"] < s["counts"]["read"]
assert s["time_share"]["erase"] > 0.5
passed += 1
print(f"[PASS] 负载对账: 恰好 10,000 次；擦除仅 {s['counts']['erase']:,} 次"
      f"（{s['counts']['erase'] / s['total_ops']:.1%}）却占 "
      f"{s['time_share']['erase']:.1%} 耗时——次数最少，时间最贵")

# 6) 编程语义：部分页编程，未写区域保持 0xFF，读回内容与写入一致
chip4 = NandChip(num_blocks=1)
chip4.program_page(0, 5, payload(5))
page = chip4.read_page(0, 5)
assert page.startswith(payload(5))
assert page[len(payload(5)):] == bytes([ERASED]) * (PAGE_SIZE - len(payload(5)))
passed += 1
print("[PASS] 编程语义: 部分页编程合法，未写区域保持全 1（0xFF），读回与写入一致")

print(f"{passed}/6 断言通过 —— 一切 SSD 机制都建立在'擦除先行'这条规矩上")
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
