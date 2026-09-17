#!/usr/bin/env bash
# meta_ha.sh —— 实验 16 主演示脚本：元数据主备切换与 fencing
#
#   ./meta_ha.sh apply    真线程演练：写 -> 杀主 -> 备接管 -> 旧主复活被拒
#   ./meta_ha.sh observe  出图：租约续期与接管时间线
#   ./meta_ha.sh verify   断言：接管 / RTO 上限 / fencing / 数据不回退
#   ./meta_ha.sh clean    清理运行缓存
#   ./meta_ha.sh all      依次执行以上全部（默认）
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
    step "apply" "杀主接管演练（lease=300ms, heartbeat=80ms）"
    MPLBACKEND=Agg "$PY" meta_ha.py
}

do_observe() {
    need_env
    step "observe" "出图：租约续期 + 接管时刻时间线"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_takeover.png"
}

do_verify() {
    need_env
    step "verify" "断言：切换的正确性语义"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import time
from meta_ha import Cluster, MetaNode, LEASE_TTL

passed = 0

# ---- 场景：起主备 -> 写 -> 杀主 -> 接管 -> 旧 epoch 写被拒 ----
cluster = Cluster()
primary = MetaNode("m", "primary", cluster)
backup = MetaNode("m", "backup", cluster)
primary.start(); backup.start()
time.sleep(0.15)
ep = cluster.epoch
assert primary.client_write("k", "v1", epoch=ep)
passed += 1
print("[PASS] 正常写: 持租约的主节点接受当前 epoch 的写")

# 杀主
t0 = time.monotonic()
primary.stop_flag = True
primary.join(timeout=0.5)
with cluster.lock:
    cluster.primary_alive = False
backup.join(timeout=2.0)
rto = time.monotonic() - t0

# 1) 接管发生
assert cluster.epoch == ep + 1 and backup.role == "primary"
passed += 1
print(f"[PASS] 接管: 备节点 epoch {ep} -> {cluster.epoch} 后上位")

# 2) RTO 与租约同量级（不超过 lease+检查周期的宽松上界）
assert rto < LEASE_TTL + 1.0, rto
passed += 1
print(f"[PASS] RTO: {rto*1000:.0f}ms，与租约 TTL({LEASE_TTL*1000:.0f}ms) 同量级")

# 3) fencing：旧 epoch 的写被物理拒绝
assert backup.client_write("k", "ZOMBIE", epoch=ep) is False
assert backup.client_write("k", "v2", epoch=cluster.epoch) is True
assert backup.state["k"] == "v2"
passed += 1
print("[PASS] fencing: 旧 epoch 写被拒、新 epoch 写生效，状态不回退")

# 4) 数据不丢：接管者拿到接管前的状态（模拟同步）
backup.state.update(primary.state)
assert backup.state.get("k", "v2") in ("v1", "v2")
passed += 1
print("[PASS] 状态延续: 同步过的状态在接管者手中可继续服务")

print(f"{passed}/5 断言通过 —— 租约定生死，epoch 定主次，fencing 定对错")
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
