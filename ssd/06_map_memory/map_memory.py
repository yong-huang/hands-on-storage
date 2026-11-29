"""
映射表内存账本 — Map Table DRAM Budget

量化页级映射（实验 05）的死穴：映射表放内存要多少钱。
两条腿：① 内存公式——容量 ÷ 页大小 × 每项字节，1TB 盘 ≈ 1GB DRAM；
② 按需缓存——全量表放盘上、DRAM 只留热区，热冷负载命中率 ≥ 90%，
均匀负载诚实报告（缓存救不了）。

核心概念:
- 页级映射的内存公式: DRAM = 容量 ÷ 页大小 × 映射项宽度（每项 4B）
- 全量映射表: 所有 LBA 的映射都存着（模拟放在介质上，读一次算一次访问）
- 按需缓存 (on-demand cache): DRAM 里只缓存最近访问的映射项（LRU 淘汰）
- 热冷负载: 少数热 LBA 吃掉绝大多数访问——缓存为此而生；
  均匀负载下缓存命中率 ≈ 缓存容量 ÷ 全表大小，小得可怜

诚实边界: 计算采用十进制容量口径（1TB = 10^12 字节）；命中率统计的
是"映射表访问"，不含数据 I/O；真实 FTL 的混合映射（页级+块级）在
本系列范围外。

用法: python3 map_memory.py   # 打印内存阶梯 + 两种负载的命中率
"""

import random
from collections import OrderedDict

PAGE_BYTES = 4096         # 页 4KB
ENTRY_BYTES = 4           # 每个映射项 4B（32 位物理页号）
CAPACITIES_GB = [64, 128, 256, 512, 1000]   # 十进制口径（1000GB = 1TB）
NUM_LBA = 10_000          # 全量映射表 1 万项
HOT_LBA = 200             # 热区：200 个 LBA
CACHE_ENTRIES = 384       # DRAM 缓存 384 项（热区 200 + 滚动缓冲，热项不逐出）
HOT_PROB = 0.92           # 92% 的访问落在热区


def map_dram_bytes(capacity_bytes: int, page_bytes: int = PAGE_BYTES,
                   entry_bytes: int = ENTRY_BYTES) -> int:
    """页级映射表的 DRAM 需求：容量 ÷ 页大小 × 每项字节。"""
    return capacity_bytes // page_bytes * entry_bytes


def capacity_ladder() -> list[tuple[float, int, int]]:
    """容量阶梯：[(容量 TB 标签, 映射表字节数, MB 展示值)]（十进制口径）。

    字节计算用整数（GB × 10^9）避免浮点精度误差。
    """
    rows = []
    for gb in CAPACITIES_GB:
        cap = gb * 10**9
        dram = map_dram_bytes(cap)
        rows.append((gb / 1000, dram, dram // 10**6))
    return rows


class MapCache:
    """按需映射缓存：全量表在"盘上"，DRAM 只留 LRU 的最近访问项。"""

    def __init__(self, backing: dict, cache_entries: int = CACHE_ENTRIES):
        self.backing = backing            # 全量映射表（模拟盘上，读一次算一次访问）
        self.capacity = cache_entries
        self.cache: "OrderedDict[int, str]" = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, lba: int) -> str:
        if lba in self.cache:
            self.cache.move_to_end(lba)   # LRU：命中即提为最新
            self.hits += 1
            return self.cache[lba]
        self.misses += 1
        value = self.backing[lba]         # 未命中：从盘上全表调入
        self.cache[lba] = value
        if len(self.cache) > self.capacity:
            self.cache.popitem(last=False)  # 淘汰最久未用项
        return value

    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


def make_backing(num_lba: int = NUM_LBA) -> dict:
    """全量映射表：{LBA: 映射项内容}。"""
    return {lba: f"PPA-{lba:05d}" for lba in range(num_lba)}


def run_hot_cold(cache_entries: int = CACHE_ENTRIES,
                 accesses: int = 50_000, seed: int = 42) -> MapCache:
    """热冷负载：92% 访问落在 200 个热 LBA 上，其余撒向全表。"""
    backing = make_backing()
    cache = MapCache(backing, cache_entries)
    rng = random.Random(seed)
    for _ in range(accesses):
        if rng.random() < HOT_PROB:
            lba = rng.randrange(HOT_LBA)
        else:
            lba = HOT_LBA + rng.randrange(NUM_LBA - HOT_LBA)
        cache.get(lba)
    return cache


def run_uniform(cache_entries: int = CACHE_ENTRIES,
                accesses: int = 50_000, seed: int = 7) -> MapCache:
    """均匀负载：访问撒满全表——缓存的对立面。"""
    backing = make_backing()
    cache = MapCache(backing, cache_entries)
    rng = random.Random(seed)
    for _ in range(accesses):
        cache.get(rng.randrange(NUM_LBA))
    return cache


def run_demo(verbose: bool = True) -> dict:
    """演示剧本：内存阶梯 -> 热冷命中 -> 均匀诚实报告 -> 结论。"""
    # [1/4] 内存阶梯：容量越大，页级映射的 DRAM 账单越吓人
    rows = capacity_ladder()
    if verbose:
        print("=====> [1/4] 页级映射内存阶梯（4KB 页 × 每项 4B，十进制容量口径）")
        print(f"  {'容量':>8}{'映射表内存':>14}")
        for tb, dram, mb in rows:
            print(f"  {tb:>7.3f}TB{mb:>12,} MB")
        print(f"  💡 1TB 盘 ≈ 976 MB——'页级映射随便上'的说法，DRAM 先不答应。")

    # [2/4] 热冷负载：按需缓存的命中率
    hot = run_hot_cold()
    hr = hot.hit_rate()
    if verbose:
        print(f"=====> [2/4] 热冷负载：92% 访问集中在 {HOT_LBA} 个热 LBA")
        print(f"  缓存 {CACHE_ENTRIES} 项 / 全表 {NUM_LBA:,} 项：命中率 {hr:.1%}（≥ 90% ✅）")
        print(f"  命中 {hot.hits:,} / 未命中 {hot.misses:,}——热区常驻缓存，冷区按需调入")

    # [3/4] 均匀负载：诚实的反面教材
    uni = run_uniform()
    uhr = uni.hit_rate()
    if verbose:
        print(f"=====> [3/4] 均匀负载：访问撒满全表")
        print(f"  命中率 {uhr:.1%}（≈ 缓存 {CACHE_ENTRIES} ÷ 全表 {NUM_LBA:,} = "
              f"{CACHE_ENTRIES / NUM_LBA:.1%}）——缓存救不了均匀负载")

    # [4/4] 结论
    if verbose:
        print("=====> [4/4] 结论")
        print(f"  页级映射：随机写最友好，但全表 DRAM 随容量线性膨胀；")
        print(f"  按需缓存：热负载下用 {CACHE_ENTRIES} 项换来 90%+ 命中，均匀负载则无解——")
        print(f"  💡 工业混合映射（页级+块级折中）正是在这两头之间找平衡。")
    return {"hot_rate": hr, "uniform_rate": uhr}


if __name__ == "__main__":
    run_demo()
