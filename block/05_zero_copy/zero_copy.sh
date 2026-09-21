#!/usr/bin/env bash
# zero_copy.sh —— 实验 05 主演示脚本：零拷贝数据路径
#
#   ./zero_copy.sh apply    实测两条复制路径：拷贝次数 / 系统调用 / 吞吐 / CPU
#   ./zero_copy.sh observe  独立可视化：数据路径对比图 + 吞吐/CPU 对比图
#   ./zero_copy.sh verify   断言：两路径结果一致 / 拷贝与系统调用账本 / 用户态 CPU
#   ./zero_copy.sh clean    清理运行缓存
#   ./zero_copy.sh all      依次执行以上全部（默认）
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
    step "apply" "实测 256MB 复制：传统 read/write vs mmap + write（3 次取最优）"
    "$PY" zero_copy.py
}

do_observe() {
    need_env
    step "observe" "独立可视化：数据路径对比图 / 吞吐与 CPU 占用对比图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/data_path.png 与 output/perf_compare.png"
}

do_verify() {
    need_env
    step "verify" "断言：两条数据路径的账本——拷贝次数、系统调用与用户态 CPU"
    "$PY" - <<'EOF'
import hashlib
import os
import zero_copy as zc

passed = 0
zc.make_test_file()


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


src_sum = sha256_of(zc.TEST_FILE)
tmp_trad = "/tmp/zc_verify_trad.bin"
tmp_mmap = "/tmp/zc_verify_mmap.bin"
try:
    # 1) 两条路径各跑一遍到独立临时文件，拷贝结果必须与源文件逐字节一致
    zc.OUT_FILE = tmp_trad
    t = zc.path_traditional()
    zc.OUT_FILE = tmp_mmap
    m = zc.path_mmap()
    assert sha256_of(tmp_trad) == src_sum and sha256_of(tmp_mmap) == src_sum
    passed += 1
    print("[PASS] 结果一致: 传统与 mmap 两路径拷出的文件，校验和都与源文件相同")

    # 2) mmap 路径的账本：1 次拷贝、全程 2 次系统调用（open + 一次大 write）
    assert m["copies"] == 1 and m["syscalls"] == 2, m
    passed += 1
    print("[PASS] mmap 路径: copies=1 / syscalls=2 —— page cache 直接映射，用户态零搬运")

    # 3) 传统路径的账本：2 次拷贝，系统调用 = 2×4096 块 = 8192（偶数且远大于 2）
    assert t["copies"] == 2, t
    assert t["syscalls"] == 2 * (zc.FILE_SIZE // zc.CHUNK), t
    assert t["syscalls"] % 2 == 0 and t["syscalls"] > 100
    passed += 1
    print(f"[PASS] 传统路径: copies=2 / syscalls={t['syscalls']}（256MB/64KB=4096 块 × 2）")

    # 4) 系统调用差距：传统是 mmap 的上千倍——syscall 上下文切换也是真金白银
    assert t["syscalls"] // m["syscalls"] >= 100
    passed += 1
    print(f"[PASS] 系统调用对比: {t['syscalls']} vs {m['syscalls']}，"
          f"差距 {t['syscalls'] // m['syscalls']} 倍")

    # 5) 用户态 CPU：mmap 显著低于传统——省掉的正是逐字节 memcpy 那一趟
    zc.OUT_FILE = "/tmp/zc_dst.bin"  # 恢复默认输出路径供 measure 使用
    trad = zc.measure(zc.path_traditional, "传统", iters=1)
    mm = zc.measure(zc.path_mmap, "mmap", iters=1)
    assert mm["user_pct"] < trad["user_pct"] and mm["user_pct"] < 1.0, (trad, mm)
    passed += 1
    print(f"[PASS] 用户态 CPU: mmap {mm['user_pct']:.2f}% < 传统 {trad['user_pct']:.2f}%，"
          f"逐字节拷贝归零")
finally:
    for p in (tmp_trad, tmp_mmap):
        if os.path.exists(p):
            os.remove(p)

print(f"{passed}/5 断言通过 —— mmap 把最贵的「内核→用户」那趟拷贝省掉了")
EOF
}

do_clean() {
    step "clean" "清理 __pycache__ 与 /tmp 测试文件（output/ 下的图保留供 README 引用）"
    rm -rf __pycache__
    rm -f /tmp/zc_src.bin /tmp/zc_dst.bin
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
