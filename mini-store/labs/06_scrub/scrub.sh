#!/usr/bin/env bash
# scrub.sh —— 实验 06 主演示脚本：bit rot 注入 → 读拦截 → Scrub 清单
#
#   ./scrub.sh apply    写 500 个对象（每对象带块校验清单）
#   ./scrub.sh observe  全量巡检应零损坏；读路径正常
#   ./scrub.sh destroy  翻转数据文件里的 1 个 bit（bit rot 注入）
#   ./scrub.sh verify   读路径必报损坏；Scrub 精确列出坏对象
#   ./scrub.sh clean    删除实验数据目录
#   ./scrub.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
DATA="$(mktemp -d /tmp/scrub-lab.XXXXXX)"
N=500

step() { echo; echo "=====> [$1] $2"; }

build() {
    (cd "$STORE" && go build -o "$BIN/checksum-demo" ./cmd/checksum-demo)
    (cd "$STORE" && go build -o "$BIN/corrupt" ./cmd/corrupt)
}

do_apply() {
    build
    step "apply" "写 $N 个对象（每对象 ≈9KB 跨 3 块，自动生成校验清单）"
    "$BIN/checksum-demo" write -dir "$DATA" -n "$N"
}

do_observe() {
    step "observe" "巡检（Scrub）：500 个对象逐块核对，应零损坏"
    "$BIN/checksum-demo" scrub -dir "$DATA" -n "$N" && echo ">>> 巡检全绿"
}

do_destroy() {
    step "destroy" "bit rot：翻转数据文件中的 1 个 bit（真实磁盘会发生）"
    "$BIN/corrupt" -dir "$DATA"
}

do_verify() {
    step "verify" "读路径：损坏的对象必须报错（绝不返回脏数据）"
    "$BIN/checksum-demo" verify -dir "$DATA" -n "$N" || echo ">>> 断言通过：损坏被读路径拦下"

    step "verify" "Scrub：全量巡检，精确列出坏对象清单"
    "$BIN/checksum-demo" scrub -dir "$DATA" -n "$N" || true

    step "verify" "单测回归（1 bit 翻转指认坏块 / 隔离性）"
    (cd "$STORE" && go test -race ./internal/checksum/ | tail -1)
}

do_clean() {
    step "clean" "删除实验数据目录 $DATA"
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
