"""
块设备映射表 — Block Device Mapping Table (LBA -> PBA)

模拟 SSD FTL 的核心：逻辑块地址(LBA)与物理块地址(PBA)的映射。

核心概念:
- LBA: 逻辑块地址，上层（文件系统/应用）看到并操作的地址
- PBA: 物理块地址，真正的存储介质位置
- 映射表: lba -> pba 的动态字典，类似 SSD 的 flash translation layer
- flash 不能就地覆盖写 → 新写落新 PBA，旧 PBA 变 stale（垃圾）
- 物理块三态: FREE / ACTIVE(被引用) / STALE(已释放、数据待回收)

用法: python3 block_mapping.py   # 跑一遍 SSD 生命周期剧本，打印映射统计
"""

import random
from typing import Optional

NUM_LBA = 64   # 逻辑块数（对上层可见）
NUM_PBA = 80   # 物理块数（含 16 块预留，模拟 SSD 的 spare 区）

ST_FREE, ST_ACTIVE, ST_STALE = 0, 1, 2


class BlockMapping:
    """LBA -> PBA 映射表，支持动态映射更新和查询。"""

    def __init__(self, num_lba: int, num_pba: int):
        self.num_lba = num_lba
        self.num_pba = num_pba
        self.table: dict[int, int] = {}       # lba -> pba
        self.active: set[int] = set()         # 被引用的物理块
        self.stale: set[int] = set()          # 已释放但数据仍在（垃圾）
        self.free: set[int] = set(range(num_pba))
        self.alloc_next = 0                   # 顺序分配指针
        self.history: list[dict] = []         # 每次操作记录
        self.snapshots: list[list[int]] = []  # 每步的物理块状态快照
        self.step = 0

    def pba_state(self, pba: int) -> int:
        if pba in self.active:
            return ST_ACTIVE
        if pba in self.stale:
            return ST_STALE
        return ST_FREE

    def _snapshot(self):
        self.snapshots.append([self.pba_state(p) for p in range(self.num_pba)])

    def map(self, lba: int, pba: Optional[int] = None) -> int:
        """建立 lba->pba 映射；pba 缺省时自动分配一个空闲物理块。"""
        if lba < 0 or lba >= self.num_lba:
            raise ValueError(f"LBA {lba} out of range")
        self.step += 1
        old = self.table.get(lba)
        if pba is None:
            pba = self._alloc()
        if pba in self.active:
            raise ValueError(f"PBA {pba} already active")
        if old is not None:                  # 旧映射的物理块变 stale
            self.active.discard(old)
            self.stale.add(old)
        self.table[lba] = pba
        self.active.add(pba)
        self.free.discard(pba)
        self.stale.discard(pba)
        self.history.append({"step": self.step, "op": "map",
                             "lba": lba, "pba": pba, "old": old})
        self._snapshot()
        return pba

    def get(self, lba: int) -> Optional[int]:
        """查询 lba 当前映射到的物理块；未映射返回 None。"""
        return self.table.get(lba)

    def unmap(self, lba: int) -> Optional[int]:
        """解除映射，物理块释放为 stale（数据仍占着，等回收）。"""
        self.step += 1
        pba = self.table.pop(lba, None)
        if pba is not None:
            self.active.discard(pba)
            self.stale.add(pba)
            self.history.append({"step": self.step, "op": "unmap",
                                 "lba": lba, "pba": pba, "old": pba})
            self._snapshot()
        return pba

    def _alloc(self) -> int:
        # 先取 FREE；空闲用尽后复用 stale 块（模拟垃圾回收）
        for start in (self.alloc_next, 0):
            for p in range(start, self.num_pba):
                if p in self.free:
                    self.alloc_next = p + 1
                    return p
        if self.stale:
            p = min(self.stale)
            self.stale.remove(p)
            return p
        raise RuntimeError("no free PBA")

    def stats(self) -> dict:
        return {"mapped": len(self.table), "free": len(self.free),
                "stale": len(self.stale), "active": len(self.active),
                "steps": self.step}


def run_demo(verbose: bool = True) -> BlockMapping:
    """模拟 SSD 生命周期：顺序写 → 热点更新 → 随机扩展 → 删除 → 复用。

    返回演完剧本的映射表（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    random.seed(7)
    m = BlockMapping(NUM_LBA, NUM_PBA)

    say("========== 1. 顺序写入（LBA 0-39 -> PBA 0-39）==========")
    for lba in range(40):
        m.map(lba)

    say("========== 2. 热点更新 15 次（就地更新 → 新 PBA，旧块变 stale）==========")
    for _ in range(15):
        m.map(random.randrange(40))

    say("========== 3. 随机扩展 12 次（写入更高 LBA）==========")
    for _ in range(12):
        m.map(random.randrange(40, NUM_LBA))

    say("========== 4. 删除 8 个块（unmap → 物理块释放为 stale）==========")
    for lba in random.sample(range(NUM_LBA), 8):
        m.unmap(lba)

    say("========== 5. 随机写 15 次（含复用 stale 空闲块）==========")
    for _ in range(15):
        m.map(random.randrange(NUM_LBA))

    s = m.stats()
    say("========== 结果 ==========")
    say(f"  映射条目 : {s['mapped']}/{NUM_LBA}")
    say(f"  物理块   : active={s['active']}  stale={s['stale']}  free={s['free']}")
    say("  查询演示 :")
    for lba in [0, 7, 31, 63]:
        say(f"    get({lba}) -> {m.get(lba)}")
    return m


if __name__ == "__main__":
    run_demo()
