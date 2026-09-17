#!/usr/bin/env bash
# mmap.sh —— 实验 12 主演示脚本：mmap 内存映射文件
#
#   ./mmap.sh apply    三问验证：改内存=改文件 / 随机访问性能 / 零拷贝检索
#   ./mmap.sh observe  出图：两条 I/O 路径 + 实测对比
#   ./mmap.sh verify   断言：映射写入落盘 / 读回一致 / 检索结果一致
#   ./mmap.sh clean    清理运行缓存
#   ./mmap.sh all      依次执行以上全部（默认）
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
    step "apply" "8MB 实验文件上的三问实测（性能数字看比例）"
    MPLBACKEND=Agg "$PY" mmap_lab.py
}

do_observe() {
    need_env
    step "observe" "出图：两条 I/O 路径 + 随机访问实测"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_mmap.png"
}

do_verify() {
    need_env
    step "verify" "断言：mmap 的正确性语义"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import mmap, os, random, tempfile

passed = 0
random.seed(42)
fd, path = tempfile.mkstemp(prefix="mmap_v_")
try:
    os.write(fd, b"A" * 4096)

    # 1) 映射写入：flush 后另一通道可见
    with open(path, "r+b") as f:
        with mmap.mmap(f.fileno(), 0) as mm:
            mm[100:105] = b"HELLO"
            mm.flush()
    with open(path, "rb") as f:
        f.seek(100)
        assert f.read(5) == b"HELLO"
    passed += 1
    print("[PASS] 映射写入落盘: mmap 写的 5 字节，read 通道原样可见")

    # 2) 大偏移随机写读回一致
    with open(path, "r+b") as f:
        with mmap.mmap(f.fileno(), 0) as mm:
            payload = bytes(random.randrange(256) for _ in range(600))
            mm[3000:3600] = payload
    with open(path, "rb") as f:
        f.seek(3000)
        assert f.read(600) == payload
    passed += 1
    print("[PASS] 大偏移写读: 600B 随机内容在偏移 3000 写入读回逐字节一致")

    # 3) mmap 检索与 read-all 检索结果一致
    needle = b"A" * 8
    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            a = mm.find(needle)
        f.seek(0)
        b = f.read().find(needle)
    assert a == b
    passed += 1
    print(f"[PASS] 检索一致: mmap.find 与 read().find 同为偏移 {a}")

    # 4) size=0 映射空文件应报错（ValueError），mmap 不施魔法
    fd2, empty = tempfile.mkstemp()
    try:
        with open(empty, "rb") as f:
            try:
                mmap.mmap(f.fileno(), 0); raise SystemExit("should fail")
            except ValueError:
                pass
        passed += 1
        print("[PASS] 空文件拒绝: length=0 映射抛 ValueError（映射不是 read 的替身）")
    finally:
        os.close(fd2); os.unlink(empty)

    print(f"{passed}/4 断言通过 —— mmap：文件出现在地址空间，指针即内容")
finally:
    os.close(fd); os.unlink(path)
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
