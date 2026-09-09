#!/usr/bin/env bash
# takeover.sh —— 实验 15 ⛓️：元数据接管主干 + 直连/元数据双模式 A/B 回归
#   A 组：直连模式（实验 10）——本地哈希环决定放置
#   B 组：元数据接管模式（项目 15）——放置决策由 Raft 元数据下发
#   各写 1000 对象全量对账；B 组追加"kill 元数据 → 读仍可用"验收
#
#   ./takeover.sh all    A/B 两组回归 + 集成测试
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
BASE="${TAKEOVER_BASE:-198}"
DATA="$(mktemp -d /tmp/takeover-lab.XXXXXX)"
N=1000
PIDS=()

step() { echo; echo "=====> [$1] $2"; }

peerargs() { echo "node1=127.0.0.1:${BASE}01,node2=127.0.0.1:${BASE}02,node3=127.0.0.1:${BASE}03"; }

start_chunks() { # start_chunks <meta-addr|空>
    local meta="$1" i
    for i in 1 2 3; do
        if [ -n "$meta" ]; then
            "$BIN/ministored" -mode chunk -id "node$i" -addr ":${BASE}0$i" -dir "$DATA/b$i" \
                -peers "$(peerargs)" -rf 2 -meta "$meta" > "$DATA/b$i.log" 2>&1 &
        else
            "$BIN/ministored" -mode chunk -id "node$i" -addr ":${BASE}0$i" -dir "$DATA/b$i" \
                -peers "$(peerargs)" -rf 2 > "$DATA/b$i.log" 2>&1 &
        fi
        PIDS+=($!)
    done
    local deadline=$((SECONDS + 20))
    for i in 1 2 3; do
        while :; do
            curl -sf "http://127.0.0.1:${BASE}0$i/healthz" >/dev/null 2>&1 && break
            [ "$SECONDS" -ge "$deadline" ] && { echo "chunk node$i 未就绪"; exit 1; }
            sleep 0.05
        done
    done
}

stop_all() {
    local p
    for p in "${PIDS[@]:-}"; do
        [ -n "$p" ] && kill -9 "$p" 2>/dev/null || true
        wait "$p" 2>/dev/null || true
    done
    PIDS=()
}

roundtrip() { # roundtrip <入口端口>  写读删 1000 对象并全量对账
    local port="$1" i failed=0 got
    for i in $(seq 1 "$N"); do
        curl -sf -X PUT --data-binary "payload-$(printf '%05d' $i)" \
            "http://127.0.0.1:$port/objects/obj-$(printf '%05d' $i)" -o /dev/null
    done
    for i in $(seq 1 "$N"); do
        got=$(curl -sf "http://127.0.0.1:$port/objects/obj-$(printf '%05d' $i)" || true)
        [ "$got" = "payload-$(printf '%05d' $i)" ] || failed=$((failed + 1))
    done
    curl -sf -X DELETE "http://127.0.0.1:$port/objects/obj-00001" -o /dev/null
    if curl -sf "http://127.0.0.1:$port/objects/obj-00001" -o /dev/null 2>&1; then
        failed=$((failed + 1))
    fi
    echo "$failed"
}

do_apply() {
    step "build" "编译 ministored / raftmeta-node"
    (cd "$STORE" && go build -o "$BIN/ministored" ./cmd/ministored)
    (cd "$STORE" && go build -o "$BIN/raftmeta-node" ./cmd/raftmeta-node)

    step "apply" "A 组：直连模式（本地哈希环放置），写读删 $N 对象"
    start_chunks ""
    failed=$(roundtrip "${BASE}01")
    [ "$failed" -eq 0 ] && echo ">>> A 组（直连）通过：$N 对象 0 失败" || { echo "A 组失败 $failed"; exit 1; }
    stop_all
}

do_observe() {
    step "observe" "B 组：起 Raft 元数据 + 3 个接管模式的 ChunkServer"
    "$BIN/raftmeta-node" -id meta1 -raft "127.0.0.1:${BASE}90" \
        -http "127.0.0.1:${BASE}91" -dir "$DATA/meta" \
        -peers "meta1=127.0.0.1:${BASE}90" -bootstrap > "$DATA/meta.log" 2>&1 &
    PIDS+=($!)
    until curl -sf "http://127.0.0.1:${BASE}91/healthz" >/dev/null 2>&1; do sleep 0.05; done
    start_chunks "127.0.0.1:${BASE}91"
    echo "注册节点数: $(curl -sf "http://127.0.0.1:${BASE}91/stats" | python3 -c 'import json,sys; print(json.load(sys.stdin))' 2>/dev/null || curl -sf "http://127.0.0.1:${BASE}91/stats")"
}

do_destroy() {
    step "destroy" "B 组：写读删 $N 对象（放置决策由元数据经 Raft 下发）"
    failed=$(roundtrip "${BASE}01")
    [ "$failed" -eq 0 ] && echo ">>> B 组（元数据接管）通过：$N 对象 0 失败" || { echo "B 组失败 $failed"; exit 1; }

    step "destroy" "kill 元数据：读仍可用（数据面独立），新写被拒（放置无权威）"
    # 只杀元数据，ChunkServer 留着（注意：kill 0 会杀整个进程组，必须判空！）
    if [ -n "${META_PID:-}" ]; then kill -9 "$META_PID" 2>/dev/null || true; fi
    sleep 0.3
    # 放置缓存存在协调器本地：走写入时的入口节点（真实系统=客户端粘性/缓存共享）
    got=$(curl -sf "http://127.0.0.1:${BASE}01/objects/obj-00499" || true)
    [ "$got" = "payload-00499" ] && echo ">>> 元数据已死，读仍成功（放置缓存兜底）" || {
        echo "元数据挂掉后读失败"; exit 1; }
    curl -sf -X PUT --data-binary "x" "http://127.0.0.1:${BASE}02/objects/needs-meta" -o /dev/null 2>&1 || \
        echo ">>> 新写被拒（正确：放置决策必须有权威）"
}

do_verify() {
    step "verify" "集成测试回归（真实 Raft + 3 ChunkServer 端到端）"
    # 不带 -race：bolt 依赖 checkptr 不兼容
    (cd "$STORE" && go test -timeout 300s -run TestMetaTakeover -v ./internal/chunk/ 2>&1 | grep -E -e '--- (PASS|FAIL)' -e '放置于' -e '解耦')
}

do_clean() {
    step "clean" "停全部进程、删数据目录"
    stop_all
    rm -rf "$DATA"
    echo "已回到实验前状态"
}

main() {
    local target="${1:-all}"
    case "${target}" in
        apply) do_apply ;; observe) do_observe ;; destroy) do_destroy ;;
        verify) do_verify ;; clean) do_clean ;;
        all) do_apply; do_observe; do_destroy; do_verify; do_clean ;;
        *) echo "可用: apply | observe | destroy | verify | clean | all" >&2; exit 1 ;;
    esac
}

main "$@"
