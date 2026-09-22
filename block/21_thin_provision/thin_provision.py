"""
Thin Provisioning 核心实现 — Thin Provisioning

项目 21：实验 20 的快照靠"共享基底 + 独占增量"省空间，但卷本身还是
"创建即占满"的粗放模式。本项目实现 Thin Provisioning（瘦供给）：
卷号称虚拟容量 40 块，物理空间却一块都不预占——**写时才分配**
（allocate-on-write），读未写块返回全零。4 个瘦卷共 160 块虚拟容量
架在 64 块物理池上，超配 2.5 倍。

核心概念:
- 超配（overprovision）：Σ虚拟容量 / 物理容量 = 160/64 = 2.5x，
  卖空的是承诺，兑现的是写入
- 按需分配：write(lba) 时才从池里拿物理块；覆盖已有映射不新分配
- 池耗尽：物理块用光时抛 PoolExhaustedError（信息带需求/剩余数字），
  这就是超配的风险兑现时刻
- 统计口径：virtual（承诺容量）/ physical（池容量）/ mapped（已写
  且不同的物理块数）/ 超配比

用法: python3 thin_provision.py   # 4 瘦卷交替写入，触发 overflow，打印统计
"""

from dataclasses import dataclass, field

POOL_BLOCKS = 64        # 物理池容量（块）
VOLUME_VIRTUAL = 40     # 每个瘦卷的虚拟容量（块）
N_VOLUMES = 4           # 瘦卷个数：4 × 40 = 160 块虚拟 vs 64 块物理
ZERO_BLOCK = "\x00" * 16  # 模拟块数据：未映射的块读回全零


class PoolExhaustedError(RuntimeError):
    """物理池耗尽：超配的风险兑现。信息带需求与剩余的明确数字。"""


@dataclass
class ThinPool:
    """共享物理池：唯一真正存放数据的地方，allocate/free 管理物理块。"""
    total_blocks: int = POOL_BLOCKS
    free_blocks: set[int] = field(default_factory=lambda: set(range(POOL_BLOCKS)))
    alloc_count: int = 0    # 累计分配次数（含回收后再分配）
    free_count: int = 0     # 累计回收次数

    def allocate(self) -> int:
        """从池里取一个物理块；没有空闲块时抛出信息明确的异常。"""
        if not self.free_blocks:
            raise PoolExhaustedError(
                f"ThinPool 已满：无法分配新物理块 "
                f"(已用 {self.used}/{self.total_blocks} 块，剩余 0 块)——"
                f"超配池的虚拟容量已兑现完毕，需删除数据/UNMAP 或扩池")
        blk = min(self.free_blocks)      # 取最小编号：确定性
        self.free_blocks.remove(blk)
        self.alloc_count += 1
        return blk

    def free(self, blk: int) -> None:
        self.free_blocks.add(blk)
        self.free_count += 1

    @property
    def used(self) -> int:
        return self.total_blocks - len(self.free_blocks)

    def stats(self) -> dict:
        return {"total": self.total_blocks, "used": self.used,
                "free": len(self.free_blocks),
                "allocs": self.alloc_count, "frees": self.free_count}


@dataclass
class ThinVolume:
    """瘦卷：虚拟容量远大于池。mapping 记录 LBA -> 物理块，写时才建。"""
    name: str
    pool: ThinPool
    virtual_size: int = VOLUME_VIRTUAL
    mapping: dict[int, int] = field(default_factory=dict)   # 已映射的 LBA
    data: dict[int, str] = field(default_factory=dict)      # 物理块 -> 内容
    write_ops: int = 0      # 写操作计数（含覆盖写）
    alloc_ops: int = 0      # 触发新分配的写次数

    def write(self, lba: int, payload: str = "D") -> str:
        """写一个 LBA：未映射则分配物理块（可能抛 PoolExhaustedError）。"""
        if not 0 <= lba < self.virtual_size:
            raise ValueError(f"LBA {lba} 超出卷 {self.name} 虚拟范围 [0, {self.virtual_size})")
        self.write_ops += 1
        if lba in self.mapping:          # 覆盖写：复用已映射的物理块
            blk = self.mapping[lba]
            self.data[blk] = payload
            return "overwrite"
        blk = self.pool.allocate()       # 按需分配：写时才占物理空间
        self.mapping[lba] = blk
        self.data[blk] = payload
        self.alloc_ops += 1
        return "allocate"

    def read(self, lba: int) -> str:
        """读一个 LBA：未映射返回全零（TRIM 语义的前置：稀疏读）。"""
        if not 0 <= lba < self.virtual_size:
            raise ValueError(f"LBA {lba} 超出卷 {self.name} 虚拟范围 [0, {self.virtual_size})")
        if lba not in self.mapping:
            return ZERO_BLOCK
        return self.data[self.mapping[lba]]

    @property
    def used_blocks(self) -> int:
        return len(self.mapping)


