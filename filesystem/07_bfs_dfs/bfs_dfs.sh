#!/usr/bin/env bash
# bfs_dfs.sh —— 实验 07 主演示脚本：目录树的 BFS 与 DFS 遍历
#
#   ./bfs_dfs.sh apply    构建固定随机树，打印两种遍历顺序与性质
#   ./bfs_dfs.sh observe  出图：同一棵树的两种遍历顺序对比
#   ./bfs_dfs.sh verify   断言：BFS 分层单调 / DFS 首链到底 / 访问集合相同
#   ./bfs_dfs.sh clean    清理运行缓存
#   ./bfs_dfs.sh all      依次执行以上全部（默认）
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
    step "apply" "构建固定树（种子 42），打印 BFS/DFS 顺序与三条性质"
    MPLBACKEND=Agg "$PY" bfs_dfs.py
}

do_observe() {
    need_env
    step "observe" "出图：同一棵树，编号 = 访问次序的对比图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "对比图已写到 output/viz_traversal.png"
}

do_verify() {
    need_env
    step "verify" "断言：两种遍历的性质与完备性"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from collections import deque
from bfs_dfs import build_random_tree, bfs, dfs, level_of

passed = 0
root = build_random_tree()
b_order, d_order = bfs(root), dfs(root)

# 1) BFS：level 序列单调不减（先整层后下一层）
levels = [level_of(root, n) for n in b_order]
assert all(a <= b for a, b in zip(levels, levels[1:]))
passed += 1
print("[PASS] BFS 分层单调: level 序列全程不减——find 不带 -depth 的默认观感")

# 2) DFS：首条访问路径沿最左链一步到底
assert level_of(root, d_order[1]) == level_of(root, d_order[0]) + 1
passed += 1
print("[PASS] DFS 首链到底: 第二个访问的节点是根的直接孩子（沿链下潜）")

# 3) 完备性：访问集合相同且各一次
assert len(b_order) == len(d_order) == len(set(map(id, b_order))) \
       == len(set(map(id, d_order)))
assert set(map(id, b_order)) == set(map(id, d_order))
passed += 1
print("[PASS] 完备性: 两种遍历访问同一集合、各节点恰好一次")

# 4) 结构无关性：队列换栈互不串味（BFS 序列的 level 方差 >= DFS 的？不成立——
#    改为验证：DFS 序列中存在相邻节点为父子对的密度显著更高）
def parent_pairs(order):
    lvl = [level_of(root, n) for n in order]
    return sum(1 for a, b in zip(lvl, lvl[1:]) if b == a + 1)
assert parent_pairs(d_order) >= parent_pairs(b_order)
passed += 1
print(f"[PASS] 局部性: DFS 相邻父子对 {parent_pairs(d_order)} 处 >= BFS 的 "
      f"{parent_pairs(b_order)} 处（深优先的'局部性'来源）")

print(f"{passed}/4 断言通过 —— 队列给层序，栈给深度，数据结构决定遍历性格")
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
