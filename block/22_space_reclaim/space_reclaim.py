"""
空间回收（UNMAP/TRIM） — Space Reclaim

项目 22：实验 21 的瘦卷"写时才分配"，但占用只增不减——文件系统
delete 只是卷内元数据变动，物理块依旧被映射着。本项目实现显式
回收接口：unmap(lba) 与 unmap_range(lba, n)，解除映射、物理块
归还空闲池；unmap 后读该 LBA 返回全零（TRIM 语义），回收的块
立即可被新写入复用。

核心概念:
- UNMAP/TRIM: 上层显式宣告"这些 LBA 不要了"，存储才有机会回收
  （文件系统 delete ≠ 自动回收）
- 幂等: 对未映射 LBA 反复 unmap 无副作用（返回 0），_scsi UNMAP
  规范即此语义
- 碎片率（本实验口径，自定并写明）: 空闲 LBA 区个数 / 空闲块总数。
  把 LBA 地址空间里的"未映射块"看成空闲区：散布删除切出许多小
  空洞，frag→1；整段删除只剩少数长空闲段，frag 很低。它是"空闲
  空间有多碎"的度量，不是内存外部碎片的那种口径

用法: python3 space_reclaim.py   # 写入 -> 散布/整段删除对比 -> 打印占用与碎片率
"""

import random
from dataclasses import dataclass, field

SIZE = 64              # 卷的 LBA 地址空间（块）
POOL_BLOCKS = 64       # 物理池容量（块）
ZERO_BLOCK = "\x00" * 16
DEMO_SEED = 22         # 散布删除的随机种子（保证每次运行一致）


@dataclass
class ReclaimVolume:
    """带 UNMAP 的瘦卷：mapping 只增不减，直到显式 unmap。"""
    size: int = SIZE
    mapping: dict[int, int] = field(default_factory=dict)   # LBA -> 物理块
    free_pool: set[int] = field(default_factory=lambda: set(range(POOL_BLOCKS)))
    trim_reads: int = 0        # 读到未映射块（全零）的次数
    unmap_calls: int = 0       # unmap 调用次数（含幂等空转）
    reclaimed_blocks: int = 0  # 累计回收的物理块数

    # ---------- 写 / 读 ----------
    def write(self, lba: int, payload: str = "D") -> str:
        """写 LBA：未映射才分配物理块（沿用实验 21 的按需分配）。"""
        if not 0 <= lba < self.size:
            raise ValueError(f"LBA {lba} 超出卷范围 [0, {self.size})")
        if lba in self.mapping:
            return "overwrite"
        if not self.free_pool:
            raise RuntimeError("物理池已满：先 UNMAP 回收再写")
        blk = min(self.free_pool)
        self.free_pool.remove(blk)
        self.mapping[lba] = blk
        return "allocate"

    def read(self, lba: int) -> str:
        """读 LBA：未映射返回全零（TRIM 语义），并计数 trim_reads。"""
        if not 0 <= lba < self.size:
            raise ValueError(f"LBA {lba} 超出卷范围 [0, {self.size})")
        if lba not in self.mapping:
            self.trim_reads += 1
            return ZERO_BLOCK
        return "D"                       # 模拟块内容统一为 "D"

    # ---------- 空间回收 ----------
    def unmap(self, lba: int) -> int:
        """解除单个 LBA 的映射，物理块归还空闲池；返回实际回收块数（0/1）。"""
        return self.unmap_range(lba, 1)

    def unmap_range(self, lba: int, n: int) -> int:
        """解除 [lba, lba+n) 的映射；越界拒绝，未写块跳过，返回实际回收数。"""
        if n < 0 or not 0 <= lba or lba + n > self.size:
            raise ValueError(f"UNMAP 范围 [{lba}, {lba + n}) 越界（卷大小 {self.size}）")
        self.unmap_calls += 1
        freed = 0
        for a in range(lba, lba + n):
            blk = self.mapping.pop(a, None)   # 未映射的 LBA：幂等跳过
            if blk is None:
                continue
            self.free_pool.add(blk)           # 物理块回空闲池，立即可复用
            freed += 1
        self.reclaimed_blocks += freed
        return freed

    # ---------- 指标 ----------
    def usage(self) -> int:
        """物理占用 = 仍在映射表里的块数。"""
        return len(self.mapping)

    def free_runs(self) -> int:
        """空闲区个数：LBA 空间里极长连续未映射段的段数。"""
        runs = 0
        prev_free = False
        for a in range(self.size):
            cur = a not in self.mapping
            if cur and not prev_free:
                runs += 1
            prev_free = cur
        return runs

    def fragmentation(self) -> float:
        """碎片率 = 空闲区个数 / 空闲块总数（本实验口径）。

        全满（空闲 0）定义为 0；全空闲时 = 1/size 接近 0；
        散布删除把空闲空间切成单块小洞时 -> 接近 1。
        """
        free_cnt = self.size - self.usage()
        if free_cnt == 0:
            return 0.0
        return self.free_runs() / free_cnt


@dataclass
class OpRecord:
    """一次删除操作的记录（供曲线图使用）。"""
    op: int
    kind: str          # scatter / sequential
    lba: int
    n: int
    freed: int
    usage: int
    frag: float


