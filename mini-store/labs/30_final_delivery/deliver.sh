#!/usr/bin/env bash
# deliver.sh —— 实验 30 🏁：v1.0 终极验收
#   本地集群 + 端到端验收套件 + 全量测试
#   ./deliver.sh all    六项验收 + go test 全量
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
BASE="${BASE:-199}"
step() { echo; echo "=====> [$1] $2"; }

step "build" "全量测试（16 个包）"
(cd "$ROOT/mini-store" && go test -timeout 300s ./... 2>&1 | grep -v 'no test files' | tail -14)

step "apply" "本地起 3 节点集群（复用实验 10 的脚本）"
bash "$ROOT/labs/10_chunk_cluster/chunk.sh" apply

step "verify" "端到端验收套件"
(cd "$ROOT/test/acceptance" && go build -o /tmp/acceptance . && /tmp/acceptance -chunk 127.0.0.1:19201,127.0.0.1:19202,127.0.0.1:19203)

step "clean" "清理集群"
bash "$ROOT/labs/10_chunk_cluster/chunk.sh" clean
echo "🏁 mini-store v1.0 验收完成"
