#!/usr/bin/env bash
# cache_dfs.sh —— 实验 24 主演示脚本：Alluxio 风格缓存层
#
#   ./cache_dfs.sh apply    均匀 vs 热点两种访问模式的命中率对照
#   ./cache_dfs.sh observe  出图：命中率演化 + 三层路径
#   ./cache_dfs.sh verify   断言：命中/回源/逐出/版本一致性
#   ./cache_dfs.sh clean    清理运行缓存
#   ./cache_dfs.sh all      依次执行以上全部（默认）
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
    step "apply" "容量 30 / UFS 100 / 2000 读，两种访问模式"
    MPLBACKEND=Agg "$PY" cache_dfs.py
}

do_observe() {
    need_env
    step "observe" "出图：命中率演化 + 三层读路径"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_cache.png"
}

do_verify() {
    need_env
    step "verify" "断言：缓存的核心语义"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from cache_dfs import UFS, Worker, Master

passed = 0

# 1) 未命中回源并填充：第二次读命中且值一致
ufs = UFS()
w = Worker("w", capacity=10, ufs=ufs)
v1 = w.read("blk-7")
assert w.misses == 1 and ufs.reads == 1
v2 = w.read("blk-7")
assert v1 == v2 and w.hits == 1 and ufs.reads == 1
passed += 1
print("[PASS] 回源填充: 首读 miss+UFS 加载，再读命中且值一致")

# 2) LRU 逐出：容量 2 时最久未用者被逐出
ufs2 = UFS()
w2 = Worker("w", capacity=2, ufs=ufs2)
w2.read("blk-0"); w2.read("blk-1")
w2.read("blk-0")            # blk-0 变为最近使用
w2.read("blk-2")            # 容量满，逐出 blk-1
assert "blk-1" not in w2.cache and "blk-0" in w2.cache
assert w2.evictions == 1
passed += 1
print("[PASS] LRU 逐出: 最久未访问的 blk-1 被逐出，blk-0 幸存")

# 3) 容量硬约束：任意访问序列后缓存不超容
import random
random.seed(42)
ufs3 = UFS()
w3 = Worker("w", capacity=5, ufs=ufs3)
for i in range(500):
    w3.read(f"blk-{random.randrange(100)}")
assert len(w3.cache) == 5
passed += 1
print("[PASS] 容量约束: 500 次随机读后缓存恰好 5 块（不多不少）")

# 4) 热点模式命中率显著高于均匀模式
from cache_dfs import run_workload, Master
ufs4 = UFS(); w4 = Worker("worker-1", 30, ufs4); m4 = Master(); m4.register(w4)
r_uniform = run_workload([w4], m4, "uniform")
ufs5 = UFS(); w5 = Worker("worker-1", 30, ufs5); m5 = Master(); m5.register(w5)
r_hot = run_workload([w5], m5, "hotspot")
assert r_hot["hit_rate"] > r_uniform["hit_rate"]
passed += 1
print(f"[PASS] 缓存爱热点: 热点命中率 {r_hot['hit_rate']:.0%} > "
      f"均匀 {r_uniform['hit_rate']:.0%}")

# 5) Master 路由：注册后可寻址，每次读记一次 lookup
m = Master(); u = UFS(); wk = Worker("worker-1", 10, u); m.register(wk)
assert m.route("blk-1", "worker-1") is wk and m.lookups == 1
passed += 1
print("[PASS] Master 路由: 块位置查询单独计数")

print(f"{passed}/5 断言通过 —— 命中省 100 倍成本，容量与淘汰决定命运")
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
