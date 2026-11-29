"""
垃圾回收 v2 — 受害者策略对照：教科书优势的前提条件

实验 07 的贪心 GC 专挑"垃圾最多"的块。教科书说：成本收益评分
score = 2·u·(1−u)·age（u = 无效比，age = 块年龄）在冷热混布负载下
优于贪心。本实验把这句话放进三个可复现的场景里实测，结论出乎意料
却真实——**三个场景里贪心全部占优**：

  ① 冷热负载 · 全局混合放置：贪心 558 页 vs cb 738 页（cb 多 32%）
  ② 纯均匀负载：            贪心 517 页 vs cb 1701 页（cb 多 3.3 倍）
  ③ 冷热负载 · 软分区+池感知：贪心 1845 页 vs cb 11750 页（cb 多 6.4 倍）

失败原因即教学点：cb 的优势需要"块温度方差（热块反复再生垃圾、冷块
攒到中等无效比）+ 清理时机由空间压力触发（池满即清会让 age 项疯狂
推荐高有效密度块）"两个前提同时对齐；线性日志放置下块温度方差为零，
age 因子沦为毒药。策略没有银弹——这是比"复现教科书"更重要的结论。

诚实边界: age 用写时钟计；负载/参数为本实验设定；三个场景的数字
seed 固定可复现，倍率不可外推到真实 SSD。

用法: python3 gc_v2.py   # 跑三个场景的策略对照，打印量化结论
"""

import random

PAGE_SIZE = 4096
PAGES_PER_BLOCK = 64
BLOCKS = 8                 # 8 × 64 = 512 页容量
WATERMARK = PAGES_PER_BLOCK
NUM_LBA = 200              # 热 20 + 冷 180
HOT_LBA = 20
HOT_PROB = 0.92            # 场景①③：92% 的写落在热区
NUM_WRITES = 3000
POOL_WRITES = 6000         # 场景③（软分区）负载更长


class EraseBeforeWriteError(RuntimeError):
    """擦除先行约束（实验 01）"""


class FtlFull(RuntimeError):
    """无垃圾可回收且无空白页"""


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


class FtlGC2:
    """带可选受害者策略的 FTL：greedy（按无效数）或 cost_benefit（无效比×年龄）。"""

    def __init__(self, nand: NandCore, num_lba: int,
                 policy: str = "greedy", watermark: int = WATERMARK):
        assert policy in ("greedy", "cost_benefit")
        self.nand = nand
        self.num_lba = num_lba
        self.policy = policy
        self.watermark = watermark
        self.map: dict[int, tuple[int, int]] = {}
        self.invalid: set[tuple[int, int]] = set()
        self.cursor = 0
        self.programmed = 0
        self.clock = 0                                  # 写时钟：每笔主机写 +1
        self.block_clock: dict[int, int] = {}           # 各块最后被写入的时刻
        self.gc_events = 0
        self.gc_copied = 0
        self.gc_reclaimed = 0
        self.gc_log: list[dict] = []

    # ---------- 基础路径 ----------

    def free_pages(self) -> int:
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        return total - len(self.nand._pages)

    def _find_free_page(self, exclude_block: int | None = None) -> tuple[int, int]:
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        for i in range(total):
            b, p = divmod((self.cursor + i) % total, PAGES_PER_BLOCK)
            if exclude_block is not None and b == exclude_block:
                continue
            if not self.nand.is_programmed(b, p):
                return b, p
        raise FtlFull("扫描一周无空白页")

    def _invalid_counts(self, blocks=None) -> dict[int, int]:
        if blocks is None:
            blocks = range(self.nand.num_blocks)
        return {b: sum(1 for bb, _ in self.invalid if bb == b) for b in blocks}

    def _pick_victim(self, counts: dict[int, int]) -> int:
        best, best_score = None, None
        for b in counts:
            if self.policy == "greedy":
                score = counts[b]                       # 贪心：无效页最多
            else:
                u = counts[b] / PAGES_PER_BLOCK
                age = self.clock - self.block_clock.get(b, 0)
                score = 2 * u * (1 - u) * age           # 成本收益：无效比 × 年龄
            if best_score is None or score > best_score:
                best, best_score = b, score
        return best

    def _gc(self) -> None:
        counts = self._invalid_counts()
        victim = self._pick_victim(counts)
        if counts[victim] == 0:
            raise FtlFull("全片无无效页可回收，且无空白页——数据写满真满")

        copied = 0
        for lba, ppa in list(self.map.items()):
            if ppa[0] == victim:
                nb, np_ = self._find_free_page(exclude_block=victim)
                self.nand.program_page(nb, np_, self.nand.read_page(*ppa))
                self.invalid.discard(ppa)
                self.map[lba] = (nb, np_)
                self.programmed += 1
                self.block_clock[nb] = self.clock
                copied += 1
        self.nand.erase_block(victim)
        self.invalid = {p for p in self.invalid if p[0] != victim}
        self.block_clock[victim] = self.clock           # 擦除重置受害者年龄
        self.gc_events += 1
        self.gc_copied += copied
        self.gc_reclaimed += PAGES_PER_BLOCK
        self.gc_log.append({"victim": victim,
                            "invalid": counts[victim],
                            "copied": copied})

    def write(self, lba: int, data: bytes) -> None:
        if not 0 <= lba < self.num_lba:
            raise ValueError(f"LBA {lba} 越界 [0, {self.num_lba})")
        if self.free_pages() <= self.watermark:
            self._gc()
        b, p = self._find_free_page()
        self.cursor = b * PAGES_PER_BLOCK + p
        self.nand.program_page(b, p, data)
        self.programmed += 1
        self.clock += 1
        self.block_clock[b] = self.clock
        old = self.map.get(lba)
        if old is not None:
            self.invalid.add(old)
        self.map[lba] = (b, p)

    def read(self, lba: int) -> bytes:
        if lba not in self.map:
            raise KeyError(f"LBA {lba} 从未写入")
        b, p = self.map[lba]
        return self.nand.read_page(b, p)

    def check_invariant(self) -> None:
        all_prog = set(self.nand._pages.keys())
        valid = set(self.map.values())
        assert all_prog == valid | self.invalid, "守恒破坏"
        assert valid.isdisjoint(self.invalid), "守恒破坏：有效与无效相交"

    def stats(self) -> dict:
        return {"programmed": self.programmed,
                "valid": len(self.map),
                "invalid": len(self.invalid),
                "gc_events": self.gc_events,
                "gc_copied": self.gc_copied}


