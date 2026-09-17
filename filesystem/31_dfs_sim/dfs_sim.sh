#!/usr/bin/env bash
# dfs_sim.sh —— 实验 31 主演示脚本：分布式文件系统终极串联
#
#   ./dfs_sim.sh apply    选主 -> 写 200 文件 -> 杀主 -> 全量校验
#   ./dfs_sim.sh observe  出图：拓扑与副本分布
#   ./dfs_sim.sh verify   断言：全链路六连
#   ./dfs_sim.sh clean    清理运行缓存
#   ./dfs_sim.sh all      依次执行以上全部（默认）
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
    step "apply" "选主 -> 写入 -> 杀主 -> 校验（种子 42 全确定性）"
    MPLBACKEND=Agg "$PY" dfs_sim.py
}

do_observe() {
    need_env
    step "observe" "出图：拓扑 + 副本负载分布"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_cluster.png"
}

do_verify() {
    need_env
    step "verify" "断言：全链路六连"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from dfs_sim import DFSCluster

passed = 0
cluster = DFSCluster({"rack-a": ["n0", "n1"], "rack-b": ["n2", "n3"],
                      "rack-c": ["n4"]})

# 1) 选主产生 epoch 与 primary
leader = cluster.elect()
assert cluster.primary == leader and cluster.epoch == 1
passed += 1
print(f"[PASS] 选主: epoch=1, primary={leader}")

# 2) 写入：200 文件全部 3 副本
for i in range(200):
    assert cluster.write(f"f{i:03d}", f"d{i}")
assert all(len(ns) == 3 for ns in cluster.namespace.values())
passed += 1
print("[PASS] 写入: 200 个文件各 3 副本")

# 3) 放置：副本跨 >=2 机架
cross = sum(1 for ns in cluster.namespace.values()
            if len({cluster.nodes[n].rack for n in ns}) >= 2)
assert cross == 200
passed += 1
print(f"[PASS] 机架感知: {cross}/200 个文件跨 >=2 机架")

# 4) 全量读回一致
ok = sum(1 for i in range(200)
         if cluster.read(f"f{i:03d}") == f"d{i}")
assert ok == 200
passed += 1
print(f"[PASS] 全量校验: {ok}/200 读回一致")

# 5) 杀主：接管 + 数据零丢失
cluster.kill(leader)
assert cluster.primary is not None and cluster.epoch == 2
readable, total = cluster.heal_check()
assert readable == total == 200
passed += 1
print(f"[PASS] 容错接管: 杀 primary 后 epoch=2、新主 "
      f"{cluster.primary}，数据 {readable}/{total} 零丢失")

# 6) 接管后继续写入
assert cluster.write("post-failover.dat", "still-alive")
assert cluster.read("post-failover.dat") == "still-alive"
passed += 1
print("[PASS] 可用性恢复: 接管后新写入照常工作")

print(f"{passed}/6 断言通过 —— 31 个实验的零件，一台会自愈的机器")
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
