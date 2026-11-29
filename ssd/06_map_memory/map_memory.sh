#!/usr/bin/env bash
# map_memory.sh —— 实验 06 主演示脚本：映射表内存账本
#
#   ./map_memory.sh apply    演示剧本：内存阶梯 -> 热冷命中 -> 均匀诚实报告 -> 结论
#   ./map_memory.sh observe  独立可视化：内存阶梯 + 命中率对比
#   ./map_memory.sh verify   断言：公式 / 阶梯 / 命中率 / 均匀无解 / LRU 淘汰 / 剧本对账
#   ./map_memory.sh clean    清理运行缓存
#   ./map_memory.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：内存阶梯 -> 热冷命中 -> 均匀诚实报告 -> 结论"
    "$PY" map_memory.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：内存阶梯 / 命中率对比"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/map_memory.png"
}

do_verify() {
    need_env
    step "verify" "断言：公式、阶梯、命中率、均匀无解、LRU 淘汰——内存账本分毫不差"
    "$PY" - <<'EOF'
from collections import OrderedDict
from map_memory import (map_dram_bytes, capacity_ladder, MapCache,
                        run_hot_cold, run_uniform, run_demo,
                        PAGE_BYTES, ENTRY_BYTES, NUM_LBA, HOT_LBA,
                        CACHE_ENTRIES)

passed = 0

# 1) 公式断言：1TB（十进制）→ 容量//页大小×4B = 976,562,500 B，恰在 1GB 量级
dram = map_dram_bytes(10**12)
assert dram == 10**12 // PAGE_BYTES * ENTRY_BYTES == 976_562_500
assert 0.9e9 <= dram <= 1.05e9
passed += 1
print(f"[PASS] 公式断言: 1TB → {dram:,} B ≈ 1GB 量级（容量//4096×4 逐位对齐）")

# 2) 阶梯断言：128GB → 125,000,000 B；1TB → 976,562,500 B；阶梯单调递增
rows = capacity_ladder()
assert rows[1][1] == 128 * 10**9 // PAGE_BYTES * ENTRY_BYTES == 125_000_000
assert rows[-1][1] == 976_562_500
assert all(rows[i][1] < rows[i + 1][1] for i in range(len(rows) - 1))
passed += 1
print(f"[PASS] 阶梯断言: 128GB → {rows[1][1]:,} B，1TB → {rows[-1][1]:,} B；"
      "五档容量内存严格单调递增")

# 3) 命中率断言：热冷负载（92% 访问集中 200 个热 LBA）命中率 ≥ 90%
hot = run_hot_cold()
assert hot.hit_rate() >= 0.90, hot.hit_rate()
passed += 1
print(f"[PASS] 命中率: 热冷负载命中率 {hot.hit_rate():.1%}（≥ 90%，"
      f"命中 {hot.hits:,} / 未命中 {hot.misses:,}）")

# 4) 均匀无解断言：均匀负载命中率退化到理论随机值附近（< 5%）
uni = run_uniform()
assert uni.hit_rate() < 0.05, uni.hit_rate()
passed += 1
print(f"[PASS] 均匀无解: 均匀负载命中率 {uni.hit_rate():.1%}（< 5%，≈ 缓存÷全表）")

# 5) LRU 断言：容量 4 的缓存，访问第 5 项挤掉最老的 1；再访问 1 未命中重调、挤掉 2
cache = MapCache({k: f"v{k}" for k in range(10)}, cache_entries=4)
for k in (1, 2, 3, 4):
    cache.get(k)                       # 缓存 {1,2,3,4}，已满
assert set(cache.cache.keys()) == {1, 2, 3, 4}
cache.get(5)                           # 淘汰最久未用的 1，缓存变 {2,3,4,5}
assert set(cache.cache.keys()) == {2, 3, 4, 5}
misses_before = cache.misses
cache.get(1)                           # 1 已被淘汰：这次必然未命中并重新调入
assert cache.misses == misses_before + 1
assert cache.cache.get(1) == "v1" and 2 not in cache.cache
passed += 1
print("[PASS] LRU 淘汰: 缓满后新项挤掉最久未用项；被挤出的项再访问未命中一次、"
      "重调时又挤掉新的最久未用项")

# 6) 剧本对账：演示返回的命中率与独立测量一致（同 seed 同口径）
demo = run_demo(verbose=False)
hot2 = run_hot_cold()
uni2 = run_uniform()
assert abs(demo["hot_rate"] - hot2.hit_rate()) < 1e-9
assert abs(demo["uniform_rate"] - uni2.hit_rate()) < 1e-9
passed += 1
print(f"[PASS] 剧本对账: 演示命中率（热 {demo['hot_rate']:.1%} / 均匀 "
      f"{demo['uniform_rate']:.1%}）与独立测量完全一致")

print(f"{passed}/6 断言通过 —— 页级映射的 DRAM 账单与按需缓存的边界，全部可复现")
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
