#!/usr/bin/env bash
# dist_kv.sh —— 实验 23 主演示脚本：真 TCP 三节点分布式 KV
#
#   ./dist_kv.sh apply    一键起 3 节点 + 客户端路由演示（9 键写入读回）
#   ./dist_kv.sh observe  出图：分片分布 + 路由示意
#   ./dist_kv.sh verify   断言：路由确定性 / 数据落点 / 行协议 / 读回一致
#   ./dist_kv.sh clean    清理运行缓存
#   ./dist_kv.sh all      依次执行以上全部（默认）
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
    step "apply" "三节点 KV：真 TCP 端口 + 一致性哈希路由"
    MPLBACKEND=Agg "$PY" dist_kv.py demo
}

do_observe() {
    need_env
    step "observe" "出图：300 键分片分布 + 路由示意"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_distkv.png"
}

do_verify() {
    need_env
    step "verify" "断言：路由 / 落点 / 协议"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import threading
from dist_kv import Client, serve, HOST

ports = {"kv-0": 7311, "kv-1": 7312, "kv-2": 7313}
for name, port in ports.items():
    ev = threading.Event()
    threading.Thread(target=serve, args=(port, name, ev),
                     daemon=True).start()
    ev.wait(timeout=2)

passed = 0
client = Client(ports)

# 1) 路由确定性：同一 key 反复寻址结果一致
owner = client.owner("fixed-key")
assert all(client.owner("fixed-key") == owner for _ in range(10))
passed += 1
print(f"[PASS] 路由确定性: fixed-key 稳定归属 {owner}")

# 2) 数据真实落在 owner 节点（其他节点查无此键）
owner = client.owner("shared-key")            # 按 shared-key 计算归属
client.set("shared-key", "hello")
direct_owner = client.call(owner, "GET shared-key")
others = [n for n in ports if n != owner]
others_miss = [client.call(n, "GET shared-key") for n in others]
assert direct_owner == "VALUE hello" and all(m == "MISS" for m in others_miss)
passed += 1
print(f"[PASS] 数据落点: {owner} 有值，其余节点全部 MISS——真分片")

# 3) 读回一致：50 键随机值
import random
random.seed(42)
for i in range(50):
    k, v = f"r{i}", f"v{random.randrange(10000)}"
    client.set(k, v)
    assert client.get(k) == f"VALUE {v}"
passed += 1
print("[PASS] 读回一致: 50 键经 TCP 写入后逐键读回一致")

# 4) 行协议健壮性：坏命令返回 ERR
assert client.call(list(ports)[0], "FROB x") == "ERR bad command"
passed += 1
print("[PASS] 行协议: 非法命令返回 ERR 而非崩溃")

print(f"{passed}/4 断言通过 —— 哈希决定归属，TCP 负责送达")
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
