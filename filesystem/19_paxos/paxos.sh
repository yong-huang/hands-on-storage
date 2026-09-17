#!/usr/bin/env bash
# paxos.sh —— 实验 19 主演示脚本：Paxos 两阶段与提案者竞争
#
#   ./paxos.sh apply    场景演示：单提案者 + 双提案者竞争
#   ./paxos.sh observe  出图：两阶段消息流 + 竞争统计
#   ./paxos.sh verify   断言：Safety——每实例至多一个值被选定
#   ./paxos.sh clean    清理运行缓存
#   ./paxos.sh all      依次执行以上全部（默认）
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
    step "apply" "单提案者 + 同拍竞争两个场景"
    MPLBACKEND=Agg "$PY" paxos.py
}

do_observe() {
    need_env
    step "observe" "出图：两阶段消息流 + 50 实例竞争统计"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_paxos.png"
}

do_verify() {
    need_env
    step "verify" "断言：Safety 与机制行为"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import random
from paxos import Acceptor, Proposer, run_round

passed = 0

# 1) 无竞争：值按提案者意愿被选定
v, _ = run_round([Proposer(0, "V0")],
                 [Acceptor() for _ in range(5)], {0: 0})
assert v == "V0"
passed += 1
print("[PASS] 无竞争: 单提案者的值顺利成为 chosen")

# 2) 竞争：每实例恰有一个值；两值都可能赢（取决于时机）
random.seed(7)
winners = set()
for i in range(60):
    st = {0: random.randrange(0, 8), 1: random.randrange(0, 8)}
    v, events = run_round([Proposer(0, "A"), Proposer(1, "B")],
                          [Acceptor() for _ in range(5)], st)
    if v is not None:
        winners.add(v)
        chosen_cnt = sum(1 for e in events if "CHOSEN" in e)
        assert chosen_cnt == 1, (i, chosen_cnt)     # 至多一次 CHOSEN
assert winners <= {"A", "B"} and len(winners) == 2
passed += 1
print(f"[PASS] Safety: 60 个竞争实例每个恰有一个 CHOSEN；两值均可能胜出"
      f"（{sorted(winners)}）——Safety 与 liveness 的分界")

# 3) 尊重先到值：P1 晚于 P0 的 Accept 启动时，只会选定 'A'
v, events = run_round([Proposer(0, "A"), Proposer(1, "B")],
                      [Acceptor() for _ in range(5)], {0: 0, 1: 3})
assert v == "A"
passed += 1
print("[PASS] 尊重先到值: P1 的 Phase1 读到了已接受值，选定 'A' 而非自己的 'B'")

# 4) 拒绝语义：acceptor 的 promised 单调不回退
a = Acceptor()
assert a.prepare(5)[0] and not a.prepare(3)[0] and a.accept(4, "x") is False
assert a.accept(6, "y") is True
passed += 1
print("[PASS] 编号单调: Prepare(3)<5 被拒；Accept(4)<5 被拒；Accept(6) 通过")

print(f"{passed}/4 断言通过 —— 两阶段 + 单调编号 = 一个值定终身")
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