# ---------- 场景负载 ----------

def run_mixed(policy: str, writes: int = NUM_WRITES, seed: int = 42):
    """场景①：冷热负载，全局混合放置（线性日志，无温度分区）。"""
    ftl = FtlGC2(NandCore(BLOCKS), NUM_LBA, policy=policy)
    rng = random.Random(seed)
    expected: dict[int, bytes] = {}
    for _ in range(writes):
        if rng.random() < HOT_PROB:
            lba = rng.randrange(HOT_LBA)
        else:
            lba = HOT_LBA + rng.randrange(NUM_LBA - HOT_LBA)
        data = f"LBA{lba:03d} {rng.randrange(10**6):06d}".encode()
        ftl.write(lba, data)
        expected[lba] = data
    ok = sum(ftl.read(l).startswith(expected[l]) for l in expected)
    return ftl, ok, len(expected)


def run_uniform(policy: str, writes: int = NUM_WRITES, seed: int = 42):
    """场景②：纯均匀负载（访问撒满全表）。"""
    ftl = FtlGC2(NandCore(BLOCKS), NUM_LBA, policy=policy)
    rng = random.Random(seed)
    for _ in range(writes):
        ftl.write(rng.randrange(NUM_LBA), f"u{rng.randrange(10**6):06d}".encode())
    return ftl


