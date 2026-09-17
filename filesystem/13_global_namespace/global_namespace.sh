#!/usr/bin/env bash
# global_namespace.sh —— 实验 13 主演示脚本：分布式统一命名空间
#
#   ./global_namespace.sh apply    三后端挂载 + 最长前缀路由演示
#   ./global_namespace.sh observe  出图：全局树到后端的路由
#   ./global_namespace.sh verify   断言：路由 / 冲突 / 卸载 / 写入落点
#   ./global_namespace.sh clean    清理运行缓存
#   ./global_namespace.sh all      依次执行以上全部（默认）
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
    step "apply" "三后端（local/s3/hdfs）挂成全局树并路由"
    MPLBACKEND=Agg "$PY" global_namespace.py
}

do_observe() {
    need_env
    step "observe" "出图：全局树 + 最长前缀路由"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_namespace.png"
}

do_verify() {
    need_env
    step "verify" "断言：统一命名空间的边界语义"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from global_namespace import GlobalNamespace, Backend

passed = 0
ns = GlobalNamespace()
local, s3, hdfs = Backend("l", "local"), Backend("s", "s3"), Backend("h", "hdfs")
s3.put("data/x.parquet"); hdfs.put("user/a.out"); local.put("tmp/s.txt")
ns.mount("/", local); ns.mount("/s3", s3); ns.mount("/warehouse", hdfs)

# 1) 路由正确：每个路径恰好一个后端
assert ns._route("/s3/data/x.parquet")[0] is s3
assert ns._route("/warehouse/user/a.out")[0] is hdfs
assert ns._route("/tmp/s.txt")[0] is local
passed += 1
print("[PASS] 路由唯一: 三个挂载点的路径各自落到正确后端")

# 2) 最长前缀：深挂载遮蔽浅挂载
cold = Backend("c", "s3"); cold.put("cold.txt")
ns.mount("/s3/private", cold)
assert ns._route("/s3/private/cold.txt")[0] is cold
assert ns._route("/s3/data/x.parquet")[0] is s3
passed += 1
print("[PASS] 最长前缀: /s3/private 命中深层挂载，/s3/data 不受影响")

# 3) 写入落到后端：全局树上的 put 落在正确存储里
ns.put("/warehouse/user/new.out")
assert hdfs.has("user/new.out") and not s3.has("user/new.out")
passed += 1
print("[PASS] 写入落点: put 落在 warehouse 后端，其他后端零污染")

# 4) 冲突与卸载
try:
    ns.mount("/s3", Backend("x", "local")); raise SystemExit("should fail")
except ValueError:
    pass
ns.umount("/s3/private")
assert not ns.exists("/s3/private/cold.txt")
passed += 1
print("[PASS] 冲突/卸载: 重复挂载点被拒；卸载后该子树从全局视图消失")

# 5) 未挂载路径不可达（无根挂载的命名空间才有"洞"）
ns2 = GlobalNamespace()
ns2.mount("/data", s3)
try:
    ns2._route("/nowhere/file"); raise SystemExit("should fail")
except KeyError:
    pass
passed += 1
print("[PASS] 边界清晰: 无根挂载时，未挂载路径抛 KeyError")

print(f"{passed}/5 断言通过 —— 一棵树、多个后端、最长前缀说了算")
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