@dataclass
class ReclaimResult:
    """演示的最终状态（viz.py / verify 复用同一份）。"""
    vol: ReclaimVolume
    scatter_ops: list[OpRecord]
    seq_ops: list[OpRecord]
    usage_before: int
    usage_after: int
    frag_scatter: float
    frag_seq: float
    reclaimed_total: int
    scatter_free_runs: int = 0   # 散布删除刚结束时的空闲区段数（快照口径）


def _fresh_volume() -> ReclaimVolume:
    vol = ReclaimVolume()
    for a in range(40):                  # 写满 LBA 0..39（尾段 40..63 本就空闲）
        vol.write(a, f"D{a}")
    return vol


def run_demo(verbose: bool = True) -> ReclaimResult:
    """演示剧本：写入 40 块 -> 散布删 16 块 -> 整段删 16 块对比 -> 幂等与复用。

    verbose=False 时静默返回结果（viz.py 复用同一状态出图）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(DEMO_SEED)
    vol = _fresh_volume()
    say("=" * 62)
    say("Space Reclaim (UNMAP/TRIM) -- Demo Mode")
    say(f"  卷 {SIZE} 个 LBA，先写入 0..39（占用 40）；物理池 {POOL_BLOCKS} 块")
    say(f"  碎片率口径: 空闲区(连续空闲 LBA 段)个数 / 空闲块总数")
    say("=" * 62)

    # 1) 散布删除：随机挑 16 个已写 LBA，逐个 unmap
    say("\n--- [1] 散布删除：随机 unmap 16 个已写 LBA ---")
    victims = rng.sample(range(40), 16)
    scatter_ops: list[OpRecord] = []
    for i, lba in enumerate(victims, 1):
        freed = vol.unmap(lba)
        scatter_ops.append(OpRecord(i, "scatter", lba, 1, freed,
                                    vol.usage(), vol.fragmentation()))
        if i <= 4 or i == 16:
            say(f"  op{i:>2}  unmap({lba:>2}) 回收 {freed} 块 -> "
                f"占用 {vol.usage():>2}, 碎片率 {vol.fragmentation():.3f}")
    say(f"  ...（中间 {len(victims) - 5} 条省略）" if len(victims) > 5 else "")
    say(f"  散布删除后: 占用 {vol.usage()} / 空闲 LBA {vol.size - vol.usage()}"
        f" / 空闲区 {vol.free_runs()} 段 / 碎片率 {vol.fragmentation():.3f}")
    usage_before, usage_after = 40, vol.usage()

    # 2) TRIM 语义：unmap 后读全零；再删一次幂等
    say("\n--- [2] TRIM 语义与幂等 ---")
    sample = victims[0]
    say(f"  读已 unmap 的 LBA {sample}: {'全零' if vol.read(sample) == ZERO_BLOCK else '有数据'}"
        f"（trim_reads 计数 {vol.trim_reads}）")
    usage_snapshot, frag_snapshot = vol.usage(), vol.fragmentation()
    again = vol.unmap(sample)
    say(f"  重复 unmap({sample}): 回收 {again} 块（幂等），占用 "
        f"{vol.usage()}（不变），碎片率 {vol.fragmentation():.3f}")
    assert again == 0 and vol.usage() == usage_snapshot

    # 3) 整段删除对照：新卷同样写 40，unmap_range(0,16) 一刀切
    say("\n--- [3] 整段删除对照：unmap_range(0, 16) ---")
    vol2 = _fresh_volume()
    seq_ops: list[OpRecord] = []
    freed = vol2.unmap_range(0, 16)
    seq_ops.append(OpRecord(1, "sequential", 0, 16, freed,
                            vol2.usage(), vol2.fragmentation()))
    frag_seq = vol2.fragmentation()
    say(f"  回收 {freed} 块 -> 占用 {vol2.usage()} / 空闲区 {vol2.free_runs()} 段"
        f" / 碎片率 {frag_seq:.3f}")
    frag_scatter = vol.fragmentation()
    scatter_free_runs = vol.free_runs()   # 快照：此刻空闲区段数（12）
    say(f"\n  对比: 同样回收 16 块，散布碎片率 {frag_scatter:.3f} vs "
        f"整段 {frag_seq:.3f}（差 {frag_scatter - frag_seq:.3f}）")

    # 4) 回收的块立即可复用
    say("\n--- [4] 回收即复用 ---")
    free_before = len(vol.free_pool)
    vol.write(50, "NEW")
    say(f"  回收后空闲池 {free_before} 块 -> 写新 LBA 50: 分配成功，"
        f"空闲池剩 {len(vol.free_pool)} 块")

    result = ReclaimResult(vol=vol, scatter_ops=scatter_ops, seq_ops=seq_ops,
                           usage_before=usage_before, usage_after=usage_after,
                           frag_scatter=frag_scatter, frag_seq=frag_seq,
                           reclaimed_total=sum(o.freed for o in scatter_ops),
                           scatter_free_runs=scatter_free_runs)
    say("\n--- 汇总 ---")
    say(f"  散布删除: 回收 {result.reclaimed_total} 块，占用 {usage_before} -> "
        f"{usage_after}，碎片率 -> {frag_scatter:.3f}")
    say(f"  整段删除: 回收 16 块，碎片率 -> {frag_seq:.3f}")
    say(f"  TRIM 读 {vol.trim_reads} 次 / unmap 调用 {vol.unmap_calls} 次（含幂等空转）")
    return result


if __name__ == "__main__":
    run_demo()
