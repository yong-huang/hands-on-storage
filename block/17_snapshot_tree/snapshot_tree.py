"""
快照树与级联快照 — Snapshot Tree

实验 16 的 CoW 快照是一条独苗链：一个卷只挂一条直线历史。真实存储系统
（btrfs subvolume、ZFS、企业阵列）把快照组织成**树**：任何快照都可以
再分叉出子快照，"谁依赖谁"由树结构显式管理。

核心概念:
- 块池 + 引用计数: 数据块不可变（写 = 分配新块），refcount 记录
  "当前有几个节点引用这块"
- 快照树: create() 从工作卷拍快照（挂在卷根下）；branch() 从任意快照
  再分叉；节点带 parent / children
- 删除语义（二选一里的"拒绝"路线）: 叶子可删——独占块 refcount 归零、
  出池回收；有子节点的中间快照必须拒绝删除（子快照还依赖它的共享块）
- 空间口径: 每快照占用 = 独占块数（refcount==1），共享块不计入——
  多级快照"几乎不额外占空间"的来源

用法: python3 snapshot_tree.py   # 跑一遍演示剧本，打印快照树报告
"""

import random
from dataclasses import dataclass, field

BLOCK_SIZE = 4096   # 4KB per block
NUM_LBA = 16        # 卷的 LBA 空间：0..15
VOLUME = "volume"   # 树根 = 工作卷本身


@dataclass
class PoolBlock:
    """块池里的一个不可变数据块，refcount = 引用它的节点数。"""
    data: bytes
    refcount: int = 1


@dataclass
class SnapNode:
    """快照树节点：table 是该节点视角的 lba -> block_id 映射。"""
    name: str
    parent: str | None
    children: list[str] = field(default_factory=list)
    table: dict[int, int] = field(default_factory=dict)


@dataclass
class DemoState:
    """演示终态 + 删除前关键现场，供 viz.py 复用出图。"""
    tree: "SnapshotTree"
    pre_nodes: dict            # name -> {"parent":..., "children":[...]}
    pre_usage: dict            # name -> (独占块数, 共享块数)
    deleted: dict              # name -> 回收的独占块数
    pool_size_before: int
    pool_size_after: int


