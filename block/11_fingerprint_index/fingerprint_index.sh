#!/usr/bin/env bash
# fingerprint_index.sh —— 实验 11 主演示脚本：块指纹计算与哈希索引
#
#   ./fingerprint_index.sh apply    演示剧本：三种重复率数据集切块算指纹 -> 命中与桶分布
#   ./fingerprint_index.sh observe  独立可视化：指纹数值分布 + 哈希桶占用
#   ./fingerprint_index.sh verify   断言：指纹确定性 / 雪崩 / 只登记一次 / 定长 / 零碰撞
#   ./fingerprint_index.sh clean    清理运行缓存
#   ./fingerprint_index.sh all      依次执行以上全部（默认）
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
    step "apply" "演示剧本：三种重复率数据集切块算 SHA-256 指纹 -> 重复命中 + 哈希桶分布"
    "$PY" fingerprint_index.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：指纹数值分布直方图 / 哈希索引 256 桶占用"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/fingerprint_dist.png 与 output/index_buckets.png"
}

do_verify() {
    need_env
    step "verify" "断言：指纹是内容身份证——确定、抗碰撞、定长、均匀"
    "$PY" - <<'EOF'
from fingerprint_index import (FingerprintIndex, sha256_fingerprint,
                               run_demo, NUM_BUCKETS)

passed = 0

# 1) 确定性：相同内容算一万次指纹也必须一模一样——这是"比对指纹代替比对全块"的前提
data = b"dedup me: the same 4KB content" * 128
assert all(sha256_fingerprint(data) == sha256_fingerprint(data) for _ in range(1000))
assert sha256_fingerprint(data) == sha256_fingerprint(bytes(data))
passed += 1
print("[PASS] 确定性: 相同内容指纹相同，重复计算一万次无一漂移")

# 2) 雪崩效应：内容差 1 个比特，指纹面目全非——不同内容不可能靠"长得像"蒙混过关
a = b"block-A" + b"x" * 4000
b = b"block-B" + b"x" * 4000
fa, fb = sha256_fingerprint(a), sha256_fingerprint(b)
assert fa != fb and sum(c1 != c2 for c1, c2 in zip(fa, fb)) > 30
passed += 1
print(f"[PASS] 雪崩: 一字之差的两块，64 位指纹里 "
      f"{sum(c1 != c2 for c1, c2 in zip(fa, fb))}/64 位不同")

# 3) 只登记一次：重复指纹的第二次 insert 被拒收，但 lookup 永远能查到首次位置
idx = FingerprintIndex()
fp = sha256_fingerprint(b"hello dedup")
assert idx.insert(fp, 7) is True and idx.insert(fp, 99) is False
assert idx.duplicate_inserts == 1 and idx.lookup(fp) == 7 and idx.contains(fp)
passed += 1
print("[PASS] 只登记一次: 重复 insert 被拒收（计数 +1），lookup 仍返回首次位置 7")

# 4) 定长指纹：空块 / 1 字节 / 4KB / 1MB，指纹恒为 64 位 hex——比对成本与块大小无关
import string
hexset = set(string.hexdigits.lower())
sizes = [b"", b"x", b"y" * 4096, b"z" * (1024 * 1024)]
fps = [sha256_fingerprint(s) for s in sizes]
assert all(len(f) == 64 for f in fps)
assert all(set(f) <= hexset for f in fps)
assert len(set(fps)) == len(fps)
passed += 1
print(f"[PASS] 定长: 空块/1B/4KB/1MB 的指纹都是 64 hex 且互不相同（如 {fps[1][:12]}...）")

# 5) 零碰撞：1024 个随机 4KB 块入索引，条目数必须恰好 1024——一次碰撞都没有
import random
rng = random.Random(42)
big = FingerprintIndex()
for i in range(1024):
    big.insert(sha256_fingerprint(rng.randbytes(4096)), i)
s = big.stats()
assert s.entries == 1024 and big.duplicate_inserts == 0, s
assert s.num_buckets == NUM_BUCKETS
passed += 1
print(f"[PASS] 零碰撞: 1024 个随机块全部入册（{s.used_buckets}/{NUM_BUCKETS} 桶非空，"
      f"单桶最大 {s.max_load}），零碰撞")

# 6) 剧本对账：三档重复率实测值与目标一致，全局索引账实相符
st = run_demo(verbose=False)
ratios = [r.dup_ratio for r in st.reports]
assert ratios[0] < 0.15 and 0.4 < ratios[1] < 0.6 and ratios[2] > 0.85, ratios
assert st.total_chunks == 600 and st.total_hits + st.total_unique == 600
assert len(st.bucket_hist) == NUM_BUCKETS and sum(st.bucket_hist) == st.total_unique
passed += 1
print(f"[PASS] 剧本对账: 重复率 {ratios[0]:.1%} / {ratios[1]:.1%} / {ratios[2]:.1%}，"
      f"600 块 -> {st.total_unique} 条唯一指纹 + {st.total_hits} 次命中")

print(f"{passed}/6 断言通过 —— 指纹是内容的身份证，比对指纹代替比对全块")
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
