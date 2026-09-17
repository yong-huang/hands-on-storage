#!/usr/bin/env bash
# quorum.sh —— 实验 21 主演示脚本：Quorum 读写仲裁
#
#   ./quorum.sh apply    (N,W,R) 组合矩阵：理论判定 vs 随机交错模拟
#   ./quorum.sh observe  出图：交集保证示意 + 验证矩阵
#   ./quorum.sh verify   断言：理论-模拟一致 / 交集数学 / 旧值交错存在
#   ./quorum.sh clean    清理运行缓存
#   ./quorum.sh all      依次执行以上全部（默认）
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
    step "apply" "7 组 (N,W,R) 的理论与模拟对账"
    MPLBACKEND=Agg "$PY" quorum.py
}

do_observe() {
    need_env
    step "observe" "出图：交集示意 + 组合矩阵"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_quorum.png"
}

do_verify() {
    need_env
    step "verify" "断言：Quorum 的数学与实证"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from itertools import combinations
from quorum import (Node, write_quorum, read_quorum,
                    can_read_stale, guaranteed_fresh)

passed = 0

# 1) 数学：W+R>N 的全部组合都判 fresh
for n in (3, 4, 5, 7):
    for w in range(1, n + 1):
        for r in range(1, n + 1):
            assert guaranteed_fresh(n, w, r) == (w + r > n)
passed += 1
print("[PASS] 数学判定: guaranteed_fresh 等价于 W+R>N（四组 N 全量组合）")

# 2) 集合论：W+R>N 时任意读写集合交集 >= W+R-N >= 1
n, w, r = 5, 3, 3
universe = set(range(n))
for wset in combinations(universe, w):
    for rset in combinations(universe, r):
        assert len(set(wset) & set(rset)) >= w + r - n
passed += 1
print("[PASS] 交集数学: (5,3,3) 的全部 C(5,3)xC(5,3) 组合交集 >= 1")

# 3) 实证：W+R>N 时 2000 次随机交错零旧值
import random
random.seed(42)
stale = 0
for _ in range(2000):
    nodes = [Node(i) for i in range(n)]
    ws = set(random.sample(range(n), w))
    write_quorum(nodes, ws, "k", 2, "new")
    rs = set(random.sample(range(n), r))
    v, _ = read_quorum(nodes, rs, "k")
    if v < 2:
        stale += 1
assert stale == 0
passed += 1
print(f"[PASS] 实证 fresh: (5,3,3) 2000 次随机交错，旧值出现 {stale} 次")

# 4) 反例：W+R<=N 能构造出旧值（用最差组合验证）
assert can_read_stale(5, 3, 2)
passed += 1
print("[PASS] 反例存在: (5,3,2) 随机交错中出现旧值——没有免费的一致性")

# 5) 版本仲裁：读 R 份取最大版本就是最新（节点不回退前提下）
nodes = [Node(i) for i in range(5)]
write_quorum(nodes, {0, 1, 2}, "k", 3, "v3")
write_quorum(nodes, {2, 3, 4}, "k", 2, "v2-stale-write")   # 旧版本后写
v, val = read_quorum(nodes, {0, 3, 4}, "k")
assert (v, val) == (3, "v3")
passed += 1
print(f"[PASS] 版本仲裁: 旧版本乱序写入被拒，读回 (v={v}, {val!r})")

print(f"{passed}/5 断言通过 —— W+R>N 用冗余买新鲜，一笔清醒的交易")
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
