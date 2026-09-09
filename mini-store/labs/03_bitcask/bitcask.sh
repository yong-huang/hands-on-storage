#!/usr/bin/env bash
# bitcask.sh —— 实验 03 主演示脚本：bitcask 引擎的完整生命周期
#   灌数据 → 观察布局与恢复加速（hint 快/慢对比）→ bit rot 破坏 → 验证 → 清理
#
#   ./bitcask.sh apply    灌入 10 万条（256B value，8MB 一段）
#   ./bitcask.sh observe  布局 + hint 快/慢恢复对比
#   ./bitcask.sh destroy  翻转数据末字节（bit rot）
#   ./bitcask.sh verify   CRC 精确拦截坏数据；好数据不受连坐
#   ./bitcask.sh clean    删除实验数据目录
#   ./bitcask.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
DATA="$(mktemp -d /tmp/bitcask-lab.XXXXXX)"
N=100000
SEG=8388608   # 8MB 一段

step() { echo; echo "=====> [$1] $2"; }

build() {
    step "build" "编译 bitcask-demo / wal-demo"
    (cd "$STORE" && go build -o "$BIN/bitcask-demo" ./cmd/bitcask-demo)
    (cd "$STORE" && go build -o "$BIN/wal-demo" ./cmd/wal-demo)
}

do_apply() {
    build
    step "apply" "灌入 $N 条记录（value 256B，每 8MB 滚动一个数据段）"
    "$BIN/bitcask-demo" fill -dir "$DATA" -n "$N" -seg "$SEG"
    "$BIN/bitcask-demo" stats -dir "$DATA" -seg "$SEG"
}

do_observe() {
    step "observe" "数据目录：数据段(.wal) + hint 文件(.hint，Close 时生成)"
    ls -lk "$DATA" | grep -E 'seg-00000[1-4]' || true
    echo "  ……（共 $(ls "$DATA" | wc -l | tr -d ' ') 个文件，段:hint 一一配对）"

    step "observe" "带 hint 重开（快速恢复路径）：记下这个耗时"
    "$BIN/bitcask-demo" reopen -dir "$DATA" -seg "$SEG"

    step "observe" "删光 hint 再重开（全量扫描慢路径）：对比上面的快速路径"
    rm -f "$DATA"/*.hint
    "$BIN/bitcask-demo" reopen -dir "$DATA" -seg "$SEG"
    echo ">>> reopen 内部会 Close，hint 已自动重建回来"
}

do_destroy() {
    step "destroy" "bit rot：翻转最后一个数据字节的某个位（真实磁盘会发生）"
    "$BIN/wal-demo" corrupt -dir "$DATA"
    echo "（被砸中的是最后写入的那条记录 = key-00099999 所在帧的 CRC 区）"
}

do_verify() {
    step "verify" "CRC 必须精确拦截：坏的那条报错，相邻的好数据照常读"
    "$BIN/bitcask-demo" get -dir "$DATA" -seg "$SEG" -key key-00099999 || \
        echo ">>> 断言通过：损坏记录被 CRC 拦下，绝不返回脏数据"
    "$BIN/bitcask-demo" get -dir "$DATA" -seg "$SEG" -key key-00000001
    echo ">>> 相邻完好数据不受影响——损坏的影响范围 = 单条记录"

    step "verify" "带 hint 再开：hint 索引不读数据文件，坏帧不挡引擎启动"
    "$BIN/bitcask-demo" reopen -dir "$DATA" -seg "$SEG"
    echo ">>> 反过来，若走全量重放（无 hint），坏帧会直接卡死启动——"
    echo "    静默损坏的最终解法是 scrub 扫描 + 副本修复，见实验 06"

    step "verify" "单测全量回归（随机写 2 万 key 重启对账 / 墓碑 / 并发）"
    (cd "$STORE" && go test -race ./internal/bitcask/ | tail -1)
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
