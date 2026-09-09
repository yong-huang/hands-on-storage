#!/usr/bin/env bash
# single_store.sh —— 实验 05 主演示脚本：单机对象存储 v0 的"不丢不假"验收
#   起服务 → 增查删走通 → 压测中 kill -9 → 重启对账 → 清理
#
#   ./single_store.sh apply    启动 ministored（single 模式），curl 走通 PUT/GET/DELETE
#   ./single_store.sh observe  /stats 观察引擎账本
#   ./single_store.sh destroy  连续 PUT 300 个对象，写到一半 kill -9
#   ./single_store.sh verify   重启服务，已确认对象全部完好（RPO=0）
#   ./single_store.sh clean    停服务、删数据目录
#   ./single_store.sh all      依次执行以上全部（默认）
#
# 环境变量：PORT（默认 19100）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
PORT="${PORT:-19100}"
DATA="$(mktemp -d /tmp/ministored-lab.XXXXXX)"
LOG="$DATA/server.log"
ACK="$DATA/acked.keys"
N=300

step() { echo; echo "=====> [$1] $2"; }

build() {
    step "build" "编译 ministored"
    (cd "$STORE" && go build -o "$BIN/ministored" ./cmd/ministored)
}

start_server() {
    # 清掉可能占用端口的残留进程（上次异常退出的服务），避免误连旧实例
    pkill -9 -f "ministored .*:${PORT}" 2>/dev/null || true
    sleep 0.2
    "$BIN/ministored" -mode single -addr ":$PORT" -dir "$DATA/store" > "$LOG" 2>&1 &
    SERVER_PID=$!
    local deadline=$((SECONDS + 15))
    while :; do
        curl -sf "http://localhost:$PORT/healthz" >/dev/null 2>&1 && return 0
        [ "$SECONDS" -ge "$deadline" ] && { echo "服务 15s 未就绪"; exit 1; }
        sleep 0.05
    done
}

stop_server() {
    [ -n "${SERVER_PID:-}" ] && kill -9 "$SERVER_PID" 2>/dev/null || true
    wait "${SERVER_PID:-0}" 2>/dev/null || true
    SERVER_PID=""
}

# value_for 生成 key 的确定性内容：验证时原样再生，无需存底稿
value_for() {
    { printf 'payload-for-%s;' "$1"; head -c 1000 /dev/zero | tr '\0' 'x'; }
}

do_apply() {
    build
    step "apply" "启动 ministored（single 模式，SyncEach=确认即持久）"
    start_server
    cat "$LOG"

    step "apply" "curl 走通 增 → 查 → 删"
    curl -sf -X PUT --data-binary "hello-mini-store" "http://localhost:$PORT/objects/hello.txt" -w "PUT hello.txt -> %{http_code}\n" -o /dev/null
    echo -n "GET hello.txt -> "; curl -sf "http://localhost:$PORT/objects/hello.txt"; echo
    curl -sf -X DELETE "http://localhost:$PORT/objects/hello.txt" -w "DELETE hello.txt -> %{http_code}\n" -o /dev/null
    local code
    code=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$PORT/objects/hello.txt")
    echo "GET (已删) -> $code （期望 404）"
    [ "$code" = "404" ] || { echo "删除后应 404"; exit 1; }
}

do_observe() {
    step "observe" "/stats：bitcask 引擎的活/死字节账本"
    curl -sf "http://localhost:$PORT/stats"; echo
    step "observe" "数据目录（bitcask 段文件，就是实验 02/03 看过的 WAL 段）"
    ls -lk "$DATA/store" | tail -n +2 | head -8
}

do_destroy() {
    step "destroy" "连续 PUT $N 个对象（每个 1KB），中途 kill -9"
    echo "ack 写入 ${ACK}（每一行 = 服务端已确认 fsync 的对象）"
    local i key j inflight=0
    for i in $(seq 1 "$N"); do
        key=$(printf 'obj-%04d' "$i")
        if curl -sf -X PUT --data-binary @- < <(value_for "$key") \
             "http://localhost:$PORT/objects/$key" -o /dev/null; then
            echo "$key" >> "$ACK"
        fi
        if [ "$(wc -l < "$ACK" | tr -d ' ')" -ge 150 ]; then
            echo "--- 已确认 150 个，放出 10 个并发在途 PUT，kill -9 不等它们 ---"
            for j in $(seq 1 10); do
                key=$(printf 'obj-%04d' $((i + j)))
                curl -s -X PUT --data-binary @- < <(value_for "$key") \
                    "http://localhost:$PORT/objects/$key" -o /dev/null 2>/dev/null &
            done
            inflight=10
            sleep 0.05   # 让在途请求真的打进服务端
            break
        fi
    done
    ATTEMPTED=$((i + inflight))   # 留给 verify（destroy 的局部变量出了函数就没了）
    kill -9 "$SERVER_PID" && echo "kill -9 已送达 (pid=$SERVER_PID)"
    wait "$SERVER_PID" 2>/dev/null || true
    SERVER_PID=""
    echo "确认数: $(wc -l < "$ACK" | tr -d ' ')  尝试数: $i"
}

do_verify() {
    step "verify" "重启服务，重放恢复后逐个对账"
    start_server
    local acked=0 intact=0 phantom404=0 unacked_present=0 bad=0 key code
    local attempted=${ATTEMPTED:-$N}   # destroy 阶段实际尝试到的编号
    for i in $(seq 1 "$attempted"); do
        key=$(printf 'obj-%04d' "$i")
        code=$(curl -s -o "$DATA/resp.bin" -w "%{http_code}" "http://localhost:$PORT/objects/$key")
        if [ "$code" = "200" ]; then
            if cmp -s "$DATA/resp.bin" <(value_for "$key"); then
                intact=$((intact + 1))
            else
                bad=$((bad + 1)); echo "内容损坏: $key"; fi
            if grep -q "^$key\$" "$ACK"; then
                acked=$((acked + 1))
            else
                unacked_present=$((unacked_present + 1)); fi
        elif [ "$code" = "404" ]; then
            if grep -q "^$key\$" "$ACK"; then
                bad=$((bad + 1)); echo "已确认对象丢失: $key"
            else
                phantom404=$((phantom404 + 1)); fi
        else
            bad=$((bad + 1)); echo "异常响应 $code: $key"
        fi
    done
    echo
    echo "========== RPO 对账报告 =========="
    echo "已确认（服务端回过 200）: ${acked}  —— 完好: ${acked}"
    echo "未确认（kill 时在途）    : $((phantom404 + unacked_present))  —— 已落盘且完好: ${unacked_present}，不存在: ${phantom404}"
    echo "损坏/丢失/异常           : ${bad}"
    echo "引擎账本: $(curl -sf http://localhost:${PORT}/stats)"
    echo "=================================="
    if [ "${bad}" -eq 0 ] && [ "${acked}" -gt 0 ]; then
        echo ">>> 断言通过：确认即持久（RPO=0），未确认的要么完整存在要么不存在（不假）"
    else
        echo ">>> 断言失败"; exit 1
    fi
}

do_clean() {
    step "clean" "停服务、删数据目录"
    stop_server
    rm -rf "$DATA"
    echo "已回到实验前状态"
}

main() {
    local target="${1:-all}"
    case "${target}" in
        apply) do_apply ;;
        observe) do_observe ;;
        destroy) do_destroy ;;
        verify) do_verify ;;
        clean) do_clean ;;
        all) do_apply; do_observe; do_destroy; do_verify; do_clean ;;
        *) echo "可用: apply | observe | destroy | verify | clean | all" >&2; exit 1 ;;
    esac
}

main "$@"
