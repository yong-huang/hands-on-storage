#!/usr/bin/env bash
# dedup_write.sh —— 实验 13 主演示脚本：去重写入路径
#
#   ./dedup_write.sh apply    演示剧本：三种重复率数据集写入 -> 命中率与空间节省对比
#   ./dedup_write.sh observe  独立可视化：写路径决策示意 + 命中率/节省柱状
#   ./dedup_write.sh verify   断言：全重只存 1 块 / 命中率吻合 / 命中 ref>1 / 读回无损
#   ./dedup_write.sh clean    清理运行缓存
#   ./dedup_write.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：低/中/高三档重复率写入 -> 命中即引用，未命中才落盘"
    "$PY" dedup_write.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：写路径决策条带 / 命中率与空间节省柱状"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/dedup_flow.png 与 output/hit_rate.png"
}

do_verify() {
    need_env
    step "verify" "断言：去重的三条铁律——物理最少、账实吻合、读回无损"
    "$PY" - <<'EOF'
from dedup_write import DedupWriter, make_dataset, run_demo, CHUNK_SIZE

passed = 0

# 1) 全重复数据集：50 笔相同内容，物理只存 1 块，引用计数 50
w = DedupWriter()
w.write((b"identical-4KB-block" * 256)[:CHUNK_SIZE] * 50)
s = w.stats
assert s.logical_chunks == 50 and s.physical_chunks == 1 and s.hits == 49
pba = w.lba_map[0]
assert w.refcount[pba] == 50 and s.space_saving == 0.98
passed += 1
print("[PASS] 全重极限: 50 块相同内容物理只存 1 块（ref=50），空间节省 98%")

# 2) 命中率与数据集重复率吻合：三档实测命中率随目标重复率单调爬升、误差带内
st = run_demo(verbose=False)
rates = [r.stats.hit_rate for r in st.reports]
targets = [r.dup_target for r in st.reports]
assert rates[0] < rates[1] < rates[2], rates
assert abs(rates[0] - targets[0]) < 0.05 and abs(rates[1] - targets[1]) < 0.08 \
    and abs(rates[2] - targets[2]) < 0.05, list(zip(rates, targets))
passed += 1
print(f"[PASS] 命中率吻合: 实测 {rates[0]:.1%} / {rates[1]:.1%} / {rates[2]:.1%}"
      f" 对目标 5% / 50% / 90%，单调且在误差带内")

# 3) 命中块引用计数 >1：所有命中的逻辑块都指向 ref>=2 的物理块
w = DedupWriter()
data = make_dataset("mid", 200, 0.50, seed=142)
w.write(data)
for lba, d in enumerate(w.decisions):
    if d == 1:
        assert w.refcount[w.lba_map[lba]] >= 2, lba
assert all(r >= 1 for r in w.refcount.values())
passed += 1
print("[PASS] 命中即共享: 每个命中块指向的 PBA 引用计数 >= 2，账本无悬空")

# 4) 读回无损：三档数据集逐块读回，与原始数据（含末块补零）完全一致
for i, (name, n, rate) in enumerate([("low", 180, 0.05), ("mid", 200, 0.50),
                                     ("high", 220, 0.90)]):
    raw = make_dataset(name, n, rate, seed=42 + i * 100)
    chunks = [raw[o:o + CHUNK_SIZE].ljust(CHUNK_SIZE, b"\x00")
              for o in range(0, len(raw), CHUNK_SIZE)]
    ww = DedupWriter()
    ww.write(raw)
    assert len(ww.lba_map) == len(chunks) == n
    assert all(ww.read(lba) == chunks[lba] for lba in range(n)), name
passed += 1
print("[PASS] 读回无损: 600 个逻辑块逐块读回与原始数据一致——去重不改内容")

# 5) 决策流水对账：decisions 与统计严丝合缝，命中+未命中 = 逻辑块数
for r in st.reports:
    assert len(r.decisions) == r.stats.logical_chunks
    assert sum(r.decisions) == r.stats.hits
    assert r.stats.hits + r.stats.misses == r.stats.logical_chunks
    assert r.stats.physical_chunks == r.stats.misses
total_l = sum(x.stats.logical_chunks for x in st.reports)
total_p = sum(x.stats.physical_chunks for x in st.reports)
assert (total_l, total_p) == (600, 292)
passed += 1
print(f"[PASS] 流水对账: 逐块决策与统计一致，三集合计 600 块 -> 292 块（省 51.3%）")

print(f"{passed}/5 断言通过 —— 去重写入：命中即引用、未命中才落盘、读回分毫不差")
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
