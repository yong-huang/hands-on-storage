"""20_lease_lock —— 分布式租约锁：过期、续期与 fencing token

教学目标：分布式锁的三大真相：
  1. 锁会过期：持有者 GC 停顿/网络抖动超过 TTL，锁自动转给他人
  2. 令牌单调：每次授予 fencing token +1，存储端拒绝旧令牌的写
  3. 续期要趁早：持有者必须在 TTL 内续期，否则身份清零

本实验用可注入的虚拟时钟（不真 sleep）演示：获取/续期/过期自动释放/
fencing 拒绝旧持有者。

运行：python lease_lock.py
"""
from __future__ import annotations

from dataclasses import dataclass, field


class Clock:
    """可注入的虚拟时钟：演示时手动推进"""

    def __init__(self):
        self.now = 0

    def advance(self, dt: int) -> None:
        self.now += dt


@dataclass
class LeaseLock:
    """单键租约锁：持有者 + 到期时刻 + fencing token"""
    ttl: int = 10
    clock: Clock = field(default_factory=Clock)
    holder: str | None = None
    expires_at: int = 0
    token: int = 0                        # 单调递增的 fencing token

    def _expire_if_needed(self) -> None:
        if self.holder and self.clock.now >= self.expires_at:
            self.holder = None            # 过期自动释放

    def acquire(self, client: str) -> tuple[bool, int]:
        """尝试获取；成功返回 (True, token)，token 即 fencing 凭证"""
        self._expire_if_needed()
        if self.holder is not None:
            return False, 0
        self.token += 1
        self.holder = client
        self.expires_at = self.clock.now + self.ttl
        return True, self.token

    def renew(self, client: str, token: int) -> bool:
        """续期：只有当前持有者且令牌匹配才能续"""
        self._expire_if_needed()
        if self.holder == client and token == self.token:
            self.expires_at = self.clock.now + self.ttl
            return True
        return False

    def release(self, client: str, token: int) -> bool:
        self._expire_if_needed()
        if self.holder == client and token == self.token:
            self.holder = None
            return True
        return False


class FencedStorage:
    """带 fencing 检查的存储端：令牌小于已见最大值 -> 拒绝"""

    def __init__(self):
        self.max_token_seen = 0
        self.data: dict[str, str] = {}
        self.rejected = 0

    def write(self, token: int, key: str, value: str) -> bool:
        if token < self.max_token_seen:       # 旧持有者的迟到写：拒绝
            self.rejected += 1
            return False
        self.max_token_seen = max(self.max_token_seen, token)
        self.data[key] = value
        return True


def demo():
    clock = Clock()
    lock = LeaseLock(ttl=10, clock=clock)
    print("=" * 60)

    # 1) 正常获取与互斥
    ok1, t1 = lock.acquire("client-A")
    ok2, _ = lock.acquire("client-B")
    print(f"[1] A 获取锁: {ok1} (token={t1})；B 再获取: {ok2}（互斥生效）")

    # 2) GC 停顿导致过期，锁转手
    clock.advance(6)
    ok = lock.renew("client-A", t1)            # A 在 TTL 内续期成功
    print(f"[2] A 续期(第6拍): {ok}；token 仍为 {t1}")
    clock.advance(11)                          # A 停顿 11 拍 > TTL：过期
    ok3, t3 = lock.acquire("client-B")         # B 拿到锁，token 更大
    ok4 = lock.renew("client-A", t1)           # A 醒来续期：身份已清零
    print(f"[3] A 停顿 11 拍后: 过期转手 {ok3}，B 获得 token={t3}；"
          f"A 的旧令牌续期 {ok4}（身份已清零）")

    # 3) fencing：A 的迟到写被存储端拒绝
    store = FencedStorage()
    store.write(t3, "x", "B-fresh-write")      # B 先用新令牌写
    store.write(t1, "x", "A-stale-write")      # A 的迟到写（token=1 < 2）
    print(f"[4] 存储端内容: {store.data['x']!r}，拒绝旧令牌写 "
          f"{store.rejected} 次——fencing 挡住脑裂")


if __name__ == "__main__":
    demo()
