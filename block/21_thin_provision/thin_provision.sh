#!/usr/bin/env bash
# thin_provision.sh —— 实验 21 主演示脚本：Thin Provisioning 核心实现
#
#   ./thin_provision.sh apply    演示剧本：4 瘦卷交替写入 -> 覆盖写 -> 写满池 overflow
#   ./thin_provision.sh observe  独立可视化：容量对比 + 分配网格
#   ./thin_provision.sh verify   断言：零占用起步 / 按需分配 / 全零读 / 池耗尽 / 超配比
#   ./thin_provision.sh clean    清理运行缓存
#   ./thin_provision.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：4 瘦卷（虚拟 160 块）架在 64 块物理池上，写满触发 overflow"
    "$PY" thin_provision.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：容量对比 / 分配网格（静默重跑演示）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/capacity_compare.png 与 output/alloc_map.png"
}

do_verify() {
    need_env
    step "verify" "断言：瘦卷的账本——未写不占空间，兑现分毫不差"
    "$PY" - <<'EOF'
from thin_provision import (ThinPool, ThinVolume, PoolExhaustedError,
                            run_demo, POOL_BLOCKS, VOLUME_VIRTUAL,
                            N_VOLUMES, ZERO_BLOCK)

passed = 0

# 1) 零占用起步：4 个瘦卷号称 160 块虚拟，创建后池里一块都没占
pool = ThinPool()
vols = [ThinVolume(f"vol{i}", pool) for i in range(N_VOLUMES)]
assert pool.used == 0 and len(pool.free_blocks) == POOL_BLOCKS
passed += 1
print(f"[PASS] 零占用起步: 4 卷虚拟 {N_VOLUMES * VOLUME_VIRTUAL} 块，"
      f"池占用 {pool.used} 块——承诺不花一分物理空间")

# 2) 按需分配：物理占用 == 已写且不同的物理块数；覆盖写零成本
for r in range(8):
    for v in vols:
        v.write(r * 2, "D")                       # 每卷 8 个新 LBA（0,2,..14）
assert pool.used == sum(v.used_blocks for v in vols) == 32
before = pool.used
for lba in (0, 2):
    vols[0].write(lba, "D*")                      # 覆盖写已有映射
assert pool.used == before == 32 and vols[0].write_ops == 10
passed += 1
print(f"[PASS] 按需分配: 写 32 个新块 -> 池占用 32；覆盖写 2 次 -> 占用仍 {pool.used}")

# 3) 稀疏读：未写的 LBA 读回全零（qemu/精简卷的默认语义）
assert vols[3].read(39) == ZERO_BLOCK and vols[3].used_blocks == 8
passed += 1
print("[PASS] 稀疏读: 未写 LBA 39 读回全零，物理上根本没有这个块")

# 4) 池耗尽：异常类型明确、信息带数字（需求/剩余），不是模糊的报错
hit = None
for v in vols:
    for lba in range(16, VOLUME_VIRTUAL):
        try:
            v.write(lba, "D")
        except PoolExhaustedError as e:
            hit = (v, lba, e)
            break
    if hit:
        break
assert hit is not None, "64 块池应在此剧本内被写满"
try:
    hit[0].write(hit[1], "D")       # 同一未映射 LBA 再写：仍需分配，仍应报错
    raise AssertionError("池满后写入未被拦截")
except PoolExhaustedError as e:
    msg = str(e)
    assert "64/64" in msg and "剩余 0" in msg, msg
passed += 1
print(f"[PASS] 池耗尽: PoolExhaustedError 带明确数字 -> {msg[:34]}...")

# 5) 超配比：Σ虚拟 / 池容量 = 160/64 = 2.5x，与演示剧本口径一致
stats = run_demo(verbose=False)
assert stats.total_virtual == N_VOLUMES * VOLUME_VIRTUAL == 160
assert abs(stats.overprovision - 2.5) < 1e-9
assert stats.pool["used"] == POOL_BLOCKS and stats.overflow_op == 68
passed += 1
print(f"[PASS] 超配比: 160/64 = {stats.overprovision}x；演示写满 {POOL_BLOCKS} 块，"
      f"第 {stats.overflow_op} 个操作 overflow")

print(f"{passed}/5 断言通过 —— Thin Provisioning：卖空的是承诺，兑现的是写入")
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
