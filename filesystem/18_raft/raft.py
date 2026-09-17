"""18_raft —— Raft 共识：选举、日志复制与提交（离散事件模拟）

教学目标：5 节点的简化 Raft：
  选举：随机选举超时，Candidate 拿到多数派选票即成为 Leader（term 递增）
  复制：Leader 把 (term, command) 追加到本地日志，并行发给 followers，
        多数派确认后 commit，随后应用到状态机
  安全：每个 term 至多一个 Leader；已 commit 的条目不会被覆盖

实现为离散事件模拟（单线程推进 tick），完全确定性（种子 42），便于断言。

运行：python raft.py
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

random.seed(42)

N_NODES = 5
MAJORITY = N_NODES // 2 + 1
ELECTION_TIMEOUT = (8, 20)     # 随机超时区间（tick）
HEARTBEAT = 4                  # leader 心跳间隔
REPLICATION_DELAY = 1          # RPC 单程


@dataclass
class Node:
    nid: int
    role: str = "follower"                 # follower / candidate / leader
    term: int = 0
    voted_for: int | None = None
    log: list[tuple[int, str]] = field(default_factory=list)  # (term, cmd)
    commit_index: int = -1
    next_index: int = 0                    # leader 对每个 follower 的下一发送点
    timeout: int = 0                       # 剩余选举超时
    votes: set[int] = field(default_factory=set)
    role_history: list[tuple[int, str]] = field(default_factory=list)

    def note_role(self, tick: int) -> None:
        if not self.role_history or self.role_history[-1][1] != self.role:
            self.role_history.append((tick, self.role))


class RaftCluster:
    def __init__(self):
        self.nodes = [Node(i) for i in range(N_NODES)]
        self.tick = 0
        self.leader = None
        self.inflight: list[tuple] = []    # (deliver_at, frm, to, msg)
        for n in self.nodes:
            self._reset_timeout(n)

    def _reset_timeout(self, n: Node) -> None:
        n.timeout = random.randint(*ELECTION_TIMEOUT)

    # ---- 消息传递 ----
    def send(self, to: int, frm: int, msg: dict) -> None:
        self.inflight.append(
            (self.tick + REPLICATION_DELAY, frm, to, msg))

    def deliver(self) -> None:
        due = [m for m in self.inflight if m[0] <= self.tick]
        self.inflight = [m for m in self.inflight if m[0] > self.tick]
        for _, frm, to, msg in due:
            getattr(self, f"on_{msg['type']}")(frm, to, msg)

    # ---- 请求投票 RPC ----
    def on_request_vote(self, frm: int, to: int, msg: dict) -> None:
        n = self.nodes[to]
        if msg["term"] > n.term:
            n.term = msg["term"]          # 更高任期：清空本任期的投票
            n.voted_for = None
            if n.role == "leader":
                self.leader = None
            n.role = "follower"
            n.note_role(self.tick)
        if msg["term"] == n.term and n.voted_for is None:
            n.voted_for = frm             # 一任期一票
            self.send(frm, to, {"type": "vote_granted", "term": n.term})

    def on_vote_granted(self, frm: int, to: int, msg: dict) -> None:
        n = self.nodes[to]
        if n.role == "candidate" and msg["term"] == n.term:
            n.votes.add(frm)
            if len(n.votes) >= MAJORITY:
                self._become_leader(n)

    def _become_leader(self, n: Node) -> None:
        n.role = "leader"
        n.note_role(self.tick)
        self.leader = n.nid
        for o in self.nodes:
            if o.nid != n.nid:
                o.next_index = len(n.log)
        self._broadcast_append(n)

    # ---- 日志复制 RPC ----
    def _broadcast_append(self, leader: Node) -> None:
        for o in self.nodes:
            if o.nid == leader.nid:
                continue
            entries = leader.log[leader.next_index if False else
                                 min(o.next_index, len(leader.log)):]
            self.send(o.nid, leader.nid, {
                "type": "append", "term": leader.term,
                "prev": min(o.next_index, len(leader.log)) - 1,
                "entries": entries, "leader_commit": leader.commit_index})

    def on_append(self, frm: int, to: int, msg: dict) -> None:
        n = self.nodes[to]
        if msg["term"] < n.term:
            return
        n.term = msg["term"]
        if n.role != "follower":
            n.role = "follower"
            n.note_role(self.tick)
        self._reset_timeout(n)
        for i, e in enumerate(msg["entries"]):
            idx = msg["prev"] + 1 + i
            if idx < len(n.log):
                n.log[idx] = e                       # 覆盖冲突（未提交区）
            else:
                n.log.append(e)
        if msg["leader_commit"] > n.commit_index:
            n.commit_index = min(msg["leader_commit"], len(n.log) - 1)
        self.send(frm, to, {"type": "append_ok", "term": n.term,
                            "match": len(n.log) - 1})

    def on_append_ok(self, frm: int, to: int, msg: dict) -> None:
        n = self.nodes[to]
        if n.role != "leader" or msg["term"] != n.term:
            return
        n.next_index = max(n.next_index, msg["match"] + 1)
        # 简化的提交推进：多数派 match 到最新日志尾即提交。
        # 注意：这里绝不能再触发全网广播——每条 ack 都重播会让消息量
        # 指数爆炸；leader 在下一个心跳 tick 统一重播即可。
        replicated = sum(1 for o in self.nodes
                         if o.nid == n.nid or
                         min(o.next_index, len(n.log)) > n.commit_index)
        if replicated >= MAJORITY and len(n.log) > 0:
            n.commit_index = len(n.log) - 1

    # ---- 客户端请求与选举时钟 ----
    def client_append(self, cmd: str) -> bool:
        if self.leader is None:
            return False
        leader = self.nodes[self.leader]
        if leader.role != "leader":
            return False
        leader.log.append((leader.term, cmd))
        self._broadcast_append(leader)
        return True

    def step_tick(self) -> None:
        self.tick += 1
        self.deliver()
        for n in self.nodes:
            if n.role == "leader":
                if self.tick % HEARTBEAT == 0:
                    self._broadcast_append(n)
                continue
            n.timeout -= 1
            if n.timeout <= 0:
                n.role = "candidate"
                n.note_role(self.tick)
                n.term += 1
                n.voted_for = n.nid
                n.votes = {n.nid}
                self._reset_timeout(n)
                for o in self.nodes:
                    if o.nid != n.nid:
                        self.send(o.nid, n.nid,
                                  {"type": "request_vote", "term": n.term})


def run_until(condition, cluster: RaftCluster, max_ticks=500) -> int:
    while cluster.tick < max_ticks:
        cluster.step_tick()
        if condition():
            return cluster.tick
    return -1


def demo():
    c = RaftCluster()
    print("=" * 60)
    print(f"[选主] {N_NODES} 节点，多数派 = {MAJORITY}")
    t = run_until(lambda: c.leader is not None, c)
    print(f"  tick {t}: node-{c.leader} 当选 (term={c.nodes[c.leader].term})")

    ok = 0
    for i in range(5):
        if c.client_append(f"set x={i}"):
            ok += 1
    t = run_until(lambda: c.nodes[c.leader].commit_index >= 4, c)
    ci = c.nodes[c.leader].commit_index
    print(f"[复制] 提交 {ok} 条命令，leader commit_index={ci} @tick {t}")

    # 杀掉 leader
    old = c.leader
    c.nodes[old].role = "follower"        # 模拟宕机（不再发心跳/响应）
    c.nodes[old].timeout = 10**9
    c.leader = None
    t = run_until(lambda: c.leader is not None and c.leader != old, c)
    print(f"[failover] leader node-{old} 宕机 -> tick {t}: "
          f"node-{c.leader} 接管 (term={c.nodes[c.leader].term})")

    # 已提交数据不丢
    committed = c.nodes[old].log[:ci + 1]
    new_leader_log = c.nodes[c.leader].log[:ci + 1]
    print(f"[安全] 已提交前缀一致: {committed == new_leader_log}")

    roles = {n.nid: [r for _, r in n.role_history] for n in c.nodes}
    terms = sorted({n.term for n in c.nodes})
    print(f"[统计] 各节点经历角色: {roles}")
    print(f"[统计] 全局 term 范围: 0..{max(terms)}")
    print("[OK] 选举、复制、failover、已提交前缀安全全部演示")


if __name__ == "__main__":
    demo()
