#!/usr/bin/env bash
# read_path.sh —— 实验 18：智能读路径（副本选择 + CRC 换副本 + 旧 epoch 跳过）
#   ./read_path.sh all    基础读写 / 坏副本自动切换（客户端无感）/ 全坏报错 / 旧 epoch 跳过
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "verify" "健康集群：100 次读写全对，读放大 ≈ 1.0"
(cd "$ROOT/mini-store" && go test -race -run TestReadPathBasics -v ./internal/replica/ 2>&1 | grep -E -e '读放大' -e '--- (PASS|FAIL)')

step "destroy" "砸坏一个副本的值字节（bit rot）"
step "verify" "客户端无感：CRC 失败自动换副本，坏副本被顺手修复"
(cd "$ROOT/mini-store" && go test -race -run TestCorruptReplicaAutoFailover -v ./internal/replica/ 2>&1 | grep -E -e 'CRC 失败' -e '--- (PASS|FAIL)')

step "verify" "全部副本都坏 → 明确报错，绝不返回未校验数据；旧 epoch 数据被跳过"
(cd "$ROOT/mini-store" && go test -race -run 'TestAllReplicasCorrupt|TestStaleEpochSkipped' -v ./internal/replica/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "clean" "本实验为内存节点协议验证，无数据目录"
echo "完成"
