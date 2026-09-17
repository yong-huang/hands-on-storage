#!/usr/bin/env bash
# wal_journal.sh —— 实验 03 主演示脚本：WAL 预写日志与 ARIES 崩溃恢复
#
#   ./wal_journal.sh apply    重现崩溃现场：四事务（三提交一活跃）-> crash -> 三阶段恢复
#   ./wal_journal.sh observe  独立可视化：事务时间线 / 恢复流程 / 块一致性
#   ./wal_journal.sh verify   断言：提交的存活 / 未提交的蒸发 / 回滚即时生效 / 先日志后数据
#   ./wal_journal.sh clean    清理运行缓存
#   ./wal_journal.sh all      依次执行以上全部（默认）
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
    step "apply" "崩溃现场：T1/T2/T4 提交，T3 写了 B5/B6 未提交 -> simulate_crash -> recover"
    MPLBACKEND=Agg "$PY" wal_journal.py
    echo "崩溃前后对比图已写到 output/journal_before_crash.png、journal_after_recovery.png"
}

do_observe() {
    need_env
    step "observe" "独立可视化：事务时间线（T3 活跃标橙）/ ARIES 三阶段 / 块一致性"
    MPLBACKEND=Agg "$PY" viz.py
    echo "分析图已写到 output/viz_before_crash.png、viz_recovery.png、viz_consistency.png"
}

do_verify() {
    need_env
    step "verify" "断言：WAL 的承诺——提交的活下来，没提交的像没发生过"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from wal_journal import Journal

passed = 0

# 1) 已提交事务：崩溃+恢复后数据原样存活
j = Journal()
t = j.begin()
j.write(t, 1, "Hello"); j.write(t, 2, "World"); j.commit(t)
j.simulate_crash(); j.recover()
assert j.data_store.get(1) == "Hello" and j.data_store.get(2) == "World"
passed += 1
print("[PASS] 已提交事务存活: 崩溃+恢复后 B1='Hello'、B2='World' 原样保留")

# 2) 未提交事务：Undo 后数据块像从未存在过
j = Journal()
t = j.begin(); j.write(t, 5, "Important")   # 不 commit
j.simulate_crash(); j.recover()
assert 5 not in j.data_store
passed += 1
print("[PASS] 未提交事务蒸发: T 写入的 B5 已被 Undo，数据块不存在")

# 3) rollback：当场逆序撤销，不等崩溃
j = Journal()
t = j.begin(); j.write(t, 4, "Tmp"); j.rollback(t)
assert 4 not in j.data_store
passed += 1
print("[PASS] 回滚即时生效: rollback 后 B4 恢复旧值（逆序逐条恢复）")

# 4) Write-Ahead 铁律：日志先于数据变更
class LogSpy(list):
    def append(self, r):
        order.append("log"); super().append(r)

class DataSpy(dict):
    def __setitem__(self, k, v):
        order.append("data"); super().__setitem__(k, v)

order = []
j = Journal()
j.logs, j.data_store = LogSpy(), DataSpy()
t = j.begin(); j.write(t, 7, "X")
assert order == ["log", "data"], f"应为 先日志 后数据，实际 {order}"
passed += 1
print("[PASS] 先写日志后动数据: 每条写入在 data_store 变更前已有日志记录")

print(f"{passed}/4 断言通过 —— WAL 的承诺兑现：提交的活下来，没提交的像没发生过")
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
