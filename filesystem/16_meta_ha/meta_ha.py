"""16_meta_ha —— 元数据高可用：租约、心跳、故障接管与 fencing

教学目标：命名空间、块位置这些元数据是集群的"大脑"，单点不可接受。
最小可用方案是主备（primary-backup）+ 租约（lease）+ epoch fencing：
  - 主节点持租约提供服务，周期性把状态同步给备节点并续约
  - 备节点盯着租约：主挂了 -> 租约过期 -> epoch+1 接管
  - 旧主的写请求带旧 epoch -> 被物理拒绝（脑裂防护）

本实验用真线程 + 真时钟跑一次完整的"杀主 -> 接管"演练。

运行：python meta_ha.py
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

LEASE_TTL = 0.30        # 租约时长（秒）
HEARTBEAT = 0.08        # 主节点续约周期
CHECK = 0.03            # 备节点检查周期


@dataclass
class Cluster:
    """两个元数据节点共享的"网络"：锁 + 当前 epoch + 租约"""
    lock: threading.Lock = field(default_factory=threading.Lock)
    epoch: int = 1
    lease_until: float = 0.0
    primary_alive: bool = True
    history: list[tuple[str, float, int]] = field(default_factory=list)


class MetaNode(threading.Thread):
    """primary：服务写 + 续约 + 同步；backup：盯租约，过期接管"""

    def __init__(self, name: str, role: str, cluster: Cluster):
        super().__init__(name=f"{name}-{role}", daemon=True)
        self.role = role
        self.cluster = cluster
        self.state: dict[str, str] = {}
        self.stop_flag = False
        self.accepted_writes = 0
        self.rejected_stale = 0

    # ---- 主节点服务面 ----
    def client_write(self, key: str, value: str, epoch: int) -> bool:
        """带 fencing 的写：epoch 落后就拒（脑裂防护）"""
        with self.cluster.lock:
            if epoch != self.cluster.epoch:
                self.rejected_stale += 1
                return False
            self.state[key] = value
            self.accepted_writes += 1
            return True

    # ---- 后台循环 ----
    def run(self):
        if self.role == "primary":
            self._primary_loop()
        else:
            self._backup_loop()

    def _primary_loop(self):
        while not self.stop_flag:
            with self.cluster.lock:
                if not self.cluster.primary_alive:
                    return                       # 被kill：不再续约
                self.cluster.lease_until = time.monotonic() + LEASE_TTL
                self.cluster.history.append(("renew", time.monotonic(),
                                             self.cluster.epoch))
            time.sleep(HEARTBEAT)

    def _backup_loop(self):
        while not self.stop_flag:
            with self.cluster.lock:
                expired = time.monotonic() > self.cluster.lease_until
                if expired:
                    # 租约本身就是主节点的"存活证明"：过期即接管，
                    # epoch +1 让旧主的后续写全部被 fencing 拒绝
                    self.cluster.epoch += 1
                    self.cluster.primary_alive = False
                    self.role = "primary"
                    self.cluster.history.append(
                        ("takeover", time.monotonic(), self.cluster.epoch))
                    return
            time.sleep(CHECK)


def replicate(src: MetaNode, dst: MetaNode) -> None:
    """主->备 状态同步（演示用：直接拷字典）"""
    with src.cluster.lock:
        dst.state = dict(src.state)


def demo():
    cluster = Cluster()
    primary = MetaNode("meta", "primary", cluster)
    backup = MetaNode("meta", "backup", cluster)
    primary.start(); backup.start()
    time.sleep(0.1)

    ok = primary.client_write("ns:/s3", "bucket-a", epoch=cluster.epoch)
    replicate(primary, backup)
    print("=" * 56)
    print(f"[正常] 客户端写 ns:/s3 -> {ok}（epoch={cluster.epoch}）")
    print(f"[正常] 备节点状态: {backup.state}")

    t0 = time.monotonic()
    primary.stop_flag = True
    primary.join(timeout=0.5)
    with cluster.lock:
        cluster.primary_alive = False        # 主节点"死亡"：停止续约
    backup.join(timeout=2.0)                 # 备节点接管后自然退出
    rto = time.monotonic() - t0
    new_epoch = cluster.epoch
    print(f"[崩溃] 杀掉主节点 -> 备节点接管，RTO={rto*1000:.0f}ms，"
          f"epoch {new_epoch - 1} -> {new_epoch}")

    # 接管后的写走新 epoch
    ok = backup.client_write("ns:/s3", "bucket-a-v2", epoch=new_epoch)
    print(f"[接管] 新主写 ns:/s3 -> {ok}（epoch={new_epoch}）")

    # 旧主复活，带着旧 epoch 来写 -> 被 fencing 拒绝
    zombie_writes_ok = primary.client_write("ns:/s3", "ZOMBIE",
                                            epoch=new_epoch - 1)
    print(f"[fencing] 旧主带旧 epoch 复活写 -> 接受={zombie_writes_ok}"
          f"（应为 False），状态仍是 {backup.state.get('ns:/s3')!r}")

    # 恢复期间每 50ms 写一次的可用性统计
    print(f"[统计] 主节点生前接受 {primary.accepted_writes} 次写，"
          f"拒绝过期写 {primary.rejected_stale} 次")


if __name__ == "__main__":
    demo()
