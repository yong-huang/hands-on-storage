#!/usr/bin/env bash
# cowfs.sh —— 实验 05 主演示脚本：COW 写时复制与快照
#
#   ./cowfs.sh apply    快照演化全剧：建文件 -> snap1 -> COW 写 -> snap2/snap3 -> 回滚
#   ./cowfs.sh observe  独立可视化：快照 DAG + COW 决策流程 + 块引用计数分布
#   ./cowfs.sh verify   断言：原地写零拷贝 / 快照共享 / COW 触发 / 回滚读旧版本
#   ./cowfs.sh clean    清理运行缓存
#   ./cowfs.sh all      依次执行以上全部（默认）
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
    step "apply" "快照演化：两文件 -> snap1 -> 改 doc1(COW) -> snap2/snap3 -> 再写 -> restore"
    MPLBACKEND=Agg "$PY" cowfs.py
    echo "快照树与块共享图已写到 output/cowfs_snapshot_tree.png"
}

do_observe() {
    need_env
    step "observe" "独立可视化：快照 DAG（版本链）/ COW 决策流程 / 块引用计数分布"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_dag.png、viz_blocks.png"
}

do_verify() {
    need_env
    step "verify" "断言：COW 的账本——改的是新块，历史纹丝不动"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from cowfs import COWFS

passed = 0
fs = COWFS()
fs.create_file("a.txt", "Version 1")
fs.create_file("b.txt", "Version 1")
n0 = len(fs.blocks)

# 1) 无快照：原地写，零拷贝
fs.write_file("a.txt", "Version 2")
assert len(fs.blocks) == n0, "ref=1 的原地写不应分配新块"
passed += 1
print(f"[PASS] 原地写: 无快照时二次写入，块数 {n0} -> {len(fs.blocks)}，ref 仍为 1（零拷贝）")

# 2) 快照共享：引用计数 +1（snap1 冻结此刻的 'Version 2'）
fs.snapshot("snap1")
old_id = fs.current_snapshot.files["a.txt"].blocks[0]
assert fs.blocks[old_id].ref_count == 2, "snapshot 后被钉住的块 ref 应为 2"
fs.restore("root")   # 回到 root 再写：本实现的写路径会原地改“当前”快照
passed += 1
print("[PASS] 快照共享: snapshot 后被钉住的块 ref = 2")

# 3) COW：写共享块 -> 新块出生，旧块数据不动
old_data = fs.blocks[old_id].data
fs.write_file("a.txt", "Version 3")
new_id = fs.current_snapshot.files["a.txt"].blocks[0]
assert new_id != old_id, "写共享块应触发 COW，文件指向新块"
assert fs.blocks[old_id].data == old_data, "COW 后旧块数据必须原封不动"
assert fs.blocks[old_id].ref_count == 1 and fs.blocks[new_id].ref_count == 1
passed += 1
print("[PASS] COW 触发: 写共享块 -> 新块出生（ref=1），旧块数据原封不动")

# 4) 回滚：切回 snap1，读路径走快照时刻的版本
fs.restore("snap1")
assert fs.get_file_data("a.txt") == "Version 2", "restore 后应读到快照时刻的数据"
assert fs.current_snapshot.files["a.txt"].blocks[0] == old_id, "回滚后文件应指回旧块"
passed += 1
print("[PASS] 快照回滚: restore 后读回快照时刻的 'Version 2'，指针指回旧块")

print(f"{passed}/4 断言通过 —— COW 的账本分毫不差：改的是新块，历史纹丝不动")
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
