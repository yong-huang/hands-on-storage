#!/usr/bin/env bash
# rw_pipeline.sh —— 实验 17 主演示脚本：流水线写与最近副本读
#
#   ./rw_pipeline.sh apply    三种写模式对照 + 读路径距离对比
#   ./rw_pipeline.sh observe  出图：流水线 Gantt + 写模式对比
#   ./rw_pipeline.sh verify   断言：流水线时延构成 / 星型对比 / 读局部性
#   ./rw_pipeline.sh clean    清理运行缓存
#   ./rw_pipeline.sh all      依次执行以上全部（默认）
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
    step "apply" "拓扑 client@rack-a + 三 DataNode 的写读对照"
    MPLBACKEND=Agg "$PY" rw_pipeline.py
}

do_observe() {
    need_env
    step "observe" "出图：流水线 Gantt + 写模式柱状对比"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_pipeline.png"
}

do_verify() {
    need_env
    step "verify" "断言：流水线的时延构成与读局部性"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from rw_pipeline import (DataNode, pipeline_write, star_serial,
                         star_parallel, read)

passed = 0
dns = [DataNode("dn-a1", "rack-a", link=54.0),
       DataNode("dn-b1", "rack-b", link=30.0),
       DataNode("dn-c1", "rack-c", link=30.0)]

# 1) 流水线时延 = 上行 1 遍 + 内部链路逐跳（64/12 + 64/30 + 64/30）
from rw_pipeline import CLIENT_UPLINK, transfer_mb_time
pw = pipeline_write(dns, 64)
expect = (transfer_mb_time(64, CLIENT_UPLINK)
          + transfer_mb_time(64, 30.0) + transfer_mb_time(64, 30.0))
assert abs(pw["time"] - expect) < 1e-9
assert pw["acks"] == ["dn-a1", "dn-b1", "dn-c1"]
passed += 1
print(f"[PASS] 流水线时延: 上行 1 遍 + 两跳内部链路 = {pw['time']:.2f}s")

# 2) 星型 = 上行跑 3 遍数据，明显更慢
sw = star_serial(dns, 64)
sp = star_parallel(dns, 64)
assert sw["time"] > pw["time"] and sp["time"] > pw["time"]
passed += 1
print(f"[PASS] 星型对比: 串行 {sw['time']:.2f}s / 并发 {sp['time']:.2f}s "
      f"vs 流水线 {pw['time']:.2f}s（上行只跑 1 遍数据的红利）")

# 3) 加速比 >= 1.5x
speed = sw["time"] / pw["time"]
assert speed >= 1.5
passed += 1
print(f"[PASS] 加速比: {speed:.2f}x >= 1.5x")

# 4) 读局部性：同机架副本的读时间只有最远副本的 40%
rd = read(dns[0], dns[2])
assert 64 / rd["nearest"][1] < 64 / rd["farthest"][1]
passed += 1
print(f"[PASS] 读局部性: {rd['nearest'][0]} 64MB/{rd['nearest'][1]:.0f}MB/s"
      f"={64/rd['nearest'][1]:.2f}s vs {rd['farthest'][0]} "
      f"{64/rd['farthest'][1]:.2f}s")

print(f"{passed}/4 断言通过 —— 写重叠等待，读就近取数")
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
