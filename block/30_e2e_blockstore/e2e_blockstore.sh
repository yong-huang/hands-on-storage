#!/usr/bin/env bash
# e2e_blockstore.sh —— 实验 30 主演示脚本：端到端块存储 BlockStore
#
#   ./e2e_blockstore.sh apply    演示剧本：混合负载 -> 仪表板 -> 快照/回滚 -> 故障演练
#   ./e2e_blockstore.sh observe  独立可视化：四联仪表板 + 故障演练状态图
#   ./e2e_blockstore.sh verify   断言：全量对账 / 去重 / 零块 / 快照 / 故障 / 指标
#   ./e2e_blockstore.sh clean    清理运行缓存
#   ./e2e_blockstore.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：522 次混合写 -> 双仪表板 -> 快照/回滚 -> fail_node/heal"
    "$PY" e2e_blockstore.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：四联仪表板 / 故障演练状态图（静默重跑剧本）"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/dashboard.png 与 output/failover.png"
}

do_verify() {
    need_env
    step "verify" "断言：整机的账本——对账、去重、零块、快照、容错与指标分毫不差"
    "$PY" - <<'EOF'
import hashlib
from e2e_blockstore import (BlockStore, run_demo, BLOCK_SIZE, ZERO_BLOCK,
                            LBA_SPACE, N_NODES)

passed = 0

# 1) 全量对账：所有写过的 LBA 读回与原始写入逐字节一致（含覆盖写），未写的读全零
bs = BlockStore()
expect = {}
for i in range(20):
    data = f"payload-{i}".encode() + bytes([i]) * (100 + i)
    bs.write(i, data)
    expect[i] = data + b"\x00" * (BLOCK_SIZE - len(data))   # pad 后的账面
for i in range(0, 20, 3):                                   # 覆盖写一半
    data = b"OVERWRITE-" + str(i).encode()
    bs.write(i, data)
    expect[i] = data + b"\x00" * (BLOCK_SIZE - len(data))
for lba in range(LBA_SPACE):
    assert bs.read(lba) == expect.get(lba, ZERO_BLOCK), lba
passed += 1
print("[PASS] 全量对账: 20 个 LBA（含 7 个覆盖写）读回逐字节一致，"
      "未写的 LBA 读全零")

# 2) 重复数据物理只存一份：同一内容写 5 个 LBA，物理块只有 1 个，引用记 5
bs2 = BlockStore()
blob = b"same-content-block" * 20
for lba in range(5):
    bs2.write(lba, blob)
assert len(bs2.refs) == 1 and bs2.refs[list(bs2.refs)[0]] == 5
assert all(nd and list(nd) == list(bs2.refs) for nd in bs2.nodes)  # 3 节点都有
demo = run_demo(verbose=False)
assert demo.m2["physical_chunks"] < demo.m2["logical_writes"]
passed += 1
print(f"[PASS] 去重: 同内容 5 LBA 只存 1 个物理块（引用=5，3 节点各一份）；"
      f"剧本里 {demo.m2['physical_chunks']} 物理块 < {demo.m2['logical_writes']} 逻辑写")

# 3) 零块不占物理空间：写全零块后物理块数不变、LBA 保持未映射、读回全零
before = len(bs2.refs)
bs2.write(10, b"\x00" * 128)      # 任意长度的全零
assert len(bs2.refs) == before and 10 not in bs2.lba_map
assert bs2.read(10) == ZERO_BLOCK
passed += 1
print("[PASS] 零块: 全零写不产生物理块、不进卷映射，读回全零")

# 4) 快照回滚：快照点数据可恢复；引用账目 = 活动 LBA 引用 + 快照钉
bs3 = BlockStore()
bs3.write(0, b"version-A" * 8)
sid = bs3.snapshot("s")
bs3.write(0, b"version-B" * 8)
bs3.write(1, b"version-C" * 8)     # 快照后新增块
bs3.rollback(sid)
assert bs3.read(0) == (b"version-A" * 8).ljust(BLOCK_SIZE, b"\x00")
assert bs3.lba_map.get(1) is None  # 快照后新增的映射随回滚消失
assert sum(bs3.refs.values()) == len(bs3.lba_map) + len(set(bs3.snapshots[sid]))
passed += 1
print("[PASS] 快照: 回滚后读到快照点 version-A；引用账目 = 映射数 + 快照钉")

# 5) 故障容错: 依次挂掉任一节点，全部数据仍可读；heal 后三节点块数一致
bs4 = BlockStore()
for i in range(12):
    bs4.write(i, f"redundant-{i}".encode() + bytes([i]) * 64)
counts = [len(nd) for nd in bs4.nodes]
for dead in range(N_NODES):
    bs4.fail_node(dead)
    assert all(bs4.read(i) == (f"redundant-{i}".encode() + bytes([i]) * 64)
               .ljust(BLOCK_SIZE, b"\x00") for i in range(12)), dead
    assert bs4.heal(dead) == counts[dead]
assert [len(nd) for nd in bs4.nodes] == counts
passed += 1
print(f"[PASS] 容错: 3 轮单节点故障（node-0/1/2）12 个 LBA 全部可读，"
      f"heal 后块数恢复 {counts}")

# 6) metrics 对账: 手写一个可手算的剧本，比率逐一与 metrics() 对照（容差内）
bs5 = BlockStore()
uniq = [f"unique-{i}".encode().ljust(BLOCK_SIZE, b".") for i in range(4)]
for i, d in enumerate(uniq):          # 4 个唯一块
    bs5.write(i, d)
bs5.write(5, uniq[0])                 # 跨 LBA 重复 -> 去重命中 1
bs5.write(6, b"")                     # 零块 -> 零块 1（后同）
bs5.write(7, b"")
m5 = bs5.metrics()
assert m5["write_ops"] == 7 and m5["logical_writes"] == 5
assert abs(m5["dedup_rate"] - 1 / 5) < 1e-9
assert abs(m5["zero_rate"] - 2 / 7) < 1e-9
assert m5["physical_chunks"] == 4
assert abs(m5["compress_ratio"] - 4 * BLOCK_SIZE / m5["actual_bytes"]) < 1e-9
assert m5["naive_bytes"] - sum(m5["saving"].values()) == m5["actual_bytes"]
assert abs(m5["write_amp"] * m5["logical_bytes"] - m5["replica_bytes"]) < 1e-6
m = demo.m2                           # 剧本大账本同样对得上
assert m["naive_bytes"] - sum(m["saving"].values()) == m["actual_bytes"]
assert abs(m["write_amp"] * m["logical_bytes"] - m["replica_bytes"]) < 1e-6
passed += 1
print(f"[PASS] 指标对账: 去重 {m5['dedup_rate']:.0%} / 零块 {m5['zero_rate']:.0%} 手算"
      f"一致；剧本账本 节省 {m['space_saved_pct']:.1%} / 写放大 {m['write_amp']:.2f}x "
      f"恒等式成立")

print(f"{passed}/6 断言通过 —— 一台整机把零块、去重、压缩、快照、复制全部对上账")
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
