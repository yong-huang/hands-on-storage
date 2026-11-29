"""
垃圾回收 v1 — Garbage Collection (Greedy Victim)

实验 05 的 FTL v1 写满即停，垃圾只记账不动手。v1 在同一副账本上加上
"动手"的部分：空闲页跌破水位时触发 GC——贪心挑无效页最多的块作受害者，
把其中的有效页搬到新页，然后整块擦除回收。

核心概念:
- 水位触发: 空闲页 ≤ 水位（一个块的页数）即启动 GC，保证永远有笔可写
- 贪心受害者: 每次挑无效页最多的块——单次回收的净收益最大
- GC 搬移: 受害者里的有效页先搬到新页（映射表同步改指），再整块擦除
- 记账守恒: 每次 GC 搬回的有效页数、擦除回收的页数全部入账，
  守恒式 编程页 = 有效 + 无效 在 GC 前后始终成立

诚实边界: v1 GC 只实现贪心策略（实验 08 引入成本收益策略）；搬移
不计擦除时延的调度优化；映射表仍在内存（掉电安全是实验 21）。

用法: python3 gc_v1.py   # 对比"无 GC 写满即死"与"开 GC 长写不倒"
"""

import random

PAGE_SIZE = 4096
PAGES_PER_BLOCK = 64
GC_BLOCKS = 8            # GC 芯片：8 × 64 = 512 页容量
WATERMARK = PAGES_PER_BLOCK   # 水位 = 一个块的页数
NUM_LBA = 128
NUM_WRITES = 2000        # 无 GC 时 512 页就写满——2000 次必须靠 GC 扛


class EraseBeforeWriteError(RuntimeError):
    """擦除先行约束（实验 01）"""


class FtlFull(RuntimeError):
    """无 GC 的 v1 写满即停（实验 05 的行为，作对照组）"""


class NandCore:
    """裸 NAND 内核：三原语 + 擦除先行 + 整块擦除。"""

    def __init__(self, num_blocks: int):
        self.num_blocks = num_blocks
        self._pages: dict[tuple[int, int], bytes] = {}
        self.erase_count = 0

    def _check(self, block: int, page: int) -> None:
        if not 0 <= block < self.num_blocks:
            raise ValueError(f"块 {block} 越界 [0, {self.num_blocks})")
        if not 0 <= page < PAGES_PER_BLOCK:
            raise ValueError(f"页 {page} 越界 [0, {PAGES_PER_BLOCK})")

    def read_page(self, block: int, page: int) -> bytes:
        self._check(block, page)
        return self._pages.get((block, page), bytes([0xFF]) * PAGE_SIZE)

    def program_page(self, block: int, page: int, data: bytes) -> None:
        self._check(block, page)
        if (block, page) in self._pages:
            raise EraseBeforeWriteError(
                f"页 (块 {block}, 页 {page}) 已编程：先整块擦除再写")
        self._pages[(block, page)] = data.ljust(PAGE_SIZE, bytes([0xFF]))

    def erase_block(self, block: int) -> None:
        self._check(block, 0)
        for key in [k for k in self._pages if k[0] == block]:
            del self._pages[key]
        self.erase_count += 1

    def is_programmed(self, block: int, page: int) -> bool:
        self._check(block, page)
        return (block, page) in self._pages


class FtlV1NoGC:
    """实验 05 的 v1：写满即停（对照组，代码与 P5 等价）。"""

    def __init__(self, nand: NandCore, num_lba: int):
        self.nand = nand
        self.num_lba = num_lba
        self.map: dict[int, tuple[int, int]] = {}
        self.invalid: set[tuple[int, int]] = set()
        self.cursor = 0
        self.programmed = 0

    def _alloc(self) -> tuple[int, int]:
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        while self.cursor < total:
            b, p = divmod(self.cursor, PAGES_PER_BLOCK)
            if not self.nand.is_programmed(b, p):
                return b, p
            self.cursor += 1
        raise FtlFull(f"追加区写满：v1 无垃圾回收，无法继续写入")

    def write(self, lba: int, data: bytes) -> None:
        b, p = self._alloc()
        self.nand.program_page(b, p, data)
        self.programmed += 1
        old = self.map.get(lba)
        if old is not None:
            self.invalid.add(old)
        self.map[lba] = (b, p)

    def read(self, lba: int) -> bytes:
        if lba not in self.map:
            raise KeyError(f"LBA {lba} 从未写入")
        b, p = self.map[lba]
        return self.nand.read_page(b, p)


