#!/usr/bin/env bash
# io_trace.sh —— 实验 29 主演示脚本：I/O 操作追踪
#
#   ./io_trace.sh apply    audit hook 追踪演示负载，输出操作矩阵
#   ./io_trace.sh observe  出图：文件 x 操作热力图
#   ./io_trace.sh verify   断言：事件全捕获 / 配比正确 / 矩阵与计数一致
#   ./io_trace.sh clean    清理运行缓存
#   ./io_trace.sh all      依次执行以上全部（默认）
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
    step "apply" "audit hook 追踪演示负载（三个文件不同读写配比）"
    MPLBACKEND=Agg "$PY" io_trace.py
}

do_observe() {
    need_env
    step "observe" "出图：文件 x 操作热力图"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_trace.png"
}

do_verify() {
    need_env
    step "verify" "断言：追踪的完备性与准确性"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import os, tempfile
from io_trace import IOTracer, demo_workload, as_matrix

passed = 0
tmp = tempfile.mkdtemp(prefix="io_verify_")
tracer = IOTracer()
tracer.start()
demo_workload(tmp)

files, ops, matrix = as_matrix(tracer.events)

# 1) 全量捕获：事件总数 = 负载的 open 次数（3 初始写 + 14 次操作）
total = sum(sum(row) for row in matrix)
assert total == 17, total
passed += 1
print(f"[PASS] 全量捕获: 17 次 open 全部进入计数（3 初始写 + 14 演示操作）")

# 2) 配比正确：a=5 读 / b=3 读 2 追加 / c=4 追加
by_file = {f: dict(zip(ops, row)) for f, row in zip(files, matrix)}
a = next(v for k, v in by_file.items() if k.endswith("a.log"))
b = next(v for k, v in by_file.items() if k.endswith("b.log"))
c = next(v for k, v in by_file.items() if k.endswith(".dat"))
assert a.get("read") == 5 and b.get("read") == 3
assert b.get("append") == 2 and c.get("append") == 4
passed += 1
print("[PASS] 配比正确: a=5读 / b=3读+2追加 / c=4追加，与负载脚本一一对应")

# 3) 矩阵与原始事件一致（两个视图不能说谎）
from collections import Counter
raw = Counter(tracer.raw)
for i, f in enumerate(files):
    for j, o in enumerate(ops):
        assert raw.get((f, o), 0) == matrix[i][j]
passed += 1
print("[PASS] 视图一致: 矩阵逐格等于原始事件计数——聚合无丢失")

# 4) 不在追踪范围的路径不进矩阵（只关注目标前缀）
assert all(("trace_demo" in f or f.startswith(tempfile.gettempdir()))
           for f in files)
passed += 1
print("[PASS] 范围过滤: 矩阵只含演示负载的文件，无噪声路径")

print(f"{passed}/4 断言通过 —— 追踪的三要素：全捕获、准分类、可对账")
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
