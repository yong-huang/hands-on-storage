#!/usr/bin/env bash
# objstream.sh —— 实验 19：大文件切分 / 并发条带上传 / 断点续传
#   ./objstream.sh all    100MB 上传读回 / 并发 vs 串行（<50%）/ 续传秒传 / 防篡改
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
step() { echo; echo "=====> [$1] $2"; }

step "apply" "100MB 对象：25 个 4MB 分片并发上传，清单校验，读回逐分片验 SHA"
(cd "$ROOT/mini-store" && go test -race -run TestUploadAndReadBack -v ./internal/objstream/ 2>&1 | grep -E -e '--- (PASS|FAIL)')

step "observe" "并发 vs 串行（每分片注入 60ms 传输时延）"
(cd "$ROOT/mini-store" && go test -race -run TestConcurrentBeatsSerial -v ./internal/objstream/ 2>&1 | grep -E -e '比例' -e '--- (PASS|FAIL)')

step "destroy" "人为中断：只传一半就断开"
step "verify" "续传：已传分片秒传跳过，只补缺失；篡改分片被 SHA 拦下"
(cd "$ROOT/mini-store" && go test -race -run 'TestResumeSkipsUploaded|TestManifestVerify' -v ./internal/objstream/ 2>&1 | grep -E -e '拦下' -e '--- (PASS|FAIL)')

step "clean" "测试目录由 go test 自动清理"
echo "完成"
