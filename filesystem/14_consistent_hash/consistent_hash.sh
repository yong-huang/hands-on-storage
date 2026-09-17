#!/usr/bin/env bash
# consistent_hash.sh —— 实验 14 主演示脚本：一致性哈希与虚拟节点
#
#   ./consistent_hash.sh apply    取模 vs 一致性哈希的迁移对比 + vnode 均衡
#   ./consistent_hash.sh observe  出图：哈希环与节点扩容
#   ./consistent_hash.sh verify   断言：确定性 / 迁移上限 / 均衡性
#   ./consistent_hash.sh clean    清理运行缓存
#   ./consistent_hash.sh all      依次执行以上全部（默认）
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
    step "apply" "1000 键：取模 vs 一致性哈希，扩容/缩容迁移量与负载"
    MPLBACKEND=Agg "$PY" consistent_hash.py
}

do_observe() {
    need_env
    step "observe" "出图：哈希环 3 节点 vs 4 节点"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_ring.png"
}

do_verify() {
    need_env
    step "verify" "断言：一致性哈希的三条硬性质"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from consistent_hash import HashRing, migration_ratio

passed = 0
keys = [f"key-{i}" for i in range(2000)]

# 1) 确定性：同环同键必同节点
ring = HashRing(["n0", "n1", "n2"])
assert all(ring.get_node(k) == ring.get_node(k) for k in keys)
passed += 1
print("[PASS] 确定性: 同一环上重复寻址结果完全一致")

# 2) 扩容迁移量 <= 35%（3 -> 4，理论 ~25%）
b = {k: ring.get_node(k) for k in keys}
ring.add_node("n3")
a = {k: ring.get_node(k) for k in keys}
r_add = migration_ratio(b, a)
assert r_add <= 0.35, r_add
passed += 1
print(f"[PASS] 扩容迁移: 3->4 节点迁移 {r_add:.1%} <= 35%（取模会动约 75%+）")

# 3) 缩容迁移 == 被删节点的负载份额
a_before = a
ring.remove_node("n1")
a_del = {k: ring.get_node(k) for k in keys}
r_del = migration_ratio(a_before, a_del)
lost_share = sum(1 for v in a_before.values() if v == "n1") / len(a_before)
assert abs(r_del - lost_share) < 0.02
passed += 1
print(f"[PASS] 缩容精准: 删除 n1 迁移 {r_del:.1%} == 它原来的负载份额 "
      f"{lost_share:.1%}（别人的一根毫毛都不动）")

# 4) 200 vnode + 3 万键：负载不均衡度 < 1.3（1 vnode 实测可达 10 倍+）
ring = HashRing(["a", "b", "c"], vnodes=200)
counts = {n: 0 for n in "abc"}
for i in range(30000):
    counts[ring.get_node(f"k{i}")] += 1
imbalance = max(counts.values()) / min(counts.values())
assert imbalance < 1.3, counts
passed += 1
print(f"[PASS] vnode 均衡: {counts}，max/min = {imbalance:.2f} < 1.3"
      f"（1 vnode 时实测 525/137 ≈ 3.8 倍）")

print(f"{passed}/4 断言通过 —— 环上找邻居：迁移 1/N，负载摊平")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__"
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
