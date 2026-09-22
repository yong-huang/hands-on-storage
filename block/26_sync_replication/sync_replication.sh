#!/usr/bin/env bash
# sync_replication.sh —— 实验 26 主演示脚本：同步复制协议模拟
#
#   ./sync_replication.sh apply    演示剧本：正常写 -> 杀副本 -> 降级写 -> resync -> 对账
#   ./sync_replication.sh observe  独立可视化：复制时序甘特 + 副本状态时间线
#   ./sync_replication.sh verify   断言：逐字节一致 / 读回相同 / 降级窗口 / resync / strict
#   ./sync_replication.sh clean    清理运行缓存
#   ./sync_replication.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：正常写 10 条 -> 杀 replica1 -> 降级写 5 条 -> resync -> 全员对账"
    "$PY" sync_replication.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：复制时序甘特 / 副本状态时间线（静默重跑剧本）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/replica_timeline.png 与 output/replica_state.png"
}

do_verify() {
    need_env
    step "verify" "断言：同步复制的账本——三副本一致、降级可查、补齐复原"
    "$PY" - <<'EOF'
from sync_replication import ReplicaGroup, ReplicaState, run_demo

passed = 0

# 1) 正常写：15 条全走同步复制，三副本逐字节一致
group = ReplicaGroup(policy="degraded")
for i in range(10):
    group.write(i, f"data-{i}".encode())
assert group.consistent(), "正常写后三副本应逐字节一致"
passed += 1
print("[PASS] 同步复制: 正常写 10 条，primary/replica1/replica2 逐字节一致")

# 2) 任一副本读回相同：三个节点各自读 lba=7，内容与 primary 落盘一致
probe = group.read("primary", 7)
assert all(group.read(n, 7) == probe for n in ("replica1", "replica2"))
passed += 1
print("[PASS] 读路径: 任一副本读回 lba=7 与 primary 完全相同")

# 3) 降级模式：杀 replica1 后继续写，健康副本一致且降级窗口被记录
group.kill("replica1")
for i in range(10, 15):
    rec = group.write(i, f"data-{i}".encode())
    assert rec.degraded and len(rec.acks) == 1, "降级写应只等健康副本 ack"
assert group.read("replica2", 12) == group.read("primary", 12)
w = group.degraded_windows[-1]
assert w["start"] == group.records[10].issued_at and w["end"] is None, w
passed += 1
print(f"[PASS] 降级写: 2/3 多数派继续写 5 条且健康副本一致，"
      f"降级窗口 [tick {w['start']}, ?) 已记录")

# 4) resync 差量补齐：副本复活补齐后三副本重新逐字节一致
group.revive("replica1")
assert group.nodes["replica1"].state == ReplicaState.SYNCING
fixed = group.resync("replica1")
assert fixed == 5, f"宕机期间落下的 5 条都该补，实际 {fixed}"
assert group.consistent(), "resync 后三副本应重新逐字节一致"
passed += 1
print(f"[PASS] resync: 补齐 {fixed} 条差量，三副本重新逐字节一致")

# 5) strict 模式：副本不足时写入被拒（宁可拒服不强写），且不留脏数据
strict = ReplicaGroup(policy="strict")
strict.write(0, b"a")
strict.kill("replica2")
rec = strict.write(99, b"nope")
assert rec.rejected and 99 not in strict.primary.storage
passed += 1
print("[PASS] strict: 副本 2/3 时 write(lba=99) 被拒，primary 不留脏数据")

print(f"{passed}/5 断言通过 —— 同步复制 = 全部 ack 才返回，降级与补齐都有账可查")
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
