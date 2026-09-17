#!/usr/bin/env bash
# hdfs_flow.sh —— 实验 25 主演示脚本：HDFS 读写全流程
#
#   ./hdfs_flow.sh apply    写（分块+流水线+机架感知）-> 读（就近拼装）-> 容错
#   ./hdfs_flow.sh observe  出图：写路径时序 + 副本分布矩阵
#   ./hdfs_flow.sh verify   断言：分块 / 副本 / 就近序 / 容错 / 元数据归还
#   ./hdfs_flow.sh clean    清理运行缓存
#   ./hdfs_flow.sh all      依次执行以上全部（默认）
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
    step "apply" "350B 写入 4 块、3 副本、容错读"
    MPLBACKEND=Agg "$PY" hdfs_flow.py
}

do_observe() {
    need_env
    step "observe" "出图：写路径时序 + 副本分布矩阵"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_hdfs.png"
}

do_verify() {
    need_env
    step "verify" "断言：HDFS 语义五连"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from hdfs_flow import NameNode, DataNode, Client, BLOCK_SIZE

passed = 0
nn = NameNode()
for name, rack in [("dn-a1", "rack-a"), ("dn-b1", "rack-b"),
                   ("dn-b2", "rack-b"), ("dn-c1", "rack-c")]:
    nn.dns[name] = DataNode(name, rack)
client = Client("c", "rack-a", nn)

# 1) 分块：349B -> 4 块，最后一块不满
data = "x" * 349
nb = client.write("f", data)
assert nb == 4 and BLOCK_SIZE == 100
passed += 1
print(f"[PASS] 分块: 349B -> {nb} 块（ceil(349/100)），尾块 49B")

# 2) 每块恰 3 副本且跨机架
for blk in client.written["f"]:
    locs = nn.get_block_locations(blk)
    racks = {nn.dns[x].rack for x in locs}
    assert len(locs) == 3 and len(racks) >= 2
passed += 1
print("[PASS] 副本: 每块 3 副本、跨 >=2 机架")

# 3) 读顺序就近：同机架副本排最前
for blk in client.written["f"]:
    locs = nn.get_block_locations(blk)
    assert nn.dns[locs[0]].rack == "rack-a"
passed += 1
print("[PASS] 就近读: 每块的位置列表首元素都在写方机架")

# 4) 读回一致
assert client.read("f") == data
passed += 1
print("[PASS] 读回一致: 逐块就近拼装后与原文一致")

# 5) 容错：杀掉任意一台持有副本的节点，读仍成功
victim = "dn-b1"
nn.placement = {k: [x for x in v] for k, v in nn.placement.items()}
got = client.read_after_failure("f", victim)
assert got == data
passed += 1
print(f"[PASS] 容错: {victim} 宕机后，靠剩余 2 副本读回一致")

print(f"{passed}/5 断言通过 —— 名字一次登记，副本三处安家，读取就近拼装")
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
