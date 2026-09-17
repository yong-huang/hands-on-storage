"""19_paxos —— Paxos：两阶段共识与提案者竞争（离散事件模拟）

教学目标：单个共识实例上的经典 Paxos：
  Phase 1  Prepare(n) -> Promise(n, accepted)   多数派承诺不再接受更小编号
  Phase 2  Accept(n, v) -> Accepted(n, v)       多数派接受后"已选定"(chosen)
两个 Proposer 竞争时的行为：编号低者会被 Promise 顶掉、被迫重试；后到者
会"尊重先到值"。Safety（至多一个值被选定）由此成立；交错重试可能活锁
——这正是实践中固定一个 Leader Proposer 的原因。

运行：python paxos.py
"""
from __future__ import annotations

from dataclasses import dataclass, field

N_ACCEPTORS = 5
MAJORITY = 3


@dataclass
class Acceptor:
    promised: int = 0                        # 已承诺的最高提案号
    accepted: tuple[int, str] | None = None  # (编号, 值)

    def prepare(self, n: int) -> tuple[bool, tuple | None]:
        if n > self.promised:
            self.promised = n
            return True, self.accepted       # 承诺，交出已接受值（若有）
        return False, None

    def accept(self, n: int, v: str) -> bool:
        if n >= self.promised:               # 承诺未被更高编号推翻
            self.accepted = (n, v)
            return True
        return False


@dataclass
class Proposer:
    pid: int
    value: str
    round_no: int = 0                        # 同 pid 内递增，保证编号唯一

    def proposal_number(self, attempt: int) -> int:
        return attempt * 100 + self.pid      # 唯一且单调


def run_round(proposers: list[Proposer], acceptors: list[Acceptor],
              stagger: dict[int, int], max_ticks: int = 40):
    """单实例共识。返回 (chosen_value | None, events)"""
    events: list[str] = []
    # phase: idle -> preparing -> accepting -> done
    st = {p.pid: {"phase": "idle", "n": 0, "value": None, "promises": 0,
                  "okays": 0, "max_accepted": None, "attempt": 0,
                  "start": stagger[p.pid]}
          for p in proposers}

    for tick in range(max_ticks):
        # ---- 发起 / 重试 ----
        for p in proposers:
            s = st[p.pid]
            if s["phase"] == "idle" and tick >= s["start"]:
                s["attempt"] += 1
                s["n"] = p.proposal_number(s["attempt"])
                s["phase"] = "preparing"
                s["promises"] = 0
                s["max_accepted"] = None
                events.append(f"t{tick:02d} P{p.pid} Prepare(n={s['n']})")
            # Phase1 被拒或无进展 -> 更高编号重来
            elif s["phase"] == "preparing" and tick - s["start"] > 4:
                s["phase"] = "idle"

        # ---- Phase 1: Prepare -> Promise ----
        if tick % 2 == 1:                    # RPC 在奇数 tick 送达
            for a_id, a in enumerate(acceptors):
                for p in proposers:
                    s = st[p.pid]
                    if s["phase"] != "preparing":
                        continue
                    ok, acc = a.prepare(s["n"])
                    if ok:
                        s["promises"] += 1
                        if acc and (s["max_accepted"] is None
                                    or acc[0] > s["max_accepted"][0]):
                            s["max_accepted"] = acc
                        events.append(f"t{tick:02d}   A{a_id} "
                                      f"Promise(n={s['n']})")
                        if acc:
                            events.append(f"t{tick:02d}   A{a_id} 交出已接受值"
                                          f" {acc}")
                    else:
                        events.append(f"t{tick:02d}   A{a_id} "
                                      f"RejectPrepare(n={s['n']})")

        # ---- Phase 1 完成 -> 进 Phase 2 ----
        for p in proposers:
            s = st[p.pid]
            if s["phase"] == "preparing" and s["promises"] >= MAJORITY:
                s["value"] = (s["max_accepted"][1] if s["max_accepted"]
                              else p.value)
                if s["max_accepted"]:
                    events.append(f"t{tick:02d} P{p.pid} 尊重先到值 "
                                  f"'{s['value']}'")
                s["phase"] = "accepting"
                s["okays"] = 0
                events.append(f"t{tick:02d} P{p.pid} Accept(n={s['n']}, "
                              f"v='{s['value']}')")

        # ---- Phase 2: Accept -> Accepted ----
        if tick % 2 == 1:
            for a_id, a in enumerate(acceptors):
                for p in proposers:
                    s = st[p.pid]
                    if s["phase"] != "accepting":
                        continue
                    if a.accept(s["n"], s["value"]):
                        s["okays"] += 1
                        events.append(f"t{tick:02d}   A{a_id} "
                                      f"Accepted('{s['value']}')")
                    else:
                        events.append(f"t{tick:02d}   A{a_id} "
                                      f"RejectAccept(n={s['n']})")

        # ---- 多数派 Accepted -> chosen ----
        for p in proposers:
            s = st[p.pid]
            if s["phase"] == "accepting" and s["okays"] >= MAJORITY:
                events.append(f"t{tick:02d} ★ CHOSEN '{s['value']}' "
                              f"(by P{p.pid})")
                return s["value"], events
    return None, events


def demo():
    print("=" * 60)
    print("[场景一] 单 Proposer，无竞争")
    value, events = run_round([Proposer(0, "SET x=1")],
                              [Acceptor() for _ in range(N_ACCEPTORS)],
                              {0: 0})
    for e in events:
        print("  " + e)
    print(f"  => chosen = {value!r}\n")

    print("[场景二] 两个 Proposer 同拍竞争（值 'A' vs 'B'）")
    value, events = run_round([Proposer(0, "A"), Proposer(1, "B")],
                              [Acceptor() for _ in range(N_ACCEPTORS)],
                              {0: 0, 1: 0})
    for e in events:
        print("  " + e)
    print(f"  => chosen = {value!r}")
    print("  后到者要么尊重已接受值，要么以更高编号重试——Safety："
          "一个实例至多一个值被选定。")


if __name__ == "__main__":
    demo()
