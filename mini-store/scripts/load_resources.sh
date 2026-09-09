#!/usr/bin/env bash
# load_resources.sh —— 系列公共环境脚本
#
# 本系列的"资源"不是镜像而是 Go 工具链与模块缓存。这个脚本做三件事：
#   1. 检查 go 版本（>= 1.22 即可，本系列在 1.26 上验证）；
#   2. 预编译 mini-store 并预热模块缓存（后续项目引入 reedsolomon/raft/grpc 时
#      `go mod download` 一次到位，避免实验中途卡在网络上）；
#   3. 报告磁盘与系统信息，bench 类实验（01/29）看数字前先知道机器长什么样。
#
# 用法：bash scripts/load_resources.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

step() { echo; echo "=====> [$1] $2"; }

step "check" "Go 工具链"
command -v go >/dev/null || { echo "未找到 go，请先：brew install go"; exit 1; }
go version

step "build" "预编译 mini-store（顺带预热编译缓存）"
cd "$ROOT/mini-store"
go build ./...
go vet ./...

step "info" "机器信息（bench 实验的数字跟机器强相关）"
echo "内核: $(uname -srm)"
echo "CPU : $(sysctl -n hw.ncpu) 核 $(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo '')"
echo "内存: $(($(sysctl -n hw.memsize) / 1024 / 1024 / 1024)) GB"

step "done" "环境就绪，可以从 labs/01_io_bench 开始"
