#!/usr/bin/env bash
# io_bench.sh —— 实验 30 主演示脚本：磁盘 I/O 基准矩阵
#
#   ./io_bench.sh apply    顺序/随机 x 4KB/64KB/1MB 全矩阵实测
#   ./io_bench.sh observe  出图：IOPS/吞吐矩阵
#   ./io_bench.sh verify   断言：数据完整性 / 矩阵完备 / 指标自洽
#   ./io_bench.sh clean    清理运行缓存
#   ./io_bench.sh all      依次执行以上全部（默认）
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
    step "apply" "6 组实测（性能 3 秒/组，数字看比例）"
    MPLBACKEND=Agg "$PY" io_bench.py
}

do_observe() {
    need_env
    step "observe" "出图：IOPS/吞吐矩阵"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_iobench.png"
}

do_verify() {
    need_env
    step "verify" "断言：基准的正确性（性能不入断言）"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import os, random, tempfile
from io_bench import bench_read, make_file, BLOCKS

passed = 0
random.seed(42)
fd, path = tempfile.mkstemp(prefix="io_v_", suffix=".bin")
os.close(fd)
try:
    make_file(path)

    # 1) 矩阵完备：六组配置全部产出四个指标
    for rnd in (False, True):
        for blk in BLOCKS:
            r = bench_read(path, blk, rnd, seconds=0.6)
            assert all(r[k] > 0 for k in ("iops", "mbps", "avg_ms", "p99_ms"))
    passed += 1
    print("[PASS] 矩阵完备: 6 组配置全部产出 IOPS/吞吐/avg/P99")

    # 2) 指标自洽：P99 >= avg（延迟分布的数学性质）
    r = bench_read(path, 4096, random_io=True, seconds=0.8)
    assert r["p99_ms"] >= r["avg_ms"]
    passed += 1
    print(f"[PASS] 指标自洽: P99({r['p99_ms']:.2f}ms) >= avg({r['avg_ms']:.2f}ms)")

    # 3) 读取内容正确：随机偏移读与文件内容逐字节一致
    data = open(path, "rb").read()
    with open(path, "rb", buffering=0) as f:
        for off in (0, 12345, os.path.getsize(path) - 4096):
            f.seek(off)
            assert f.read(4096) == data[off:off + 4096]
    passed += 1
    print("[PASS] 读取正确: 三个偏移的读回与文件内容逐字节一致")

    # 4) 大块的吞吐应不低于小块（带宽模型的单调性，页缓存下成立）
    seq_small = bench_read(path, BLOCKS[0], False, seconds=0.8)
    seq_big = bench_read(path, BLOCKS[-1], False, seconds=0.8)
    assert seq_big["mbps"] >= seq_small["mbps"] * 0.9
    passed += 1
    print(f"[PASS] 带宽单调: 顺序 1MB 吞吐 {seq_big['mbps']:.0f} >= "
          f"4KB 吞吐 {seq_small['mbps']:.0f}（比例≈1，即页缓存上限）")

    print(f"{passed}/4 断言通过 —— 基准测的是机器，断言保的是基准本身")
finally:
    os.unlink(path)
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
