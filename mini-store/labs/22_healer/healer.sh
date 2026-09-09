#!/usr/bin/env bash
# healer.sh —— 实验 22：副本补齐（优先级 / 限速 / 进度 / 取消）
#   ./healer.sh all    节点死亡补齐计划 / 0 副本优先 / 限速执行 / 失败计数 / 取消
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "n3 死亡 → 生成补齐计划（不含未受影响对象、不补到死亡节点）"
(cd "$ROOT/mini-store" && go test -race -run TestPlanAfterNodeDeath -v ./internal/healer/ 2>&1 | grep -E -e '补齐 obj' -e '--- (PASS|FAIL)')

step "observe" "优先级：唯一副本死亡的对象（离丢失最近）最优先"
(cd "$ROOT/mini-store" && go test -race -run TestPlanPriorityZeroReplica -v ./internal/healer/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "destroy" "执行补齐：限速生效、进度可查、失败计数、可取消"
(cd "$ROOT/mini-store" && go test -race -v ./internal/healer/ 2>&1 | grep -E -e '限速执行|取消时' -e '--- (PASS|FAIL)')

step "clean" "本实验为模拟状态验证，无数据目录"
echo "完成"
