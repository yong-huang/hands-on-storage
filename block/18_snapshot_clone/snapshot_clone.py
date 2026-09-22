"""
快照克隆与差异比对 — Snapshot Clone & Diff

实验 17 的快照树解决了"多级共享"，但快照仍是只读保险片：想"从某个
时间点拉起一套可写副本"（测试验证、实验沙箱、数据回写）就需要**克隆**
（clone / 可写快照）。克隆创建时与源共享全部数据块（引用 +1、零拷贝），
此后双方写时才分配新块——克隆 ≈ 永不过期的快照 + 写时分配。

核心概念:
- 可写克隆: clone_from(snapshot) 初始全部共享源块，写时才 CoW 出新块
- diff 位图: diff_bitmap(a, b) 按 LBA 逐位标记两边内容不同的位置，
  popcount = 差异块数
- 空间对账: 快照基线块数 = 仍共享块数 + 已分叉块数；差异位图覆盖
  全部 LBA（含一侧稀疏的情况），popcount 即差异块数
- 引用纪律: 源快照永远读旧值——克隆/原卷的任何写入都不许动它的块

用法: python3 snapshot_clone.py   # 跑一遍演示剧本，打印克隆对账报告
"""

import random
from dataclasses import dataclass, field

BLOCK_SIZE = 4096
NUM_LBA = 32          # LBA 空间 0..31（原卷只写前 20 个，其余稀疏）


@dataclass
class Block:
    """块池里的不可变数据块，refcount = 引用它的视图数。"""
    data: bytes
    refcount: int = 1


class BlockStore:
    """refcount 块池：alloc / retain / release。"""

    def __init__(self):
        self.blocks: dict[int, Block] = {}
        self._next_bid = 0

    def alloc(self, data: bytes) -> int:
        bid = self._next_bid
        self._next_bid += 1
        self.blocks[bid] = Block(data.ljust(BLOCK_SIZE, b"\x00")[:BLOCK_SIZE])
        return bid

    def retain(self, bid: int) -> None:
        self.blocks[bid].refcount += 1

    def release(self, bid: int) -> None:
        blk = self.blocks[bid]
        blk.refcount -= 1
        if blk.refcount == 0:
            del self.blocks[bid]              # 归零出池：真正的空间回收


class BlockView:
    """卷 / 快照 / 克隆的公共底座：一张 lba -> block_id 映射表。"""

    def __init__(self, store: BlockStore, name: str):
        self.store = store
        self.name = name
        self.table: dict[int, int] = {}

    def read(self, lba: int) -> bytes:
        if lba not in self.table:
            return b"\x00" * BLOCK_SIZE       # 稀疏：未写读全零
        return self.store.blocks[self.table[lba]].data

    def write(self, lba: int, data: bytes) -> None:
        """块不可变 => 写 = 分配新块 + 旧块引用 -1（写时复制）。"""
        if not 0 <= lba < NUM_LBA:
            raise ValueError(f"LBA {lba} 越界")
        new_bid = self.store.alloc(data)
        if lba in self.table:
            self.store.release(self.table[lba])
        self.table[lba] = new_bid


class Snapshot(BlockView):
    """只读快照：write 直接拒绝（它是所有人的"旧值"基准）。"""

    def write(self, lba: int, data: bytes) -> None:
        raise TypeError(f"快照 {self.name} 只读，拒绝写入 LBA {lba}")


class Volume(BlockView):
    """原卷：可写，且能给自己拍快照。"""

    def snapshot(self, name: str) -> Snapshot:
        snap = Snapshot(self.store, name)
        for lba, bid in self.table.items():   # 全部共享：引用 +1，零拷贝
            self.store.retain(bid)
            snap.table[lba] = bid
        return snap


class Clone(BlockView):
    """可写克隆：从快照拉起，初始与源共享全部块。"""

    def __init__(self, store: BlockStore, name: str, source: Snapshot):
        super().__init__(store, name)
        self.source = source.name
        for lba, bid in source.table.items():  # 引用 +1：克隆不花一块新空间
            store.retain(bid)
            self.table[lba] = bid

    def exclusive_blocks(self) -> int:
        """克隆独占块数（refcount==1）：写时分配出来的那部分。"""
        return sum(1 for bid in self.table.values()
                   if self.store.blocks[bid].refcount == 1)


