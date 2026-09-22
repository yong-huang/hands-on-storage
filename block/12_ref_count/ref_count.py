"""
引用计数管理 — RefCount Manager

指纹索引（实验 11）认得出"同一个块"，却数不清"几个 LBA 在用它"。
多个 LBA 写相同内容时共享同一 PBA，物理块从"独占"变成"共享"——这时
谁也不能再原地改写它：引用者各写各的，就触发写时复制（COW）分裂。
决定块生死的账本是引用计数：inc_ref +1、dec_ref -1，减到 0 的块无人
引用，立即回收（并从指纹表摘除，防止后续"命中"一个已回收的块）。

核心概念:
- 共享: 相同内容只存一份，多个 LBA 的映射指向同一 PBA
- 引用计数: 每个物理块记录"被几个 LBA 引用"，inc/dec 必须严格成对
- COW 分裂: 重写共享块时分配新块给写者，旧块 ref-1，绝不原地改
- 归零回收: ref=0 即进回收列表，块的一生就此终结

用法: python3 ref_count.py   # 多 LBA 写重复数据 -> 共享 -> 逐个重写 -> 归零回收
"""

import hashlib
import random
from dataclasses import dataclass

SEED = 42          # 固定随机种子，输出可复现


def sha256_fingerprint(data: bytes) -> str:
    """数据块的 SHA-256 指纹（同实验 11：指纹即内容身份）。"""
    return hashlib.sha256(data).hexdigest()


@dataclass
class RefEvent:
    """一次引用计数事件：op 为 write / share / rewrite / cow。"""
    step: int
    op: str
    lba: int
    pba: int               # 事件主角（写者最终指向的 PBA）
    pba_old: int | None    # 重写前的旧 PBA（首次写为 None）
    ref_old: int           # 旧 PBA 事件前的引用数
    ref_after: int         # 主角 PBA 事件后的引用数
    note: str = ""


class RefCountManager:
    """引用计数账本：inc_ref/dec_ref/get_count，减到 0 触发回收。"""

    def __init__(self) -> None:
        self._counts: dict[int, int] = {}
        self.reclaimed: list[int] = []   # ref=0 被回收的 PBA 账单
        self.on_reclaim = None           # 可选回调（回收时的钩子）
        self.total_inc = 0               # 对账用：inc/dec 必须成对
        self.total_dec = 0

    def inc_ref(self, pba: int) -> int:
        """引用 +1，返回新计数值。"""
        self._counts[pba] = self._counts.get(pba, 0) + 1
        self.total_inc += 1
        return self._counts[pba]

    def dec_ref(self, pba: int) -> int:
        """引用 -1，返回新计数值；减到 0 的块进回收列表并触发回调。"""
        if self._counts.get(pba, 0) <= 0:
            raise KeyError(f"PBA {pba} 无引用可减")
        self._counts[pba] -= 1
        self.total_dec += 1
        if self._counts[pba] == 0:       # 无人引用 -> 回收
            self.reclaimed.append(pba)
            if self.on_reclaim:
                self.on_reclaim(pba)
        return self._counts[pba]

    def get_count(self, pba: int) -> int:
        """查询当前引用数（未登记的块为 0）。"""
        return self._counts.get(pba, 0)

    def stats(self) -> dict:
        """在册块数、共享块数（ref>1）、在账总引用、已回收块数。"""
        live = [c for c in self._counts.values() if c > 0]
        return {"live_blocks": len(live),
                "shared_blocks": sum(1 for c in live if c > 1),
                "total_refs": sum(live), "reclaimed": len(self.reclaimed)}


