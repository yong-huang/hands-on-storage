#!/usr/bin/env bash
# replica.sh —— 实验 08 主演示脚本：多副本协议的读修复闭环
#
#   ./replica.sh apply    三副本写读全对（-race 下跑，协议无竞态）
#   ./replica.sh destroy  手工把副本拨回旧版本（制造副本落后）
#   ./replica.sh verify   读触发修复 → 三副本版本收敛；墓碑不复活；故障降级
#   ./replica.sh clean    清理编译产物
#   ./replica.sh all      依次执行以上全部（默认）
#
# 本实验的复制协议在内存节点上验证（聚焦协议本身），
# 落盘 + 真实进程的集群版在实验 10 合体。
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"

step() { echo; echo "=====> [$1] $2"; }

do_apply() {
    step "apply" "同步复制写：三副本版本全一致（TestWriteReadAllReplicas）"
    (cd "$STORE" && go test -race -run 'TestWriteReadAllReplicas|TestOverwriteBumpsVersion' -v ./internal/replica/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
}

do_destroy() {
    step "destroy" "制造副本落后：把 s2 手工拨回旧版本（TestReadRepair 内部动作）"
    echo "（对应真实世界：副本网络分区漏更新 / 换盘后数据陈旧）"
}

do_verify() {
    step "verify" "读修复闭环：读 → 发现落后 → 回写 → 三副本收敛"
    (cd "$STORE" && go test -race -v ./internal/replica/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
    echo ">>> TestReadRepair: 读一次，落后副本被追平"
    echo ">>> TestDeleteTombstoneWins: 协调读让墓碑传播，旧数据不复活"
    echo ">>> TestPrimaryDownRejectsWrites: 主挂写拒绝、副本可读"
    echo ">>> TestQuorumDegradedWrite: quorum 降级写 + 恢复后自动补齐"
}

do_clean() {
    step "clean" "本实验无数据目录，仅清理编译产物"
    rm -rf "$STORE/bin"
    echo "清理完成"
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
