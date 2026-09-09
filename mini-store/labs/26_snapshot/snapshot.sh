#!/usr/bin/env bash
# snapshot.sh —— 实验 26：快照 COW（覆盖/删除后快照读旧值，回滚，空间统计）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }
step "apply" "COW 主线：10 对象快照 → 覆盖/删除/新增 → 快照读旧值 → chunk 只增 2"
(cd "$ROOT/mini-store" && go test -race -run TestSnapshotCOW -v ./internal/snapshot/ 2>&1 | grep -E -e 'chunks:' -e '--- (PASS|FAIL)')
step "verify" "回滚：恢复旧值，二次回滚结果一致"
(cd "$ROOT/mini-store" && go test -race -run TestRollback -v ./internal/snapshot/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
step "verify" "内容寻址去重（3 份同内容 = 1 个 chunk）+ 死块统计"
(cd "$ROOT/mini-store" && go test -race -run 'TestContentAddressing|TestDeadChunks' -v ./internal/snapshot/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
step "clean" "测试目录由 go test 自动清理"
echo "完成"
