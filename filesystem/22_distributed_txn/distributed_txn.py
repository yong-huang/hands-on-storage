"""22 · distributed_txn —— 2PC 与 Saga：跨节点事务的两种命运

教学目标：一个事务要改 A、B、C 三个节点的数据，怎么保证"要么全做、要么
全不做"？
  2PC：协调者先问所有参与者"能否提交"（Prepare），全 Yes 才下发 Commit。
       原子性完美，但协调者挂了参与者会卡在"锁定"状态（阻塞）。
  Saga：把事务拆成一串本地事务 + 补偿动作，失败时逆序补偿。
       不阻塞、高可用，但中间态对外可见（没有隔离性）。

本实验注入"第三个参与者提交时失败"，对照两种协议的命运。

运行：python 22_distributed_txn.py
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Participant:
    name: str
    committed: dict = field(default_factory=dict)
    locked: dict = field(default_factory=dict)
    fail_on_prepare: bool = False
    fail_on_commit: bool = False

    def prepare(self, key: str, value: str) -> bool:
        if self.fail_on_prepare:
            return False
        self.locked[key] = value          # 锁定资源（未对外可见）
        return True

    def commit(self, key: str) -> bool:
        if self.fail_on_commit:
            return False
        if key in self.locked:
            self.committed[key] = self.locked.pop(key)
            return True
        return False

    def abort(self, key: str) -> None:
        self.locked.pop(key, None)        # 释放锁，数据回滚


def two_pc(participants: list[Participant], key: str, value: str) -> dict:
    """两阶段提交：Prepare 全 Yes -> Commit；否则 Abort"""
    trace = []
    # Phase 1
    votes = []
    for p in participants:
        ok = p.prepare(key, f"{value}@{p.name}")
        votes.append(ok)
        trace.append(f"  prepare({p.name}) -> {'YES' if ok else 'NO'}")
    if all(votes):
        # Phase 2
        for p in participants:
            ok = p.commit(key)
            trace.append(f"  commit({p.name}) -> {'OK' if ok else 'FAIL'}")
            if not ok:
                trace.append("  !! 协调者已决定 commit，该参与者却失败："
                             "阻塞/需人工介入（2PC 的脆弱点）")
                return {"outcome": "IN-DOUBT", "trace": trace}
        trace.append("  => COMMITTED（全量原子生效）")
        return {"outcome": "COMMITTED", "trace": trace}
    for p in participants:
        p.abort(key)
    trace.append("  => ABORTED（全部回滚，原子性保住）")
    return {"outcome": "ABORTED", "trace": trace}


@dataclass
class SagaStep:
    action: str
    compensate: str


def saga(participants: dict[str, Participant], steps: list[tuple[SagaStep, str, str]],
         fail_at: str) -> dict:
    """Saga：顺序执行本地事务；失败时逆序补偿已完成的步骤"""
    trace, done, failed = [], [], False
    for step, target, arg in steps:
        p = participants[target]
        if target == fail_at:
            trace.append(f"  {step.action}({target}) -> FAIL")
            failed = True
            break
        p.committed[step.action] = arg
        done.append((step, target, arg))
        trace.append(f"  {step.action}({target}) -> OK")
    if failed:
        for step, target, arg in reversed(done):   # 仅失败时逆序补偿
            participants[target].committed.pop(step.action, None)
            trace.append(f"  compensate: {step.compensate}({target}) -> OK")
        trace.append("  => COMPENSATED（最终一致：中间态曾被外界看到）")
        return {"outcome": "COMPENSATED", "trace": trace}
    trace.append("  => ALL STEPS OK（无补偿发生）")
    return {"outcome": "SUCCEEDED", "trace": trace}


def demo():
    print("=" * 60)
    print("[场景] 转账：A 扣 100，B 加 100，C 记流水（C 提交时故障）\n")

    print("--- 2PC：C 在 prepare 阶段失败 ---")
    parts = [Participant("A"), Participant("B"), Participant("C",
             fail_on_prepare=True)]
    r = two_pc(parts, "txn1", "transfer-100")
    for line in r["trace"]:
        print(line)
    print(f"  结局: {r['outcome']} | A/B committed: "
          f"{[p.committed for p in parts if p.name in 'AB']}\n")

    print("--- 2PC：C 在 commit 阶段失败（更危险）---")
    parts = [Participant("A"), Participant("B"),
             Participant("C", fail_on_commit=True)]
    r = two_pc(parts, "txn1", "transfer-100")
    for line in r["trace"]:
        print(line)
    print(f"  结局: {r['outcome']} | A 的 committed={parts[0].committed}\n")

    print("--- Saga：三步走，第 3 步失败，逆序补偿前两步 ---")
    parts = {"A": Participant("A"), "B": Participant("B"), "C": Participant("C")}
    steps = [
        (SagaStep("debit", "credit-back"), "A", "100"),
        (SagaStep("credit", "debit-back"), "B", "100"),
        (SagaStep("log", "delete-log"), "C", "record"),
    ]
    r = saga(parts, steps, fail_at="C")
    for line in r["trace"]:
        print(line)
    print(f"  A 的最终 committed: {parts['A'].committed}（扣款被补偿退回）")


if __name__ == "__main__":
    demo()
