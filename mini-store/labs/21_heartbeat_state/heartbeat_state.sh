#!/usr/bin/env bash
# heartbeat_state.sh —— 实验 21：故障检测状态机（Up/Suspect/Down/Draining）
#   ./heartbeat_state.sh all    抖动缓冲 / Down 路径 / 幽灵心跳拒绝 / 排水 / 事件广播
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "抖动容忍：错过部分心跳 → Suspect；心跳恢复 → 回 Up"
(cd "$ROOT/mini-store" && go test -race -run TestSuspectIntermediate -v ./internal/cluster/ 2>&1 | grep -E -e '状态机事件' -e '--- (PASS|FAIL)')

step "destroy" "持续超时：Suspect → Down"
(cd "$ROOT/mini-store" && go test -race -run TestDownPath -v ./internal/cluster/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "关键规则：Down 节点的迟到心跳不予复活（防幽灵脑裂）"
(cd "$ROOT/mini-store" && go test -race -run TestDownNotRevivedByHeartbeat -v ./internal/cluster/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "排水：Draining 不参与放置、不被 Sweep 误杀；事件广播多订阅"
(cd "$ROOT/mini-store" && go test -race -run 'TestDrainFlow|TestEventBroadcast' -v ./internal/cluster/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "clean" "本实验无外部数据目录"
echo "完成"
