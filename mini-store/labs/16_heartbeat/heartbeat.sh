#!/usr/bin/env bash
# heartbeat.sh —— 实验 16：心跳与成员视图（真 HTTP 心跳环 + 超时摘除）
#   ./heartbeat.sh all    心跳超时摘除 / 重启复活 / 真实 HTTP 心跳循环
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "verify" "3 节点注册；node2 停跳 → 超时内标记 Down（抖动容忍）"
(cd "$ROOT/mini-store" && go test -race -run TestRegisterHeartbeatTimeout -v ./internal/cluster/ 2>&1 | grep -E -e '--- (PASS|FAIL)' -e '→ Down')

step "verify" "Down 的节点重新注册即复活（重启场景）"
(cd "$ROOT/mini-store" && go test -race -run TestReregisterRevives -v ./internal/cluster/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "真实 HTTP 心跳循环：Agent 周期上报 → 停跳 → 摘除"
(cd "$ROOT/mini-store" && go test -race -run TestAgentHeartbeatOverHTTP -v ./internal/cluster/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "clean" "本实验无外部数据目录"
echo "完成"
