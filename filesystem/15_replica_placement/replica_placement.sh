#!/usr/bin/env bash
# replica_placement.sh —— 实验 15 主演示脚本：机架感知的三副本
#
#   ./replica_placement.sh apply    放置 6 个文件 + 杀整机架 + 补齐
#   ./replica_placement.sh observe  出图：放置策略与补齐
#   ./replica_placement.sh verify   断言：三副本 / 跨机架 / 整机架存活 / 补齐
#   ./replica_placement.sh clean    清理运行缓存
#   ./replica_placement.sh all      依次执行以上全部（默认）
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
    step "apply" "放置 -> 杀 rack-a 全部节点 -> 补齐"
    MPLBACKEND=Agg "$PY" replica_placement.py
}

do_observe() {
    need_env
    step "observe" "出图：放置策略 + 整机架故障后的补齐"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_placement.png"
}

do_verify() {
    need_env
    step "verify" "断言：副本策略的四条硬性质"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import replica_placement as rp

passed = 0
cluster = rp.Cluster({"rack-a": ["dn-a1", "dn-a2"],
                      "rack-b": ["dn-b1", "dn-b2"],
                      "rack-c": ["dn-c1", "dn-c2"]})
files = [f"f{i}" for i in range(30)]
for f in files:
    cluster.place(f, writer_rack="rack-a")

# 1) 每个文件恰好 3 副本且在 3 台不同节点
assert all(len(cluster.replicas[f]) == 3 for f in files)
passed += 1
print("[PASS] 三副本: 30 个文件各 3 副本、3 台不同节点")

# 2) 跨机架：每个文件至少分布在 2 个机架
assert all(len(cluster.files_on_racks(f)) >= 2 for f in files)
passed += 1
print("[PASS] 机架感知: 每个文件的副本跨 >= 2 机架（一个机架炸不炸全丢）")

# 3) 写方机架必有 1 副本（读局部性）
assert all("rack-a" in cluster.files_on_racks(f) for f in files)
passed += 1
print("[PASS] 读局部性: 副本 1 总在写方机架——rack-a 的读不用跨机架")

# 4) 杀 rack-a 两台 + 补齐：所有文件仍可读
for n in ("dn-a1", "dn-a2"):
    cluster.kill_node(n)
before_alive = cluster.healthy_files()
rep = cluster.heal()
assert rep["lost"] == [] and cluster.healthy_files() == len(files)
assert all(len(ns) == 3 for ns in cluster.replicas.values())
passed += 1
print(f"[PASS] 补齐闭环: 整机架死亡后 {before_alive}/{len(files)} 可读，"
      f"补齐后 30/30 可读且恢复 3 副本")

print(f"{passed}/4 断言通过 —— 机架感知：单机架故障不再是数据事故")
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
