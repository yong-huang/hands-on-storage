#!/usr/bin/env bash
# minfs.sh —— 实验 06 主演示脚本：16KB 上的完整文件系统
#
#   ./minfs.sh apply    整机演示：mkfs -> 建目录/文件 -> 跨块写 -> 读回 -> stat -> 布局图
#   ./minfs.sh observe  独立可视化：块号布局 / inode 表 / 四层架构
#   ./minfs.sh verify   断言：布局 / 跨块写 / 读回一致 / 位图对账 / 命名空间
#   ./minfs.sh clean    清理运行缓存
#   ./minfs.sh all      依次执行以上全部（默认）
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
    step "apply" "整机演示：mkfs -> mkdir/touch -> 写 README/notes/big.bin -> 读回 -> stat"
    MPLBACKEND=Agg "$PY" minfs.py
    echo "全盘着色布局已写到 output/minfs_layout.png"
}

do_observe() {
    need_env
    step "observe" "独立可视化：块号布局 / 16 inode 表格 / 四层架构"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_layout.png、viz_inodes.png、viz_architecture.png"
}

do_verify() {
    need_env
    step "verify" "断言：布局 / 跨块写 / 读回一致 / 位图对账 / 命名空间"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from minfs import MinFS, BLOCK_SIZE, DATA_START, TOTAL_BLOCKS

passed = 0
fs = MinFS()
fs.mkfs()

# 1) 布局：元数据 5 块，数据区 59 块（根目录自己占 1 块）
assert TOTAL_BLOCKS - DATA_START == 59
assert fs.superblock.free_blocks == 58, "mkfs 后应为 59-1(根目录块)=58"
passed += 1
print("[PASS] mkfs 布局: 元数据 5 块 + 数据区 59 块，根目录占 1 块 -> free_blocks=58")

# 2) 小文件：146B 占 1 块
fs.touch("/README.md")
fd = fs.open("/README.md", "w")
content = (b"MinFS - A Minimal File System\n"
           b"Supports: mkfs, mkdir, touch, open, read, write, close, ls, stat\n"
           b"Disk layout: [SB][IBmap][DBmap][InodeTbl][Data...]\n")
assert len(content) == 146
fs.write(fd, content); fs.close(fd)
ino = fs._resolve_path("/README.md")
assert fs.inodes[ino].size == 146 and len(fs.inodes[ino].used_blocks()) == 1
passed += 1
print("[PASS] 小文件: 146B 的 README.md 只占 1 个数据块，inode.size=146")

# 3) 跨块写：600B 自动落到 3 个块
big = bytes(range(256)) * 2 + bytes(range(88))          # 600 字节，无重复可校验
fs.touch("/big.bin")
fd = fs.open("/big.bin", "w")
fs.write(fd, big); fs.close(fd)
ino_big = fs._resolve_path("/big.bin")
blocks_big = fs.inodes[ino_big].used_blocks()
assert fs.inodes[ino_big].size == 600 and len(blocks_big) == 3
passed += 1
print(f"[PASS] 跨块写: 600B 自动落到 {len(blocks_big)} 个块 {blocks_big}")

# 4) 读回一致：逐字节校验
fd = fs.open("/big.bin", "r")
back = fs.read(fd, -1); fs.close(fd)
assert back == big
passed += 1
print("[PASS] 读回一致: read 回来的 600 字节与写入逐字节相同")

# 5) 位图对账：superblock 空闲计数 == 位图 0 的个数
free_in_bitmap = int((fs.data_bitmap == 0).sum())
assert fs.superblock.free_blocks == free_in_bitmap
passed += 1
print("[PASS] 位图对账: superblock.free_blocks 与位图中 0 的个数完全一致")

# 6) 命名空间：ls 只给名字，元数据在 inode
assert "README.md" in fs.ls("/")
passed += 1
print("[PASS] 命名空间: ls / 能看到 README.md——目录项只存「名字 → inode 号」")

print(f"{passed}/6 断言通过 —— 16KB 上的一台文件系统通过了它该有的全部体检")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__（output/ 下的图保留供 README 引用）"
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
