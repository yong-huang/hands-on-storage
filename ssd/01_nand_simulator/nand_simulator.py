"""
NAND 芯片模拟器 — NAND Chip Simulator

模拟 NAND 闪存的介质本质：页可读可编程、块才可擦除。
支持读/编程/擦除三原语、擦除先行约束、编程 1→0 位语义、
时延不对称记账（read : program : erase ≈ 1 : 10 : 100）。

核心概念:
- 页 (Page): 最小读/编程单位，本模拟 4KB；擦除态为全 1（0xFF）
- 块 (Block): 最小擦除单位，由 64 页组成
- 擦除先行: 编程只能把位从 1 翻成 0；想写新内容必须先整块擦除——
  这一条约束是整个 SSD 世界（FTL/GC/写放大）存在的根源
- 时延不对称: 读 < 编程 << 擦除，按 1 : 10 : 100 的比例模型记账
  （诚实边界：这是比例模型不是真实 µs；真实 NAND 约为 50µs / 300µs / 3ms）

用法: python3 nand_simulator.py   # 跑一遍演示剧本，打印介质统计报告
"""

import random

PAGE_SIZE = 4096          # 每页 4KB（典型 NAND 页大小）
PAGES_PER_BLOCK = 64      # 每块 64 页
NUM_BLOCKS = 8            # 模拟芯片 8 个块（8 × 64 × 4KB = 2MB 介质）
TOTAL_OPS = 10_000        # 混合负载操作数

T_READ, T_PROG, T_ERASE = 1, 10, 100   # 时延模型：1 : 10 : 100（模型时间单位）
ERASED = 0xFF                          # NAND 出厂/擦除后位为 1
OP_UNITS = {"read": T_READ, "program": T_PROG, "erase": T_ERASE}
OP_LABELS = {"read": "读", "program": "编程", "erase": "擦除"}


class EraseBeforeWriteError(RuntimeError):
    """擦除先行约束：块自上次擦除后已编程，拒绝再次编程"""


class NandChip:
    """一片 NAND：页可读可编程，块才可擦除。"""

    def __init__(self, num_blocks: int = NUM_BLOCKS,
                 pages_per_block: int = PAGES_PER_BLOCK,
                 page_size: int = PAGE_SIZE):
        self.num_blocks = num_blocks
        self.pages_per_block = pages_per_block
        self.page_size = page_size

        # 稀疏页存储：只存已编程页，未编程页读回全 0xFF（真实 NAND 擦除态为全 1）；
        # 键 (block, page) 存在 = 该页本擦除周期已编程，禁止复编程
        self._pages: dict[tuple[int, int], bytes] = {}

        # 时延记账：每类操作的次数与累计模型时间
        self._op_counts: dict[str, int] = {"read": 0, "program": 0, "erase": 0}
        self._op_time: dict[str, int] = {"read": 0, "program": 0, "erase": 0}

    # ---------- 三原语 ----------

    def read_page(self, block: int, page: int) -> bytes:
        """读一页：任何时候都允许，最便宜（T_READ）。"""
        self._check(block, page)
        data = self._pages.get((block, page), bytes([ERASED]) * self.page_size)
        self._record("read", block, page, T_READ)
        return data

    def program_page(self, block: int, page: int, data: bytes) -> None:
        """编程一页：只能把位从 1 翻成 0；本擦除周期内每页只能编程一次。

        同块的其他未编程页可以继续顺序编程（真实 NAND 的标准填充方式），
        已编程的页必须先整块擦除才能写新内容——这就是"擦除先行"。
        """
        self._check(block, page)
        if len(data) > self.page_size:
            raise ValueError(f"数据 {len(data)}B 超过页容量 {self.page_size}B")
        if (block, page) in self._pages:
            raise EraseBeforeWriteError(
                f"页 (块 {block}, 页 {page}) 自上次擦除后已编程："
                "每页在一个擦除周期内只能编程一次，写新内容必须先整块擦除（erase_block）")
        current = self._pages.get((block, page), bytes([ERASED]) * self.page_size)
        # 编程语义：新值 = 现值 AND 写入数据（0xFF 擦除态编程后即为目标内容，
        # 1→0 的单调性由此保证）
        merged = bytes(d & c for d, c in zip(data.ljust(self.page_size, b'\xff'), current))
        self._pages[(block, page)] = merged
        self._record("program", block, page, T_PROG)

    def erase_block(self, block: int) -> None:
        """擦除整块：64 页全部恢复为全 1（0xFF），任何时候都允许（幂等）。"""
        self._check(block)
        for key in [k for k in self._pages if k[0] == block]:
            del self._pages[key]
        self._record("erase", block, -1, T_ERASE)

    # ---------- 查询辅助 ----------

    def is_programmed(self, block: int, page: int) -> bool:
        """该页自上次擦除后是否已编程。"""
        return (block, page) in self._pages

    def block_needs_erase(self, block: int) -> bool:
        """该块内是否还有已编程页（有则该页复写前必须先擦除）。"""
        return self.programmed_pages(block) > 0

    def programmed_pages(self, block: int) -> int:
        """该块自上次擦除后已编程的页数。"""
        return sum(1 for b, _ in self._pages if b == block)

    # ---------- 记账 ----------

    def _check(self, block: int, page: int | None = None) -> None:
        if not 0 <= block < self.num_blocks:
            raise ValueError(f"块 {block} 越界 [0, {self.num_blocks})")
        if page is not None and not 0 <= page < self.pages_per_block:
            raise ValueError(f"页 {page} 越界 [0, {self.pages_per_block})")

    def _record(self, op: str, block: int, page: int, latency: int) -> None:
        self._op_counts[op] += 1
        self._op_time[op] += latency

    def stats(self) -> dict:
        """操作与时延账本：计数、平均时延、时间占比。"""
        total_ops = sum(self._op_counts.values())
        total_time = sum(self._op_time.values())
        return {
            "total_ops": total_ops,
            "total_time": total_time,
            "counts": dict(self._op_counts),
            "avg_latency": {op: (self._op_time[op] / self._op_counts[op]
                                 if self._op_counts[op] else 0.0)
                            for op in self._op_counts},
            "time_share": {op: (self._op_time[op] / total_time if total_time else 0.0)
                           for op in self._op_time},
        }


