"""
写时复制（COW）快照 — Copy-on-Write Snapshot

快照 = "某个瞬间的卷映射 + 被钉住的块"。创建快照不拷贝任何数据：
冻结一份 lba→块号 映射副本，引用到的块 ref_count +1。之后写入发现
目标块 ref>1（有快照钉着）就写时复制：新块接新数据、旧块 ref-1 留
给快照；ref=1 原地覆盖。回滚 = 切回快照映射；删除 = 释放引用，ref
归零的块回收。

核心概念:
- 引用计数不变式: ref_count == 引用该块的映射数（卷 + 所有快照）
- 快照 O(1) 完成: 只拷映射、不拷数据，瞬间完成零空间
- 写时复制: 只有被改写的块才分裂出新版本，其余块继续共享

用法: python3 cow_snapshot.py   # 写入 -> snap1 -> COW 改写 -> snap2 -> 回滚 -> 删除回收
"""

from dataclasses import dataclass, field

LBA_COUNT = 16         # 卷的逻辑地址数
PAYLOAD_SIZE = 512     # 每块数据 512B（演示量级）


@dataclass
class Block:
    """物理块：数据 + 引用计数。ref_count == 引用它的映射数"""
    block_id: int
    data: bytes
    ref_count: int = 1


@dataclass
class SpaceEvent:
    """空间演化事件：卷每动一步，账本记一笔"""
    label: str
    alive_blocks: int
    alive_bytes: int


class CowVolume:
    """以卷为中心的 COW 快照：块存储（ref_count）+ 卷映射（lba→块号）"""

    def __init__(self, lba_count: int = LBA_COUNT) -> None:
        self.lba_count = lba_count
        self.blocks: dict[int, Block] = {}
        self.volume: dict[int, int] = {}          # lba -> block_id
        self.snapshots: dict[str, dict[int, int]] = {}
        self._next_id: int = 0
        self.recycled: list[int] = []             # ref 归零被回收的块

    # ---- 基础设施 ----
    def _alloc(self, data: bytes) -> int:
        bid = self._next_id
        self._next_id += 1
        self.blocks[bid] = Block(block_id=bid, data=data)
        return bid

    def alive_bytes(self) -> int:
        return sum(len(b.data) for b in self.blocks.values())

    # ---- 写路径：COW 的心脏 ----
    def write(self, lba: int, data: bytes) -> str:
        """写一个 LBA。返回 'new' | 'inplace' | 'cow'"""
        if not 0 <= lba < self.lba_count:
            raise ValueError(f"LBA {lba} out of range [0, {self.lba_count})")
        old = self.volume.get(lba)
        if old is None:                            # 全新 LBA：直接分配
            self.volume[lba] = self._alloc(data)
            return "new"
        blk = self.blocks[old]
        if blk.ref_count > 1:                      # 有快照钉着：COW
            blk.ref_count -= 1                     # 旧块留给快照
            self.volume[lba] = self._alloc(data)   # 新块接新数据
            return "cow"
        blk.data = data                            # ref==1：原地写
        return "inplace"

    # ---- 快照三操作 ----
    def snapshot_create(self, name: str) -> None:
        """冻结当前映射副本，引用到的块全部 +1（只拷映射，不拷数据）"""
        snap = dict(self.volume)
        self.snapshots[name] = snap
        for bid in set(snap.values()):
            self.blocks[bid].ref_count += 1

    # ---- 引用释放：ref-1，归零当场回收（回滚/删除共用） ----
    def _release(self, bids: set[int]) -> list[int]:
        """对一批块引用 -1，ref 归零的块当场回收；返回被回收的块号"""
        freed: list[int] = []
        for bid in sorted(bids):
            blk = self.blocks[bid]
            blk.ref_count -= 1
            if blk.ref_count == 0:
                del self.blocks[bid]
                self.recycled.append(bid)
                freed.append(bid)
        return freed

    def snapshot_rollback(self, name: str) -> list[int]:
        """回滚：卷先释放当前引用（丢弃快照之后的版本），映射切回快照"""
        freed = self._release(set(self.volume.values()))
        self.volume = dict(self.snapshots[name])
        for bid in set(self.volume.values()):
            self.blocks[bid].ref_count += 1
        return freed

    def snapshot_delete(self, name: str) -> list[int]:
        """删除快照：释放引用，ref 归零的块当场回收，返回被回收的块号"""
        snap = self.snapshots.pop(name)
        return self._release(set(snap.values()))

    # ---- 读路径 ----
    def read(self, lba: int) -> bytes:
        return self.blocks[self.volume[lba]].data

    def read_snapshot(self, name: str, lba: int) -> bytes:
        return self.blocks[self.snapshots[name][lba]].data

    # ---- 审计：引用计数不变式 ----
    def check_invariant(self) -> bool:
        """数一遍所有映射（卷 + 快照），应与每块的 ref_count 严格相等"""
        expect: dict[int, int] = {}
        for mapping in [self.volume, *self.snapshots.values()]:
            for bid in mapping.values():
                expect[bid] = expect.get(bid, 0) + 1
        return (set(self.blocks) == set(expect)
                and all(blk.ref_count == expect[bid]
                        for bid, blk in self.blocks.items()))


