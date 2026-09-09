#!/usr/bin/env bash
# meta.sh —— 实验 11：元数据模型的生命周期（CRUD → 重启恢复 → 坏日志拒启）
#   ./meta.sh all    跑全部三组验收
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "verify" "CRUD + chunk 状态机：建桶/放对象/查映射/删对象→孤儿分片"
(cd "$ROOT/mini-store" && go test -race -run TestCRUDFlow -v ./internal/meta/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "重启恢复：100 个对象 + 墓碑 + 版本计数器，重启后逐一比对"
(cd "$ROOT/mini-store" && go test -race -run TestRestartRecovery -v ./internal/meta/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "带病日志拒启：帧完好但 op 非法时，宁可拒绝启动"
(cd "$ROOT/mini-store" && go test -race -run TestCorruptLogFails -v ./internal/meta/ 2>&1 | grep -E -e '被拦下' -e '--- (PASS|FAIL)')

step "clean" "本实验无外部数据目录"
echo "完成"
