"""
同步复制协议模拟 — Synchronous Replication Protocol

一个 ReplicaGroup（1 primary + 2 replica）的同步复制：write() 必须等
全部副本 ack 才返回，因此任意 1 副本故障都不丢已确认的数据。

核心概念:
- 同步复制: primary 写本地 + 并行发给副本，全部 ack 才向客户端返回
- 逻辑时钟 + 消息队列: 网络延迟 = 消息的 deliver_at 时刻，无 sleep/真 socket
- 副本状态机: alive -> failed(故障) -> syncing(差量补齐) -> alive
- strict = 副本不全就拒绝写保强一致; degraded = 多数派(2/3)续写并记降级窗口
- 冗余账本: 3 副本 = 200% 冗余换 2 节点容错（下一篇 EC(4,2) 用 50% 做到）

用法: python3 sync_replication.py   # 跑演示剧本：正常写->故障->降级->resync->对账
"""

import hashlib
import heapq
from dataclasses import dataclass, field
from enum import Enum

LINK_DELAY = 2      # 单程网络延迟（tick）；primary 本地写与发副本并行，不占关键路径


class ReplicaState(Enum):
    ALIVE = "alive"
    SYNCING = "syncing"
    FAILED = "failed"


@dataclass
class Message:
    """消息队列里的一封信：deliver_at 之前不投递（模拟网络在途）。"""
    deliver_at: int
    kind: str          # "write" / "ack"
    src: str
    dst: str
    write_id: int
    lba: int
    data: bytes = b""


@dataclass
class WriteRecord:
    """一次写请求的完整轨迹，viz 与对账都用它。"""
    write_id: int
    lba: int
    issued_at: int     # 客户端发起 tick
    done_at: int = -1  # 全部 ack、写完成的 tick
    degraded: bool = False
    acks: dict = field(default_factory=dict)   # replica 名 -> ack 到达 tick
    rejected: bool = False


class Replica:
    """一个副本节点：一块稀疏字典存储 + 一个状态。"""

    def __init__(self, name: str):
        self.name = name
        self.state = ReplicaState.ALIVE
        self.storage: dict[int, bytes] = {}
        self.checksum: dict[int, str] = {}   # lba -> sha256 前 16 位

    def write(self, lba: int, data: bytes) -> None:
        self.storage[lba] = data
        self.checksum[lba] = hashlib.sha256(data).hexdigest()[:16]


class ReplicaGroup:
    """1 primary + 2 replica 的同步复制组，逻辑时钟驱动。"""

    def __init__(self, policy: str = "degraded"):
        assert policy in ("strict", "degraded")
        self.policy = policy
        self.primary = Replica("primary")
        self.replicas = [Replica(f"replica{i}") for i in (1, 2)]
        self.nodes = {"primary": self.primary, **{r.name: r for r in self.replicas}}
        self.clock = 0
        self.queue: list[tuple] = []         # 最小堆: (deliver_at, seq, msg)
        self.records: list[WriteRecord] = []
        self.pending: dict[int, WriteRecord] = {}
        self.degraded_windows: list[dict] = []   # {start, end, reason}
        self._next_id = 0
        self._next_seq = 0                   # 堆里同 tick 消息的出队次序
        self.state_log: list[tuple] = []     # (tick, node, ReplicaState) 变迁
        self.resync_log: list[dict] = []

    # ---------- 基础设施：逻辑时钟 + 消息队列 ----------
    def _send(self, kind: str, src: str, dst: str, write_id: int,
              lba: int, data: bytes = b"") -> None:
        self._next_seq += 1
        msg = Message(0, kind, src, dst, write_id, lba, data)
        heapq.heappush(self.queue, (self.clock + LINK_DELAY, self._next_seq, msg))

    def _drain_until(self, stop) -> None:
        """推进时钟投递消息，直到 stop(record) 为真或队列空。"""
        while self.queue:
            deliver_at, _, msg = heapq.heappop(self.queue)
            self.clock = max(self.clock, deliver_at)
            if msg.kind == "write":
                node = self.nodes[msg.dst]
                node.write(msg.lba, msg.data)
                self._send("ack", msg.dst, "primary", msg.write_id, msg.lba)
            elif msg.kind == "ack":
                rec = self.pending.get(msg.write_id)
                if rec is not None:
                    rec.acks[msg.src] = self.clock
                    if stop(rec):
                        return

    # ---------- 副本状态机 ----------
    def kill(self, name: str) -> None:
        node = self.nodes[name]
        node.state = ReplicaState.FAILED
        self.state_log.append((self.clock, name, node.state))
        self.degraded_windows.append(
            {"start": self.clock, "end": None,
             "reason": f"{name} 宕机，副本数 3 -> 2（多数派）"})

    def revive(self, name: str) -> None:
        """节点重新上线：心跳恢复但数据落后 -> 先进 SYNCING。"""
        node = self.nodes[name]
        node.state = ReplicaState.SYNCING
        self.state_log.append((self.clock, name, node.state))
        if self.degraded_windows and self.degraded_windows[-1]["end"] is None:
            self.degraded_windows[-1]["end"] = self.clock

    # ---------- 协议主体 ----------
    def write(self, lba: int, data: bytes) -> WriteRecord:
        """同步复制写：primary 写本地 + 并行发副本，全部 ack 才返回。"""
        rec = WriteRecord(self._next_id, lba, issued_at=self.clock)
        self._next_id += 1
        targets = [r for r in self.replicas if r.state == ReplicaState.ALIVE]

        if len(targets) < len(self.replicas):
            if self.policy == "strict":
                rec.rejected = True          # 副本不全：拒绝写，保强一致
                self.records.append(rec)
                return rec
            rec.degraded = True              # 多数派(2/3)继续写，记降级窗口

        self.primary.write(lba, data)        # primary 先落本地
        for r in targets:                    # 并行发给所有存活副本
            self._send("write", "primary", r.name, rec.write_id, lba, data)
        self.pending[rec.write_id] = rec
        self._drain_until(lambda r: len(r.acks) == len(targets))
        rec.done_at = self.clock
        del self.pending[rec.write_id]
        self.records.append(rec)
        return rec

    def read(self, name: str, lba: int) -> bytes:
        """从指定节点读（验证任一副本读回相同）。"""
        return self.nodes[name].storage.get(lba, b"")

    def resync(self, name: str) -> int:
        """差量补齐：对账校验和，缺啥补啥，补完才回 ALIVE。"""
        node = self.nodes[name]
        assert node.state == ReplicaState.SYNCING
        fixed = 0
        start = self.clock
        for rec in self.records:             # 逐条对账：宕机期间漏掉的写
            if rec.rejected:
                continue
            if node.checksum.get(rec.lba) != self.primary.checksum[rec.lba]:
                node.write(rec.lba, self.primary.storage[rec.lba])
                fixed += 1
                self.clock += 1              # 每补一条走 1 tick（逐块拷贝）
        node.state = ReplicaState.ALIVE
        self.state_log.append((self.clock, name, node.state))
        self.resync_log.append({"node": name, "start": start, "end": self.clock,
                                "fixed": fixed})
        return fixed

    def consistent(self) -> bool:
        """三副本逐字节对账：所有非空存储的 sha256 完全一致。"""
        digests = []
        for node in [self.primary] + self.replicas:
            blob = b"".join(node.storage[k] for k in sorted(node.storage))
            digests.append(hashlib.sha256(blob).hexdigest())
        return len(set(digests)) == 1