class FtlGC(FtlV1NoGC):
    """带垃圾回收的 FTL：水位触发 + 贪心受害者 + 有效页搬移。"""

    def __init__(self, nand: NandCore, num_lba: int,
                 watermark: int = WATERMARK):
        super().__init__(nand, num_lba)
        self.watermark = watermark
        self.rewrites = 0
        self.gc_events = 0
        self.gc_copied = 0        # GC 搬移的有效页总数
        self.gc_reclaimed = 0     # GC 擦除回收的物理页总数
        self.gc_log: list[dict] = []   # 每次 GC 的受害者与记账

    def free_pages(self) -> int:
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        return total - len(self.nand._pages)

    def _find_free_page(self, exclude_block: int | None = None) -> tuple[int, int]:
        """从游标起绕圈扫描第一个未编程页（GC 擦除后页会重新出现）。

        exclude_block：GC 搬移时排除受害者块——它马上要被整块擦除，
        搬进去的数据会陪葬。
        """
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        for i in range(total):
            b, p = divmod((self.cursor + i) % total, PAGES_PER_BLOCK)
            if exclude_block is not None and b == exclude_block:
                continue
            if not self.nand.is_programmed(b, p):
                return b, p
        raise FtlFull("扫描一周无空白页")

    def _gc(self) -> None:
        """贪心 GC：挑无效页最多的块，搬走有效页，整块擦除回收。"""
        counts = {b: sum(1 for bb, _ in self.invalid if bb == b)
                  for b in range(self.nand.num_blocks)}
        victim = max(counts, key=lambda b: counts[b])
        if counts[victim] == 0:
            raise FtlFull("全片无无效页可回收，且无空白页——数据写满真满")

        copied = 0
        for lba, ppa in list(self.map.items()):
            if ppa[0] == victim:                 # 受害者里的有效页：搬到新页
                nb, np_ = self._find_free_page(exclude_block=victim)
                self.nand.program_page(nb, np_, self.nand.read_page(*ppa))
                self.invalid.discard(ppa)
                self.map[lba] = (nb, np_)
                self.programmed += 1
                copied += 1
        self.nand.erase_block(victim)            # 整块擦除：无效页一并消失
        self.invalid = {p for p in self.invalid if p[0] != victim}
        self.gc_events += 1
        self.gc_copied += copied
        self.gc_reclaimed += PAGES_PER_BLOCK
        self.gc_log.append({"victim": victim,
                            "invalid": counts[victim],
                            "copied": copied})

    def write(self, lba: int, data: bytes) -> None:
        if self.free_pages() <= self.watermark:
            self._gc()                           # 跌破水位：先回收再写入
        b, p = self._find_free_page()
        self.cursor = b * PAGES_PER_BLOCK + p    # 游标跟进到当前落点
        self.nand.program_page(b, p, data)
        self.programmed += 1
        old = self.map.get(lba)
        if old is not None:
            self.invalid.add(old)
            self.rewrites += 1
        self.map[lba] = (b, p)

    def check_invariant(self) -> None:
        all_prog = set(self.nand._pages.keys())
        valid = set(self.map.values())
        assert all_prog == valid | self.invalid, "守恒破坏：编程页 ≠ 有效 ∪ 无效"
        assert valid.isdisjoint(self.invalid), "守恒破坏：有效与无效相交"

    def stats(self) -> dict:
        """账本快照：空间三账 + GC 三账。"""
        return {"programmed": self.programmed,
                "valid": len(self.map),
                "invalid": len(self.invalid),
                "gc_events": self.gc_events,
                "gc_copied": self.gc_copied,
                "gc_reclaimed": self.gc_reclaimed}


