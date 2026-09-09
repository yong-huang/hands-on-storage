#!/usr/bin/env bash
# merge.sh —— 实验 04 主演示脚本：Merge 空间回收的完整生命周期
#   制造死字节 → 观察空间放大 → 合并回收 → 验证数据完好 → 清理
#
#   ./merge.sh apply    灌 5 万条 + 覆盖写一半，制造死字节
#   ./merge.sh observe  合并前：段布局与死字节分布
#   ./merge.sh destroy  （本实验的"破坏"是建设性的）执行 Merge：删旧段回收空间
#   ./merge.sh verify   合并后数据全量对账 + 空间放大系数对比 + 幂等重跑
#   ./merge.sh clean    删除实验数据目录
#   ./merge.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
DATA="$(mktemp -d /tmp/merge-lab.XXXXXX)"
N=50000
SEG=4194304   # 4MB 一段：段多一点，合并前后的对比更直观

step() { echo; echo "=====> [$1] $2"; }

build() {
    step "build" "编译 bitcask-demo"
    (cd "$STORE" && go build -o "$BIN/bitcask-demo" ./cmd/bitcask-demo)
}

segs() {
    echo "段文件："
    ls -lh "$DATA"/*.wal 2>/dev/null | awk '{printf "  %-22s %7s\n", "${DATA#/tmp/}/"${NF##*/}, $5}' || echo "  （空）"
}

do_apply() {
    build
    step "apply" "灌入 $N 条（value 256B）"
    "$BIN/bitcask-demo" fill -dir "$DATA" -n "$N" -seg "$SEG"
    step "apply" "覆盖写其中一半 25000 条：旧版本变成死字节"
    "$BIN/bitcask-demo" overwrite -dir "$DATA" -n "$N" -seg "$SEG"
}

do_observe() {
    step "observe" "合并前的账本：磁盘占用 = 活数据 + 死字节，放大系数 > 1"
    "$BIN/bitcask-demo" stats -dir "$DATA" -seg "$SEG"
    segs
}

do_destroy() {
    step "destroy" "执行 Merge：活记录重写到新段 → 原子换索引 → 删除旧段"
    "$BIN/bitcask-demo" merge -dir "$DATA" -seg "$SEG"
}

do_verify() {
    step "verify" "合并后全量对账（$N 条一个一个读，0 不符才算过）"
    "$BIN/bitcask-demo" verify -dir "$DATA" -n "$N" -seg "$SEG" \
        && echo ">>> 断言通过：合并没有丢一条、没有错一条"

    step "verify" "合并后的账本与段布局（放大系数应 ≈ 1.00）"
    "$BIN/bitcask-demo" stats -dir "$DATA" -seg "$SEG"
    segs

    step "verify" "再合并一次（幂等性观察）：已无死字节，重写纯属白工——"
    echo "    真实系统按放大系数阈值触发 merge，而不是盲目定期合并"
    "$BIN/bitcask-demo" merge -dir "$DATA" -seg "$SEG"

    step "verify" "单测回归：并发读写中的 merge（-race）+ 崩溃残留清理"
    (cd "$STORE" && go test -race -run 'TestMerge|TestStaleMerging|TestReopenAfterMerge' ./internal/bitcask/ | tail -1)
}

do_clean() {
    step "clean" "删除实验数据目录 $DATA"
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
