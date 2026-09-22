#!/usr/bin/env bash
# ref_count.sh —— 实验 12 主演示脚本：引用计数管理
#
#   ./ref_count.sh apply    演示剧本：多 LBA 写重复数据 -> 共享 -> 逐个重写 -> 归零回收
#   ./ref_count.sh observe  独立可视化：引用计数阶梯曲线 + LBA->PBA 共享关系
#   ./ref_count.sh verify   断言：inc/dec 对称 / 归零必回收 / COW 分裂 / 共享发现
#   ./ref_count.sh clean    清理运行缓存
#   ./ref_count.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：6 LBA 写重复数据 -> 共享形成 -> 逐个重写（COW）-> 归零回收"
    "$PY" ref_count.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：引用计数阶梯曲线 / LBA->PBA 共享关系图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/ref_curve.png 与 output/sharing_map.png"
}

do_verify() {
    need_env
    step "verify" "断言：引用账本的纪律——inc/dec 对称、归零必回收、COW 必分离"
    "$PY" - <<'EOF'
from ref_count import RefCountManager, SharedVolume, run_demo

passed = 0
m = RefCountManager()

# 1) inc/dec 严格对称：加几次、减几次，计数与不变量 inc-dec==在账引用 全程吻合
assert m.inc_ref(7) == 1 and m.inc_ref(7) == 2 and m.inc_ref(7) == 3
assert m.get_count(7) == 3 and m.dec_ref(7) == 2 and m.dec_ref(7) == 1
assert m.get_count(7) == 1
assert m.total_inc - m.total_dec == m.stats()["total_refs"]
passed += 1
print("[PASS] inc/dec 对称: 3 加 2 减后 PBA 7 ref=1，不变量 inc-dec == 在账引用")

# 2) ref=0 必进回收列表：最后一笔 dec 触发回收，无引用的块绝不能赖在账上
last = m.dec_ref(7)
assert last == 0 and 7 in m.reclaimed and m.get_count(7) == 0
try:
    m.dec_ref(7)
    raise AssertionError("无引用可减却未报错")
except KeyError:
    passed += 1
print("[PASS] 归零回收: ref=0 即进回收列表，再减抛 KeyError——账本不容透支")

# 3) 两个 LBA 写同一内容 -> 共享同一 PBA（ref=2），物理块只有一份
vol = SharedVolume()
vol.write_lba(0, b"same-content-block")
vol.write_lba(1, b"same-content-block")
p0, p1 = vol.lba_table[0], vol.lba_table[1]
assert p0 == p1 and vol.refmgr.get_count(p0) == 2
passed += 1
print(f"[PASS] 共享发现: 两个 LBA 写同一内容 -> 同一 PBA {p0}，ref=2")

# 4) COW 分裂：重写共享块的一个引用者，旧块 ref-1、新块 ref=1，数据彻底分离
vol.write_lba(0, b"brand-new-content")
assert vol.lba_table[0] != p0
assert vol.refmgr.get_count(p0) == 1 and vol.refmgr.get_count(vol.lba_table[0]) == 1
assert vol.read_lba(0) == b"brand-new-content" and vol.read_lba(1) == b"same-content-block"
assert vol.events[-1].op == "cow"
passed += 1
print(f"[PASS] COW 分裂: LBA0 重写 -> 旧块 ref 2->1、新块 ref=1，两边读回各自数据")

# 5) 归零连指纹：旧块 ref=0 回收后指纹同步摘除，相同内容再写不会命中死块
vol2 = SharedVolume()
vol2.write_lba(0, b"doomed-block")
pba = vol2.lba_table[0]
vol2.write_lba(0, b"other-data")            # 旧块 ref=0 回收
assert pba in vol2.refmgr.reclaimed
fp = __import__("ref_count").sha256_fingerprint(b"doomed-block")
assert fp not in vol2.fp2pba, "已回收块的指纹必须摘除"
vol2.write_lba(1, b"doomed-block")          # 相同内容重现 -> 新块，而非命中死块
assert vol2.lba_table[1] != pba and vol2.read_lba(1) == b"doomed-block"
passed += 1
print("[PASS] 归零连指纹: 回收块指纹同步摘除，相同内容再写分配全新 PBA")

# 6) 剧本对账：PBA 0 引用阶梯 1->2->3（共享形成）-> 2->1->0（逐个重写回收）
vol = run_demo(verbose=False)
ladder = [s.get(0, 0) for s in vol.snapshots[:9]]
assert ladder == [1, 1, 2, 2, 3, 3, 2, 1, 0], ladder
assert vol.refmgr.reclaimed == [0, 1, 2]
assert vol.refmgr.total_inc - vol.refmgr.total_dec == vol.refmgr.stats()["total_refs"] == 6
assert all(vol.refmgr.get_count(p) == 1 for p in vol.lba_table.values())
passed += 1
print(f"[PASS] 剧本对账: PBA 0 阶梯 {ladder}，回收 [0,1,2]，期末 6 LBA 各占独占块")

print(f"{passed}/6 断言通过 —— 引用计数是共享块的生死簿：共享、COW、归零回收")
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