@dataclass
class OverwriteStats:
    """演示的最终统计（viz.py / verify 复用同一份状态）。"""
    pool: dict
    volumes: dict[str, dict]         # 每卷：virtual/used/write_ops/alloc_ops
    total_virtual: int               # Σ虚拟容量
    overprovision: float             # 超配比 = Σ虚拟 / 池容量
    overflow_op: int                 # 触发池耗尽的第几个操作
    timeline: list[tuple]            # (op 序号, 卷名, lba, 动作, 池已用)


def run_demo(verbose: bool = True) -> OverwriteStats:
    """演示剧本：4 瘦卷交替写入 -> 覆盖写不增分配 -> 写满池触发 overflow。

    verbose=False 时静默返回统计（viz.py 复用同一状态出图）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    pool = ThinPool()
    vols = [ThinVolume(f"vol{i}", pool) for i in range(N_VOLUMES)]
    timeline: list[tuple] = []
    op = 0

    say("=" * 62)
    say("Thin Provisioning -- Demo Mode")
    say(f"  物理池 {POOL_BLOCKS} 块；{N_VOLUMES} 个瘦卷 × 虚拟 {VOLUME_VIRTUAL} 块"
        f" = {N_VOLUMES * VOLUME_VIRTUAL} 块虚拟（超配 "
        f"{N_VOLUMES * VOLUME_VIRTUAL / POOL_BLOCKS:.1f}x）")
    say("=" * 62)

    # 1) 起步：三个卷都还没写任何数据——池占用为 0
    say("\n--- [1] 创建即承诺：4 卷共 160 块虚拟，池占用 0 块 ---")
    for v in vols:
        say(f"  {v.name}: 虚拟 {v.virtual_size} 块, 已写 {v.used_blocks} 块")
    say(f"  池占用: {pool.used}/{POOL_BLOCKS} 块 <- 未写一块，物理零占用")

    # 2) 交替写入：每卷各写 8 个 LBA（轮转），物理占用爬到 32
    say("\n--- [2] 轮转写入：每卷 8 个 LBA，物理占用 = 已写块数 ---")
    for r in range(8):
        for v in vols:
            lba = r * 2            # 每轮写各自 LBA 0,2,4..14
            op += 1
            action = v.write(lba, f"{v.name}:L{lba}")
            timeline.append((op, v.name, lba, action, pool.used))
    for v in vols:
        say(f"  {v.name}: 已写 {v.used_blocks} 块（write {v.write_ops} 次, "
            f"分配 {v.alloc_ops} 次）")
    say(f"  池占用: {pool.used}/{POOL_BLOCKS} 块")

    # 3) 覆盖写：vol0 重写已有 LBA——物理占用不动
    say("\n--- [3] 覆盖写：3 次写 0 代价，物理占用不变 ---")
    for lba in (0, 4, 8):
        op += 1
        action = vols[0].write(lba, f"vol0:L{lba}*")
        timeline.append((op, "vol0", lba, action, pool.used))
        say(f"  op{op:>3}  vol0 写 LBA {lba:<3} -> {action}, 池占用 {pool.used}")

    # 4) 写满池：继续给 vol1/vol2/vol3 写新 LBA，直到池耗尽抛异常
    say("\n--- [4] 写满池：继续写新 LBA，物理块用光即 overflow ---")
    overflow_op = None
    flood: list[tuple[ThinVolume, int]] = [
        (v, lba) for v in vols[1:] for lba in range(16, VOLUME_VIRTUAL)]
    for v, lba in flood:
        op += 1
        try:
            action = v.write(lba, f"{v.name}:L{lba}")
            timeline.append((op, v.name, lba, action, pool.used))
        except PoolExhaustedError as e:
            overflow_op = op
            timeline.append((op, v.name, lba, "OVERFLOW", pool.used))
            say(f"  op{op:>3}  {v.name} 写 LBA {lba} -> PoolExhaustedError!")
            say(f"        {e}")
            break

    # 5) 统计
    total_virtual = N_VOLUMES * VOLUME_VIRTUAL
    say("\n--- [5] 容量统计 ---")
    say(f"  池: {pool.stats()}")
    for v in vols:
        say(f"  {v.name}: 虚拟 {v.virtual_size} / 已映射 {v.used_blocks} 块 "
            f"(write {v.write_ops}, 分配 {v.alloc_ops})")
    say(f"  虚拟容量 Σ{total_virtual} 块 vs 物理容量 {POOL_BLOCKS} 块 "
        f"-> 超配 {total_virtual / POOL_BLOCKS:.1f}x")
    say(f"  实际兑现: {pool.used} 块物理（{pool.used / POOL_BLOCKS:.0%} 满）"
        f"，第 {overflow_op} 个操作触发 overflow")

    return OverwriteStats(pool=pool.stats(), volumes={
        v.name: {"virtual": v.virtual_size, "used": v.used_blocks,
                 "write_ops": v.write_ops, "alloc_ops": v.alloc_ops,
                 "lbas": sorted(v.mapping), "mapping": dict(v.mapping)}
        for v in vols},
        total_virtual=total_virtual, overprovision=total_virtual / POOL_BLOCKS,
        overflow_op=overflow_op or 0, timeline=timeline)


if __name__ == "__main__":
    run_demo()