class SharedVolume:
    """LBA→PBA 卷：写相同内容自动共享，重写共享块触发 COW 分裂。

    fp2pba 复用"指纹即身份"（实验 11）：写入口先算指纹，同指纹即共享。
    """

    def __init__(self) -> None:
        self.refmgr = RefCountManager()
        self.lba_table: dict[int, int] = {}     # LBA -> PBA
        self.fp2pba: dict[str, int] = {}        # 指纹 -> PBA（发现共享）
        self.store: dict[int, bytes] = {}       # PBA -> 数据（模拟物理块）
        self.next_pba = 0
        self.events: list[RefEvent] = []
        self.snapshots: list[dict[int, int]] = []  # 每步后的 {PBA: ref} 快照
        # 回收时同步摘指纹——否则相同内容会"命中"一个已回收的块
        self.refmgr.on_reclaim = self._forget_pba

    def _forget_pba(self, pba: int) -> None:
        """回收回调：把该 PBA 的指纹从表里摘除。"""
        for fp, p in list(self.fp2pba.items()):
            if p == pba:
                del self.fp2pba[fp]

    def _allocate(self, data: bytes) -> int:
        pba = self.next_pba
        self.next_pba += 1
        self.store[pba] = data
        return pba

    def write_lba(self, lba: int, data: bytes) -> int:
        """写一个 LBA：命中指纹 -> 共享；未命中 -> 新块。旧映射 dec_ref。"""
        step = len(self.events) + 1
        fp = sha256_fingerprint(data)
        pba_old = self.lba_table.get(lba)
        ref_old = self.refmgr.get_count(pba_old) if pba_old is not None else 0

        if pba_old is not None and self.fp2pba.get(fp) == pba_old:
            # 同 LBA 重写相同内容：引用不变（idempotent，防止 inc/dec 泄漏）
            self.events.append(RefEvent(step, "rewrite", lba, pba_old,
                                        pba_old, ref_old, ref_old,
                                        "内容未变，引用不变"))
            self.snapshots.append(dict(self.refmgr._counts))
            return pba_old

        if fp in self.fp2pba:                        # 命中：内容重复，共享
            pba = self.fp2pba[fp]
            ref_after = self.refmgr.inc_ref(pba)
            op, note = "share", f"命中指纹，共享 PBA {pba}（ref={ref_after}）"
        else:                                        # 未命中：新块落盘
            pba = self._allocate(data)
            self.fp2pba[fp] = pba
            ref_after = self.refmgr.inc_ref(pba)
            op, note = "write", "新块落盘（ref=1，独占）"
            if pba_old is not None:
                op = "rewrite"
                if ref_old > 1:                      # 旧块仍被别人引用 -> COW
                    op = "cow"
                    note = (f"COW 分裂：旧 PBA {pba_old} ref "
                            f"{ref_old}->{ref_old - 1}，新块 ref=1")

        if pba_old is not None and pba_old != pba:
            self.refmgr.dec_ref(pba_old)             # 旧映射断开，引用 -1
            if self.refmgr.get_count(pba_old) == 0:
                note += f"；旧 PBA {pba_old} ref=0 已回收"
        self.lba_table[lba] = pba
        self.events.append(RefEvent(step, op, lba, pba, pba_old,
                                    ref_old, self.refmgr.get_count(pba), note))
        self.snapshots.append(dict(self.refmgr._counts))
        return pba

    def read_lba(self, lba: int) -> bytes:
        """按映射读回数据（验证无损用）。"""
        return self.store[self.lba_table[lba]]


def run_demo(verbose: bool = True) -> SharedVolume:
    """演示剧本：6 个 LBA 写重复数据形成共享 -> 逐个重写 -> COW 分裂 -> 归零回收。

    verbose=False 时静默返回终态卷（viz.py 与 verify 消费同一剧本）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(SEED)
    vol = SharedVolume()
    payloads = {tag: f"{tag}-{rng.randbytes(8).hex()}".encode()
                for tag in "ABC"}

    say("=" * 62)
    say("Refcount Manager -- Demo Mode")
    say("  幕一：6 个 LBA 写数据（A/B/C 各写多份）-> 共享形成")
    say("=" * 62)

    # [1] 共享形成：LBA0/2/4 写 A，LBA1/5 写 B，LBA3 写 C
    for lba, tag in [(0, "A"), (1, "B"), (2, "A"), (3, "C"), (4, "A"), (5, "B")]:
        vol.write_lba(lba, payloads[tag])
    say("\n--- [1] 写入后映射与引用 ---")
    for lba in sorted(vol.lba_table):
        pba = vol.lba_table[lba]
        say(f"  LBA {lba} -> PBA {pba}（ref={vol.refmgr.get_count(pba)}，"
            f"内容 {vol.store[pba][:1].decode()}）")
    a_pba = vol.lba_table[0]
    say(f"  共享组: PBA {a_pba} 被 3 个 LBA 引用（ref=3），"
        f"PBA {vol.lba_table[1]} ref=2，PBA {vol.lba_table[3]} 独占 ref=1")
    s = vol.refmgr.stats()
    say(f"  物理块从 6 个压缩到 {s['live_blocks']} 个：重复内容只存一份")

    # [2] 逐个重写：观察共享块的引用阶梯 3->2->1->0 与 COW 分裂
    say("\n--- [2] 幕二：逐个重写（新内容各不相同）---")
    say(f"  {'步':>3} {'LBA':>4} {'旧PBA':>6} {'新PBA':>6}  事件")
    for i, lba in enumerate([0, 2, 4, 1, 5, 3]):
        before = len(vol.events)
        vol.write_lba(lba, f"NEW-{i}".encode().ljust(32, b"."))
        ev = vol.events[before]
        say(f"  {ev.step:>3} {lba:>4} {str(ev.pba_old):>6} {ev.pba:>6}  "
            f"[{ev.op}] {ev.note}")

    # [3] 期末账本
    s = vol.refmgr.stats()
    say("\n--- [3] 期末账本 ---")
    say(f"  在册 {s['live_blocks']} 块 / 共享 {s['shared_blocks']} 组 / "
        f"在账引用 {s['total_refs']}（全部独占 ref=1）")
    say(f"  inc {vol.refmgr.total_inc} 次 / dec {vol.refmgr.total_dec} 次，"
        f"差额 {vol.refmgr.total_inc - vol.refmgr.total_dec}"
        f" = 在账引用 {s['total_refs']}（每笔 inc 都有一笔 dec 与之配对，"
        f"只是还没发生）")
    say(f"  回收列表: {vol.refmgr.reclaimed}"
        f" —— 三个老块引用归零，全部进了回收账单")
    say("结论：共享是写出来的，分离靠 COW；引用计数减到 0，块就死了。")
    return vol


if __name__ == "__main__":
    run_demo()
