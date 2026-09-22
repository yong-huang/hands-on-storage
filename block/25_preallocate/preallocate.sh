#!/usr/bin/env bash
# preallocate.sh —— 实验 25 主演示脚本：空间预分配与预留策略
#
#   ./preallocate.sh apply    演示剧本：同一负载跑两策略 -> 对比表 -> QoS 预留保障
#   ./preallocate.sh observe  独立可视化：写路径开销对比 + 空间占用曲线
#   ./preallocate.sh verify   断言：建卷即全占 / 零起步 / 分配动作 / 读回一致 / 预留生效
#   ./preallocate.sh clean    清理运行缓存
#   ./preallocate.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：同一负载跑 Eager/Thin 两策略 -> 对比表 -> 超配 -> QoS 预留"
    "$PY" preallocate.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：写路径分配开销对比 / 池占用随写入量曲线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/latency_compare.png 与 output/utilization.png"
}

do_verify() {
    need_env
    step "verify" "断言：两种对赌——eager 全占零分配、thin 零起步高开销、预留保关键卷"
    "$PY" - <<'EOF'
from preallocate import (BLOCK_SIZE, POOL_BLOCKS, LOAD_BLOCKS, PoolExhausted,
                         PhysicalPool, EagerVolume, ThinVolume, run_demo)

passed = 0

# 1) eager 建卷即全占：物理占用 == 全容量，哪怕一个块都没写
pool = PhysicalPool()
ev = EagerVolume(pool, "v-eager", POOL_BLOCKS)
assert ev.occupied == POOL_BLOCKS and pool.free == 0
assert ev.stats.writes == 0 and ev.stats.allocs == 0
passed += 1
print(f"[PASS] eager 全占: 建卷即占 {ev.occupied} 块，池剩 {pool.free} 块，写 0 块也一样")

# 2) thin 零起步：初始物理占用 0，池容量原封不动
pool_t = PhysicalPool()
tv = ThinVolume(pool_t, "v-thin", POOL_BLOCKS)
assert tv.occupied == 0 and pool_t.free == POOL_BLOCKS
passed += 1
print(f"[PASS] thin 零起步: 初始占用 {tv.occupied} 块，池 {pool_t.free} 块原封不动")

# 3) 同一负载：thin 分配动作 200 次 > eager 的 0 次（eager 全部直接落位）
scene = run_demo(verbose=False)
assert scene.thin.stats.allocs == LOAD_BLOCKS
assert scene.eager.stats.allocs == 0
assert scene.eager.stats.direct_writes == LOAD_BLOCKS
passed += 1
print(f"[PASS] 分配动作: thin {scene.thin.stats.allocs} 次首写分配 vs eager 0 次（直接算偏移）")

# 4) 读回一致性：全部 400 个逻辑块（含未写的）两策略答案逐块相同
mismatch = sum(1 for lbid in range(POOL_BLOCKS)
               if scene.eager.read(lbid) != scene.thin.read(lbid))
assert mismatch == 0
assert scene.thin.read(0) == scene.eager.read(0)
passed += 1
print("[PASS] 读回一致: 400 个逻辑块逐块比对 0 处不一致，未写块双双全零")

# 5) 预留生效：池只剩 30 块且全被预留保护，带预留的分配成功、无预留被拒
pool_q = PhysicalPool()
EagerVolume(pool_q, "q-eager", 150)
bulk = ThinVolume(pool_q, "q-bulk", POOL_BLOCKS)
for i in range(170):
    bulk.write(i, b"x")
assert pool_q.free == 80
crit = ThinVolume(pool_q, "q-crit", POOL_BLOCKS, reservation=30)
plain = ThinVolume(pool_q, "q-plain", POOL_BLOCKS)
for i in range(50):                    # 预留保护下 filler 仍可写（free 80 -> 30）
    plain.write(200 + i, b"x")
assert pool_q.free == 30
crit.write(500, b"critical-data")      # 带预留：占掉最后的空间也成功
assert crit.occupied == 1 and crit.reserved_used == 1
try:
    plain.write(600, b"no-quota")      # 无预留：空闲块全在预留保护内 -> 拒绝
    raise AssertionError("无预留分配未被拒绝")
except PoolExhausted:
    pass
passed += 1
print(f"[PASS] 预留 QoS: 池剩 {pool_q.free} 块全在保护内，critical-thin 分配成功，plain 被拒")

# 6) 利用率与超配口径：eager 写/占 50%，thin 100%，虚拟/物理超配 2.0x
util_e = scene.eager.written_blocks / scene.eager.occupied
util_t = scene.thin.written_blocks / scene.thin.occupied
assert util_e == 0.5 and util_t == 1.0
assert scene.eager.occupied == POOL_BLOCKS and scene.thin.occupied == LOAD_BLOCKS
passed += 1
print(f"[PASS] 利用率: eager {util_e:.0%}（200 写 / 400 占）vs thin {util_t:.0%}"
      f"（200 写 / 200 占），虚拟容量可超配 2.0x")

print(f"{passed}/6 断言通过 —— eager 付现免息，thin 分期有险，预留是关键卷的保单")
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
