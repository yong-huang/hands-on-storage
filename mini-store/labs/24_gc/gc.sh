#!/usr/bin/env bash
# gc.sh —— 实验 24：删除与空间回收（三段式删除 + 对账清孤儿）
#   ./gc.sh all    三段式主线 / 宽限期边界 / 失败重试 / 孤儿对账清扫
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "三段式主线：删除（墓碑）→ 宽限期内反悔 → 到期物理回收 → 孤儿清扫"
(cd "$ROOT/mini-store" && go test -race -run TestThreePhaseDelete -v ./internal/gc/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "宽限期边界：差 1 分钟不回收，超期立即回收"
(cd "$ROOT/mini-store" && go test -race -run TestGraceProtectsFromClockJitter -v ./internal/gc/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "destroy" "数据面删除失败 → 墓碑保留 → 下一轮重试成功"
(cd "$ROOT/mini-store" && go test -race -run TestFailedDeleteRetriedNextSweep -v ./internal/gc/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "孤儿对账：数据面存着、元数据不认领的分片被清出"
(cd "$ROOT/mini-store" && go test -race -run TestOrphanSweep -v ./internal/gc/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "clean" "测试目录由 go test 自动清理"
echo "完成"
