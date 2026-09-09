#!/usr/bin/env bash
# metrics.sh —— 实验 27：可观测性（Prometheus 文本 / 直方图分位数 / 慢请求）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }
step "apply" "Prometheus 文本格式渲染（计数器/仪表）"
(cd "$ROOT/mini-store" && go test -race -run TestCounterGaugeFormat -v ./internal/metrics/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
step "observe" "直方图累计桶与 P99 估计（桶内插值的取舍）"
(cd "$ROOT/mini-store" && go test -race -run TestHistogramQuantile -v ./internal/metrics/ 2>&1 | grep -E -e 'P99' -e '--- (PASS|FAIL)')
step "verify" "中间件 + 慢请求追踪（≥阈值进入环形缓冲）"
(cd "$ROOT/mini-store" && go test -race -run TestMiddlewareAndSlowTrace -v ./internal/metrics/ 2>&1 | grep -E -e '慢请求' -e '--- (PASS|FAIL)')
step "clean" "本实验无外部数据目录"
echo "完成"
