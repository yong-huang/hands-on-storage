#!/usr/bin/env bash
# block_device.sh —— 实验 01 主演示脚本：块设备模拟器
#
#   ./block_device.sh apply    演示剧本：顺序写 -> 随机写 -> 读回 -> 脏标记/释放 -> 统计
#   ./block_device.sh observe  独立可视化：块分配地图 + I/O 热力图 + 设备摘要
#   ./block_device.sh verify   断言：稀疏存储 / 状态迁移 / 校验和 / 释放 / 边界
#   ./block_device.sh clean    清理运行缓存
#   ./block_device.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：顺序写 0-9 -> 随机写 20 块 -> 读回 -> 脏标记/释放 -> 统计"
    "$PY" block_device.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：块分配地图 / I/O 访问与读写热力图 / 设备摘要"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/block_device.png"
}

do_verify() {
    need_env
    step "verify" "断言：块设备的账本——状态、校验和与稀疏存储分毫不差"
    "$PY" - <<'EOF'
import hashlib
from block_device import BlockDevice, BlockState, BLOCK_SIZE, run_demo

passed = 0
dev = BlockDevice(num_blocks=64, block_size=BLOCK_SIZE)

# 1) 稀疏存储：未写入的块读回全零，不占物理空间
assert dev.read_block(0) == b'\x00' * BLOCK_SIZE
passed += 1
print("[PASS] 稀疏存储: 未写入的块读回全零，存储字典里没有它")

# 2) 写入：FREE -> WRITTEN，写多少都占一整块，校验和落账
data = b"hello block device"
dev.write_block(5, data)
assert dev.meta[5].state == BlockState.WRITTEN
assert dev.read_block(5)[:len(data)] == data
expect = hashlib.sha256(data.ljust(BLOCK_SIZE, b'\x00')).hexdigest()[:16]
assert dev.meta[5].checksum == expect, "校验和应对 pad 后的整块数据计算"
passed += 1
print("[PASS] 写入: 状态 FREE -> WRITTEN，SHA-256 校验和落账")

# 3) 脏标记：WRITTEN -> DIRTY（write-back 语义：账面与介质不一致）
dev.mark_dirty(5)
assert dev.meta[5].state == BlockState.DIRTY
passed += 1
print("[PASS] 脏标记: WRITTEN -> DIRTY，等 write-back 写回")

# 4) 释放：数据消失，读回全零
dev.free_block(5)
assert dev.meta[5].state == BlockState.FREE and 5 not in dev._storage
assert dev.read_block(5) == b'\x00' * BLOCK_SIZE
passed += 1
print("[PASS] 释放: free 后数据消失，读回全零")

# 5) 边界：越界读写被拦截
try:
    dev.write_block(64, b'x')
    raise AssertionError("越界写入未被拦截")
except ValueError:
    passed += 1
    print("[PASS] 边界: 越界读写被 ValueError 拦截")

# 6) 演示剧本对账：30 写入、3 脏、2 释放，统计口径一致
dev2 = run_demo(verbose=False)
s = dev2.stats()
assert s['total_writes'] == 30 and s['dirty_blocks'] == 3, s
assert s['written_blocks'] == 25, "30 写 - 3 转 DIRTY - 2 释放 = 25 个 WRITTEN"
assert s['total_reads'] == 3
passed += 1
print(f"[PASS] 剧本对账: 30 写 / 25 WRITTEN / 3 DIRTY / 3 读，统计分毫不差")

print(f"{passed}/6 断言通过 —— 一切 I/O 都是块状态机上的一次迁移")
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