# ============================================================
# Demo
# ============================================================

def run_demo(verbose: bool = True) -> ReplicaGroup:
    """演示剧本：正常写 10 条 -> 杀 1 副本 -> 降级写 5 条 -> resync -> 全员对账。

    verbose=False 静默返回复制组（viz.py 复用同一状态出图）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    group = ReplicaGroup(policy="degraded")
    say("=" * 62)
    say("Sync Replication Simulator -- Demo Mode (policy=degraded)\n"
        "  拓扑: 1 primary + 2 replica | 链路单程 2 tick | 本地写并行")
    say("=" * 62)

    # 1) 正常写 10 条
    say("\n--- [1] 正常写 10 条（全部 ack 才返回）---")
    for i in range(10):
        rec = group.write(i, f"data-lba-{i:02d}".encode())
        say(f"  write(lba={i:2d}) 完成于 tick {rec.done_at}，"
            f"acks={sorted(rec.acks)}")
    say(f"  三副本逐字节一致: {group.consistent()}")

    # 2) 杀掉 replica1
    say("\n--- [2] 注入故障: kill replica1 ---")
    group.kill("replica1")
    say(f"  tick {group.clock}: replica1 -> FAILED，副本数 3 -> 2（仍是多数派）")

    # 3) 降级写 5 条
    say("\n--- [3] 降级写 5 条（primary + replica2 继续）---")
    for i in range(10, 15):
        rec = group.write(i, f"data-lba-{i:02d}".encode())
        say(f"  write(lba={i:2d}) degraded={rec.degraded}，"
            f"完成于 tick {rec.done_at}（仅 {len(rec.acks)} 个 ack）")
    say(f"  replica1 落下 lba 10-14，降级窗口 [{group.degraded_windows[0]['start']}, ?) 待补")

    # 4) resync 差量补齐
    say("\n--- [4] replica1 恢复 -> resync 差量补齐 ---")
    group.revive("replica1")
    say(f"  tick {group.clock}: replica1 -> SYNCING，逐条对账校验和...")
    fixed = group.resync("replica1")
    say(f"  resync 逐条对账补齐 {fixed} 条（= 宕机期间落下的全部新写）")

    # 5) 全员对账
    say("\n--- [5] 全员对账 ---")
    same = len({group.read(n, 12) for n in group.nodes}) == 1
    say(f"  抽查 lba=12: 三节点读回相同 = {same}")
    say(f"  三副本逐字节一致: {group.consistent()}")
    w = group.degraded_windows[0]
    n_ok = sum(1 for r in group.records if not r.rejected)
    say(f"  总写入 {n_ok} 条 / 最终时钟 tick {group.clock} / 降级窗口 [{w['start']}, {w['end']})")

    # 6) strict 模式对照
    say("\n--- [6] 对照: policy=strict 时副本不足直接拒绝写 ---")
    strict = ReplicaGroup(policy="strict")
    for i in range(3):
        strict.write(i, b"x")
    strict.kill("replica2")
    rec = strict.write(99, b"nope")
    say(f"  strict + 2/3 副本: write(lba=99) rejected={rec.rejected}（宁可拒服不强写）")
    return group


if __name__ == "__main__":
    run_demo()
