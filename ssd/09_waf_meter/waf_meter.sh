#!/usr/bin/env bash
# waf_meter.sh —— 实验 09 主演示脚本：写放大 WAF 计量
#
#   ./waf_meter.sh apply    演示剧本：随机写 WAF -> 顺序写 WAF -> 计量守恒 -> 结论
#   ./waf_meter.sh observe  独立可视化：WAF 累计曲线 + 编程量分解
#   ./waf_meter.sh verify   断言：随机 WAF>2 / 顺序 WAF≤1.2 / 计量守恒 / 生命周期账 / 对账
#   ./waf_meter.sh clean    清理运行缓存
#   ./waf_meter.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：随机写 WAF -> 顺序写 WAF -> 计量守恒 -> 结论"
    "$PY" waf_meter.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：WAF 累计曲线 / 编程量分解"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/waf_meter.png"
}

do_verify() {
    need_env
    step "verify" "断言：随机 WAF>2、顺序 WAF≤1.2、计量守恒、生命周期账——WAF 分毫不差"
    "$PY" - <<'EOF'
from waf_meter import (WafFtl, NandCore, run_random, run_sequential, run_demo,
                       PAGES_PER_BLOCK, RAND_BLOCKS, SEQ_BLOCKS,
                       NUM_LBA, NUM_WRITES)

passed = 0

# 1) 随机写断言：稳态随机写 WAF > 2 且数据完整
ftl_r, expected = run_random()
waf_r = ftl_r.waf()
ok_r = sum(ftl_r.read(l).startswith(expected[l]) for l in expected)
assert waf_r > 2 and ok_r == len(expected) == NUM_LBA and ftl_r.gc_events > 0
passed += 1
print(f"[PASS] 随机写: WAF = {waf_r:.2f}（> 2），GC {ftl_r.gc_events} 次介入，"
      f"{ok_r}/{NUM_LBA} 个 LBA 数据完整")

# 2) 顺序写断言：纯追加负载 GC 零触发，WAF 恰为 1
ftl_s = run_sequential()
waf_s = ftl_s.waf()
assert waf_s <= 1.2 and ftl_s.gc_events == 0
assert abs(waf_s - 1.0) < 1e-9
passed += 1
print(f"[PASS] 顺序写: GC 零触发，WAF = {waf_s:.2f}（≤ 1.2，恰为理想值 1.0）")

# 3) 计量守恒断言：WAF 可由两本生命周期账精确重算
s = ftl_r.stats() if hasattr(ftl_r, "stats") else None
host, gc = ftl_r.host_pages, ftl_r.gc_pages
assert ftl_r.waf() == (host + gc) / host
assert host == NUM_WRITES and gc > 0
passed += 1
print(f"[PASS] 计量守恒: WAF = ({host} + {gc}) ÷ {host} 精确重算一致，无估算成分")

# 4) 生命周期账断言：编程总数 = 主机写 + GC 搬移，与介质擦除历史对账
lifetime = host + gc
physical_now = len(ftl_r.nand._pages)
erased = ftl_r.nand.erase_count * PAGES_PER_BLOCK
assert lifetime - erased == physical_now
assert physical_now == len(ftl_r.map) + len(ftl_r.invalid)
passed += 1
print(f"[PASS] 生命周期账: 编程 {lifetime} − 擦除 {erased} = 当前物理 {physical_now}；"
      f"物理 = 有效 {len(ftl_r.map)} + 无效 {len(ftl_r.invalid)}")

# 5) 顺序写芯片断言：容量 3072 页 > 3000 次写，零复用零擦除
assert SEQ_BLOCKS * PAGES_PER_BLOCK > NUM_WRITES
assert ftl_s.nand.erase_count == 0
passed += 1
print(f"[PASS] 顺序写芯片: 容量 {SEQ_BLOCKS * PAGES_PER_BLOCK} 页 > 写入 {NUM_WRITES} 次，"
      "零擦除零 GC——追加型负载的 WAF 天然为 1")

# 6) 剧本对账：演示返回的 WAF 与独立测量一致
demo = run_demo(verbose=False)
assert abs(demo["random_waf"] - waf_r) < 1e-9
assert abs(demo["seq_waf"] - waf_s) < 1e-9
assert demo["random_ok"] == NUM_LBA
passed += 1
print(f"[PASS] 剧本对账: 随机 WAF {demo['random_waf']:.2f} / 顺序 WAF "
      f"{demo['seq_waf']:.2f}，与独立测量完全一致")

print(f"{passed}/6 断言通过 —— WAF 不是盘的属性，是'盘 × 负载'的属性")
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
