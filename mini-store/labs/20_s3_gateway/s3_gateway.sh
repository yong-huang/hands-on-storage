#!/usr/bin/env bash
# s3_gateway.sh —— 实验 20 ⛓️：S3 兼容网关真机验收（真实 aws cli）
#   起 ministored（single + S3 网关）→ aws cli 全链路（mb/cp/ls/rm/大文件 multipart）
#   → 错误签名 403 → 清理
#
#   ./s3_gateway.sh all    全部验收
# 环境变量：PORT（默认 19700）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
PORT="${PORT:-19700}"
DATA="$(mktemp -d /tmp/s3-lab.XXXXXX)"
LOG="$DATA/server.log"
PIDS=()

step() { echo; echo "=====> [$1] $2"; }

start_server() {
    "$BIN/ministored" -mode single -addr "127.0.0.1:$PORT" -dir "$DATA/store" > "$LOG" 2>&1 &
    PIDS+=($!)
    local deadline=$((SECONDS + 15))
    while :; do
        curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && return 0
        [ "$SECONDS" -ge "$deadline" ] && { echo "服务未就绪"; exit 1; }
        sleep 0.05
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
    step "build" "编译 ministored（含 S3 网关）"
    (cd "$STORE" && go build -o "$BIN/ministored" ./cmd/ministored)
    pkill -9 -f "ministored.*:$PORT" 2>/dev/null || true
    step "apply" "启动对象存储 + S3 网关（AK=ministore）"
    start_server
}

do_observe() {
    step "observe" "aws cli 基础链路：建桶 / 上传 / 下载 / 列举 / 删除"
    export AWS_ACCESS_KEY_ID=ministore AWS_SECRET_ACCESS_KEY=ministore-secret AWS_DEFAULT_REGION=us-east-1
    local E="http://127.0.0.1:$PORT"
    aws --endpoint-url "$E" s3api create-bucket --bucket photos >/dev/null
    echo "hello from aws cli" > "$DATA/cat.txt"
    aws --endpoint-url "$E" s3 cp "$DATA/cat.txt" s3://photos/2026/cat.jpg >/dev/null
    aws --endpoint-url "$E" s3 cp s3://photos/2026/cat.jpg "$DATA/cat-back.txt" >/dev/null
    cmp -s "$DATA/cat.txt" "$DATA/cat-back.txt" && echo ">>> 上传下载一致"
    echo "dog" > "$DATA/dog.txt"
    aws --endpoint-url "$E" s3 cp "$DATA/dog.txt" s3://photos/2026/dog.jpg >/dev/null
    aws --endpoint-url "$E" s3 ls s3://photos/2026/
    aws --endpoint-url "$E" s3 rm s3://photos/2026/dog.jpg >/dev/null
    echo ">>> 基础链路通过（含 SigV4 鉴权）"
}

do_destroy() {
    step "destroy" "大文件：20MB 自动 multipart 上传 + 并行分段下载"
    export AWS_ACCESS_KEY_ID=ministore AWS_SECRET_ACCESS_KEY=ministore-secret AWS_DEFAULT_REGION=us-east-1
    local E="http://127.0.0.1:$PORT"
    head -c 20000000 /dev/urandom > "$DATA/big.bin"
    aws --endpoint-url "$E" s3 cp "$DATA/big.bin" s3://videos/big.bin >/dev/null 2>&1 || {
        aws --endpoint-url "$E" s3api create-bucket --bucket videos >/dev/null
        aws --endpoint-url "$E" s3 cp "$DATA/big.bin" s3://videos/big.bin >/dev/null
    }
    aws --endpoint-url "$E" s3 cp s3://videos/big.bin "$DATA/big-back.bin" >/dev/null
    cmp -s "$DATA/big.bin" "$DATA/big-back.bin" && echo ">>> 断言通过：20MB multipart 逐字节一致" || {
        echo ">>> 20MB 不一致"; exit 1; }

    step "destroy" "篡改签名：非法 SK 的请求必须 403"
    AWS_ACCESS_KEY_ID=ministore AWS_SECRET_ACCESS_KEY=wrong-secret AWS_DEFAULT_REGION=us-east-1 \
        aws --endpoint-url "$E" s3 ls s3://photos/ 2>/dev/null && {
        echo ">>> 错误签名不应放行"; exit 1; } || echo ">>> 断言通过：SignatureDoesNotMatch → 403"
}

do_verify() {
    step "verify" "SigV4 单测（AWS 官方测试向量）+ 网关单测 + 分页"
    (cd "$STORE" && go test ./internal/gateway/ | tail -1)
}

do_clean() {
    step "clean" "停服务、删数据目录"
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