@dataclass
class DemoState:
    """演示终态：viz.py 重建出图所需的全部状态"""
    vol: CowVolume
    snap1_map: dict[int, int]
    snap2_map: dict[int, int]          # 删除 snap2 前留档的映射
    block_labels: dict[int, str]       # bid -> 版本标签（如 v1@lba0）
    events: list[SpaceEvent] = field(default_factory=list)


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：写入 -> snap1 -> COW 改写 -> snap2 -> 回滚 snap1 -> 删除 snap2。

    verbose=False 时静默返回状态（viz.py 与 verify 复用同一剧本）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    def data(ver: int, lba: int) -> bytes:
        return f"v{ver}@lba{lba}".ljust(PAYLOAD_SIZE, ".").encode()

    vol = CowVolume()
    labels: dict[int, str] = {}
    events: list[SpaceEvent] = []

    def mark(label: str):
        events.append(SpaceEvent(label, len(vol.blocks), vol.alive_bytes()))

    def show():
        say("  块账本: " + ", ".join(
            f"#{bid}(refs={b.ref_count})"
            for bid, b in sorted(vol.blocks.items())))
        say(f"  活跃 {len(vol.blocks)} 块 / {vol.alive_bytes()}B，已回收 {len(vol.recycled)} 块")

    say("=" * 62)
    say("COW Snapshot -- Demo Mode")
    say(f"  卷 {LBA_COUNT} 个 LBA，块 {PAYLOAD_SIZE}B，剧本：写入 -> snap1 -> COW -> snap2 -> 回滚 -> 删除")
    say("=" * 62)

    # [1] 初始写入 lba0-3：4 个新块
    for lba in range(4):
        vol.write(lba, data(1, lba))
        labels[vol.volume[lba]] = f"v1@lba{lba}"
    mark("初始写入\nlba0-3")
    say("\n--- [1] 初始写入 lba0-3（v1，全部 'new'） ---")
    show()

    # [2] 创建快照 snap1：只冻结映射，零拷贝
    vol.snapshot_create("snap1")
    mark("创建快照\nsnap1")
    say("\n--- [2] snapshot_create('snap1')：冻结映射 + 引用+1，零拷贝 ---")
    show()
    say(f"  快照只拷了一份映射 dict（{len(vol.snapshots['snap1'])} 条），数据块一个都没复制，活跃空间纹丝不动")

    # [3] 改写 lba1、lba2：目标块 refs=2，触发 COW
    for lba in (1, 2):
        mode = vol.write(lba, data(2, lba))
        labels[vol.volume[lba]] = f"v2@lba{lba}"
        assert mode == "cow"
    mark("COW 改写\nlba1/lba2")
    say("\n--- [3] 改写 lba1/lba2（v2）：目标块 refs>1，两次 COW ---")
    show()
    say("  旧块 #1/#2 refs 2->1 留给 snap1；新块 #4/#5 接 v2 数据")

    # [4] 快照内容不受改写影响
    def tag(b: bytes) -> str:
        return b[:7].decode() + "…(" + str(len(b)) + "B)"

    say("\n--- [4] 读回验证：snap1 里的 lba1 还是旧版本 ---")
    say(f"  snap1 读 lba1 = {tag(vol.read_snapshot('snap1', 1))}"
        f" | 卷读 lba1 = {tag(vol.read(1))}")

    # [5] 在 COW 后的卷上再拍 snap2
    vol.snapshot_create("snap2")
    mark("创建快照\nsnap2")
    say("\n--- [5] snapshot_create('snap2')：冻结 v2 版映射，又是零拷贝 ---")
    show()

    # [6] 回滚到 snap1：切回旧映射
    snap2_map = dict(vol.snapshots["snap2"])       # 删除前留档给 viz
    vol.snapshot_rollback("snap1")
    mark("回滚到\nsnap1")
    say("\n--- [6] snapshot_rollback('snap1')：映射切回 v1 版块 ---")
    show()
    say(f"  卷读 lba1 = {tag(vol.read(1))}（v2 块 #4/#5 只剩 snap2 在引用，refs=1）")

    # [7] 删除 snap2：独占的 v2 块回收
    freed = vol.snapshot_delete("snap2")
    mark("删除 snap2\n回收独占块")
    say("\n--- [7] snapshot_delete('snap2')：独占块 refs 归零回收 ---")
    show()
    say(f"  回收 {len(freed)} 块: {freed}（snap2 独占的 v2 块）；snap1 与卷共享的 v1 块安然无恙")
    say(f"  引用计数不变式: {'成立' if vol.check_invariant() else '破坏！'}")

    return DemoState(vol=vol, snap1_map=dict(vol.snapshots["snap1"]),
                     snap2_map=snap2_map, block_labels=labels, events=events)


if __name__ == "__main__":
    run_demo()