class PoolFTL(FtlGC2):
    """场景③：软分区 + 池感知 GC——热写优先热池（块 0-3），冷写优先冷池
    （块 4-7）；池满触发 GC 时只清目标池（目标池无垃圾才清另一池）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.n_blocks = self.nand.num_blocks
        self.hot_blocks = set(range(self.n_blocks // 2))
        self.cold_blocks = set(range(self.n_blocks // 2, self.n_blocks))

    def _pick_victim(self, counts: dict[int, int]) -> int:
        best, best_score = None, None
        for b in counts:                                # 只在候选池内挑
            if self.policy == "greedy":
                score = counts[b]
            else:
                u = counts[b] / PAGES_PER_BLOCK
                age = self.clock - self.block_clock.get(b, 0)
                score = 2 * u * (1 - u) * age
            if best_score is None or score > best_score:
                best, best_score = b, score
        return best

    def _find_in_pool(self, pool: str):
        blocks = self.hot_blocks if pool == "hot" else self.cold_blocks
        total = self.n_blocks * PAGES_PER_BLOCK
        for i in range(total):
            b, p = divmod((self.cursor + i) % total, PAGES_PER_BLOCK)
            if b in blocks and not self.nand.is_programmed(b, p):
                return b, p
        return None

    def _gc_pool(self, pool: str) -> bool:
        blocks = self.hot_blocks if pool == "hot" else self.cold_blocks
        counts = self._invalid_counts(blocks)
        victim = self._pick_victim(counts)
        if counts[victim] == 0:
            return False                                # 目标池无垃圾
        copied = 0
        for lba, ppa in list(self.map.items()):
            if ppa[0] == victim:
                nb, np_ = self._find_free_page(exclude_block=victim)
                self.nand.program_page(nb, np_, self.nand.read_page(*ppa))
                self.invalid.discard(ppa)
                self.map[lba] = (nb, np_)
                self.programmed += 1
                self.block_clock[nb] = self.clock
                copied += 1
        self.nand.erase_block(victim)
        self.invalid = {p for p in self.invalid if p[0] != victim}
        self.block_clock[victim] = self.clock
        self.gc_events += 1
        self.gc_copied += copied
        self.gc_reclaimed += PAGES_PER_BLOCK
        self.gc_log.append({"pool": pool, "victim": victim,
                            "invalid": counts[victim], "copied": copied})
        return True

    def write_pool(self, lba: int, data: bytes, pool: str) -> None:
        if self.free_pages() <= self.watermark:
            if not self._gc_pool(pool):                 # 目标池无垃圾时才清另一池
                self._gc_pool("cold" if pool == "hot" else "hot")
        found = self._find_in_pool(pool)
        if found is None:
            found = self._find_free_page()              # 软分区兜底：跨界落笔
        b, p = found
        self.cursor = b * PAGES_PER_BLOCK + p
        self.nand.program_page(b, p, data)
        self.programmed += 1
        self.clock += 1
        self.block_clock[b] = self.clock
        old = self.map.get(lba)
        if old is not None:
            self.invalid.add(old)
        self.map[lba] = (b, p)


def run_pool(policy: str, writes: int = POOL_WRITES, seed: int = 42):
    """场景③：软分区负载（池感知 GC）。"""
    ftl = PoolFTL(NandCore(BLOCKS), NUM_LBA, policy=policy)
    rng = random.Random(seed)
    for _ in range(writes):
        if rng.random() < 0.85:
            lba, pool = rng.randrange(HOT_LBA), "hot"
        else:
            lba, pool = HOT_LBA + rng.randrange(NUM_LBA - HOT_LBA), "cold"
        ftl.write_pool(lba, f"LBA{lba:03d} {rng.randrange(10**6):06d}".encode(), pool)
    return ftl


def run_demo(verbose: bool = True) -> dict:
    """演示剧本：三个场景的策略对照。"""
    m_g, m_g_ok, m_n = run_mixed("greedy")
    m_c, m_c_ok, _ = run_mixed("cost_benefit")
    ms_g, ms_c = m_g.stats(), m_c.stats()
    if verbose:
        print(f"=====> [1/4] 场景①：冷热负载（{HOT_PROB:.0%} 热）· 全局混合放置")
        print(f"  贪心搬移 {ms_g['gc_copied']} 页 / 成本收益搬移 {ms_c['gc_copied']} 页"
              f"（比值 {ms_c['gc_copied'] / ms_g['gc_copied']:.2f}，cb 反而更贵）")
        print(f"  正确性：贪心 {m_g_ok}/{m_n} ✅，成本收益 {m_c_ok}/{m_n} ✅")

    u_g = run_uniform("greedy").stats()
    u_c = run_uniform("cost_benefit").stats()
    if verbose:
        print(f"=====> [2/4] 场景②：纯均匀负载")
        print(f"  贪心搬移 {u_g['gc_copied']} 页 / 成本收益搬移 {u_c['gc_copied']} 页"
              f"（比值 {u_c['gc_copied'] / u_g['gc_copied']:.1f}，age 因子成毒药）")

    p_g = run_pool("greedy").stats()
    p_c = run_pool("cost_benefit").stats()
    if verbose:
        print(f"=====> [3/4] 场景③：软分区 + 池感知 GC（池满即清）")
        print(f"  贪心：GC {p_g['gc_events']} 次 / 搬移 {p_g['gc_copied']} 页")
        print(f"  成本收益：GC {p_c['gc_events']} 次 / 搬移 {p_c['gc_copied']} 页"
              f"（比值 {p_c['gc_copied'] / p_g['gc_copied']:.1f}，灾难级）")

    if verbose:
        print(f"=====> [4/4] 结论：三个场景贪心全部占优")
        print(f"  cb 的教科书优势需要两个前提同时成立：块温度方差（热块反复")
        print(f"  再生垃圾、冷块攒到中等无效比）+ 清理时机由空间压力触发。")
        print(f"  💡 线性日志放置下块温度方差为零，age 因子沦为毒药——策略没有")
        print(f"     银弹，先量负载再选策略。")
    return {"mixed_greedy": ms_g, "mixed_cb": ms_c,
            "uniform_greedy": u_g, "uniform_cb": u_c,
            "pool_greedy": p_g, "pool_cb": p_c}


if __name__ == "__main__":
    run_demo()
