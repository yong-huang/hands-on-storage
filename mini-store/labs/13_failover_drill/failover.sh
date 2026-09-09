#!/usr/bin/env bash
# failover.sh —— 实验 13：元数据 Failover 真机演练（3 个真实进程 + kill -9）
#   起 3 个 raftmeta-node → chaos-kill-meta 循环 kill leader 测 RTO →
#   少数派写拒绝/读可用 → 清理
#
#   ./failover.sh all          全流程演练（默认 3 轮 kill）
# 环境变量：BASE（端口段，默认 195；HTTP = BASE+100）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
BASE="${BASE:-195}"
DATA="$(mktemp -d /tmp/raftmeta-lab.XXXXXX)"
PIDS=()

step() { echo; echo "=====> [$1] $2"; }

peerargs() { echo "node1=127.0.0.1:${BASE}01,node2=127.0.0.1:${BASE}02,node3=127.0.0.1:${BASE}03"; }

start_all() {
    for i in 1 2 3; do
        cmd=("$BIN/raftmeta-node" -id "node$i" -raft "127.0.0.1:${BASE}0$i" \
            -http "127.0.0.1:$((BASE + 100))0$i" -dir "$DATA/node$i" \
            -peers "$(peerargs)" -bootstrap -piddir "$DATA")
        printf '%q ' "${cmd[@]}" >> "$DATA/node$i.cmd"   # 演练器据此复活被杀节点
        echo '>> "'"$DATA/node$i.log"'" 2>&1 &' >> "$DATA/node$i.cmd"
        "${cmd[@]}" >> "$DATA/node$i.log" 2>&1 &
        PIDS+=($!)
    done
    local deadline=$((SECONDS + 20))
    for i in 1 2 3; do
        while :; do
            curl -sf "http://127.0.0.1:$((BASE + 100))0$i/healthz" >/dev/null 2>&1 && break
            [ "$SECONDS" -ge "$deadline" ] && { echo "node$i 未就绪"; exit 1; }
            sleep 0.05
        done
    done
    echo "3 个元数据节点已就绪（raft :${BASE}01-03, http :$((BASE + 100))01-03）"
}

stop_all() {
    local p
    for p in "${PIDS[@]:-}"; do
        [ -n "$p" ] && kill -9 "$p" 2>/dev/null || true
        wait "$p" 2>/dev/null || true
    done
    PIDS=()
}

do_apply() {
    step "build" "编译 raftmeta-node 与 chaos-kill-meta"
    (cd "$STORE" && go build -o "$BIN/raftmeta-node" ./cmd/raftmeta-node)
    (cd "$STORE" && go build -o "$BIN/chaos-kill-meta" ./cmd/chaos-kill-meta)
    step "apply" "起 3 节点元数据集群"
    pkill -9 -f raftmeta-node 2>/dev/null || true   # 清残留进程，避免端口被旧实例占着
    sleep 0.3
    start_all
}

do_destroy() {
    step "destroy" "循环 kill -9 leader（3 轮），客户端重试并测量 RTO"
    "$BIN/chaos-kill-meta" \
        -http "127.0.0.1:$((BASE + 100))01,127.0.0.1:$((BASE + 100))02,127.0.0.1:$((BASE + 100))03" \
        -peers "$(peerargs)" -piddir "$DATA" -data-dir "$DATA" -rounds 3 -rto-cap-ms 5000
}

do_verify() {
    step "verify" "真机演练断言已在上一步完成：不丢数据 + RTO 达标 + 少数派只读"
    (cd "$STORE" && go test -timeout 180s ./internal/raftmeta/ | tail -1)
}

do_clean() {
    step "clean" "停全部节点、删数据目录"
    stop_all
    rm -rf "$DATA"
    echo "已回到实验前状态"
}

main() {
    local target="${1:-all}"
    case "${target}" in
        apply) do_apply ;; destroy) do_destroy ;; verify) do_verify ;; clean) do_clean ;;
        all) do_apply; do_destroy; do_verify; do_clean ;;
        *) echo "可用: apply | destroy | verify | clean | all" >&2; exit 1 ;;
    esac
}

main "$@"