def run_workload(writes: int = NUM_WRITES, num_lba: int = NUM_LBA,
                 seed: int = 42):
    """GC 芯片上的长随机写负载：返回 (ftl, min_free, 期望表)。"""
    ftl = FtlGC(NandCore(GC_BLOCKS), num_lba)
    rng = random.Random(seed)
    expected: dict[int, bytes] = {}
    min_free = ftl.free_pages()
    for i in range(writes):
        lba = rng.randrange(num_lba)
        data = f"LBA{lba:03d} 第 {i + 1} 次写入".encode()
        ftl.write(lba, data)
        expected[lba] = data
        min_free = min(min_free, ftl.free_pages())
    return ftl, min_free, expected


def run_demo(verbose: bool = True) -> FtlGC:
    """演示剧本：无 GC 写满即死 -> 开 GC 长写不倒 -> GC 账本 -> 结论。"""
    # [1/4] 对照组：无 GC 的 v1 在 512 页容量上写满即死
    dead_chip = NandCore(GC_BLOCKS)
    ftl_dead = FtlV1NoGC(dead_chip, NUM_LBA)
    died_at = 0
    try:
        for i in range(NUM_WRITES):
            ftl_dead.write(i % NUM_LBA, f"dying {i}".encode())
    except FtlFull:
        died_at = ftl_dead.programmed
    if verbose:
        print(f"=====> [1/4] 对照组：无 GC 的 v1（容量 {GC_BLOCKS * PAGES_PER_BLOCK} 页）")
        print(f"  第 {died_at + 1} 次写停笔 ✅：{FtlFull('追加区写满')}")

    # [2/4] 开 GC：同一容量扛完 2000 次写
    ftl, min_free, expected = run_workload()
    ok = sum(ftl.read(l).startswith(expected[l]) for l in expected)
    if verbose:
        print(f"=====> [2/4] 开 GC：同容量扛完 {NUM_WRITES} 次随机写")
        print(f"  读回校验 {ok}/{len(expected)} 全部最新版本 ✅")
        print(f"  全程空闲页最低 {min_free} ≥ 水位 {WATERMARK}（永不写满 ✅）")

    # [3/4] GC 账本：事件数、搬移数、回收数
    ftl.check_invariant()
    s = ftl.stats()
    physical = len(ftl.nand._pages)
    if verbose:
        print(f"=====> [3/4] GC 账本")
        print(f"  GC 事件 {s['gc_events']} 次 / 搬移有效页 {s['gc_copied']} 页 / "
              f"擦除回收 {s['gc_reclaimed']} 页（擦除 {ftl.nand.erase_count} 次）")
        print(f"  物理守恒：当前物理页 {physical} = 有效 {s['valid']} + 无效 {s['invalid']}"
              f"（check_invariant 通过 ✅）")
        print(f"  生命周期：编程 {s['programmed']} = 主机写 {NUM_WRITES} + "
              f"GC 搬移 {s['gc_copied']}（GC 的搬移也计入编程账）")

    # [4/4] 结论
    if verbose:
        avg = s['gc_copied'] / s['gc_events'] if s['gc_events'] else 0
        print(f"=====> [4/4] 结论")
        print(f"  每次 GC 平均只搬 {avg:.1f} 页就换回一整块 {PAGES_PER_BLOCK} 页——")
        print(f"  💡 贪心挑'垃圾最多'的块让搬运代价最小；但贪心看不见块的年龄，")
        print(f"     冷热混布时会有盲区——这正是实验 08 成本收益策略的出发点。")
    return ftl


if __name__ == "__main__":
    run_demo()
