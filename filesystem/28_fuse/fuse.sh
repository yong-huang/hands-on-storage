#!/usr/bin/env bash
# fuse.sh —— 实验 28 主演示脚本：FUSE 骨架（用户态文件系统调度）
#
#   ./fuse.sh apply    挂载内存 FS 走一遍 VFS 回调：mkdir/create/write/read
#   ./fuse.sh observe  出图：FUSE 调度往返时序
#   ./fuse.sh verify   断言：回调语义与真实 POSIX 一致
#   ./fuse.sh clean    清理运行缓存
#   ./fuse.sh all      依次执行以上全部（默认）
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
PY="$ROOT/.venv/bin/python"

step() { echo; echo "=====> [$1] $2"; }

need_env() {
    [ -x "$PY" ] || { echo "缺 Python 环境：先运行 bash $ROOT/scripts/load_resources.sh" >&2; exit 1; }
}

do_apply() {
    need_env
    step "apply" "KernelShim 驱动 FuseFS 回调（含调度轨迹）"
    MPLBACKEND=Agg "$PY" fuse_sim.py
}

do_observe() {
    need_env
    step "observe" "出图：VFS -> /dev/fuse -> 用户态回调的往返"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_fuse.png"
}

do_verify() {
    need_env
    step "verify" "断言：回调语义与 POSIX 对齐"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from fuse_sim import FuseFS

passed = 0
fs = FuseFS()

# 1) getattr 语义：目录带 0o040000 位，文件带 0o100000 位
fs.mkdir("/d")
fs.create("/d/f.txt")
gd = fs.getattr("/d")
gf = fs.getattr("/d/f.txt")
assert gd["st_mode"] & 0o040000 and gf["st_mode"] & 0o100000
assert gf["st_size"] == 0
passed += 1
print("[PASS] getattr: 目录/文件的类型位与 st_size 语义正确")

# 2) write 带偏移：中间补零（稀疏语义）
fs.write("/d/f.txt", b"ABC", 0)
n = fs.write("/d/f.txt", b"XYZ", 5)
assert n == 3 and fs.read("/d/f.txt", 100, 0) == b"ABC\x00\x00XYZ"
passed += 1
print("[PASS] 偏移写: 偏移 5 写入 3B，中间自动补零（类稀疏文件）")

# 3) readdir 只列直接孩子
fs.mkdir("/d/sub")
fs.create("/d/sub/inner.txt")
assert sorted(fs.readdir("/d")) == ["f.txt", "sub"]
assert fs.readdir("/d/sub") == ["inner.txt"]
passed += 1
print("[PASS] readdir: 只列直接孩子，不递归——与 ls 语义一致")

# 4) 错误语义：ENOENT / EEXIST / ENOTDIR
assert fs.getattr("/nope") is None        # None 即 ENOENT
try:
    fs.mkdir("/d"); assert False
except FileExistsError:
    pass
try:
    fs.readdir("/d/f.txt"); assert False
except NotADirectoryError:
    pass
passed += 1
print("[PASS] 错误语义: ENOENT / EEXIST / ENOTDIR 各就各位")

# 5) unlink：文件消失且从父目录除名
fs.unlink("/d/f.txt")
assert fs.getattr("/d/f.txt") is None and "f.txt" not in fs.readdir("/d")
passed += 1
print("[PASS] unlink: inode 移除 + 父目录除名")

print(f"{passed}/5 断言通过 —— 回调签名对齐 fusepy，换上真内核即可挂载")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__"
    rm -rf __pycache__
    echo "清理完成"
}

main() {
    local target="${1:-all}"
    case "${target}" in
        apply) do_apply ;; observe) do_observe ;; verify) do_verify ;; clean) do_clean ;;
        all) do_apply; do_observe; do_verify; do_clean ;;
        *) echo "可用: apply | observe | verify | clean | all" >&2; exit 1 ;;
    esac
}
main "$@"
