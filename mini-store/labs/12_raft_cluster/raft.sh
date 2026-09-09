#!/usr/bin/env bash
# raft.sh —— 实验 12：3 节点 Raft 元数据集群（真 TCP，进程内驱动）
#   ./raft.sh all    复制一致性 / follower 重启不丢 / leader failover
#
# 注：不带 -race——raft-boltdb 依赖的 unsafe 指针与 race detector 的
# checkptr 不兼容（依赖已知问题，非本系列代码）。
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "起 3 节点集群（真 TCP 互联，500ms 选举超时）并写 50 条"
step "verify" "复制一致性：三个 FSM 的对象数必须收敛"
step "verify" "follower 重启：复用同一 bolt 目录，数据从日志/快照恢复"
(cd "$ROOT/mini-store" && go test -timeout 180s -run 'TestClusterWriteReplication|TestFollowerRestartNoLoss' -v ./internal/raftmeta/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "verify" "leader failover：kill leader → 新 leader 服写（RTO 实测）→ 旧数据不丢"
(cd "$ROOT/mini-store" && go test -timeout 180s -run TestLeaderFailover -v ./internal/raftmeta/ 2>&1 | grep -E -e 'RTO' -e '--- (PASS|FAIL)')

step "clean" "测试目录由 go test 自动清理"
echo "完成"
