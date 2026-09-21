#!/usr/bin/env bash
# block_mapping.sh —— 实验 03 主演示脚本：LBA -> PBA 块映射表
#
#   ./block_mapping.sh apply    演示剧本：顺序写 -> 热点更新 -> 扩展 -> 删除 -> 复用
#   ./block_mapping.sh observe  独立可视化：状态时间线 + 映射分布 + 迁移轨迹
#   ./block_mapping.sh verify   断言：分配范围 / out-of-place / unmap / 往返 / stale 复用
#   ./block_mapping.sh clean    清理运行缓存
#   ./block_mapping.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：顺序写 -> 热点更新 -> 随机扩展 -> 删除 -> stale 复用 -> 统计"
    "$PY" block_mapping.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：物理块状态时间线 / 映射分布热力图 / PBA 迁移轨迹"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/mapping_heatmap.png 与 output/mapping_trace.png"
}

do_verify() {
    need_env
    step "verify" "断言：上层地址永远不变，物理布局随便搬"
    "$PY" - <<'EOF'
from block_mapping import BlockMapping, run_demo, ST_ACTIVE, ST_STALE

passed = 0
m = run_demo(verbose=False)

# 1) 在看什么：上层拿到的是物理块编号——自动分配必须落在介质范围 [0, 80) 内，
#    越界编号意味着映射表在撒谎。
mapped = {lba: m.get(lba) for lba in range(m.num_lba)
          if m.get(lba) is not None}
assert mapped and all(0 <= p < m.num_pba for p in mapped.values())
passed += 1
print(f"[PASS] 分配范围: 演示剧本的 {len(mapped)} 个映射 PBA 全部落在 [0, {m.num_pba})")

# 2) 在看什么：out-of-place 更新是 FTL 的灵魂——重复 map 同一 LBA，
#    新数据必须落新 PBA，旧 PBA 立刻降级 STALE，get 只指向新块。
m2 = BlockMapping(8, 8)
p1 = m2.map(3)
p2 = m2.map(3)
assert p2 != p1 and m2.get(3) == p2
assert m2.pba_state(p1) == ST_STALE and m2.pba_state(p2) == ST_ACTIVE
passed += 1
print(f"[PASS] out-of-place: 重复 map LBA3 -> 新 PBA {p2} 激活，旧 PBA {p1} 变 STALE")

# 3) 在看什么：删除文件的语义——unmap 后 get 返回 None；flash 不能就地擦，
#    物理块不会凭空消失，只能降级 STALE 等垃圾回收。
p = m2.map(5)
ret = m2.unmap(5)
assert ret == p and m2.get(5) is None and m2.pba_state(p) == ST_STALE
passed += 1
print(f"[PASS] unmap 释放: get 返回 None，PBA {p} 降级为 STALE 等回收")

# 4) 在看什么：查询与解除必须是同一本账——get 此刻返回什么，unmap 就该
#    原样交还什么，再查一次必须为 None。
m3 = BlockMapping(8, 8)
for lba in range(5):
    m3.map(lba)
before = {lba: m3.get(lba) for lba in range(5)}
for lba, pba in before.items():
    assert m3.unmap(lba) == pba and m3.get(lba) is None
passed += 1
print(f"[PASS] 往返一致: {len(before)} 个 LBA 的 get/unmap 返回值逐条相等")

# 5) 在看什么：分配器只在 FREE 耗尽时复用 STALE——用 4 LBA / 4 PBA 的小盘
#    逼到墙角：先写满（FREE=0），unmap 出一个 STALE，再 map 必须原位复用它，
#    否则分配器只能抛 "no free PBA"。
m4 = BlockMapping(4, 4)
for lba in range(4):
    m4.map(lba)
assert len(m4.free) == 0
released = m4.unmap(3)
assert m4.stats()["stale"] == 1
reused = m4.map(3)
assert reused == released and m4.stats()["stale"] == 0
passed += 1
print(f"[PASS] stale 复用: FREE 耗尽后 map 复用 STALE 块 PBA {reused}（模拟垃圾回收）")

print(f"{passed}/5 断言通过 —— 上层地址永远不变，物理布局随便搬")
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
