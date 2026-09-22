#!/usr/bin/env bash
# consistency_group.sh —— 实验 19 主演示脚本：一致性组快照
#
#   ./consistency_group.sh apply    演示剧本：转账 -> 组快照/恢复(守恒) vs 单卷恢复(丢钱)
#   ./consistency_group.sh observe  独立可视化：组快照时序 + 崩溃一致性总量对比
#   ./consistency_group.sh verify   断言：同一 commit_seq / 守恒 / 反例 / 元数据成本
#   ./consistency_group.sh clean    清理运行缓存
#   ./consistency_group.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：转账两卷 -> 单卷快照(seq 各异) -> 组快照(同一 seq) -> 两种恢复对账"
    "$PY" consistency_group.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：组快照逻辑时序 / 组恢复 vs 单卷恢复总量对比"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/cg_timeline.png 与 output/crash_consistency.png"
}

do_verify() {
    need_env
    step "verify" "断言：commit_seq 是同一原子点的身份证——同 seq 守恒，异 seq 丢钱"
    "$PY" - <<'EOF'
from consistency_group import CommitClock, Volume, ConsistencyGroup, run_demo

passed = 0
clock = CommitClock()
vol_a = Volume("vol-A", {"alice": 500, "bob": 200})
vol_b = Volume("vol-b", {"carol": 300, "dave": 100})
cg = ConsistencyGroup("cg-pay", clock)
cg.register(vol_a)
cg.register(vol_b)
INIT = vol_a.total() + vol_b.total()
assert INIT == 1100

# 1) 剧本前置：转账 + 两个不同时刻的单卷快照
vol_a.write("alice", -100)                       # A 扣款 -> A 总 600
m_a = vol_a.snapshot("a_solo", clock.next_seq())  # seq=1（扣款后）
m_b = vol_b.snapshot("b_solo", clock.next_seq())  # seq=2（入账前）
vol_b.write("carol", 100)                        # B 入账 -> B 总 500
assert vol_a.total() + vol_b.total() == INIT

# 2) 组快照：组内所有卷的 commit_seq 相同
seq = cg.snapshot_group("payday")
assert vol_a.snapshots["payday"].commit_seq == vol_b.snapshots["payday"].commit_seq == seq
passed += 1
print(f"[PASS] 同一原子点: 组快照 payday 的 commit_seq={seq} 同时落在 A、B 两卷")

# 3) 全局时钟单调递增：单卷 1,2 -> 组 3，所有 seq 严格递增不重复
all_seqs = sorted([m_a.commit_seq, m_b.commit_seq,
                   *cg.snap_seqs.values()])
assert all_seqs == [1, 2, 3] and len(set(all_seqs)) == 3
passed += 1
print(f"[PASS] 全局单调: 全部快照 seq = {all_seqs}，严格递增且不重复")

# 4) 脏写后 restore_group -> 跨卷总量守恒
vol_a.write("alice", 333)
assert vol_a.total() + vol_b.total() == 1433
cg.restore_group("payday")
assert vol_a.data == {"alice": 400, "bob": 200}
assert vol_b.data == {"carol": 400, "dave": 100}
assert vol_a.total() + vol_b.total() == INIT == 1100
passed += 1
print("[PASS] 组恢复守恒: 脏写 1433 后 restore_group 回到 A=600/B=500，总量 1100")

# 5) 反例（坏行为真实发生）：单卷快照各回各点 -> 总量 1000，丢 100
vol_a.restore("a_solo")          # seq=1: A=600（扣款后）
vol_b.restore("b_solo")          # seq=2: B=400（入账前）
total = vol_a.total() + vol_b.total()
assert total == 1000 and total != INIT
assert INIT - total == 100
passed += 1
print("[PASS] 单卷反例: 各回各的 seq 后总量 1000 != 1100，100 块钱凭空消失")

# 6) 组快照元数据成本与单卷同阶：每卷操作数相同，组 = 单卷 x 卷数（操作计数口径）
g_meta = vol_a.snapshots["payday"].meta_ops + vol_b.snapshots["payday"].meta_ops
s_meta = vol_a.snapshots["a_solo"].meta_ops
assert g_meta == 4 and s_meta == 2 and g_meta == 2 * s_meta
passed += 1
print(f"[PASS] 成本同阶: 组快照 {g_meta} 页 = 2 卷 x {s_meta} 页/卷，每卷成本与单卷相同")

# 7) 恢复可重复：restore 不消费快照，连做两次组恢复结果一致
cg.restore_group("payday"); t1 = vol_a.total() + vol_b.total()
cg.restore_group("payday"); t2 = vol_a.total() + vol_b.total()
assert t1 == t2 == INIT
passed += 1
print("[PASS] 恢复幂等: 快照是页面副本，restore_group 连做两次仍守恒")

print(f"{passed}/6 断言通过 —— 一个 commit_seq 钉住多卷，钱才不会凭空消失")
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