def clone_from(snapshot: Snapshot, name: str = "clone") -> Clone:
    """从快照创建可写克隆：初始全部共享源块（引用 +1）。"""
    return Clone(snapshot.store, name, snapshot)


def diff_bitmap(a: BlockView, b: BlockView) -> list[int]:
    """按 LBA 逐位比较两边内容：1 = 不同（含稀疏 vs 已写）。"""
    return [1 if a.read(i) != b.read(i) else 0 for i in range(NUM_LBA)]


def diff_stats(a: BlockView, b: BlockView) -> tuple[int, int, list[int]]:
    """(共享块数, 差异块数, 位图)。共享 = 两侧指向同一物理块的 LBA 数。"""
    bitmap = diff_bitmap(a, b)
    shared = sum(1 for i in range(NUM_LBA)
                 if a.table.get(i) is not None and a.table[i] == b.table.get(i))
    return shared, sum(bitmap), bitmap


@dataclass
class DemoState:
    """演示终态，供 viz.py 复用出图。"""
    vol: Volume
    snap: Snapshot
    clone: Clone
    vol_writes: list = field(default_factory=list)     # 克隆后原卷写的 LBA
    clone_writes: list = field(default_factory=list)   # 克隆写的 LBA
    shared: int = 0
    diff: int = 0
    bitmap: list = field(default_factory=list)


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：打快照 -> 克隆 -> 双边独立写 -> 位图比对 -> 数字对账。"""
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(2026)                 # 固定随机种子，输出可复现
    store = BlockStore()
    vol = Volume(store, "vol")
    say("=" * 60)
    say("Snapshot Clone & Diff -- Demo Mode")
    say("=" * 60)

    say("\n--- [1] 原卷写入 LBA 0-19（20 块基线数据）---")
    for i in range(20):
        vol.write(i, f"gen0-lba{i:02d}-{rng.randint(100, 999)}".encode())
    say(f"  块池: {len(store.blocks)} 块")

    say("\n--- [2] 打快照 snap1，再 clone_from 克隆 ---")
    snap = vol.snapshot("snap1")
    clone = clone_from(snap, "clone1")
    ref3 = sum(1 for b in store.blocks.values() if b.refcount == 3)
    say(f"  克隆创建后块池仍 {len(store.blocks)} 块；每块 refcount=3"
        f"（卷/快照/克隆）的有 {ref3} 块")
    same = all(vol.read(i) == clone.read(i) for i in range(NUM_LBA))
    say(f"  克隆与原卷逐块读比对（{NUM_LBA} 个 LBA）: {'全部一致' if same else '有差异!'}")

    say("\n--- [3] 双边独立写入：卷写 {3,8,15}，克隆写 {3,5,19,27} ---")
    vol_writes = [3, 8, 15]
    clone_writes = [3, 5, 19, 27]
    for i in vol_writes:
        vol.write(i, f"vol-w{i:02d}-{rng.randint(100, 999)}".encode())
    for i in clone_writes:
        clone.write(i, f"cln-w{i:02d}-{rng.randint(100, 999)}".encode())
    say(f"  克隆读 LBA8 = {clone.read(8).rstrip(b'\x00').decode()}  <- 卷的写入不影响克隆")
    say(f"  快照读 LBA3 = {snap.read(3).rstrip(b'\x00').decode()}  <- 两边写入都不动快照")

    say("\n--- [4] diff 位图比对 + 数字对账 ---")
    shared, diff, bitmap = diff_stats(vol, clone)
    marks = [str(i) for i in range(NUM_LBA) if bitmap[i]]
    say(f"  位图标记的 LBA: {','.join(marks)}")
    say(f"  差异块数 = 位图 popcount = {diff}")
    say(f"  共享块数 = {shared}（两侧仍指向同一物理块）")
    say(f"  对账: 快照基线 20 块 = 仍共享 {shared} + 已分叉 {20 - shared}")
    say(f"        差异 {diff} = 分叉 {20 - shared} + 克隆新写的稀疏位 LBA27")
    say(f"  克隆独占块 {clone.exclusive_blocks()} 个（写时分配），块池共 {len(store.blocks)} 块")

    return DemoState(vol=vol, snap=snap, clone=clone, vol_writes=vol_writes,
                     clone_writes=clone_writes, shared=shared, diff=diff,
                     bitmap=bitmap)


if __name__ == "__main__":
    run_demo()