class SnapshotTree:
    """以树形结构管理快照：create / branch / delete + refcount 块池。"""

    def __init__(self, num_lba: int = NUM_LBA):
        self.num_lba = num_lba
        self.pool: dict[int, PoolBlock] = {}
        self._next_bid = 0
        self.nodes: dict[str, SnapNode] = {VOLUME: SnapNode(VOLUME, None)}

    # ---- 块池原语 ----
    def _alloc(self, data: bytes) -> int:
        bid = self._next_bid
        self._next_bid += 1
        self.pool[bid] = PoolBlock(data.ljust(BLOCK_SIZE, b"\x00")[:BLOCK_SIZE])
        return bid

    def _unref(self, bid: int) -> int:
        """引用 -1；归零则出池回收。返回释放的块数（0 或 1）。"""
        blk = self.pool[bid]
        blk.refcount -= 1
        if blk.refcount == 0:
            del self.pool[bid]
            return 1
        return 0

    # ---- 树操作 ----
    def create(self, name: str) -> SnapNode:
        """从工作卷当前状态拍快照（一级快照，父 = 卷根）。"""
        return self._fork(name, VOLUME)

    def branch(self, name: str, parent: str) -> SnapNode:
        """从已有快照分叉子快照（级联快照）。"""
        if parent not in self.nodes:
            raise KeyError(f"父快照 {parent} 不存在")
        return self._fork(name, parent)

    def _fork(self, name: str, parent: str) -> SnapNode:
        if name in self.nodes:
            raise KeyError(f"节点 {name} 已存在")
        node = SnapNode(name, parent)
        src = self.nodes[parent].table
        for lba, bid in src.items():          # 全部共享：引用 +1，不拷数据
            self.pool[bid].refcount += 1
            node.table[lba] = bid
        self.nodes[name] = node
        self.nodes[parent].children.append(name)
        return node

    def delete(self, name: str) -> int:
        """删除叶子快照：回收其独占块；有子节点的中间快照拒绝删除。"""
        node = self.nodes.get(name)
        if node is None:
            raise KeyError(f"快照 {name} 不存在")
        if name == VOLUME:
            raise RuntimeError("工作卷不是快照，不能 delete")
        if node.children:
            raise RuntimeError(
                f"拒绝删除 {name}：子快照 {','.join(node.children)} 仍依赖它")
        freed = sum(self._unref(bid) for bid in node.table.values())
        self.nodes[node.parent].children.remove(name)
        del self.nodes[name]
        return freed

    # ---- 读写 ----
    def write(self, node: str, lba: int, data: bytes) -> None:
        """写任意节点（卷或可写快照）：块不可变 => 分配新块 + 旧块引用 -1。"""
        nd = self.nodes[node]
        if not 0 <= lba < self.num_lba:
            raise ValueError(f"LBA {lba} 越界")
        new_bid = self._alloc(data)
        if lba in nd.table:
            self._unref(nd.table[lba])
        nd.table[lba] = new_bid

    def read(self, node: str, lba: int) -> bytes:
        nd = self.nodes[node]
        if lba not in nd.table:
            return b"\x00" * BLOCK_SIZE       # 稀疏：未写读全零
        return self.pool[nd.table[lba]].data

    # ---- 空间口径 ----
    def usage(self, name: str) -> tuple[int, int]:
        """(独占块数, 共享块数)：独占 = refcount==1，共享块不计入占用。"""
        excl = sum(1 for bid in self.nodes[name].table.values()
                   if self.pool[bid].refcount == 1)
        return excl, len(self.nodes[name].table) - excl

    def accounting(self) -> tuple[int, int, int]:
        """全局对账：(Σ各节点独占, 共享块种数, 池大小)。三者满足
        池大小 = Σ独占 + 共享种数——每个块恰好被数一次。"""
        excl = sum(self.usage(n)[0] for n in self.nodes)
        shared_kinds = sum(1 for b in self.pool.values() if b.refcount > 1)
        return excl, shared_kinds, len(self.pool)


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：卷 -> s1 -> 分叉 s2a/s2b -> 各自写入 -> 删中间被拒
    -> 删叶子回收独占块。verbose=False 静默返回 viz 所需状态。"""
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(2026)                 # 固定随机种子，输出可复现
    tree = SnapshotTree()
    say("=" * 60)
    say("Snapshot Tree -- Demo Mode")
    say("=" * 60)

    say("\n--- [1] 卷写入 LBA 0-7（8 块基线数据）---")
    for i in range(8):
        tree.write(VOLUME, i, f"gen0-lba{i:02d}-{rng.randint(1000, 9999)}".encode())
    say(f"  块池: {len(tree.pool)} 块（全部独占于卷）")

    say("\n--- [2] create s1，再从 s1 分叉 s2a / s2b ---")
    tree.create("s1")
    tree.branch("s2a", "s1")
    tree.branch("s2b", "s1")
    for n in ("volume", "s1", "s2a", "s2b"):
        say(f"  {n:>6}: 独占 {tree.usage(n)[0]} 块 / 共享 {tree.usage(n)[1]} 块")
    say(f"  块池仍为 {len(tree.pool)} 块——三次快照零数据拷贝，只有引用 +1")

    say("\n--- [3] 两分支各自写入（LBA 冲突也互不干扰）---")
    for lba in (0, 1, 2):
        tree.write("s2a", lba, f"s2a-w{lba}-{rng.randint(1000, 9999)}".encode())
    tree.write("s2b", 0, f"s2b-w0-{rng.randint(1000, 9999)}".encode())
    tree.write("s2b", 3, f"s2b-w3-{rng.randint(1000, 9999)}".encode())
    say(f"  s2a LBA0 = {tree.read('s2a', 0).rstrip(b'\x00').decode()!r}")
    say(f"  s2b LBA0 = {tree.read('s2b', 0).rstrip(b'\x00').decode()!r}")
    say(f"  s1  LBA0 = {tree.read('s1', 0).rstrip(b'\x00').decode()!r}  <- 上游不受影响")
    for n in ("s2a", "s2b"):
        e, s = tree.usage(n)
        say(f"  {n}: 独占 {e} / 共享 {s}")
    pre_nodes = {n: {"parent": nd.parent, "children": list(nd.children)}
                 for n, nd in tree.nodes.items()}
    pre_usage = {n: tree.usage(n) for n in tree.nodes}
    pool_before = len(tree.pool)

    say("\n--- [4] 删除中间快照 s1 -> 必须被拒绝 ---")
    try:
        tree.delete("s1")
    except RuntimeError as exc:
        say(f"  RuntimeError: {exc}")

    say("\n--- [5] 删除叶子 s2a -> 独占块回收、共享块只减引用 ---")
    freed = tree.delete("s2a")
    e, s = tree.usage("s2b")
    _, shared_kinds, pool_after = tree.accounting()
    say(f"  s2a 独占块 {freed} 个 refcount 归零，出池回收；池 {pool_before} -> {pool_after} 块")
    say(f"  共享块只减引用：s2b 仍读得到全部 8 个基线 LBA，池里共享种数 {shared_kinds}")
    total_excl = sum(tree.usage(n)[0] for n in tree.nodes)
    say(f"  对账: Σ各节点独占 {total_excl} + 共享种数 {shared_kinds} "
        f"= 池大小 {pool_after}（每块恰好数一次）")
    say(f"  终态: volume(独占{tree.usage('volume')[0]}/共享{tree.usage('volume')[1]}) "
        f"s1(独占{tree.usage('s1')[0]}/共享{tree.usage('s1')[1]}) "
        f"s2b(独占{e}/共享{s})")

    return DemoState(tree=tree, pre_nodes=pre_nodes, pre_usage=pre_usage,
                     deleted={"s2a": freed}, pool_size_before=pool_before,
                     pool_size_after=pool_after)


if __name__ == "__main__":
    run_demo()
