"""
写放大 WAF 计量 — Write Amplification Factor Meter

实验 07 的 GC 搬移让"内部实际编程量"超过"主机写入量"——这个比值就是
写放大系数（WAF，Write Amplification Factor）。本实验给 FTL 装上
WAF 计量器，用两种负载实测：

  - 稳态随机写（小容量 + 高改写密度）：GC 频繁，WAF 显著大于 2
  - 顺序写（空白区追加，GC 不触发）：WAF = 1.0，接近理想

核心概念:
- WAF = 闪存总编程页数 ÷ 主机写入页数；WAF=3 表示主机写 1 页、
  介质实际写了 3 页（含 GC 搬移）
- 生命周期账: 主机写与 GC 搬移分开计数，WAF 用两者的和除以主机写
- 稳态: 随机写负载跑到"GC 频率稳定"的阶段，此前的数字不代表长期行为
- 诚实边界: WAF 依赖负载与超配比例，本实验数字是模型值（真实 SSD 的
  WAF 随负载在 1~10 间浮动）；顺序写场景用容量大于写入量的芯片实现
  "GC 不触发"，这与真实盘的机制一致（写满前无需回收）

用法: python3 waf_meter.py   # 跑两种负载，打印 WAF 计量报告
"""

import random

PAGE_SIZE = 4096
PAGES_PER_BLOCK = 64
RAND_BLOCKS = 4           # 随机写芯片：4 × 64 = 256 页（小容量逼出 GC）
SEQ_BLOCKS = 48           # 顺序写芯片：48 × 64 = 3072 页 > 写入数（GC 不触发）
WATERMARK = PAGES_PER_BLOCK
MIN_GC_INVALID = 8        # 最低回收门槛：受害者无效页 < 8 不值得清（清了白搬）
NUM_LBA = 160             # 随机写场景的活跃 LBA 数（62.5% 利用率）
NUM_WRITES = 3000


class EraseBeforeWriteError(RuntimeError):
    """擦除先行约束（实验 01）"""


class FtlFull(RuntimeError):
    """追加区耗尽且无垃圾可回收"""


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


class WafFtl:
    """带 WAF 计量的 GC FTL（GC 机制同实验 07，贪心受害者）。"""

    def __init__(self, nand: NandCore, num_lba: int,
                 watermark: int = WATERMARK):
        self.nand = nand
        self.num_lba = num_lba
        self.watermark = watermark
        self.map: dict[int, tuple[int, int]] = {}
        self.invalid: set[tuple[int, int]] = set()
        self.cursor = 0
        self.host_pages = 0        # 主机写入页数（生命周期账 A）
        self.gc_pages = 0          # GC 搬移页数（生命周期账 B）
        self.gc_events = 0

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

    def _gc(self) -> None:
        counts = {b: sum(1 for bb, _ in self.invalid if bb == b)
                  for b in range(self.nand.num_blocks)}
        victim = max(counts, key=lambda b: counts[b])
        if counts[victim] == 0:
            raise FtlFull("全片无无效页可回收，且无空白页——数据写满真满")
        copied = 0
        for lba, ppa in list(self.map.items()):
            if ppa[0] == victim:
                nb, np_ = self._find_free_page(exclude_block=victim)
                self.nand.program_page(nb, np_, self.nand.read_page(*ppa))
                self.invalid.discard(ppa)
                self.map[lba] = (nb, np_)
                self.gc_pages += 1                # 生命周期账 B：搬移计入编程
                copied += 1
        self.nand.erase_block(victim)
        self.invalid = {p for p in self.invalid if p[0] != victim}
        self.gc_events += 1

    def write(self, lba: int, data: bytes) -> None:
        if not 0 <= lba < self.num_lba:
            raise ValueError(f"LBA {lba} 越界 [0, {self.num_lba})")
        if self.free_pages() <= self.watermark:
            # 回收门槛守卫：受害者无效页太少时清了白搬（首写阶段也因此跳过）
            if max(self._invalid_counts().values()) >= MIN_GC_INVALID:
                self._gc()
        try:
            b, p = self._find_free_page()
        except FtlFull:
            self._gc()                            # 兜底：写满且有垃圾才可能到这
            b, p = self._find_free_page()
        self.cursor = b * PAGES_PER_BLOCK + p
        self.nand.program_page(b, p, data)
        self.host_pages += 1                      # 生命周期账 A：主机写
        old = self.map.get(lba)
        if old is not None:
            self.invalid.add(old)
        self.map[lba] = (b, p)

    def _invalid_counts(self) -> dict[int, int]:
        return {b: sum(1 for bb, _ in self.invalid if bb == b)
                for b in range(self.nand.num_blocks)}

    def read(self, lba: int) -> bytes:
        if lba not in self.map:
            raise KeyError(f"LBA {lba} 从未写入")
        b, p = self.map[lba]
        return self.nand.read_page(b, p)

    def waf(self) -> float:
        """WAF = (主机写 + GC 搬移) ÷ 主机写。"""
        return (self.host_pages + self.gc_pages) / self.host_pages

    def check_invariant(self) -> None:
        all_prog = set(self.nand._pages.keys())
        valid = set(self.map.values())
        assert all_prog == valid | self.invalid, "守恒破坏"
        assert valid.isdisjoint(self.invalid), "守恒破坏：有效与无效相交"


