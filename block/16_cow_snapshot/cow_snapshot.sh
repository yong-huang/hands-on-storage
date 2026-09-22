#!/usr/bin/env bash
# cow_snapshot.sh —— 实验 16 主演示脚本：写时复制（COW）快照
#
#   ./cow_snapshot.sh apply    演示剧本：写入 -> snap1 -> COW 改写 -> snap2 -> 回滚 -> 删除回收
#   ./cow_snapshot.sh observe  独立可视化：快照链分叉共享 + 空间演化台阶
#   ./cow_snapshot.sh verify   断言：快照隔离 / COW 分裂 / 回滚指回 / 独占块回收 / 不变式
#   ./cow_snapshot.sh clean    清理运行缓存
#   ./cow_snapshot.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：写入 -> snap1 -> COW 改写 -> snap2 -> 回滚 snap1 -> 删除 snap2"
    "$PY" cow_snapshot.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：快照链与块版本分流 / 空间占用演化"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/snapshot_chain.png 与 output/space_growth.png"
}

do_verify() {
    need_env
    step "verify" "断言：引用计数是快照的账本——ref>1 才分裂，ref=0 即回收"
    "$PY" - <<'EOF'
from cow_snapshot import CowVolume, run_demo

passed = 0

# 1) 快照隔离：快照后改写，快照读回的仍是旧版本
vol = CowVolume()
vol.write(1, b"v1".ljust(512, b"."))
vol.snapshot_create("s")
vol.write(1, b"v2".ljust(512, b"."))
assert vol.read_snapshot("s", 1) == b"v1".ljust(512, b".")
assert vol.read(1) == b"v2".ljust(512, b".")
passed += 1
print("[PASS] 快照隔离: 快照后改写 lba1，快照读回 v1、卷读回 v2")

# 2) COW 分裂：对被快照钉住的块（refs=2）写入 → 新块出生接新数据，旧块原封不动
vol.snapshot_create("s2")          # 再拍一拍，钉住 v2 块
old_bid = vol.volume[1]
mode = vol.write(1, b"v3".ljust(512, b"."))
new_bid = vol.volume[1]
assert mode == "cow" and new_bid != old_bid
assert vol.blocks[new_bid].data == b"v3".ljust(512, b".")
assert vol.blocks[old_bid].data == b"v2".ljust(512, b".")
assert vol.blocks[old_bid].ref_count == 1
passed += 1
print(f"[PASS] COW 分裂: v2 块被 s2 钉住（refs=2），改写 v3 触发 COW，"
      f"旧块 #{old_bid} 数据原封不动、refs 降为 1")

# 3) 回滚：映射指回快照时刻的旧块，读回旧版本；孤儿块（v3）当场回收
first_bid = vol.snapshots["s"][1]
freed = vol.snapshot_rollback("s")
assert vol.volume[1] == first_bid
assert vol.read(1) == b"v1".ljust(512, b".")
assert freed == [new_bid], "回滚丢弃的 v3 块 refs 归零，应被回收"
passed += 1
print(f"[PASS] 回滚: 卷映射指回快照 s 时刻的块 #{first_bid}，读回 v1；"
      f"孤儿块 #{new_bid} 归零回收")

# 4) 删除回收：只有快照独占的块 refs 归零被回收，共享块幸存
state = run_demo(verbose=False)
vol2 = state.vol
assert vol2.recycled == [4, 5]
assert set(vol2.blocks) == {0, 1, 2, 3}
assert all(vol2.blocks[b].ref_count == 2 for b in vol2.blocks)  # 卷 + snap1
passed += 1
print(f"[PASS] 删除回收: snap2 独占块 {vol2.recycled} 被回收，"
      f"共享块 #0-#3 refs=2 幸存")

# 5) 引用计数不变式：每个块的 refs == 引用它的映射数（卷 + 快照逐一遍历）
assert vol.check_invariant() and vol2.check_invariant()
passed += 1
print("[PASS] 不变式: 两个场景全块 refs 与映射引用数严格相等")

print(f"{passed}/5 断言通过 —— ref>1 才分裂（COW），ref=0 即回收：共享与保护两全")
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
