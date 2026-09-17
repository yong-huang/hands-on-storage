#!/usr/bin/env bash
# permission.sh —— 实验 04 主演示脚本：UGO 权限位与判定链
#
#   ./permission.sh apply    演示场景：五类用户 × 三种典型文件，输出权限热力图
#   ./permission.sh observe  独立可视化：判定矩阵 / 9 位分解 / 判定链流程图
#   ./permission.sh verify   断言：root 直通 / 三类身份 / 补充组 / chmod 双模式
#   ./permission.sh clean    清理运行缓存
#   ./permission.sh all      依次执行以上全部（默认）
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
    step "apply" "演示场景：root/alice/bob/charlie/dave 对典型文件的判定与热力图"
    MPLBACKEND=Agg "$PY" permission.py
    echo "热力图已写到 output/permission_heatmap.png、permission_heatmap_extra.png"
}

do_observe() {
    need_env
    step "observe" "独立可视化：判定矩阵 / 9 位分解 / ACL 判定链流程图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_matrix.png、viz_bits.png、viz_acl_flow.png"
}

do_verify() {
    need_env
    step "verify" "断言：UGO 判定链与两种 chmod 模式"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from permission import User, File

passed = 0

# 文件：属主 1000，属组 1000，权限 640 = rw-r-----
secret = File("doc.txt", owner_uid=1000, owner_gid=1000,
              permissions={'owner': 6, 'group': 4, 'other': 0})

# 1) root 特权：000 权限照样写
locked = File("locked", owner_uid=1000, owner_gid=1000,
              permissions={'owner': 0, 'group': 0, 'other': 0})
assert locked.check_permission(User("root", 0, 0), 'write')
passed += 1
print("[PASS] root 直通: uid=0 对 000 权限的文件照样 write —— 特权位压过一切")

# 2) owner 判定（命中即停，不看后面）
alice = User("alice", 1000, 1000)
assert secret.check_permission(alice, 'read') and secret.check_permission(alice, 'write')
assert not secret.check_permission(alice, 'execute')
passed += 1
print("[PASS] owner 判定: 属主 alice 对 640 文件可读写、不可执行")

# 3) group 判定（主组）
bob = User("bob", 1001, 1000)
assert secret.check_permission(bob, 'read') and not secret.check_permission(bob, 'write')
passed += 1
print("[PASS] group 判定: bob（主组 1000）可读不可写")

# 4) supplemental group：主组不符，附加组命中
charlie = User("charlie", 1002, 2000, groups=[2000, 1000])
assert secret.check_permission(charlie, 'read')
passed += 1
print("[PASS] supplemental group: charlie 主组不符，但附加组里有 1000 → 按组判定")

# 5) other 判定：毫无关系 → 全拒
dave = User("dave", 1003, 3000)
assert not any(secret.check_permission(dave, op) for op in ('read', 'write', 'execute'))
passed += 1
print("[PASS] other 判定: dave 与文件毫无关系 → 全部拒绝")

# 6) chmod 八进制：字符串与八进制双向一致
f = File("a", 1, 1, permissions={'owner': 0, 'group': 0, 'other': 0})
f.chmod_octal("644")
assert f.get_octal_string() == "644" and f.get_permission_string() == "rw-r--r--"
passed += 1
print("[PASS] chmod 644: 'rw-r--r--' <-> 644 双向换算一致")

# 7) chmod 符号模式：u+x 只动 owner 执行位
f2 = File("b", 1, 1, permissions={'owner': 6, 'group': 4, 'other': 4})  # 644
f2.chmod_symbolic("u+x")
assert f2.get_octal_string() == "744"
passed += 1
print("[PASS] chmod u+x 符号模式: 644 -> 744，只动了 owner 的执行位")

print(f"{passed}/7 断言通过 —— UGO 判定链与两种 chmod 模式全部符合 Unix 语义")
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
