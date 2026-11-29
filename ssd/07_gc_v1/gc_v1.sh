#!/usr/bin/env bash
# gc_v1.sh —— 实验 07 主演示脚本：垃圾回收 v1（贪心受害者）
#
#   ./gc_v1.sh apply    演示剧本：无 GC 写满即死 -> 开 GC 长写不倒 -> GC 账本 -> 结论
#   ./gc_v1.sh observe  独立可视化：空闲页锯齿 + 受害者画像
#   ./gc_v1.sh verify   断言：永不写满 / 释放记账 / 正确性 / 守恒 / 贪心受害者 / 剧本对账
#   ./gc_v1.sh clean    清理运行缓存
#   ./gc_v1.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：无 GC 写满即死 -> 开 GC 长写不倒 -> GC 账本 -> 结论"
    "$PY" gc_v1.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：空闲页锯齿 / 受害者画像"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/gc_v1.png"
}

do_verify() {
    need_env
    step "verify" "断言：永不写满、释放记账、数据正确、守恒、贪心受害者——GC 分毫不差"
    "$PY" - <<'EOF'
from gc_v1 import (FtlGC, FtlV1NoGC, NandCore, FtlFull, run_workload,
                   run_demo, WATERMARK, PAGES_PER_BLOCK, GC_BLOCKS,
                   NUM_LBA, NUM_WRITES)

passed = 0

# 1) 永不写满断言：2000 次写（容量只有 512 页）全程空闲页 ≥ 水位
ftl, min_free, expected = run_workload()
assert NUM_WRITES > GC_BLOCKS * PAGES_PER_BLOCK      # 负载超过裸容量
assert min_free >= WATERMARK, min_free
assert ftl.gc_events > 0
passed += 1
print(f"[PASS] 永不写满: {NUM_WRITES} 次写 > 容量 {GC_BLOCKS * PAGES_PER_BLOCK} 页，"
      f"GC {ftl.gc_events} 次护航，空闲页最低 {min_free} ≥ 水位 {WATERMARK}")

# 2) 释放记账断言：每次 GC 回收一整块（64 页），搬移数 = 64 - 受害者无效页数
total_reclaim = sum(g["invalid"] for g in ftl.gc_log) + ftl.gc_copied
assert total_reclaim == ftl.gc_reclaimed              # 无效 + 搬移 = 64×事件数
assert ftl.gc_reclaimed == PAGES_PER_BLOCK * ftl.gc_events
for g in ftl.gc_log:
    assert g["invalid"] + g["copied"] == PAGES_PER_BLOCK
passed += 1
print(f"[PASS] 释放记账: {ftl.gc_events} 次 GC 每次回收整块 {PAGES_PER_BLOCK} 页；"
      f"无效 {total_reclaim - ftl.gc_copied} + 搬移 {ftl.gc_copied} = "
      f"回收 {ftl.gc_reclaimed}，逐事件 64 页守恒")

# 3) 数据正确性断言：GC 搬移不丢不改，128 个 LBA 全部最新版本
ok = sum(ftl.read(l).startswith(expected[l]) for l in expected)
assert ok == len(expected) == NUM_LBA
passed += 1
print(f"[PASS] 数据正确: GC 搬移 {ftl.gc_copied} 页后，{ok}/{NUM_LBA} 个 LBA "
      "仍逐字节读回最新版本")

# 4) 守恒断言：物理页 = 有效 + 无效；生命周期编程 = 主机写 + GC 搬移
ftl.check_invariant()
s = ftl.stats()
physical = len(ftl.nand._pages)
assert physical == s["valid"] + s["invalid"], (physical, s)
assert s["programmed"] == NUM_WRITES + s["gc_copied"]
passed += 1
print(f"[PASS] 守恒: 物理页 {physical} = 有效 {s['valid']} + 无效 {s['invalid']}；"
      f"生命周期编程 {s['programmed']} = 主机 {NUM_WRITES} + GC 搬移 {s['gc_copied']}")

# 5) 贪心受害者断言：垃圾集中时，受害者永远是无效页最多的块
chip = NandCore(4)
ftl2 = FtlGC(chip, NUM_LBA)
for lba in range(PAGES_PER_BLOCK):           # 前 64 个 LBA 写满块 0
    ftl2.write(lba, f"cold {lba}".encode())
for r in range(3):                            # 全部改写 3 轮：块 0 垃圾满仓
    for lba in range(PAGES_PER_BLOCK):
        ftl2.write(lba, f"hot r{r}".encode())
for lba in range(PAGES_PER_BLOCK, PAGES_PER_BLOCK + 10):   # 新写挤占别的块
    ftl2.write(lba, "new".encode())
ftl2._gc()                                    # 手动触发一次：受害者应是块 0
assert ftl2.gc_log[0]["victim"] == 0
assert ftl2.gc_log[0]["invalid"] == PAGES_PER_BLOCK
assert ftl2.gc_copied == 0                    # 垃圾满仓：搬移为零
passed += 1
print(f"[PASS] 贪心受害者: 块 0 垃圾满仓（{PAGES_PER_BLOCK} 页无效）时，"
      "受害者必是块 0 且零搬移——贪心挑最脏的块")

# 6) 剧本对账：演示账本与独立测量一致
ftl3 = run_demo(verbose=False)
s3 = ftl3.stats()
assert s3["programmed"] == s["programmed"]
assert s3["gc_events"] == s["gc_events"]
assert s3["gc_copied"] == s["gc_copied"]
assert s3["gc_reclaimed"] == s["gc_reclaimed"]
passed += 1
print(f"[PASS] 剧本对账: GC 事件 {s3['gc_events']} / 搬移 {s3['gc_copied']} / "
      f"回收 {s3['gc_reclaimed']}，与主负载完全一致")

print(f"{passed}/6 断言通过 —— GC 用'挑最脏的块'让写入永不写满")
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
