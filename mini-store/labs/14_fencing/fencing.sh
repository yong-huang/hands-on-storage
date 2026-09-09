#!/usr/bin/env bash
# fencing.sh —— 实验 14：租约与 fencing（复现并修复脑裂写）
#   ./fencing.sh all    租约生命周期 / 旧 epoch 写被拒 / 判定随日志复制
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "租约生命周期：发放/续期/过期/禁止并发持有"
(cd "$ROOT/mini-store" && go test -race -run TestLeaseGrantRenewExpire -v ./internal/meta/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "destroy" "脑裂剧本：A 拿 epoch1 → 停顿过期 → B 拿 epoch2 → A 恢复后携旧 token 写"
step "verify" "状态机拒绝旧 epoch 的写，且该写不出现在模型里"
(cd "$ROOT/mini-store" && go test -race -run TestFencingRejectsStaleEpoch -v ./internal/meta/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "fencing 判定规则随命令日志复制：两个独立模型重放同一日志，结论一致"
(cd "$ROOT/mini-store" && go test -race -run 'TestEpochMonotonicViaRaft|TestLeaseConcurrentGrant' -v ./internal/meta/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "clean" "本实验无外部数据目录"
echo "完成"
