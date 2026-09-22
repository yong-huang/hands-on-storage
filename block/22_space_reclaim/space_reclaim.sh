#!/usr/bin/env bash
# space_reclaim.sh —— 实验 22 主演示脚本：空间回收（UNMAP/TRIM）
#
#   ./space_reclaim.sh apply    演示剧本：写入 -> 散布删除 vs 整段删除 -> 占用与碎片率
#   ./space_reclaim.sh observe  独立可视化：回收前后网格 + 碎片率曲线
#   ./space_reclaim.sh verify   断言：全零读 / 回收对账 / 幂等 / 碎片方向性 / 回收复用
#   ./space_reclaim.sh clean    清理运行缓存
#   ./space_reclaim.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：写 40 块 -> 散布 unmap 16 vs 整段 unmap_range(0,16) -> 碎片率对比"
    "$PY" space_reclaim.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：回收前后网格 / 碎片率双轴曲线（静默重跑演示）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/before_after.png 与 output/frag_curve.png"
}

do_verify() {
    need_env
    step "verify" "断言：UNMAP 的账本——回收数量、TRIM 语义与碎片率分毫不差"
    "$PY" - <<'EOF'
from space_reclaim import run_demo, ReclaimVolume, ZERO_BLOCK, SIZE

passed = 0

# 1) TRIM 语义：unmap 后该 LBA 读全零，与"从未写过"无法区分
vol = ReclaimVolume()
vol.write(7, "D7")
assert vol.read(7) != ZERO_BLOCK
assert vol.unmap(7) == 1 and vol.read(7) == ZERO_BLOCK
passed += 1
print("[PASS] TRIM 语义: unmap 后 LBA 7 读回全零，物理块已归还")

# 2) 回收对账：占用下降 == 解除映射且此前已写的块数（未写块跳过）
vol = ReclaimVolume()
for a in range(10, 20):
    vol.write(a, "D")                       # 只写 10..19
before = vol.usage()
freed = vol.unmap_range(5, 10)              # 范围 5..14：只有 10..14 写过
assert freed == 5 and before - vol.usage() == 5
passed += 1
print(f"[PASS] 回收对账: unmap_range(5,10) 命中已写 {freed} 块，"
      f"占用 {before} -> {vol.usage()}")

# 3) 幂等：重复 unmap 返回 0，占用与碎片率都不再变化
usage, frag = vol.usage(), vol.fragmentation()
assert vol.unmap(12) == 0            # 已 unmap 的 LBA：幂等空转
assert vol.unmap_range(0, SIZE) == 5  # 全卷扫一遍：只剩 15..19 共 5 块可回收
assert vol.usage() == 0 and vol.fragmentation() == vol.free_runs() / SIZE
again_usage, again_frag = vol.usage(), vol.fragmentation()
assert vol.unmap(12) == 0 and vol.unmap_range(0, SIZE) == 0
assert (again_usage, again_frag) == (vol.usage(), vol.fragmentation())
passed += 1
print(f"[PASS] 幂等: 重复 unmap 回收 0 块，占用 {again_usage} 与"
      f"碎片率 {again_frag:.3f} 不变")

# 4) 碎片方向性：同样回收 16 块，散布删除碎片率 > 整段删除
res = run_demo(verbose=False)
assert res.usage_before - res.usage_after == 16
assert res.frag_scatter > res.frag_seq, (res.frag_scatter, res.frag_seq)
passed += 1
print(f"[PASS] 碎片方向性: 散布 {res.frag_scatter:.3f} > 整段 {res.frag_seq:.3f}"
      f"（同样回收 16 块，空闲被切成 {res.scatter_free_runs} 段 vs 2 段）")

# 5) 回收即复用 + 越界拦截：归还空闲池的块立刻可分配；范围校验拒绝越界
vol2 = ReclaimVolume()
for a in range(SIZE):
    vol2.write(a, "D")                      # 写满整个卷/池
assert len(vol2.free_pool) == 0
assert vol2.unmap_range(0, 4) == 4 and len(vol2.free_pool) == 4
for a in range(4):
    vol2.write(a, "NEW")                    # 复用刚回收的物理块
assert len(vol2.free_pool) == 0
try:
    vol2.unmap_range(SIZE - 2, 4)
    raise AssertionError("越界 UNMAP 未被拦截")
except ValueError:
    pass
passed += 1
print("[PASS] 回收复用: unmap 4 块归池后立即被新写复用；越界范围被 ValueError 拦截")

print(f"{passed}/5 断言通过 —— 文件系统 delete ≠ 自动回收：要显式 UNMAP/TRIM")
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
