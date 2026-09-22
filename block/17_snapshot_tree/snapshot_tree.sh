#!/usr/bin/env bash
# snapshot_tree.sh —— 实验 17 主演示脚本：快照树与级联快照
#
#   ./snapshot_tree.sh apply    演示剧本：卷 -> s1 -> 分叉 s2a/s2b -> 删中间被拒 -> 删叶子回收
#   ./snapshot_tree.sh observe  独立可视化：快照树结构 + 各快照独占/共享空间
#   ./snapshot_tree.sh verify   断言：分支隔离 / 删除守卫 / 独占块回收 / 空间对账
#   ./snapshot_tree.sh clean    清理运行缓存
#   ./snapshot_tree.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：卷写基线 -> create s1 -> branch s2a/s2b -> 各自写入 -> 删中间被拒 -> 删叶子回收"
    "$PY" snapshot_tree.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：快照树结构 / 各快照独占与共享空间堆叠条"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/tree_structure.png 与 output/space_by_snapshot.png"
}

do_verify() {
    need_env
    step "verify" "断言：快照树的账本——共享靠引用、回收看独占、删除看依赖"
    "$PY" - <<'EOF'
from snapshot_tree import SnapshotTree, VOLUME, run_demo

passed = 0
t = SnapshotTree()
for i in range(8):
    t.write(VOLUME, i, f"gen0-{i}".encode())
t.create("s1")
t.branch("s2a", "s1")
t.branch("s2b", "s1")
t.write("s2a", 0, b"branch-A")
t.write("s2a", 1, b"branch-A1")
t.write("s2a", 2, b"branch-A2")
t.write("s2b", 0, b"branch-B")
t.write("s2b", 3, b"branch-B3")

# 1) 分支隔离：同一 LBA 两分支各写各的，上游 s1 与工作卷读回旧值
assert t.read("s2a", 0).rstrip(b"\x00") == b"branch-A"
assert t.read("s2b", 0).rstrip(b"\x00") == b"branch-B"
assert t.read("s1", 0).rstrip(b"\x00") == b"gen0-0"
assert t.read(VOLUME, 0).rstrip(b"\x00") == b"gen0-0"
passed += 1
print("[PASS] 分支隔离: s2a/s2b 同写 LBA0 互不干扰，s1 与卷不受影响")

# 2) 删除守卫：有子节点的中间快照拒绝删除
try:
    t.delete("s1")
    raise AssertionError("中间快照删除未被拒绝")
except RuntimeError:
    passed += 1
    print("[PASS] 删除守卫: s1 有子节点 s2a/s2b，delete 被 RuntimeError 拒绝")

# 3) 删叶子回收独占块：s2a 独占 3 块 refcount 归零出池，池 13 -> 10
assert len(t.pool) == 13
freed = t.delete("s2a")
assert freed == 3, f"应回收 3 个独占块，实际 {freed}"
assert len(t.pool) == 10
passed += 1
print("[PASS] 叶子回收: 删 s2a 回收 3 个独占块，块池 13 -> 10")

# 4) 共享块只减引用不回收：s2b 仍读得到全部基线数据
assert t.read("s2b", 1).rstrip(b"\x00") == b"gen0-1"
assert t.read("s1", 7).rstrip(b"\x00") == b"gen0-7"
passed += 1
print("[PASS] 共享保全: 共享块只减引用，s1/s2b 基线数据读回无损")

# 5) 空间口径：每快照占用 = Σ独占块，且 池大小 = Σ独占 + 共享种数
assert t.usage("s2b") == (2, 6), t.usage("s2b")
excl_sum, shared_kinds, pool = t.accounting()
assert excl_sum + shared_kinds == pool == 10
passed += 1
print(f"[PASS] 空间对账: s2b 独占 2/共享 6；Σ独占 {excl_sum} + 共享种数 "
      f"{shared_kinds} = 池 {pool}")

# 6) 演示剧本对账：与 verify 重建的剧本终态一致
st = run_demo(verbose=False)
assert st.deleted == {"s2a": 3} and st.pool_size_before == 13
assert st.pool_size_after == 10
passed += 1
print("[PASS] 剧本对账: 删 s2a 回收 3 块，池 13 -> 10，与断言剧本一致")

print(f"{passed}/6 断言通过 —— 快照树用引用计数管共享，用依赖关系管删除")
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
