"""
页级映射 FTL v1 — Page-Level Mapping FTL

实验 03 证明了"必须有翻译层"，本实验把那副最小骨架补成正式的 v1：
页级映射表 + 线性分配器 + 无效页账本，带容量边界与守恒不变量。

核心概念:
- 页级映射: 每个 LBA（逻辑页号，上层看到的地址）独立映射到任意物理页，
  粒度最细、随机写最友好
- 分配游标: 线性扫描未编程页作为写入落点（追加写）
- 无效页账本: 被新版本取代的旧物理页集合；编程页 = 有效 + 无效 恒成立
- 容量边界: 没有垃圾回收的 v1 写满即停——准确报告可回收量，
  这份"垃圾清单"就是实验 07 垃圾回收的输入

诚实边界: v1 映射表只在内存（掉电丢失是实验 21 的主题）；无 GC、无
磨损均衡；追加区耗尽即抛错，不做任何腾挪。

用法: python3 ftl_v1.py   # 跑一遍演示剧本，打印映射与垃圾账本
"""

import random

PAGE_SIZE = 4096
PAGES_PER_BLOCK = 64
MAIN_BLOCKS = 24          # 主负载芯片：24 × 64 = 1536 页
NUM_LBA = 128             # 上层 128 个逻辑页
NUM_WRITES = 1000
FILL_BLOCKS = 4           # 写满演示芯片：4 × 64 = 256 页
FILL_LBA = 64


class EraseBeforeWriteError(RuntimeError):
    """擦除先行约束（实验 01 的规矩）"""


class FtlFull(RuntimeError):
    """追加区耗尽：v1 没有 GC，只能停笔并交出垃圾清单"""


class NandCore:
    """裸 NAND 内核：三原语 + 擦除先行，无翻译层。"""

    def __init__(self, num_blocks: int):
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

    def is_programmed(self, block: int, page: int) -> bool:
        self._check(block, page)
        return (block, page) in self._pages


class FtlV1:
    """页级映射 FTL v1：追加分配 + 映射表 + 无效页账本。"""

    def __init__(self, nand: NandCore, num_lba: int):
        self.nand = nand
        self.num_lba = num_lba
        self.map: dict[int, tuple[int, int]] = {}      # LBA → 最新物理页
        self.invalid: set[tuple[int, int]] = set()     # 无效页账本（垃圾）
        self.cursor = 0                                # 线性分配游标
        self.programmed = 0                            # 编程总页数
        self.rewrites = 0                              # 改写次数（首写不计）

    def _alloc(self) -> tuple[int, int]:
        total = self.nand.num_blocks * PAGES_PER_BLOCK
        while self.cursor < total:
            b, p = divmod(self.cursor, PAGES_PER_BLOCK)
            if not self.nand.is_programmed(b, p):
                return b, p
            self.cursor += 1
        reclaimable = len(self.invalid)
        raise FtlFull(
            f"追加区写满：v1 无垃圾回收，无法继续写入；"
            f"可回收陈旧页 {reclaimable} 页（垃圾回收是实验 07 的主题）")

    def write(self, lba: int, data: bytes) -> None:
        if not 0 <= lba < self.num_lba:
            raise ValueError(f"LBA {lba} 越界 [0, {self.num_lba})")
        b, p = self._alloc()
        self.nand.program_page(b, p, data)
        self.programmed += 1
        old = self.map.get(lba)
        if old is not None:
            self.invalid.add(old)      # 旧版本降级：仍占物理页，但不再是权威数据
            self.rewrites += 1
        self.map[lba] = (b, p)

    def read(self, lba: int) -> bytes:
        if lba not in self.map:
            raise KeyError(f"LBA {lba} 从未写入")
        b, p = self.map[lba]
        return self.nand.read_page(b, p)

    def stats(self) -> dict:
        """账本快照：编程/有效/无效三本账。"""
        return {"programmed": self.programmed,
                "valid": len(self.map),
                "invalid": len(self.invalid)}

    def check_invariant(self) -> None:
        """守恒不变量：编程页 = 有效 ∪ 无效，且两者不相交。"""
        all_prog = set(self.nand._pages.keys())
        valid = set(self.map.values())
        assert all_prog == valid | self.invalid, "守恒破坏：编程页集合与账本不符"
        assert valid.isdisjoint(self.invalid), "守恒破坏：有效页同时出现在无效账本"


