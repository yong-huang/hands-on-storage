#!/usr/bin/env bash
# io_bench.sh —— 实验 01 主演示脚本：用真实测量回答"write() 返回 = 写完了吗？"
#
#   ./io_bench.sh apply    跑默认基准：1MB × 1000 × 三种持久化级别
#   ./io_bench.sh observe  换 4KB 小块再跑：看 fsync 代价怎么被放大
#   ./io_bench.sh verify   断言 none 吞吐 > fdatasync（页缓存效应可见）
#   ./io_bench.sh clean    清理编译产物
#   ./io_bench.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"

step() { echo; echo "=====> [$1] $2"; }

build() {
    step "build" "编译 bench-io"
    (cd "$STORE" && go build -o "$BIN/bench-io" ./cmd/bench-io)
}

do_apply() {
    build
    step "apply" "基准：顺序写 1MB × 1000 次/模式（共 3GB，需十几秒）"
    "$BIN/bench-io" -size-kb 1024 -n 1000
}

do_observe() {
    build
    step "observe" "对比：4KB 小块 × 5000 次——小块下每笔都要付 fsync，代价更触目"
    "$BIN/bench-io" -size-kb 4 -n 5000
}

do_verify() {
    step "verify" "断言：none 的吞吐显著高于 fdatasync（否则页缓存效应没看到）"
    local out
    out=$("$BIN/bench-io" -size-kb 1024 -n 300)
    echo "$out"
    local none_rate sync_rate
    none_rate=$(echo "$out" | awk '/^none/ {print $2}')
    sync_rate=$(echo "$out" | awk '/^fdatasync/ {print $2}')
    if awk -v a="$none_rate" -v b="$sync_rate" 'BEGIN { exit !(a > b * 1.5) }'; then
        echo "结论：none (${none_rate}MB/s) 是 fdatasync (${sync_rate}MB/s) 的 \
1.5 倍以上 —— 差距就是 page cache 垫的钱。"
    else
        echo "警告：本次差异不明显（机器差异/缓存命中），多跑几次或换 -dir 到慢盘再看。"
    fi
}

do_clean() {
    step "clean" "清理编译产物（基准文件由 bench-io 自行删除，无残留）"
    rm -rf "$BIN"
    ls "$STORE"/bench-io-*.bin 2>/dev/null && echo "发现残留基准文件，已清理" && \
        rm -f "$STORE"/bench-io-*.bin || true
    echo "清理完成"
}

main() {
    local target="${1:-all}"
    case "${target}" in
        apply) do_apply ;;
        observe) do_observe ;;
        verify) do_verify ;;
        clean) do_clean ;;
        all) do_apply; do_observe; do_verify; do_clean ;;
        *) echo "可用: apply | observe | verify | clean | all" >&2; exit 1 ;;
    esac
}

main "$@"
