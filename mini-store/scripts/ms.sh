#!/usr/bin/env bash
# 固定工作目录的工具：mini-store 模块内的构建/测试入口
set -e
cd "$(dirname "$0")/../mini-store"
case "${1:-all}" in
  vet)  go vet ./... ;;
  test) go test -timeout 300s ./... ;;
  build-mstore) go build -o ../bin/ministored ./cmd/ministored ;;
  build-acc)    go build -o ../bin/acceptance ../test/acceptance ;;
  *) echo "用法: ms.sh [vet|test|build-mstore|build-acc]"; exit 1 ;;
esac
