#!/usr/bin/env bash
# read4.sh —— 实验 11 主演示脚本：read4 问题家族
#
#   ./read4.sh apply    单次版/跨调用版/偷看迭代器三连演示
#   ./read4.sh observe  出图：buffer 状态逐步变化
#   ./read4.sh verify   断言：与朴素读取逐字节一致 / 残留续读 / peek 不消耗
#   ./read4.sh clean    清理运行缓存
#   ./read4.sh all      依次执行以上全部（默认）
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
    step "apply" "三件套演示：read_n / Read4Buffer / PeekingIterator"
    MPLBACKEND=Agg "$PY" read4.py
}

do_observe() {
    need_env
    step "observe" "出图：每次调用的 file 指针 / 内部 buf4 / 输出"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_buffer.png"
}

do_verify() {
    need_env
    step "verify" "断言：三个实现与朴素语义等价"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import random
from read4 import read_n, Read4Buffer, PeekingIterator

passed = 0
random.seed(42)

# 1) v1 单次调用：任意 n 与朴素切片一致
file = bytes(random.randrange(97, 123) for _ in range(37))
for n in (0, 1, 3, 4, 5, 7, 37, 38, 100):
    text, pos = read_n(file, 0, n)
    assert text == file[:n].decode()
    # v1 语义：贪心按 4 字节块前进，多读的尾巴丢弃（没有内部 buffer）
    assert pos == min((n + 3) // 4 * 4, 37), (n, pos)
passed += 1
print("[PASS] v1 read_n: 9 组 n 输出与朴素切片一致；pos 按 4 字节块封顶 EOF"
      "（这正是 v2 要解决的'多读丢弃'缺陷）")

# 2) v2 跨调用：随机切分请求序列，拼接结果与整体一致
for trial in range(5):
    total = random.randrange(1, 40)
    file2 = bytes(random.randrange(97, 123) for _ in range(total))
    reader = Read4Buffer(file2)
    got = []
    while True:
        n = random.randrange(1, 7)
        chunk = reader.read(n)
        if not chunk:
            break
        got.append(chunk)
    assert "".join(got) == file2.decode()
passed += 1
print("[PASS] v2 Read4Buffer: 5 组随机请求序列拼接后与原文逐字节一致（残留续读正确）")

# 3) EOF 后反复读：稳定返回空串
r = Read4Buffer(b"abc")
assert r.read(10) == "abc" and r.read(4) == "" and r.read(1) == ""
passed += 1
print("[PASS] EOF 幂等: 读空之后继续读，稳定返回空串不抛异常")

# 4) peek 不消耗：连续 peek 值相同，next 才推进
it = PeekingIterator("xyz")
assert it.peek() == "x" and it.peek() == "x"
assert it.next() == "x" and it.next() == "y" and it.next() == "z"
assert not it.has_next()
passed += 1
print("[PASS] PeekingIterator: peek 幂等不消耗，next 推进，has_next 收敛")

print(f"{passed}/4 断言通过 —— partial read 是常态，buffer 管理是应用层的责任")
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
