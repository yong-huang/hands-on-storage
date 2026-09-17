#!/usr/bin/env bash
# vfs.sh —— 实验 01 主演示脚本：名字（Dentry）与数据（Inode）如何分离
#
#   ./vfs.sh apply    建树：mkdir/touch/硬链接/软链接/mount，并画目录树
#   ./vfs.sh observe  独立可视化：更丰富的演示树 + inode 共享统计图
#   ./vfs.sh verify   断言：硬链接共享 inode / 软链独立 inode / 挂载替换 inode
#   ./vfs.sh clean    清理运行缓存
#   ./vfs.sh all      依次执行以上全部（默认）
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
    step "apply" "建树：mkdir/touch → 2 个硬链接 → 1 个软链接 → 挂载 /data"
    MPLBACKEND=Agg "$PY" vfs.py
    echo "目录树已画到 output/vfs_tree.png"
}

do_observe() {
    need_env
    step "observe" "独立可视化：丰富演示树 + 节点类型/inode 共享统计（看 Shared 计数）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图表已写到 output/viz_tree.png 与 output/viz_stats.png"
}

do_verify() {
    need_env
    step "verify" "断言：硬链接共享 inode / 符号链接独立 inode / 挂载替换 inode"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from vfs import VFS

vfs = VFS()
vfs.mkdir("/home"); vfs.mkdir("/home/user")
vfs.touch("/home/user/file1.txt")
vfs.ln("/home/user/file1.txt", "/home/user/file1_hardlink.txt", symbolic=False)
vfs.ln("/home/user/file1.txt", "/data_hardlink.txt", symbolic=False)
vfs.ln("/home/user/file1.txt", "/home/user/file1_symlink.log", symbolic=True)
vfs.mkdir("/data")
vfs.mkdir("/home/user/mountpoint")
vfs.mount("/data", "/home/user/mountpoint")

passed = 0
d1  = vfs.dentry_map["/home/user/file1.txt"]
dh  = vfs.dentry_map["/home/user/file1_hardlink.txt"]
ds  = vfs.dentry_map["/home/user/file1_symlink.log"]
mnt = vfs.dentry_map["/home/user/mountpoint"]
src = vfs.dentry_map["/data"]

assert d1.inode is dh.inode, "硬链接必须共享同一 inode 对象"
passed += 1
print(f"[PASS] 硬链接: '/home/user/file1.txt' 与 '/home/user/file1_hardlink.txt' 共享 inode #{d1.inode.inode_id % 100000:05d}")

refs = sum(1 for d in vfs.dentry_map.values() if d.inode is d1.inode)
assert refs == 3, "三个名字（原名+2 个硬链接）应指向同一 inode"
passed += 1
print(f"[PASS] 硬链接引用计数: 该 inode 被 {refs} 个 Dentry 引用")

assert ds.inode is not d1.inode and ds.inode.type == "symlink"
passed += 1
print(f"[PASS] 符号链接: 独立 inode #{ds.inode.inode_id % 100000:05d}，type=symlink，内容='{ds.symlink_target}'")

assert mnt.inode is src.inode
passed += 1
print("[PASS] 挂载: '/home/user/mountpoint' 的 inode 已替换为 '/data' 的 inode")

print(f"{passed}/4 断言通过 —— 三个机制全部按预期工作")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__（output/ 下的图是确定性产物，保留供 README 引用）"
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
