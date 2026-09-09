#!/usr/bin/env bash
# pipeline.sh —— 实验 17：GFS 流水线写（吞吐对比 + 链断不半写）
#   ./pipeline.sh all    正确性 / 吞吐对比（加速 ~4x）/ kill secondary / 降级策略
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "流水线写正确性：3 副本数据与版本全一致"
(cd "$ROOT/mini-store" && go test -race -run TestPipelineCorrectness -v ./internal/pipeline/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "observe" "吞吐对比：16MB×3 副本，串行 vs 流水线（链路时延注入）"
(cd "$ROOT/mini-store" && go test -race -run TestPipelineBeatsSerial -v ./internal/pipeline/ 2>&1 | grep -E -e '串行' -e '--- (PASS|FAIL)')

step "destroy" "kill secondary：链中断 → 明确报错不产生半写；quorum 下降级成功"
(cd "$ROOT/mini-store" && go test -race -run 'TestKillSecondaryMidWrite|TestQuorumDegradedOnFailure|TestVersionMonotonicAfterFailure' -v ./internal/pipeline/ 2>&1 | grep -E -e '报错' -e '--- (PASS|FAIL)')

step "clean" "本实验为内存节点协议验证，无数据目录"
echo "完成"
