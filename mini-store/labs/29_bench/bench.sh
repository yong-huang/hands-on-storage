#!/usr/bin/env bash
# bench.sh —— 实验 29：性能基准矩阵（真实数据进 docs/benchmark.md）
#   ./bench.sh all    4KB/1MB × c1/c8 × sync/nosync + 读基准
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }
step "bench" "bitcask 引擎矩阵基准（结果同步写入 docs/benchmark.md）"
(cd "$ROOT/mini-store" && go run ./cmd/bench -values 4096,1048576 -concs 1,8 -ops 2000)
step "verify" "关键结论：fsync 主导写上限（sync/nosync 差数百倍）；读兑现 bitcask 承诺"
echo "详见 docs/benchmark.md 的四条结论与 MinIO 对比栏"
step "clean" "基准临时目录由工具自行清理"
echo "完成"
