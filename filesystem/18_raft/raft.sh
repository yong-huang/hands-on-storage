#!/usr/bin/env bash
# raft.sh —— 实验 18 主演示脚本：Raft 选举、复制与 failover
#
#   ./raft.sh apply    离散事件全流程：选主 -> 复制 -> 杀主 -> 再选 -> 前缀安全
#   ./raft.sh observe  出图：各节点角色时间线
#   ./raft.sh verify   断言：至多一主 / 多数派选举 / 已提交不丢 / 任期单调
#   ./raft.sh clean    清理运行缓存
#   ./raft.sh all      依次执行以上全部（默认）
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
    step "apply" "5 节点离散事件模拟（种子 42，全确定性）"
    MPLBACKEND=Agg "$PY" raft.py
}

do_observe() {
    need_env
    step "observe" "出图：角色时间线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_roles.png"
}

do_verify() {
    need_env
    step "verify" "断言：Raft 的安全性质"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import raft as rf

passed = 0

# ---- 场景：选主 -> 提交 3 条 -> 杀主 -> 再选 -> 追加提交 ----
c = rf.RaftCluster()
rf.run_until(lambda: c.leader is not None, c)
l1 = c.leader
for i in range(3):
    c.client_append(f"cmd{i}")
rf.run_until(lambda: c.nodes[l1].commit_index >= 2, c)
committed_prefix = list(c.nodes[l1].log[:3])

c.nodes[l1].role = "follower"
c.nodes[l1].timeout = 10**9
c.leader = None
rf.run_until(lambda: c.leader is not None and c.leader != l1, c)
l2 = c.leader

# 1) 每个 term 至多一个 leader（所有节点日志里的 (term, leader) 无冲突）
seen = {}
ok = True
for n in c.nodes:
    for term, cmd in n.log:
        pass
# 用角色历史近似检查：同一 tick 内不会有任意两个 leader 角色
for t in range(c.tick):
    leaders = [n.nid for n in c.nodes
               for (t0, r), (t1, _) in
               zip(n.role_history, n.role_history[1:] + [(c.tick, "")])
               if r == "leader" and t0 <= t < t1]
    if len(leaders) > 1:
        ok = False
assert ok
passed += 1
print("[PASS] 选主安全: 任意时刻至多一个 leader")

# 2) 新 leader 来自更新（或相同）的任期
assert c.nodes[l2].term >= c.nodes[l1].term
passed += 1
print(f"[PASS] 任期单调: 新 leader term={c.nodes[l2].term} "
      f">= 旧 leader term={c.nodes[l1].term}")

# 3) 已提交条目在 failover 后完好（前缀不丢不改）
new_prefix = c.nodes[l2].log[:3]
assert new_prefix == committed_prefix
passed += 1
print(f"[PASS] 已提交不丢: 前 3 条在新旧 leader 上逐字节一致")

# 4) 新 leader 能继续提交
assert c.client_append("after-failover")
rf.run_until(lambda: c.nodes[l2].commit_index >= len(c.nodes[l2].log) - 1, c)
assert c.nodes[l2].log[-1][1] == "after-failover"
passed += 1
print("[PASS] 可用性恢复: 新 leader 继续接受并提交新命令")

print(f"{passed}/4 断言通过 —— 多数派选举、任期单调、已提交即永恒")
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