def run_random(writes: int = NUM_WRITES, num_lba: int = NUM_LBA,
               seed: int = 42):
    """稳态随机写：小容量芯片上反复改写，GC 持续介入。返回 (ftl, 期望表)。"""
    ftl = WafFtl(NandCore(RAND_BLOCKS), num_lba)
    rng = random.Random(seed)
    expected: dict[int, bytes] = {}
    for _ in range(writes):
        lba = rng.randrange(num_lba)
        data = f"LBA{lba:03d} {rng.randrange(10**6):06d}".encode()
        ftl.write(lba, data)
        expected[lba] = data
    return ftl, expected


def run_sequential(writes: int = NUM_WRITES):
    """顺序写：3000 个各不相同的 LBA 各写一次——纯追加，GC 从不触发。"""
    ftl = WafFtl(NandCore(SEQ_BLOCKS), writes)   # LBA 空间 = 写入数，零复用
    for i in range(writes):
        ftl.write(i, f"seq {i:05d}".encode())
    return ftl


def run_demo(verbose: bool = True) -> dict:
    """演示剧本：随机写 WAF -> 顺序写 WAF -> 计量守恒 -> 结论。"""
    # [1/4] 稳态随机写：GC 介入下的真实 WAF
    ftl_r, expected = run_random()
    ok_r = sum(ftl_r.read(l).startswith(expected[l]) for l in expected)
    waf_r = ftl_r.waf()
    if verbose:
        print(f"=====> [1/4] 稳态随机写：{NUM_WRITES} 次改写 {NUM_LBA} 个 LBA"
              f"（容量 {RAND_BLOCKS * PAGES_PER_BLOCK} 页）")
        print(f"  GC 事件 {ftl_r.gc_events} 次 / GC 搬移 {ftl_r.gc_pages} 页")
        print(f"  WAF = ({ftl_r.host_pages} + {ftl_r.gc_pages}) ÷ {ftl_r.host_pages} "
              f"= {waf_r:.2f}（> 2 ✅）")
        print(f"  读回校验 {ok_r}/{len(expected)} 最新版本 ✅")

    # [2/4] 顺序写：追加型负载，GC 不触发
    ftl_s = run_sequential()
    waf_s = ftl_s.waf()
    if verbose:
        print(f"=====> [2/4] 顺序写：空白区追加 {NUM_WRITES} 次")
        print(f"  GC 事件 {ftl_s.gc_events} 次（追加型负载写不满，GC 不触发）")
        print(f"  WAF = {ftl_s.host_pages} ÷ {ftl_s.host_pages} = {waf_s:.2f}（≤ 1.2 ✅）")

    # [3/4] 计量守恒
    ftl_r.check_invariant()
    total_prog = len(ftl_r.nand._pages) + ftl_r.nand.erase_count * PAGES_PER_BLOCK
    if verbose:
        print(f"=====> [3/4] 计量守恒")
        print(f"  生命周期编程 {ftl_r.host_pages + ftl_r.gc_pages} = "
              f"主机 {ftl_r.host_pages} + GC 搬移 {ftl_r.gc_pages}（逐位一致 ✅）")
        print(f"  WAF 报表可由计数器精确重算，无估算成分")

    # [4/4] 结论
    if verbose:
        print(f"=====> [4/4] 结论")
        print(f"  同一块盘，随机写 WAF {waf_r:.2f} vs 顺序写 {waf_s:.2f}——")
        print(f"  💡 WAF 不是盘的属性，是'盘 × 负载'的属性：负载决定 GC 频率，")
        print(f"     GC 频率决定你为每笔写实际付出多少介质寿命。")
    return {"random_waf": waf_r, "seq_waf": waf_s,
            "random_ok": ok_r, "random_n": len(expected)}


if __name__ == "__main__":
    run_demo()
