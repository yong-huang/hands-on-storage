#!/usr/bin/env bash
# distributed_txn.sh —— 实验 22 主演示脚本：2PC 与 Saga
#
#   ./distributed_txn.sh apply    三个故障场景：prepare 失败 / commit 失败 / Saga 补偿
#   ./distributed_txn.sh observe  出图：2PC 阻塞 vs Saga 补偿
#   ./distributed_txn.sh verify   断言：2PC 原子性 / 阻塞窗口 / Saga 最终一致
#   ./distributed_txn.sh clean    清理运行缓存
#   ./distributed_txn.sh all      依次执行以上全部（默认）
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
    step "apply" "2PC 两种失败 + Saga 补偿"
    MPLBACKEND=Agg "$PY" distributed_txn.py
}

do_observe() {
    need_env
    step "observe" "出图：2PC 时序与 Saga 补偿链"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_txn.png"
}

do_verify() {
    need_env
    step "verify" "断言：两种协议的命运"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from distributed_txn import Participant, two_pc, SagaStep, saga

passed = 0

# 1) 2PC：全 Yes 才提交，原子性成立
parts = [Participant("A"), Participant("B"), Participant("C")]
r = two_pc(parts, "t", "v")
assert r["outcome"] == "COMMITTED"
assert all(p.committed.get("t") for p in parts)
passed += 1
print("[PASS] 2PC 提交: 三参与者同时生效——原子性")

# 2) 2PC：prepare 阶段一票否决，全员回滚
parts = [Participant("A"), Participant("B"),
         Participant("C", fail_on_prepare=True)]
r = two_pc(parts, "t", "v")
assert r["outcome"] == "ABORTED"
assert all(not p.committed for p in parts)
passed += 1
print("[PASS] 2PC 一票否决: 任一 prepare 为 NO，全员 ABORTED、零残留")

# 3) 2PC：commit 阶段失败 -> IN-DOUBT（阻塞窗口），部分已提交
parts = [Participant("A"), Participant("B"),
         Participant("C", fail_on_commit=True)]
r = two_pc(parts, "t", "v")
assert r["outcome"] == "IN-DOUBT"
assert parts[0].committed and parts[1].committed   # A/B 已提交
passed += 1
print("[PASS] 2PC 脆弱点: commit 阶段失败 -> 部分提交+阻塞，需人工/协议恢复")

# 4) Saga：失败触发逆序补偿，最终一致
parts = {"A": Participant("A"), "B": Participant("B"),
         "C": Participant("C")}
steps = [(SagaStep("debit", "credit-back"), "A", "100"),
         (SagaStep("credit", "debit-back"), "B", "100"),
         (SagaStep("log", "delete-log"), "C", "rec")]
r = saga(parts, steps, fail_at="C")
assert r["outcome"] == "COMPENSATED"
assert parts["A"].committed == {} and parts["B"].committed == {}
passed += 1
print("[PASS] Saga 补偿: 失败后逆序冲正，A/B 回到事务前状态")

# 5) Saga 全成功：无补偿发生
r = saga(parts, steps, fail_at="__none__")
assert r["outcome"] == "SUCCEEDED"
assert parts["A"].committed == {"debit": "100"}
assert parts["B"].committed == {"credit": "100"}
passed += 1
print("[PASS] Saga 成功路径: 三步全部生效，无补偿触发")

print(f"{passed}/5 断言通过 —— 2PC 买原子性付阻塞，Saga 买可用性付中间态")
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
