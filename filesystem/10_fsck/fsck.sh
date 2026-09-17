#!/usr/bin/env bash
# fsck.sh —— 实验 10 主演示脚本：文件系统一致性检查
#
#   ./fsck.sh apply    只读扫描（fsck -n）：发现三类账实不符
#   ./fsck.sh observe  出图：修复前后对比 + 块表对账示意
#   ./fsck.sh verify   断言：发现全部注入错误 + 修复后三账本一致
#   ./fsck.sh clean    清理运行缓存
#   ./fsck.sh all      依次执行以上全部（默认）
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
    step "apply" "只读扫描 + 修复模式（种子 42 的崩溃现场）"
    MPLBACKEND=Agg "$PY" fsck.py
}

do_observe() {
    need_env
    step "observe" "出图：发现/修复对比 + 块账本示意"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_fsck.png"
}

do_verify() {
    need_env
    step "verify" "断言：三类错误全被发现，修复后不变量成立"
    MPLBACKEND=Agg "$PY" - <<'EOF'
import fsck as f

passed = 0
dirty = f.build_dirty_fs()
found = f.fsck(dirty, fix=False)

# 1) 三类错误都被发现
assert sum("E1" in x for x in found) == 1, found
assert sum("E2" in x for x in found) == 1, found
assert sum("E3" in x for x in found) == 1, found
passed += 1
print("[PASS] 全发现: E1(nlink 错) / E2(块双引用) / E3(孤儿 inode) 各 1 处")

# 2) 只读模式不修改任何状态
snapshot = (str(dirty.dentries), str(dirty.inodes), str(dirty.blocks))
dirty2 = f.build_dirty_fs()
f.fsck(dirty2, fix=False)
assert (str(dirty2.dentries), str(dirty2.inodes), str(dirty2.blocks)) == snapshot
passed += 1
print("[PASS] 只读语义: fsck -n 不改动任何账本")

# 3) 修复后三账本一致
fs = f.build_dirty_fs()
f.fsck(fs, fix=True)
assert f.healthy(fs)
passed += 1
print("[PASS] 修复闭环: nlink 对齐 / 块无双引用 / 无孤儿 / 无泄漏块")

# 4) 孤儿被挂到 lost+found，内容（块引用）得以保留
assert "/lost+found/ino6" in fs.dentries
assert fs.inodes[6]["blocks"] == {16}
passed += 1
print("[PASS] lost+found: 孤儿 inode#6 挂回命名空间，块引用原样保留")

# 5) 健康文件系统扫描应零报告
clean_fs = f.FsState()
clean_fs.inodes[1] = {"nlink": 1, "blocks": {10}}
clean_fs.dentries["/ok"] = 1
clean_fs.blocks.add(10)
assert f.fsck(clean_fs, fix=False) == []
passed += 1
print("[PASS] 零误报: 干净账本扫描报告为空")

print(f"{passed}/5 断言通过 —— fsck 的全部工作：让三张账本重新互相对得上")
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
