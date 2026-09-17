#!/usr/bin/env bash
# links.sh —— 实验 09 主演示脚本：硬链接与符号链接
#
#   ./links.sh apply    四组事实：nlink 计数 / 悬空 / ELOOP / 两大禁手
#   ./links.sh observe  出图：nlink 生命周期 + 软链解析路径
#   ./links.sh verify   断言：卸名语义 / 悬空判定 / 跨 fs 拒绝 / 环检测
#   ./links.sh clean    清理运行缓存
#   ./links.sh all      依次执行以上全部（默认）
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
    step "apply" "四组 Unix 事实演示"
    MPLBACKEND=Agg "$PY" links.py
}

do_observe() {
    need_env
    step "observe" "出图：nlink 生命周期 + 悬空软链解析"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_links.png"
}

do_verify() {
    need_env
    step "verify" "断言：链接的边界行为"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import links as lk

passed = 0

# 1) 硬链接：三个名字一个 inode，卸名到 0 才释放
fs = lk.FS("rootfs")
f = fs.touch("/a.txt", "payload")
fs.link("/a.txt", "/b.txt"); fs.link("/a.txt", "/c.txt")
assert f.nlink == 3
fs.unlink("/a.txt"); fs.unlink("/b.txt")
assert fs.resolve("/c.txt").data == "payload" and f.nlink == 1
fs.unlink("/c.txt")
assert f.nlink == 0
passed += 1
print("[PASS] 卸名语义: 3 名 -> 逐一卸名 -> nlink=0 才释放，/c.txt 全程可读")

# 2) 悬空：软链独立 inode，目标删除后 is_dangling 为真
fs = lk.FS("rootfs")
fs.touch("/t.txt", "x"); fs.symlink("/t.txt", "/s.txt")
assert not fs.is_dangling("/s.txt")
fs.unlink("/t.txt")
assert fs.is_dangling("/s.txt")
passed += 1
print("[PASS] 悬空判定: 目标删除后软链仍在命名空间，resolve 返回 None")

# 3) 相对路径软链：解析相对软链所在目录
fs = lk.FS("rootfs")
fs.mkdir("/dir"); fs.touch("/dir/real.txt", "R")
fs.symlink("real.txt", "/dir/alias.txt")       # 相对目标
assert fs.resolve("/dir/alias.txt").data == "R"
passed += 1
print("[PASS] 相对软链: 'real.txt' 相对 /dir 解析成功")

# 4) 两大禁手：跨 fs 与目录硬链接
#    （U 盘挂载后文件在命名空间可见，但 fsid 属于另一个文件系统）
from links import Inode
fs.names["/mnt/usb.img"] = Inode("usbfat", "file", "USB-DATA")
try:
    fs.link("/mnt/usb.img", "/stolen"); raise SystemExit("should reject")
except OSError as e:
    assert "EXDEV" in str(e)
try:
    fs.mkdir("/d"); fs.link("/d", "/dh"); raise SystemExit("should reject")
except IsADirectoryError:
    pass
passed += 1
print("[PASS] 两大禁手: 跨 fs -> EXDEV；目录硬链接 -> IsADirectoryError")

# 5) ELOOP：软链环 8 层封顶
fs.symlink("/loop-b", "/loop-a"); fs.symlink("/loop-a", "/loop-b")
try:
    fs.resolve("/loop-a"); raise SystemExit("should reject")
except OSError as e:
    assert "ELOOP" in str(e)
passed += 1
print("[PASS] ELOOP: 软链自环在深度上限处被拒绝（内核默认 40 层）")

print(f"{passed}/5 断言通过 —— 链接的边界行为与真实 Unix 一致")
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
