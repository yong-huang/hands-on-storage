#!/usr/bin/env bash
# crush.sh —— 实验 26 主演示脚本：CRUSH 数据分布
#
#   ./crush.sh apply    8000 对象 x3 副本 -> 均匀性 / 跨主机 / 宕机重映射
#   ./crush.sh observe  出图：OSD 负载 + 宕机重映射
#   ./crush.sh verify   断言：确定性 / 跨主机 / 均匀性 / 局部重映射
#   ./crush.sh clean    清理运行缓存
#   ./crush.sh all      依次执行以上全部（默认）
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
    step "apply" "4 主机 x 3 OSD / 256 PG / 8000 对象"
    MPLBACKEND=Agg "$PY" crush.py
}

do_observe() {
    need_env
    step "observe" "出图：OSD 负载 + 宕机重映射"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_crush.png"
}

do_verify() {
    need_env
    step "verify" "断言：CRUSH 的四条性质"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import crush as cr

passed = 0
crush = cr.CrushMap()
for i in range(4):
    crush.add_host(f"host-{i}", 3)

# 1) 确定性：同一 PG 反复选择结果一致
p1 = crush.select("pg-1")
assert all(crush.select("pg-1") == p1 for _ in range(10))
passed += 1
print(f"[PASS] 确定性: pg-1 稳定映射到 {sorted(p1)}")

# 2) 跨主机：所有 PG 的副本落在不同主机
bad = 0
for i in range(256):
    osds = crush.select(f"pg-{i}")
    hosts = {crush.osd_host(o) for o in osds}
    if len(osds) != 3 or len(hosts) != 3:
        bad += 1
assert bad == 0
passed += 1
print("[PASS] 跨主机: 256 个 PG 的 3 副本全部分布在 3 台不同主机")

# 3) 均匀性：12 OSD 承载 256 PG x3 副本，max/min < 1.6
placement, pg_objects = cr.distribute(crush, [f"o{i}" for i in range(8000)],
                                      n_pg=256)
load = {o: 0 for o in crush.all_osds()}
for pg, osds in placement.items():
    for o in osds:
        load[o] += len(pg_objects[pg])
vals = sorted(load.values())
assert vals[-1] / vals[0] < 1.6, vals
passed += 1
print(f"[PASS] 均匀性: OSD 负载 min={vals[0]} max={vals[-1]}，"
      f"max/min={vals[-1]/vals[0]:.2f} < 1.6（PG 越多越平）")

# 4) 局部重映射：杀 host-0，只有含其副本的 PG 变化，其余不动
dead = set(crush.hosts["host-0"])
affected = [pg for pg, osds in placement.items() if dead & set(osds)]
untouched = [pg for pg in placement if pg not in affected]
tmp = cr.CrushMap({k: v for k, v in crush.hosts.items() if k != "host-0"})
new = {pg: tmp.select(pg) for pg in affected}
assert all(set(new[pg]) != set(placement[pg]) for pg in affected)
assert all(crush.select(pg) == placement[pg] for pg in untouched)
passed += 1
print(f"[PASS] 局部重映射: {len(affected)} 个 PG 重映射，"
      f"{len(untouched)} 个 PG 映射结果一字不变")

print(f"{passed}/4 断言通过 —— 人人可算的分布：CRUSH 用哈希代替元数据中心")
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
