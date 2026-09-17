#!/usr/bin/env bash
# load_resources.sh —— filesystem 系列公共环境脚本
#
# 本系列最普遍的环境阻塞是"没有 Python 环境和画图依赖"。本脚本一次性解决：
#   1. 检查 Python >= 3.12 与 uv
#   2. uv sync 创建 .venv 并安装 matplotlib / numpy / networkx（按 uv.lock 复现）
#   3. 冒烟验证三个依赖可导入
#
# 用法：bash scripts/load_resources.sh   （在 filesystem/ 下，任意 cwd 亦可）
set -euo pipefail
cd "$(dirname "$0")/.."

ok()   { echo "✅ $1"; }
fail() { echo "❌ $1" >&2; exit 1; }

echo "=====> [1/3] 检查 uv 与 Python"
command -v uv >/dev/null 2>&1 || fail "未找到 uv。安装：curl -LsSf https://astral.sh/uv/install.sh | sh"
ok "uv: $(uv --version)"
uv python find 3.12 >/dev/null 2>&1 || uv python install 3.12
ok "Python: $(uv python find 3.12)"

echo "=====> [2/3] 同步依赖（按 uv.lock 精确复现）"
uv sync --frozen
ok "依赖已装入 .venv/"

echo "=====> [3/3] 冒烟验证"
uv run python - <<'EOF'
import matplotlib, numpy, networkx
print(f"matplotlib {matplotlib.__version__} / numpy {numpy.__version__} / networkx {networkx.__version__}")
EOF
ok "三个依赖均可导入"

echo
echo "环境就绪。试试：cd 01_vfs && ./vfs.sh"
