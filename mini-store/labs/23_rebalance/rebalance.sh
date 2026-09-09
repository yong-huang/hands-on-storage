#!/usr/bin/env bash
# rebalance.sh —— 实验 23：在线扩容与再平衡
#   ./rebalance.sh all    迁移计划(≈1/4) / 在线扩容双读 / 中断续迁 / 负载对比
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "3→4 扩容迁移计划：≈25%（确定性可重放）"
(cd "$ROOT/mini-store" && go test -race -run 'TestPlanQuarter|TestDeterministicPlan' -v ./internal/rebalancer/ 2>&1 | grep -E -e '计划迁移' -e '--- (PASS|FAIL)')

step "observe" "在线扩容：迁移期间双读不失败，迁移后负载均衡"
(cd "$ROOT/mini-store" && go test -race -run TestOnlineExpansion -v ./internal/rebalancer/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "destroy" "迁移中断（断电）→ 续传跳过已迁移 → 最终完成"
(cd "$ROOT/mini-store" && go test -race -run TestInterruptAndResume -v ./internal/rebalancer/ 2>&1 | grep -E -e '中断时' -e '恢复后' -e '--- (PASS|FAIL)')

step "verify" "负载对比（迁移前后每节点对象数）"
(cd "$ROOT/mini-store" && go test -race -run TestLoadBalanceAfterMigration -v ./internal/rebalancer/ 2>&1 | grep -E -e 'n[1-4] ' -e '--- (PASS|FAIL)')

step "clean" "本实验为模拟状态验证，无数据目录"
echo "完成"
