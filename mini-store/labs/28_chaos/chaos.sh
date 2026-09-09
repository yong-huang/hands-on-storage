#!/usr/bin/env bash
# chaos.sh —— 实验 28：混沌框架（代理分区/慢盘注入/种子复现/0 误报校验器）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }
step "apply" "TCP 代理：正常转发 → Cut 分区 → Heal 恢复"
(cd "$ROOT/mini-store" && go test -race -run TestProxyRoundtripAndCut -v ./test/chaos/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
step "destroy" "慢盘注入：后端 ack 耗时因注入延迟后移 ≥100ms"
(cd "$ROOT/mini-store" && go test -race -run TestSlowDelay -v ./test/chaos/ 2>&1 | grep -E -e '慢盘|注入' -e '--- (PASS|FAIL)')
step "verify" "种子化调度：同种子重放同序列（指纹一致）"
(cd "$ROOT/mini-store" && go test -race -run TestScheduleReproducible -v ./test/chaos/ 2>&1 | grep -E -e '指纹' -e '--- (PASS|FAIL)')
step "verify" "校验器 0 误报：只对确认过的写负责；并发代理稳定"
(cd "$ROOT/mini-store" && go test -race -run 'TestVerifierZeroFalsePositive|TestConcurrentProxy' -v ./test/chaos/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
step "clean" "本实验无外部数据目录"
echo "完成"
