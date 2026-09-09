#!/usr/bin/env bash
# ec.sh —— 实验 09 主演示脚本：纠删码的数学与工程
#
#   ./ec.sh apply    EC(4,2) 编码后遍历全部 C(6,2)=15 种两片丢失组合，逐一重建
#   ./ec.sh destroy  丢 3 片（> m）——数学上不可恢复，必须明确失败
#   ./ec.sh verify   空间效率对比（EC 4+2 = 3 副本的 50%）+ 篡改检测 + 单测
#   ./ec.sh clean    清理编译产物
#   ./ec.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
STORE="$ROOT/mini-store"

step() { echo; echo "=====> [$1] $2"; }

do_apply() {
    step "apply" "EC(4,2)：10MB 对象编码 6 片，15 种两片丢失组合逐一重建"
    (cd "$STORE" && go test -run TestEncodeReconstruct -v ./internal/ec/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
    echo ">>> C(6,2)=15 种组合全部重建成功——任意 2 片丢失数据完整"
}

do_destroy() {
    step "destroy" "丢 3 片（超过 m=2）：必须失败，绝不静默吐错数据"
    (cd "$STORE" && go test -run TestLoseThreeFails -v ./internal/ec/ 2>&1 | grep -E -e '符合预期' -e '--- (PASS|FAIL)')
}

do_verify() {
    step "verify" "空间账单：1GB 对象，EC(4,2)=1.5GB vs 3副本=3GB（正好一半）"
    (cd "$STORE" && go test -run TestSpaceAndBandwidth -v ./internal/ec/ 2>&1 | grep -E -e '修复读' -e '--- (PASS|FAIL)')
    step "verify" "篡改检测：任一分片被改，Verify 必须发现"
    (cd "$STORE" && go test -run TestVerifyDetectsTamper -v ./internal/ec/ 2>&1 | grep -E -e '--- (PASS|FAIL)')
    step "verify" "全量单测（-race）"
    (cd "$STORE" && go test -race ./internal/ec/ | tail -1)
}

do_clean() {
    step "clean" "清理编译产物"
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
