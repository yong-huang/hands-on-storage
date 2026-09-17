#!/usr/bin/env bash
# dashboard.sh —— 实验 27 主演示脚本：监控仪表板
#
#   ./dashboard.sh apply    四类指标的模拟与核心结论
#   ./dashboard.sh observe  出图：四联屏仪表板
#   ./dashboard.sh verify   断言：状态升级 / 容量预警 / P99 长尾 / 故障效应
#   ./dashboard.sh clean    清理运行缓存
#   ./dashboard.sh all      依次执行以上全部（默认）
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
    step "apply" "8 节点 / 60 拍模拟（node-5 注入故障）"
    MPLBACKEND=Agg "$PY" dashboard.py
}

do_observe() {
    need_env
    step "observe" "出图：四联屏"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_dashboard.png"
}

do_verify() {
    need_env
    step "verify" "断言：监控的核心语义"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from dashboard import ClusterSim, dashboard, percentile

passed = 0
sim = ClusterSim().run()
d = dashboard(sim)

# 1) 状态升级链：ok -> suspect -> down（在第 30/38 拍）
s5 = sim.node_status["node-5"]
assert s5[29] == 0 and s5[30] == 1 and s5[38] == 2
assert sim.node_status["node-0"][-1] == 0
passed += 1
print("[PASS] 状态升级: node-5 在 30 拍转可疑、38 拍转离线，其余在线")

# 2) 容量预警：node-3 超过 90% 阈值被点名
assert "node-3" in d["full_nodes"]
passed += 1
print(f"[PASS] 容量预警: node-3 利用率 {sim.usage['node-3']:.0%} 被点名")

# 3) 故障影响吞吐：故障前后相邻拍对比（抵消增长趋势后仍明显下跌）
j38, j39 = sim.qps[38], sim.qps[39]
j37, j36 = sim.qps[37], sim.qps[36]
assert (j38 + j39) / 2 < (j36 + j37) / 2 * 0.9
passed += 1
print(f"[PASS] 故障效应: 相邻窗口 QPS {((j36+j37)/2):.0f} -> "
      f"{((j38+j39)/2):.0f}（离线瞬间的下跌清晰可见）")

# 4) 长尾可见：P99 显著大于 P50
assert d["p99_ms"] > d["p50_ms"] * 2
passed += 1
print(f"[PASS] 长尾: P50={d['p50_ms']:.0f}ms 但 P99={d['p99_ms']:.0f}ms"
      f"（{d['p99_over_p50']:.1f}x）——平均值会骗人")

# 5) 百分位函数：P50 <= P90 <= P99 单调
p90 = percentile(sim.latencies, 0.9)
assert d["p50_ms"] <= p90 <= d["p99_ms"]
passed += 1
print("[PASS] 分位单调: P50 <= P90 <= P99")

print(f"{passed}/5 断言通过 —— 四联屏读完，集群的故事讲完")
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
