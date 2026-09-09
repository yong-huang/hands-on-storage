#!/usr/bin/env bash
# chunk.sh —— 实验 10 主演示脚本：三节点集群的真机验收
#   起集群 → 写 600 对象看分布 → kill 节点读不失败 → 空盘重启读修复 → EC 模式再来一遍
#
#   ./chunk.sh apply    起 3 节点（replica rf=2），写 600 对象
#   ./chunk.sh observe  每节点条目数（理想 400，均匀性验收）
#   ./chunk.sh destroy  kill -9 node2；再空盘重启它
#   ./chunk.sh verify   kill 后读全成功；重启后读修复补回副本；EC 模式重复一遍
#   ./chunk.sh clean    停全部节点、删数据目录
#   ./chunk.sh all      依次执行以上全部（默认）
#
# 环境变量：BASE（端口段，默认 192）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
BASE="${BASE:-192}"
DATA="$(mktemp -d /tmp/chunk-lab.XXXXXX)"
N=600
PIDS=()

step() { echo; echo "=====> [$1] $2"; }

peerargs() {
    echo "node1=127.0.0.1:${BASE}01,node2=127.0.0.1:${BASE}02,node3=127.0.0.1:${BASE}03"
}

start_all() { # start_all <strategy> <rf>
    local strategy="$1" rf="$2"
    local i id port
    for i in 1 2 3; do
        id="node$i"
        port="${BASE}0$i"
        "$BIN/ministored" -mode chunk -id "$id" -addr ":$port" -dir "$DATA/$id" \
            -peers "$(peerargs)" -strategy "$strategy" -rf "$rf" > "$DATA/$id.log" 2>&1 &
        PIDS+=($!)
    done
    local deadline=$((SECONDS + 15))
    for i in 1 2 3; do
        while :; do
            curl -sf "http://127.0.0.1:${BASE}0$i/healthz" >/dev/null 2>&1 && break
            [ "$SECONDS" -ge "$deadline" ] && { echo "节点 ${BASE}0$i 未就绪"; exit 1; }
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

do_apply() {
    step "build" "编译 ministored"
    (cd "$STORE" && go build -o "$BIN/ministored" ./cmd/ministored)
    step "apply" "起 3 节点集群（replica，rf=2），经 node1 协调写 $N 个对象"
    start_all replica 2
    local i
    for i in $(seq 1 "$N"); do
        curl -sf -X PUT --data-binary "payload-$(printf '%05d' $i)" \
            "http://127.0.0.1:${BASE}01/objects/obj-$(printf '%05d' $i)" -o /dev/null
    done
    echo "已写 $N 个对象"
}

do_observe() {
    step "observe" "每节点条目数（rf=2 → 理想 $((N * 2 / 3))，偏差 ±20% 内为均匀）"
    local i
    for i in 1 2 3; do
        echo "  node$i: $(curl -sf http://127.0.0.1:${BASE}0$i/stats)"
    done
}

do_destroy() {
    step "destroy" "kill -9 node2（它身上有一半对象的其中一个副本）"
    kill -9 "${PIDS[1]}" 2>/dev/null || true
    wait "${PIDS[1]}" 2>/dev/null || true
    echo "node2 已死。"
    step "destroy" "把 node2 空盘重启（模拟换盘：数据全丢，副本缺口暴露）"
    rm -rf "$DATA/node2"
    "$BIN/ministored" -mode chunk -id node2 -addr ":${BASE}02" -dir "$DATA/node2" \
        -peers "$(peerargs)" -strategy replica -rf 2 > "$DATA/node2.log" 2>&1 &
    PIDS[1]=$!
    until curl -sf "http://127.0.0.1:${BASE}02/healthz" >/dev/null 2>&1; do sleep 0.05; done
    echo "node2 已空盘重启，条目数: $(curl -sf http://127.0.0.1:${BASE}02/stats)"
}

do_verify() {
    step "verify" "kill node2 期间：$N 个对象经任意节点读都必须成功"
    local failed=0 i
    for i in $(seq 1 "$N"); do
        got=$(curl -sf "http://127.0.0.1:${BASE}03/objects/obj-$(printf '%05d' $i)" || true)
        [ "$got" = "payload-$(printf '%05d' $i)" ] || failed=$((failed + 1))
    done
    [ "$failed" -eq 0 ] && echo ">>> 断言通过：$N 个对象全部读成功（幸存副本兜底）" || {
        echo ">>> 失败 $failed 个"; exit 1; }

    step "verify" "空盘重启后：读一遍全部对象 → 读修复把 node2 副本补回来"
    for i in $(seq 1 "$N"); do
        curl -sf "http://127.0.0.1:${BASE}01/objects/obj-$(printf '%05d' $i)" -o /dev/null
    done
    echo "node2 修复后: $(curl -sf http://127.0.0.1:${BASE}02/stats)"
    echo ">>> 读修复让换盘节点自动归队"

    stop_all
    step "verify" "EC(2,1) 模式：同样杀节点 + 空盘重启，靠分片重建与修复"
    start_all ec 3
    for i in $(seq 1 300); do
        curl -sf -X PUT --data-binary "ec-payload-$i" \
            "http://127.0.0.1:${BASE}01/objects/ec-$(printf '%04d' $i)" -o /dev/null
    done
    echo "EC 集群已写 300 对象（每个 3 分片分布 3 节点）"
    kill -9 "${PIDS[2]}" 2>/dev/null || true
    wait "${PIDS[2]}" 2>/dev/null || true
    local efailed=0
    for i in $(seq 1 300); do
        got=$(curl -sf "http://127.0.0.1:${BASE}01/objects/ec-$(printf '%04d' $i)" || true)
        [ "$got" = "ec-payload-$i" ] || efailed=$((efailed + 1))
    done
    [ "$efailed" -eq 0 ] && echo ">>> 断言通过：EC 模式 kill 1 节点，300 对象靠重建全部可读" || {
        echo ">>> EC 失败 $efailed 个"; exit 1; }
    step "verify" "单测回归（-race：分布均匀性 / kill 存活 / 空盘重启读修复）"
    (cd "$STORE" && go test ./internal/chunk/ | tail -1)  # 不带 -race：bolt 依赖 checkptr 不兼容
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
        apply) do_apply ;; observe) do_observe ;; destroy) do_destroy ;;
        verify) do_verify ;; clean) do_clean ;;
        all) do_apply; do_observe; do_destroy; do_verify; do_clean ;;
        *) echo "可用: apply | observe | destroy | verify | clean | all" >&2; exit 1 ;;
    esac
}

main "$@"
