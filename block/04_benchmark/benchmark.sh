#!/usr/bin/env bash
# benchmark.sh —— 实验 04 主演示脚本：FIO 风格基准测试
#
#   ./benchmark.sh apply    跑满负载矩阵：2 块大小 × 4 模式 × 5 队列深度
#   ./benchmark.sh observe  独立可视化：IOPS vs QD 曲线 + 延迟分布直方图
#   ./benchmark.sh verify   断言：随机慢于顺序 / QD 线性区 / 并行瓶颈 / p99>p50
#   ./benchmark.sh clean    清理运行缓存
#   ./benchmark.sh all      依次执行以上全部（默认）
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
    step "apply" "负载矩阵：顺序/随机 × 读/写 × 4K/64K × QD 1..16，打印 IOPS 与延迟报告"
    "$PY" benchmark.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：IOPS vs 队列深度（瓶颈线）/ 延迟分布直方图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/iops_qd.png、latency_hist.png"
}

do_verify() {
    need_env
    step "verify" "断言：设备模型的三条铁律——随机罚、线性区、并行天花板"
    "$PY" - <<'EOF'
from benchmark import BLOCK_SIZES, BenchDevice, Benchmark, run_all

passed = 0

# 1) 随机访问慢于顺序：同参数下寻道惩罚 ×3 直接写进 IOPS
b = run_all()
def iops_of(mode, rw, bs, qd):
    return next(r["iops"] for r in b.results
                if r["mode"] == mode and r["rw"] == rw
                and r["block_size"] == bs and r["qd"] == qd)
for rw in ("read", "write"):
    assert iops_of("rand", rw, 4096, 4) < iops_of("seq", rw, 4096, 4)
passed += 1
print("[PASS] 随机惩罚: rand-read/rand-write 的 IOPS 均低于 seq 同参数（寻道 ×3）")

# 2) 线性区：QD 1->4（≤并行度）IOPS 单调上升
dev = BenchDevice(parallel_units=4)
bench = Benchmark(dev)
growth = []
for qd in (1, 2, 4):
    growth.append(bench.run("seq", "read", 4096, qd)["iops"])
assert growth[0] < growth[1] < growth[2], growth
passed += 1
print(f"[PASS] 线性区: QD 1->2->4 IOPS 单调上升 "
      f"({growth[0]:.0f} -> {growth[1]:.0f} -> {growth[2]:.0f})")

# 3) 并行天花板：QD=16 与 QD=8 同为 min(QD,4)=4 路并行，IOPS 不再翻倍
iops8 = bench.run("seq", "read", 4096, 8)["iops"]
iops16 = bench.run("seq", "read", 4096, 16)["iops"]
assert iops16 < iops8 * 1.3, (iops8, iops16)
passed += 1
print(f"[PASS] 并行瓶颈: QD 8->16 IOPS 仅 {iops16 / iops8:.2f}x"
      f"（远低于线性翻倍）——并行度钉在 4")

# 4) 尾部延迟：p99 > p50（右偏分布，平均掩盖长尾）
r = bench.run("rand", "write", 4096, 4)
assert r["lat_p99"] > r["lat_p50"]
passed += 1
print(f"[PASS] 长尾: rand-write p99 {r['lat_p99']:.3f}ms > p50 {r['lat_p50']:.3f}ms")

# 5) 口径自洽：吞吐 = IOPS × 块大小（MiB 换算）
expect = r["iops"] * 4096 / (1024 * 1024)
assert abs(r["throughput_mib"] - expect) < 1e-9
passed += 1
print(f"[PASS] 口径换算: IOPS×4KB = {expect:.2f} MiB/s，与报告一致")

print(f"{passed}/5 断言通过 —— IOPS 的三条铁律：随机罚、线性区、并行天花板")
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
