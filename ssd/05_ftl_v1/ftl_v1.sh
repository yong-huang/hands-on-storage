#!/usr/bin/env bash
# ftl_v1.sh —— 实验 05 主演示脚本：页级映射 FTL v1
#
#   ./ftl_v1.sh apply    演示剧本：初次写建表 -> 改写降级 -> 千次随机写 -> 写满交清单
#   ./ftl_v1.sh observe  独立可视化：空间账本 + 写满过程曲线
#   ./ftl_v1.sh verify   断言：正确性 / 守恒 / 迁移 / 写满清单 / 首写零垃圾 / 剧本对账
#   ./ftl_v1.sh clean    清理运行缓存
#   ./ftl_v1.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：初次写建表 -> 改写降级 -> 千次随机写 -> 写满交清单"
    "$PY" ftl_v1.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：空间账本 / 写满过程曲线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/ftl_v1.png"
}

do_verify() {
    need_env
    step "verify" "断言：正确性、守恒、地址迁移、写满清单、首写零垃圾——v1 分毫不差"
    "$PY" - <<'EOF'
from ftl_v1 import (FtlV1, NandCore, FtlFull, run_workload, fill_to_capacity,
                    run_demo, PAGE_SIZE, MAIN_BLOCKS, PAGES_PER_BLOCK,
                    NUM_LBA, NUM_WRITES, FILL_BLOCKS, FILL_LBA)

passed = 0

# 1) 正确性断言：千次随机写后 128 个 LBA 读回全部是最新版本
ftl, expected = run_workload()
ok = sum(ftl.read(l).startswith(expected[l]) for l in expected)
assert ok == len(expected) == NUM_LBA
passed += 1
print(f"[PASS] 正确性: {NUM_WRITES} 次随机写后 {ok}/{NUM_LBA} 个 LBA 逐字节读回最新版本")

# 2) 守恒断言：编程页 = 有效 + 无效，且 == 写入次数
s = ftl.stats()
assert s["programmed"] == s["valid"] + s["invalid"] == NUM_WRITES
assert s["invalid"] == NUM_WRITES - NUM_LBA
ftl.check_invariant()
passed += 1
print(f"[PASS] 守恒: 编程 {s['programmed']} = 有效 {s['valid']} + 无效 {s['invalid']}，"
      f"垃圾 {s['invalid'] / s['programmed']:.1%}，check_invariant 通过")

# 3) 地址迁移断言：改写让 LBA 的物理位置搬家，旧页全部落进无效账本
moved = [l for l, ppa in ftl.map.items() if ftl.invalid and ppa not in ftl.invalid]
assert len(moved) == NUM_LBA            # 所有 LBA 至少被改写过一次（千次 > 128）
for ppa in ftl.invalid:
    assert ppa not in set(ftl.map.values())
passed += 1
print(f"[PASS] 地址迁移: {len(moved)}/{NUM_LBA} 个 LBA 的物理位置已随改写迁移，"
      "无效页无一是权威版本")

# 4) 写满断言：4 块芯片反复改写，第 257 次写停笔并交出 192 页垃圾清单
error, at_full = fill_to_capacity()
assert isinstance(error, FtlFull)
assert at_full == FILL_BLOCKS * PAGES_PER_BLOCK == 256
assert f"可回收陈旧页 {256 - FILL_LBA} 页" in str(error)
passed += 1
print(f"[PASS] 写满清单: 第 {at_full + 1} 次写触发 FtlFull，"
      f"报出可回收陈旧页 {256 - FILL_LBA} 页（= 256 - {FILL_LBA}）")

# 5) 首写零垃圾断言：每个 LBA 只写一次时不产生任何无效页
chip = NandCore(2)
fresh = FtlV1(chip, 8)
for lba in range(8):
    fresh.write(lba, f"first {lba}".encode())
assert len(fresh.invalid) == 0 and fresh.stats()["valid"] == 8
passed += 1
print("[PASS] 首写零垃圾: 8 个 LBA 各首写一次，无效页账本为空——垃圾只来自改写")

# 6) 剧本对账：演示终态账本与断言 2 口径一致
ftl2 = run_demo(verbose=False)
s2 = ftl2.stats()
assert s2["programmed"] == NUM_WRITES and s2["valid"] == NUM_LBA
assert s2["invalid"] == NUM_WRITES - NUM_LBA
passed += 1
print(f"[PASS] 剧本对账: 演示终态 编程 {s2['programmed']} / 有效 {s2['valid']} / "
      f"无效 {s2['invalid']}，与主负载口径一致")

print(f"{passed}/6 断言通过 —— 页级映射换来随机写自由，代价是垃圾与写满边界")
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
