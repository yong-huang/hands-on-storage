#!/usr/bin/env bash
# index_rebuild.sh —— 实验 14 主演示脚本：索引重建与恢复
#
#   ./index_rebuild.sh apply    演示剧本：写入 -> 崩溃丢索引 -> 全盘重建 -> 对账 -> 恢复
#   ./index_rebuild.sh observe  独立可视化：重建进度曲线 + 索引对账与命中验证
#   ./index_rebuild.sh verify   断言：索引重建 / 恢复命中 / 篡改检出 / 空库重建
#   ./index_rebuild.sh clean    清理运行缓存
#   ./index_rebuild.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：500 笔写入 -> 崩溃清零 -> 全盘重建 364 条指纹 -> 对账 -> 恢复去重"
    "$PY" index_rebuild.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：重建进度/累计指纹曲线 / 索引对账与命中验证"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/rebuild_progress.png 与 output/index_compare.png"
}

do_verify() {
    need_env
    step "verify" "断言：索引是缓存——数据在，指纹就能重新长出来"
    "$PY" - <<'EOF'
from index_rebuild import (BlockStore, IndexRebuilder, DedupWriter,
                           make_dataset, run_demo, sha256_hex)

passed = 0
state = run_demo(verbose=False)

# 1) 重建正确性：重建索引与崩溃前索引逐条相等（指纹->块号一条不差）
assert state.index_after == state.index_before
passed += 1
print(f"[PASS] 逐条对账: 重建索引 {len(state.index_after)} 条与崩溃前完全相等")

# 2) 恢复命中：重建后重放已存块全部命中，全新块照常未命中落盘
assert state.recovery.hits == state.replay_total
assert state.recovery.misses == state.new_total
passed += 1
print(f"[PASS] 恢复命中: 重放 {state.replay_total} 笔全命中，"
      f"新写 {state.new_total} 笔照常落盘")

# 3) 篡改检出：改数据不动校验指纹，重建时被检出并排除出索引
store = BlockStore()
index = {}
writer = DedupWriter(store, index)
for data in make_dataset()[:8]:
    writer.write(data)
victim = 3
store.corrupt(victim)
rebuilder = IndexRebuilder(store)
rebuilt = rebuilder.rebuild()
assert rebuilder.tampered == [victim]
real_fp = None
for fp, bid in index.items():
    if bid == victim:
        real_fp = fp
assert real_fp not in rebuilt, "篡改块的原指纹不该出现在重建索引里"
assert len(rebuilt) == len(index) - 1
passed += 1
print(f"[PASS] 篡改检出: 块 {victim} 数据被改后重建报 1 个篡改块并排除出索引")

# 4) 空存储重建：没有数据就没有索引，重建得空表而不是报错
reb_empty = IndexRebuilder(BlockStore())
result = reb_empty.rebuild()
assert result == {} and reb_empty.progress == []
passed += 1
print("[PASS] 空库重建: 空存储扫描 0 块，得空索引，不报错")

# 5) 进度记账：每扫一块记一笔采样，最终 indexed+篡改 == 磁盘块数
reb = IndexRebuilder(state.store)
reb.rebuild()
assert len(reb.progress) == len(state.store)
last = reb.progress[-1]
assert last[1] + len(reb.tampered) == len(state.store)  # (扫描,入索引,篡改,μs)
passed += 1
print(f"[PASS] 进度记账: {len(reb.progress)} 笔采样，"
      f"末点 indexed={last[1]} 与磁盘 {len(state.store)} 块对得上")

print(f"{passed}/5 断言通过 —— 磁盘数据自证：索引只是缓存，扫描全盘即可重生")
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
