"""
擦写寿命与 P/E 循环计数 — P/E Cycle Wear Simulator

在 NAND 三原语（读/编程/擦除）之上引入"磨损"维度：每次擦除消耗一次
P/E 循环，耗尽耐久极限的块物理报废（坏块）。支持磨损计数账本、
耐久上限拦截、坏块标记与隔离。

核心概念:
- P/E cycle: Program/Erase 循环——块被完整擦写一次的计数单位，
  NAND 磨损的计量口径
- 耐久极限: 每块能承受的 P/E 次数上限（TLC 约 3000 次量级）
- 坏块: 超过极限后介质不再可靠存储，控制器必须将其隔离出地址空间
- 磨损账本: 每块的擦除计数——守恒、可查询，是磨损均衡（实验 11/12）
  的决策依据

诚实边界: 模拟用"计数到上限即报废"的确定性模型近似真实磨损——
真实 NAND 的失效是概率性的（误码率随 P/E 上升，ECC 纠不动才判坏），
3000 是 TLC 的典型量级，非本机测量值。

用法: python3 pe_cycles.py   # 跑一遍演示剧本，打印磨损账本与坏块报告
"""

PAGES_PER_BLOCK = 64
NUM_BLOCKS = 8
ENDURANCE = 3000         # TLC 耐久极限（P/E 次数量级）
ERASED = 0xFF
PAGE_SIZE = 4096


class BadBlockError(RuntimeError):
    """坏块访问：磨损耗尽的块不再接受任何介质操作"""


class WornNand:
    """带磨损账本的 NAND：擦一次计一次，到极限变坏块。"""

    def __init__(self, num_blocks: int = NUM_BLOCKS, endurance: int = ENDURANCE):
        self.num_blocks = num_blocks
        self.endurance = endurance
        self._pages: dict[tuple[int, int], bytes] = {}   # 稀疏页存储（同实验 01）
        self.wear: list[int] = [0] * num_blocks          # 磨损账本：每块擦除计数
        self.bad: set[int] = set()                       # 坏块集合
        self.total_erasures = 0                          # 全片擦除总次数（对账用）

    # ---------- 三原语（坏块一律拦截） ----------

    def _check(self, block: int, page: int | None = None) -> None:
        if not 0 <= block < self.num_blocks:
            raise ValueError(f"块 {block} 越界 [0, {self.num_blocks})")
        if page is not None and not 0 <= page < PAGES_PER_BLOCK:
            raise ValueError(f"页 {page} 越界 [0, {PAGES_PER_BLOCK})")
        if block in self.bad:
            raise BadBlockError(f"块 {block} 已报废（{self.wear[block]} 次 P/E），拒绝访问")

    def read_page(self, block: int, page: int) -> bytes:
        self._check(block, page)
        return self._pages.get((block, page), bytes([ERASED]) * PAGE_SIZE)

    def program_page(self, block: int, page: int, data: bytes) -> None:
        self._check(block, page)
        if (block, page) in self._pages:
            raise BadBlockError(f"页 (块 {block}, 页 {page}) 已编程：先擦除再写")
        self._pages[(block, page)] = data.ljust(PAGE_SIZE, bytes([ERASED]))

    def erase_block(self, block: int) -> None:
        """擦除整块：计数 +1；计到耐久极限的这一次完成后，块随即报废。"""
        self._check(block)
        for key in [k for k in self._pages if k[0] == block]:
            del self._pages[key]
        self.total_erasures += 1
        self.wear[block] += 1
        if self.wear[block] >= self.endurance and block not in self.bad:
            self.bad.add(block)          # 坏块诞生：数据已不可靠，就地清空
            self._pages = {k: v for k, v in self._pages.items() if k[0] != block}

    # ---------- 磨损账本 ----------

    def remaining_life(self, block: int) -> int:
        """剩余寿命：还能承受的 P/E 次数（坏块为 0）。"""
        return max(0, self.endurance - self.wear[block])

    def ledger(self) -> dict[int, dict]:
        """全片磨损账本：每块的 P/E 计数、剩余寿命、健康状态。"""
        return {b: {"wear": self.wear[b],
                    "remaining": self.remaining_life(b),
                    "state": "BAD" if b in self.bad else "ok"}
                for b in range(self.num_blocks)}


def torture_block(chip: WornNand, block: int) -> int:
    """热点压测：对一块反复'写一页 + 整块擦除'直到报废，返回完成的 P/E 次数。"""
    cycles = 0
    while block not in chip.bad:
        chip.program_page(block, 0, b"hot")
        chip.erase_block(block)
        cycles += 1
    return cycles


def run_demo(verbose: bool = True) -> WornNand:
    """演示剧本：常规擦写 -> 热点压测到坏块诞生 -> 隔离性 -> 磨损账本总览。"""
    chip = WornNand()

    # [1/4] 常规擦写：8 块各做 3 次 P/E（写一页、擦一次），账本起步
    for b in range(chip.num_blocks):
        for _ in range(3):
            chip.program_page(b, 0, b"data")
            chip.erase_block(b)
    if verbose:
        print("=====> [1/4] 常规擦写：8 块各 3 次 P/E 循环")
        print(f"  全片擦除 {chip.total_erasures} 次 = 8 块 × 3 次，磨损计数均匀起步")

    # [2/4] 热点压测：块 0 反复擦写直到耐久耗尽，坏块诞生
    cycles = torture_block(chip, 0)
    rejected = ""
    try:
        chip.program_page(0, 0, b"again")
    except BadBlockError as e:
        rejected = str(e)
    if verbose:
        print(f"=====> [2/4] 热点压测：块 0 连续擦写 {cycles:,} 次到耐久极限")
        print(f"  坏块诞生 ✅：块 0 计数 {chip.wear[0]:,} = 耐久极限 {chip.endurance:,}，"
              f"状态 BAD")
        print(f"  再访问被拒 ✅：{rejected}")

    # [3/4] 隔离性：块 0 死了，其余块照常工作
    chip.program_page(1, 0, b"alive")
    alive = chip.read_page(1, 0).startswith(b"alive")
    if verbose:
        print(f"=====> [3/4] 隔离性：坏块之外的世界")
        print(f"  块 1 写入读回 {'完好 ✅' if alive else '异常 ❌'}——坏块只隔离自己，"
              f"不牵连邻居")

    # [4/4] 磨损账本总览：逐块打印计数/剩余寿命/状态，并对账
    book = chip.ledger()
    if verbose:
        print("=====> [4/4] 磨损账本总览（P/E 计数 / 剩余寿命 / 状态）")
        for b, row in book.items():
            print(f"  块 {b}: {row['wear']:>5,} / {row['remaining']:>5,} / {row['state']}")
        print(f"  💡 一块热点写入 3 天就能耗尽 3000 次 P/E——把擦除摊到所有块上"
              f"（磨损均衡，实验 11/12）是 SSD 的续命术。")
    return chip


if __name__ == "__main__":
    run_demo()