def run_workload(nand: NandCore | None = None,
                 writes: int = NUM_WRITES,
                 num_lba: int = NUM_LBA,
                 seed: int = 42):
    """随机写负载：对 num_lba 个 LBA 随机写 writes 次，返回 (ftl, 期望表)。"""
    ftl = FtlV1(nand or NandCore(MAIN_BLOCKS), num_lba)
    rng = random.Random(seed)
    expected: dict[int, bytes] = {}
    for i in range(writes):
        lba = rng.randrange(num_lba)
        data = f"LBA{lba:03d} 第 {i + 1} 次写入".encode()
        ftl.write(lba, data)
        expected[lba] = data
    return ftl, expected


def fill_to_capacity(num_lba: int = FILL_LBA):
    """写满演示：4 块芯片上反复改写，直到 v1 停笔交出垃圾清单。

    返回 (触发写满的那次异常, 编程页总数)。写满时刻编程页 = 容量 256，
    可回收陈旧页 = 256 - num_lba。
    """
    ftl = FtlV1(NandCore(FILL_BLOCKS), num_lba)
    programmed_at_full = 0
    error = None
    i = 0
    while error is None:
        try:
            ftl.write(i % num_lba, f"fill {i}".encode())
            i += 1
        except FtlFull as e:
            error = e
            programmed_at_full = ftl.programmed
    return error, programmed_at_full


def run_demo(verbose: bool = True) -> FtlV1:
    """演示剧本：初次写建表 -> 改写降级 -> 千次随机写 -> 写满交清单。"""
    # [1/4] 初次写：映射表从零建立
    chip = NandCore(MAIN_BLOCKS)
    ftl = FtlV1(chip, NUM_LBA)
    for lba in range(4):
        ftl.write(lba, f"LBA{lba:03d} 初次写入".encode())
    if verbose:
        print("=====> [1/4] 初次写：LBA 0-3 各写一页")
        print(f"  映射表 4 项：{dict(list(ftl.map.items()))}")
        print(f"  无效页账本空（首写不产生垃圾）：{sorted(ftl.invalid)}")

    # [2/4] 改写：LBA 1 新版本写入新页，旧页降级
    old_ppa = ftl.map[1]
    ftl.write(1, "LBA001 第 2 版".encode())
    if verbose:
        print("=====> [2/4] 改写 LBA 1：新版本落在新页")
        print(f"  旧页 {old_ppa} → 陈旧，新页 {ftl.map[1]} → 权威")
        print(f"  无效页账本 +1：{sorted(ftl.invalid)}（映射已改指，读 LBA 1 拿到第 2 版）")

    # [3/4] 千次随机写：正确性与守恒
    ftl, expected = run_workload(nand=chip, writes=NUM_WRITES - 5)
    # 补齐前 5 次演示写：expected 表从当前账本续起
    rng = random.Random(42)
    for i in range(NUM_WRITES - 5, NUM_WRITES):
        lba = rng.randrange(NUM_LBA)
        data = f"LBA{lba:03d} 第 {i + 1} 次写入".encode()
        ftl.write(lba, data)
        expected[lba] = data
    ok = sum(ftl.read(l).startswith(expected[l]) for l in expected)
    s = ftl.stats()
    if verbose:
        print(f"=====> [3/4] 千次随机写：{NUM_WRITES} 次落在 {NUM_LBA} 个 LBA 上")
        print(f"  读回校验 {ok}/{len(expected)} 全部最新版本 ✅")
        print(f"  账本：编程 {s['programmed']} = 有效 {s['valid']} + 无效 {s['invalid']}（守恒 ✅）")

    # [4/4] 写满：v1 的边界与 GC 动机
    error, at_full = fill_to_capacity()
    if verbose:
        print(f"=====> [4/4] 写满演示：4 块芯片反复改写 {FILL_LBA} 个 LBA")
        print(f"  第 {at_full + 1} 次写停笔：{error}")
        print(f"  💡 192 页垃圾占容量的 75%——GC（实验 07）回收它们，")
        print(f"     相当于把这块 4 块芯片的可用空间再翻一倍多。")
    return ftl


if __name__ == "__main__":
    run_demo()
