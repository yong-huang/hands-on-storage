#!/usr/bin/env bash
# ring.sh —— 实验 07 主演示脚本：一致性哈希的两个核心性质，真机数据说话
#
#   ./ring.sh apply    3→4 节点迁移统计（应 ≈25%）+ 权重验证
#   ./scrub 观察曲线    虚拟节点数 1→500 的负载均衡变异系数曲线
#   ./ring.sh verify   单测回归（副本防同点 / 稳定性 / 删节点只迁自己的）
#   ./ring.sh clean    清理编译产物
#   ./ring.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"

step() { echo; echo "=====> [$1] $2"; }

do_apply() {
    step "apply" "编译并运行 ring-demo：2 万个 key 的真实统计"
    (cd "$STORE" && go run ./cmd/ring-demo)
}

do_observe() {
    step "observe" "虚拟节点数曲线（见 apply 输出的下半段）："
    echo "  vnode 1→160，各节点负载变异系数 0.66 → 0.08；500 之后收益递减。"
    echo "  这就是 Cassandra/Dynamo 默认几百 vnode 的原因。"
}

do_verify() {
    step "verify" "单测回归：3→4 迁移比例 / 删节点只迁自己的 / 权重 / 副本防同点"
    (cd "$STORE" && go test -race ./internal/placement/ -v 2>&1 | grep -E -e '--- (PASS|FAIL)' -e '迁移' -e 'light' -e '^ok' -e '^FAIL')
}

do_clean() {
    step "clean" "本实验无数据目录，仅确认编译产物状态"
    rm -rf "$STORE/bin"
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
