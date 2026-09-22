#!/usr/bin/env bash
# snapshot_clone.sh —— 实验 18 主演示脚本：快照克隆与差异比对
#
#   ./snapshot_clone.sh apply    演示剧本：打快照 -> 克隆 -> 双边独立写 -> 位图比对 -> 对账
#   ./snapshot_clone.sh observe  独立可视化：克隆关系三视图 + diff 位图热力图
#   ./snapshot_clone.sh verify   断言：克隆一致 / 写不越界 / 位图精确 / 对账
#   ./snapshot_clone.sh clean    清理运行缓存
#   ./snapshot_clone.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：打快照 -> clone_from 克隆 -> 双边独立写 -> diff 位图比对 -> 数字对账"
    "$PY" snapshot_clone.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：克隆关系三视图 / diff 位图热力图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/clone_relation.png 与 output/diff_heatmap.png"
}

do_verify() {
    need_env
    step "verify" "断言：克隆的账本——共享靠引用、差异靠位图、写时才分配"
    "$PY" - <<'EOF'
from snapshot_clone import (Volume, BlockStore, clone_from, diff_stats,
                            NUM_LBA, BLOCK_SIZE, run_demo)

passed = 0
store = BlockStore()
vol = Volume(store, "vol")
for i in range(20):
    vol.write(i, f"gen0-{i:02d}".encode())
snap = vol.snapshot("snap1")
pool_before = len(store.blocks)
clone = clone_from(snap, "clone1")

# 1) 克隆创建后与源逐块读一致（含稀疏位）、零新空间，且每块 refcount=3
same = all(clone.read(i) == snap.read(i) for i in range(NUM_LBA))
assert same and len(store.blocks) == pool_before == 20
assert all(b.refcount == 3 for b in store.blocks.values())   # 卷+快照+克隆
passed += 1
print("[PASS] 克隆一致: 32 个 LBA 逐块同源、块池仍 20 块，refcount 全为 3")

# 2) 双边独立写：克隆写不改源，卷写不影响克隆，快照永远旧值
for i in (3, 8, 15):
    vol.write(i, f"vol-{i}".encode())
for i in (3, 5, 19, 27):
    clone.write(i, f"cln-{i}".encode())
assert snap.read(3).rstrip(b"\x00") == b"gen0-03"
assert clone.read(8).rstrip(b"\x00") == b"gen0-08"
assert vol.read(5).rstrip(b"\x00") == b"gen0-05"
assert clone.read(5).rstrip(b"\x00") == b"cln-5"
assert vol.read(27) == b"\x00" * BLOCK_SIZE      # 克隆新写的稀疏位不越界到卷
assert clone.exclusive_blocks() == 4
passed += 1
print("[PASS] 写不越界: 克隆/卷各自新块，快照读回旧值，克隆独占 4 块")

# 3) diff 位图恰好标记被写入的 LBA
shared, diff, bitmap = diff_stats(vol, clone)
marks = {i for i in range(NUM_LBA) if bitmap[i]}
assert marks == {3, 5, 8, 15, 19, 27}, marks
passed += 1
print("[PASS] 位图精确: 差异位 = {3,5,8,15,19,27}，恰为双边写入的 LBA")

# 4) 差异块数 == 位图 popcount；基线 20 = 共享 15 + 已分叉 5
assert diff == sum(bitmap) == 6 and shared == 15
assert 20 - shared == 5
passed += 1
print("[PASS] 对账: 差异 6 == popcount，基线 20 = 共享 15 + 分叉 5")

# 5) 快照只读：任何写尝试都被 TypeError 拒绝
try:
    snap.write(0, b"x")
    raise AssertionError("快照写入未被拒绝")
except TypeError:
    passed += 1
    print("[PASS] 快照只读: snap.write 被 TypeError 拒绝，旧值基准安全")

# 6) 演示剧本对账：与断言重建的剧本终态一致
st = run_demo(verbose=False)
assert (st.shared, st.diff) == (15, 6) and sum(st.bitmap) == 6
passed += 1
print("[PASS] 剧本对账: 共享 15 / 差异 6，与断言剧本一致")

print(f"{passed}/6 断言通过 —— 克隆 = 永不过期的快照 + 写时分配，位图算清每一块")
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
