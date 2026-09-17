#!/usr/bin/env bash
# indirect_blocks.sh —— 实验 08 主演示脚本：多级间接索引与大文件定位
#
#   ./indirect_blocks.sh apply    四档规模写入：直接/一级/二级/三级逐级启用
#   ./indirect_blocks.sh observe  出图：指针树 + 各层容量贡献
#   ./indirect_blocks.sh verify   断言：容量公式 / 跨级读写 / 元数据开销
#   ./indirect_blocks.sh clean    清理运行缓存
#   ./indirect_blocks.sh all      依次执行以上全部（默认）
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
    step "apply" "四档规模写入读回（500B / 20KB / 500KB / 3MB）"
    MPLBACKEND=Agg "$PY" indirect_blocks.py
}

do_observe() {
    need_env
    step "observe" "出图：多级指针树 + 对数容量贡献图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_pointer_tree.png"
}

do_verify() {
    need_env
    step "verify" "断言：容量公式 / 边界跨级 / 元数据块计数"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import indirect_blocks as ib

passed = 0

# 1) 容量公式：(4 + 64 + 64^2 + 64^3) 块
assert ib.MAX_BLOCKS == 4 + 64 + 64**2 + 64**3 == 266_308
passed += 1
print(f"[PASS] 容量公式: 4+64+4096+262144 = {ib.MAX_BLOCKS} 块"
      f" = {ib.MAX_BLOCKS * ib.BLOCK_SIZE / 1024 / 1024:.1f} MB")

# 2) 边界跨级：直接块尾 -> 一级间接 -> 二级间接，三次读回都一致
for boundary in (4 * 256, (4 + 64) * 256, (4 + 64 + 64**2) * 256):
    ib._NEXT = 100
    disk, node = {}, ib.Inode()
    payload = bytes((i * 7) % 251 for i in range(boundary + 512))
    ib.write(node, disk, payload)
    assert ib.read(node, disk) == payload
passed += 1
print("[PASS] 边界跨级: 直接/一级/二级三个边界 ±512B 写入读回逐字节一致")

# 3) 一级间接：1200B（5 块）= 4 数据块 + 1 间接块 + 1 数据 = 5 数据块 + 1 元数据块
ib._NEXT = 100
disk, node = {}, ib.Inode()
ib.write(node, disk, bytes(1200))
st = ib.stats(node, disk)
assert st["data"] == 5 and st["meta"] == 1, st
passed += 1
print(f"[PASS] 元数据开销: 1200B 文件 = {st['data']} 数据块 + {st['meta']} 一级间接块")

# 4) 定位正确性：二级间接深处第 5000 个逻辑块可读回
ib._NEXT = 100
disk, node = {}, ib.Inode()
idx = 5000
payload = bytes((idx * 13) % 251 for i in range(idx * 256)) + b"TAIL-MARK"
ib.write(node, disk, payload)
back = ib.read(node, disk, len(payload))
assert back.endswith(b"TAIL-MARK") and len(back) == len(payload)
passed += 1
print(f"[PASS] 深处定位: 逻辑块 #{idx}（二级间接区）写入读回一致")

print(f"{passed}/4 断言通过 —— 多级索引：固定 inode，无上限（在这个模型里）的文件")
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
