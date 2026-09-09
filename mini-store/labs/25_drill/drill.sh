#!/usr/bin/env bash
# drill.sh —— 实验 25 ⛓️：自愈演练日（真机：kill -9 + 持续负载 + 指标验收）
#   起 3 节点集群 → drill 随机 kill/负载 → RPO=0 / 读 100% / 写 ≥95% / 自愈全绿
#
#   ./drill.sh all              演练 60s
#   DRILL_DURATION=30s ./drill.sh all   缩短时长
# 环境变量：BASE（端口段，默认 196）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
BASE="${BASE:-196}"
DURATION="${DRILL_DURATION:-45s}"
DATA="$(mktemp -d /tmp/drill-lab.XXXXXX)"
PIDS=()

step() { echo; echo "=====> [$1] $2"; }

peerargs() { echo "node1=127.0.0.1:${BASE}01,node2=127.0.0.1:${BASE}02,node3=127.0.0.1:${BASE}03"; }

start_all() {
    for i in 1 2 3; do
        cmd=("$BIN/ministored" -mode chunk -id "node$i" -addr "127.0.0.1:${BASE}0$i" \
            -dir "$DATA/node$i" -peers "$(peerargs)" -rf 2 -piddir "$DATA")
        printf '%q ' "${cmd[@]}" >> "$DATA/node$i.cmd"
        echo '>> "'"$DATA/node$i.log"'" 2>&1 &' >> "$DATA/node$i.cmd"
        "${cmd[@]}" >> "$DATA/node$i.log" 2>&1 &
        PIDS+=($!)
    done
    local deadline=$((SECONDS + 20)) i
    for i in 1 2 3; do
        while :; do
            curl -sf "http://127.0.0.1:${BASE}0$i/healthz" >/dev/null 2>&1 && break
            [ "$SECONDS" -ge "$deadline" ] && { echo "node$i 未就绪"; exit 1; }
            sleep 0.05
        done
    done
}

do_apply() {
    step "build" "编译 ministored 与 drill"
    (cd "$STORE" && go build -o "$BIN/ministored" ./cmd/ministored)
    (cd "$STORE" && go build -o "$BIN/drill" ./cmd/drill)
    pkill -9 -f "ministored.*:${BASE}0" 2>/dev/null || true
    step "apply" "起 3 节点集群（rf=2）"
    start_all
}

do_destroy() {
    step "destroy" "自愈演练 ${DURATION}：随机 kill -9 + 持续读写打点（种子 42，可复现）"
    "$BIN/drill" -http "node1=127.0.0.1:${BASE}01,node2=127.0.0.1:${BASE}02,node3=127.0.0.1:${BASE}03" \
        -piddir "$DATA" -cmd-dir "$DATA" -duration "$DURATION" -kill-every 25s -seed 42
}

do_verify() {
    step "verify" "集群全绿确认：所有节点存活且可读"
    local i
    for i in 1 2 3; do
        curl -sf "http://127.0.0.1:${BASE}0$i/healthz" >/dev/null && echo "node$i: ok"
    done
}

do_clean() {
    step "clean" "停全部节点、删数据目录"
    stop_all
    rm -rf "$DATA"
    echo "已回到实验前状态"
}

stop_all() {
    local p
    for p in "${PIDS[@]:-}"; do
        [ -n "$p" ] && kill -9 "$p" 2>/dev/null || true
        wait "$p" 2>/dev/null || true
    done
    PIDS=()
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