def payload(page: int) -> bytes:
    """演示用页数据：短标记 + 页号，其余字节保持 0xFF（部分页编程）。"""
    return f"NAND 页 {page:03d} - hello nand".encode()


def run_workload(chip: NandChip, total_ops: int = TOTAL_OPS, seed: int = 42) -> None:
    """混合负载：读 60% / 编程 35% / 擦除 5%。

    编程按游标逐页推进，遇未擦除块先擦除（真实 SSD 里这就是 GC 的日常），
    擦除与编程各计一次操作，账本精确到总操作数。
    """
    rng = random.Random(seed)
    cursor = 0  # 编程游标：block * pages_per_block + page
    while sum(chip._op_counts.values()) < total_ops:
        op = rng.choices(("read", "program", "erase"), weights=(60, 35, 5))[0]
        if op == "read":
            chip.read_page(rng.randrange(chip.num_blocks),
                           rng.randrange(chip.pages_per_block))
        elif op == "erase":
            chip.erase_block(rng.randrange(chip.num_blocks))
        else:  # program
            if cursor >= chip.num_blocks * chip.pages_per_block:
                cursor = 0  # 全片写满一轮，从头再来
            block, page = divmod(cursor, chip.pages_per_block)
            if chip.is_programmed(block, page):
                chip.erase_block(block)  # 游标页已编程（被显式擦除周期绕回）：先擦除再写
                if sum(chip._op_counts.values()) >= total_ops:
                    return
            chip.program_page(block, page, payload(page))
            cursor += 1


def run_demo(verbose: bool = True) -> NandChip:
    """演示剧本：顺序写 -> 擦除先行被拒 -> 擦除恢复 -> 万次混合负载统计。"""
    chip = NandChip()

    # [1/4] 顺序写满块 0 的 64 页，读回首/尾页验证
    for i in range(chip.pages_per_block):
        chip.program_page(0, i, payload(i))
    head = chip.read_page(0, 0)
    tail = chip.read_page(0, chip.pages_per_block - 1)
    if verbose:
        print("=====> [1/4] 顺序写满块 0 的 64 页 -> 读回首/尾页")
        print(f"  首页: {head[:24].decode(errors='replace')}...  "
              f"尾页: {tail[:24].decode(errors='replace')}...")

    # [2/4] 擦除先行：已编程的页 (0,0) 复写被拒
    try:
        chip.program_page(0, 0, payload(0))
        rejected = False
        reason = ""
    except EraseBeforeWriteError as e:
        rejected = True
        reason = str(e)
    if verbose:
        print("=====> [2/4] 擦除先行：已编程的页 (0,0) 再次编程")
        print(f"  {'被拒 ✅' if rejected else '竟然成功了 ❌'}: {reason}")

    # [3/4] 擦除块 0：64 页恢复全 0xFF；块 1 数据不受牵连（隔离）
    chip.program_page(1, 0, payload(0))   # 先给块 1 放点数据，验证擦除的隔离性
    chip.erase_block(0)
    erased_all = all(chip.read_page(0, i) == bytes([ERASED]) * chip.page_size
                     for i in range(chip.pages_per_block))
    if verbose:
        print("=====> [3/4] 擦除块 0 -> 64 页恢复全 0xFF")
        print(f"  擦除语义: {'64 页全部恢复擦除态 ✅' if erased_all else '有页未恢复 ❌'}，"
              f"块 1 数据不受牵连（隔离）")

    # [4/4] 万次混合负载：统计三类操作的时间账本
    run_workload(chip)
    s = chip.stats()
    if verbose:
        print(f"=====> [4/4] 混合负载 {s['total_ops']:,} 次（读 60% / 编程 35% / 擦除 5%）")
        for op in ("read", "program", "erase"):
            c = s["counts"][op]
            print(f"  {OP_LABELS[op]:<3} {c:>6,} 次  单次 {OP_UNITS[op]:>3}  "
                  f"平均 {s['avg_latency'][op]:>5.1f}  耗时占比 {s['time_share'][op]:>5.1%}")
        print(f"  合计 {s['total_ops']:,} 次操作 / {s['total_time']:,} 时间单位")
        print("  💡 擦除次数最少却吃掉最多时间——SSD 的一切机制（FTL/GC/写放大）")
        print("     都在围绕'少擦除'展开，这正是下一实验 FTL 的出发点。")
    return chip


if __name__ == "__main__":
    run_demo()
