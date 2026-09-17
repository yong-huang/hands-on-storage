#!/usr/bin/env bash
# lease_lock.sh —— 实验 20 主演示脚本：分布式租约锁
#
#   ./lease_lock.sh apply    获取/续期/过期转手/fencing 全流程
#   ./lease_lock.sh observe  出图：持有时间线 + fencing 拒绝
#   ./lease_lock.sh verify   断言：互斥 / 过期转手 / 令牌单调 / 旧令牌被拒
#   ./lease_lock.sh clean    清理运行缓存
#   ./lease_lock.sh all      依次执行以上全部（默认）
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
    step "apply" "虚拟时钟演示四幕剧"
    MPLBACKEND=Agg "$PY" lease_lock.py
}

do_observe() {
    need_env
    step "observe" "出图：持有时间线 + fencing"
    MPLBACKEND=Agg "$PY" viz.py
    echo "图已写到 output/viz_lock.png"
}

do_verify() {
    need_env
    step "verify" "断言：锁的核心语义"
    MPLBACKEND=Agg "$PY" - <<'EOF'
from lease_lock import Clock, LeaseLock, FencedStorage

passed = 0

# 1) 互斥：持有者未到期时别人拿不到
clock = Clock()
lock = LeaseLock(ttl=10, clock=clock)
ok_a, t_a = lock.acquire("A")
ok_b, _ = lock.acquire("B")
assert ok_a and not ok_b
passed += 1
print("[PASS] 互斥: A 持有期间 B 获取失败")

# 2) 过期自动释放：超过 TTL 后 B 可获取，token 递增
clock.advance(11)
ok_b2, t_b = lock.acquire("B")
assert ok_b2 and t_b == t_a + 1
passed += 1
print(f"[PASS] 过期转手: A 停顿超 TTL，B 获得 token={t_b}"
      f"（比 A 的 {t_a} 大，fencing 单调）")

# 3) 旧持有者的一切操作失效
assert lock.renew("A", t_a) is False
assert lock.release("A", t_a) is False
passed += 1
print("[PASS] 身份清零: 旧持有者的续期与释放全部失败")

# 4) 令牌错配：持有正确的 client 但错误的 token 也不行
clock2 = Clock()
lock2 = LeaseLock(ttl=10, clock=clock2)
_, ta = lock2.acquire("A")
assert lock2.renew("A", ta + 5) is False        # token 不匹配
assert lock2.renew("A", ta) is True
passed += 1
print("[PASS] 令牌校验: token 错配的续期被拒；正确 token 续期成功")

# 5) fencing：存储端拒绝旧令牌的迟到写
store = FencedStorage()
store.write(t_b, "x", "B-1")
store.write(t_b, "x", "B-2")
assert store.write(t_a, "x", "A-stale") is False
assert store.data["x"] == "B-2" and store.rejected == 1
passed += 1
print("[PASS] fencing: 旧令牌写被拒，数据不被迟到的旧持有者污染")

print(f"{passed}/5 断言通过 —— 锁会过期，令牌单调，存储端是把门人")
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
