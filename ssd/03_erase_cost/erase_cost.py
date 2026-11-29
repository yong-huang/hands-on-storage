"""
擦除先行的代价 — Why FTL Must Exist

用对照实验回答"为什么必须有 FTL"：
- 方案 A（原位更新）：直接覆写 → 被擦除先行拒绝；绕开约束整块擦除 →
  同块邻居数据全部被毁。结论：原位更新在 NAND 上根本不成立。
- 方案 B（异地更新）：把新版本写到空白页、改映射指针——正确性 100%，
  但旧版本变成陈旧页（stale page）堆积成垃圾。结论：FTL 的最小骨架
  = 一张"逻辑地址 → 物理页"映射表 + 只增不改的追加写。

核心概念:
- 原位更新（in-place update）：把新数据写到旧数据所在的同一物理页
- 异地更新（out-of-place update）：新版本写到别处空白页，旧页作废
- 陈旧页（stale page）：被新版本取代但介质上还占着位置的旧版本，
  垃圾回收（实验 07）要回收的对象
- 映射表：逻辑页号 → 物理页位置，FTL 的心脏

诚实边界：本实验的 LogFTL 只做"映射 + 追加"，不做垃圾回收/磨损均衡/
掉电保护（它们是实验 07/11/21 的主题）；追加区写满即抛错，真实 FTL
在这时会触发回收腾地方。

用法: python3 erase_cost.py   # 跑一遍对照实验，打印两种方案的结局
"""

import random

PAGE_SIZE = 4096
PAGES_PER_BLOCK = 64
NUM_BLOCKS = 24            # 方案 B 的追加区：24 × 64 = 1536 页容量
NUM_LBA = 32               # 上层可见 32 个逻辑页
NUM_WRITES = 1000          # 随机写次数


class EraseBeforeWriteError(RuntimeError):
    """擦除先行约束：已编程页拒绝复编程（实验 01 的规矩）"""


class RawNand:
    """裸 NAND：只有三原语和擦除先行约束，没有任何翻译层。"""

    def __init__(self, num_blocks: int = NUM_BLOCKS):
        self.num_blocks = num_blocks
        self._pages: dict[tuple[int, int], bytes] = {}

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
                f"页 (块 {block}, 页 {page}) 自上次擦除后已编程：先整块擦除再写")
        self._pages[(block, page)] = data.ljust(PAGE_SIZE, bytes([0xFF]))

    def erase_block(self, block: int) -> None:
        self._check(block, 0)
        for key in [k for k in self._pages if k[0] == block]:
            del self._pages[key]

    def is_programmed(self, block: int, page: int) -> bool:
        self._check(block, page)
        return (block, page) in self._pages


class LogFTL:
    """方案 B 的最小骨架：追加写 + LBA→物理页映射。"""

    def __init__(self, nand: RawNand, num_lba: int = NUM_LBA):
        self.nand = nand
        self.num_lba = num_lba
        self.map: dict[int, tuple[int, int]] = {}   # LBA → 最新版本物理页
        self.stale: set[tuple[int, int]] = set()    # 被新版本取代的旧页
        self.cursor = 0                             # 追加游标（线性分配）
        self.programmed = 0                         # 编程总页数（对账用）

    def _alloc(self) -> tuple[int, int]:
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        while self.cursor < total:
            b, p = divmod(self.cursor, PAGES_PER_BLOCK)
            if not self.nand.is_programmed(b, p):
                return b, p
            self.cursor += 1
        raise RuntimeError("追加区写满：真实 FTL 在这里触发垃圾回收（实验 07）")

    def write(self, lba: int, data: bytes) -> None:
        if not 0 <= lba < self.num_lba:
            raise ValueError(f"LBA {lba} 越界 [0, {self.num_lba})")
        b, p = self._alloc()
        self.nand.program_page(b, p, data)
        self.programmed += 1
        old = self.map.get(lba)
        if old is not None:
            self.stale.add(old)          # 旧版本降级为陈旧页
        self.map[lba] = (b, p)
        self.cursor += 1

    def read(self, lba: int) -> bytes:
        if lba not in self.map:
            raise KeyError(f"LBA {lba} 从未写入")
        b, p = self.map[lba]
        return self.nand.read_page(b, p)


def run_log_workload(nand: RawNand | None = None,
                     writes: int = NUM_WRITES,
                     seed: int = 42):
    """随机写负载：对 32 个 LBA 随机写 1000 次，返回 (ftl, 期望内容表)。"""
    ftl = LogFTL(nand or RawNand())
    rng = random.Random(seed)
    expected: dict[int, bytes] = {}
    for i in range(writes):
        lba = rng.randrange(ftl.num_lba)
        data = f"LBA{lba:02d} 第 {i + 1} 次写入".encode()
        ftl.write(lba, data)
        expected[lba] = data
    return ftl, expected


def payload(tag: str) -> bytes:
    """演示用短数据。"""
    return tag.encode()


def run_demo(verbose: bool = True) -> LogFTL:
    """演示剧本：约束拦截 -> 邻居全灭 -> 异地更新 -> 垃圾账本。"""
    # [1/4] 原位更新：直接覆写已被擦除先行拦下
    raw = RawNand(num_blocks=1)
    for i in range(4):
        raw.program_page(0, i, payload(f"邻居 {i} 号"))
    reason = ""
    try:
        raw.program_page(0, 1, payload("覆写后的 1 号"))
    except EraseBeforeWriteError as e:
        reason = str(e)
    if verbose:
        print("=====> [1/4] 方案 A 第一步：直接覆写页 (0,1)")
        print(f"  {'被拒 ✅' if reason else '竟然成功 ❌'}：{reason}")

    # [2/4] 硬绕约束：整块擦除后只重写 1 号页 -> 邻居 0/2/3 号全部被毁
    raw.erase_block(0)
    raw.program_page(0, 1, payload("覆写后的 1 号"))
    destroyed = [i for i in (0, 2, 3)
                 if raw.read_page(0, i) == bytes([0xFF]) * PAGE_SIZE]
    if verbose:
        print("=====> [2/4] 方案 A 第二步：整块擦除后只重写 1 号页")
        print(f"  邻居 0/2/3 号读回全 0xFF：{len(destroyed)}/3 页数据被毁 ❌")
        print(f"  结论：更新 4KB 的代价是毁掉整个块（{PAGES_PER_BLOCK} 页 = 256KB）")

    # [3/4] 方案 B：异地更新 + 映射表，1000 次随机写全部正确
    ftl, expected = run_log_workload()
    ok = sum(ftl.read(lba).startswith(expected[lba]) for lba in expected)
    if verbose:
        print(f"=====> [3/4] 方案 B：异地更新，随机写 {NUM_WRITES} 次（{NUM_LBA} 个 LBA）")
        print(f"  读回校验 {ok}/{len(expected)} 全部是最新版本 ✅（100% 正确）")

    # [4/4] 代价：陈旧页账本——垃圾就是这么来的
    valid = len(ftl.map)
    stale = len(ftl.stale)
    if verbose:
        print("=====> [4/4] 方案 B 的代价：陈旧页堆积")
        print(f"  编程页 {ftl.programmed} / 有效页 {valid} / 陈旧页 {stale}"
              f"（占 {stale / ftl.programmed:.1%}）")
        print(f"  💡 正确性的代价是垃圾：96.8% 的已编程空间躺着旧版本——")
        print(f"     回收它们正是垃圾回收（实验 07）存在的理由。")
    return ftl


if __name__ == "__main__":
    run_demo()
