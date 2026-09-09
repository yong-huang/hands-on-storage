#!/usr/bin/env bash
# wal.sh —— 实验 02 主演示脚本：WAL 的完整生命周期
#   写入 → 观察 → kill -9 破坏 → 写一半/翻字节破坏 → 重放验证 → 清理
#
#   ./wal.sh apply    后台启动写入器，循环追加 20 万条（每 1000 条 fsync）
#   ./wal.sh observe  看段文件布局，全量重放数条数
#   ./wal.sh destroy  kill -9 写入器 + 制造"写一半" + 翻转坏字节
#   ./wal.sh verify   断言：已确认的不丢、坏尾被截断并告警
#   ./wal.sh clean    删除实验数据目录
#   ./wal.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"
BIN="$STORE/bin"
DATA="$(mktemp -d /tmp/wal-lab.XXXXXX)"
LOG="$DATA/writer.log"

step() { echo; echo "=====> [$1] $2"; }

build() {
    step "build" "编译 wal-demo"
    (cd "$STORE" && go build -o "$BIN/wal-demo" ./cmd/wal-demo)
}

# wait_for 等待日志里出现第 $1 个 WROTE 进度行，带超时（不裸 sleep）
wait_for() {
    local want=$1 deadline=$((SECONDS + 30)) got
    while :; do
        got=$(grep -c '^WROTE' "$LOG" 2>/dev/null) || got=0
        [ "$got" -ge "$want" ] && return 0
        [ "$SECONDS" -ge "$deadline" ] && { echo "等待进度超时"; exit 1; }
        sleep 0.05
    done
}

last_wrote() { grep '^WROTE' "$LOG" | tail -1 | awk '{print $2}'; }

do_apply() {
    build
    step "apply" "后台写入器：追加 20 万条，每 1000 条 fsync 并打印进度（1MB 一段）"
    "$BIN/wal-demo" write -dir "$DATA" -n 200000 -size 128 -sync-every 1000 -seg 1048576 > "$LOG" 2>&1 &
    WRITER_PID=$!
    echo "writer pid=$WRITER_PID"
    wait_for 5
    echo "写入已推进多个确认点，写入器还在跑，接下来观察它"
}

do_observe() {
    step "observe" "数据目录布局（seg-XXXXXX.wal 按段号递增）"
    ls -lk "$DATA" | grep -v writer.log || true
    step "observe" "此刻的写入进度"
    cat "$LOG" | tail -3
}

do_destroy() {
    step "destroy" "kill -9 写入器（模拟进程崩溃；已 fsync 的记录必须活下来）"
    kill -9 "$WRITER_PID" 2>/dev/null && echo "已 kill -9: $WRITER_PID"
    wait "$WRITER_PID" 2>/dev/null || true
    sleep 0.2
    echo "崩溃前最后一条确认进度: WROTE $(last_wrote)"

    step "destroy" "制造\"写一半\"：最后一条记录只落一半就断电"
    "$BIN/wal-demo" torn -dir "$DATA"

    step "destroy" "翻转最后一个字节（模拟 bit rot / 写坏）"
    "$BIN/wal-demo" corrupt -dir "$DATA"
}

do_verify() {
    step "verify" "重放恢复：坏尾逐个截断并告警，已确认记录一条不少"
    local confirmed expected
    confirmed=$(last_wrote)
    "$BIN/wal-demo" replay -dir "$DATA" 2>&1 | tee "$DATA/replay1.log"
    grep -q "坏尾" "$DATA/replay1.log" && echo ">>> 看到截断告警（OnCorrupt 回调）"

    expected=$((confirmed / 1000 * 1000))   # 进度行代表的确认水位
    local count
    count=$(grep -o 'REPLAYED [0-9]*' "$DATA/replay1.log" | awk '{print $2}')
    if [ "$count" -ge "$expected" ]; then
        echo ">>> 断言通过：重放 $count 条 ≥ 崩溃前已确认 $expected 条（RPO=0）"
        echo ">>> 多出的 $((count - expected)) 条 = 崩溃瞬间页缓存里已写未确认的记录："
        echo "    kill -9 丢不掉它们（缓存在内核），断电才会丢——这正是项目 01 的教训"
    else
        echo ">>> 断言失败：重放 $count < 已确认 $expected"; exit 1
    fi
    step "verify" "再跑一次 go test，覆盖 单测级的 kill -9/截断/中段损坏 用例"
    (cd "$STORE" && go test -race ./internal/wal/ | tail -1)
}

do_clean() {
    step "clean" "删除实验数据目录 $DATA"
    rm -rf "$DATA"
    echo "集群已回到实验前状态"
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
