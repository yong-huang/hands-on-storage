#!/usr/bin/env bash
# consistent_hash.sh —— 实验 29 主演示脚本：一致性哈希数据分布
#
#   ./consistent_hash.sh apply    演示剧本：3 节点分布 -> 加/删节点看迁移 -> 负载占比
#   ./consistent_hash.sh observe  独立可视化：哈希环展平视图 + 迁移率对比柱
#   ./consistent_hash.sh verify   断言：确定性 / 迁移率 / 删节点语义 / 负载均衡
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
    step "apply" "演示剧本：10000 个块 key 3 节点分布 -> 加第 4 节点看迁移 -> 删节点验证 -> 对比总表"
    "$PY" consistent_hash.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：哈希环展平视图 / 取模 vs 一致性哈希迁移率对比（静默重跑剧本）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/ring_dist.png 与 output/migration_compare.png"
}

do_verify() {
    need_env
    step "verify" "断言：哈希环的账本——确定性、迁移率、删节点语义与负载均衡分毫不差"
    "$PY" - <<'EOF'
from consistent_hash import (ConsistentHash, build_assignment,
                             modulo_assignment, migration_stats, N_KEYS)

passed = 0
keys = [f"blk-{i:05d}" for i in range(N_KEYS)]
nodes3 = ["node-A", "node-B", "node-C"]

# 1) 确定性：节点集合不变时，同一 key 恒映射同一节点（重建环也一样）
ring = ConsistentHash(nodes3)
first = build_assignment(ring, keys)
again = build_assignment(ConsistentHash(nodes3), keys)
assert all(first[k] == ring.get_node(k) == again[k] for k in keys)
passed += 1
print("[PASS] 确定性: 同一 key 恒映射同一节点，重建环后归属完全一致")

# 2) 覆盖性: 每个 key 都落在当前节点集合里，删掉的节点不再接收任何 key
ring.add_node("node-D")
assert all(ring.get_node(k) in ring.nodes for k in keys)
ring.remove_node("node-B")
assert all(ring.get_node(k) in ring.nodes for k in keys)
assert "node-B" not in ring.nodes
passed += 1
print("[PASS] 覆盖性: 归属永远指向存活节点，被删节点零残留")

# 3) 加 1 节点: 一致性哈希迁移率 < 35%（理论 ~25%），取模 > 70%
ring3 = ConsistentHash(nodes3)
ring4 = ConsistentHash(nodes3)
ring4.add_node("node-D")
a3, a4 = build_assignment(ring3, keys), build_assignment(ring4, keys)
ch_rate = migration_stats(a3, a4)[2]
mod_rate = migration_stats(modulo_assignment(keys, 3),
                           modulo_assignment(keys, 4))[2]
assert ch_rate < 0.35, ch_rate
assert mod_rate > 0.70, mod_rate
passed += 1
print(f"[PASS] 加节点: 一致性哈希迁移 {ch_rate:.1%} < 35%"
      f"（取模同场景 {mod_rate:.1%} > 70%），只动相邻弧段")

# 4) 删节点: 只有被删节点的 key 搬家，其余 key 原地不动
before = dict(a4)
ring4.remove_node("node-B")
after = build_assignment(ring4, keys)
moved, total, rm_rate = migration_stats(before, after)
untouched_moved = [k for k in keys
                   if before[k] != "node-B" and before[k] != after[k]]
assert not untouched_moved, untouched_moved[:5]
assert 0.15 < rm_rate < 0.35, rm_rate   # ≈被删节点的负载占比（理论 ~25%）
passed += 1
print(f"[PASS] 删节点: 迁移 {moved}/{total} = {rm_rate:.1%}"
      f"（≈被删节点负载占比），其余节点的 key 一个不动")

# 5) 负载均衡: vnode=100 时 3 节点最大/最小负载比 < 1.6
shares = {n: 0 for n in nodes3}
for owner in a3.values():
    shares[owner] += 1
ratio = max(shares.values()) / min(shares.values())
assert ratio < 1.6, (shares, ratio)
passed += 1
print(f"[PASS] 负载均衡: 3 节点占比 "
      f"{ {n: f'{c / N_KEYS:.1%}' for n, c in shares.items()} }，"
      f"最大/最小比 {ratio:.2f}x < 1.6x（vnode=100 抹平哈希倾斜）")

print(f"{passed}/5 断言通过 —— 增删节点只迁 ~1/N，这就是一致性哈希的全部意义")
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
