"""
块指纹计算与哈希索引 — Fingerprint Index

重复数据删除的第一步：给每个块发一张"内容身份证"。SHA-256 把任意 4KB
内容映射成 64 位十六进制的定长指纹——内容相同则指纹必相同，内容不同则
指纹（实际意义上）不可能相同。于是"两块是否重复"这个 O(4KB) 的逐字节
比对问题，变成 O(1) 的指纹查表问题：比对指纹代替比对全块。哈希索引
（指纹 → 物理位置）就是去重存储的核心账本，实验 12/13 都建在它之上。

核心概念:
- 内容寻址: 指纹 = SHA-256(data)，指纹即数据身份，与存储位置无关
- 定长指纹: 不管块多大，指纹恒 64 hex，比对成本与块大小无关
- 哈希索引: fp → 位置；相同内容只登记一次，再次出现即"命中"
- 均匀分布: SHA-256 输出均匀，按首字节分 256 桶不会挤在少数桶里

用法: python3 fingerprint_index.py   # 三种重复率数据集切块算指纹，看命中与桶分布
"""

import hashlib
import random
from dataclasses import dataclass, field

CHUNK_SIZE = 4096   # 4KB 定长切块（与真实去重系统同量级）
NUM_BUCKETS = 256   # 以指纹首字节分桶：0x00~0xFF
SEED = 42           # 固定随机种子，输出可复现


def sha256_fingerprint(data: bytes) -> str:
    """数据块的 SHA-256 指纹：64 位 hex，内容相同则指纹相同。"""
    return hashlib.sha256(data).hexdigest()


@dataclass
class IndexStats:
    """索引统计快照：条目数 + 哈希桶占用分布。"""
    entries: int                  # 已登记指纹条数
    num_buckets: int              # 桶总数（256）
    used_buckets: int             # 非空桶数
    max_load: int                 # 单桶最大条目数
    histogram: list[int] = field(default_factory=list)   # 每桶条目数


@dataclass
class DatasetReport:
    """一个数据集写入索引后的对账单。"""
    name: str
    chunks: int            # 逻辑块数
    dup_hits: int          # 重复块命中数（指纹已在册）
    new_entries: int       # 本数据集新登记的指纹数
    dup_ratio: float       # 重复率 = 命中 / 逻辑块
    cum_entries: int       # 写完本数据集后索引累计条目数


class FingerprintIndex:
    """指纹哈希索引：fp → 物理位置。相同指纹只登记一次，可重复查到。"""

    def __init__(self, num_buckets: int = NUM_BUCKETS):
        self.num_buckets = num_buckets
        # 定长桶数组：桶内是小 dict（真实系统是 B-树/可扩展哈希，原理相同）
        self._buckets: list[dict[str, int]] = [{} for _ in range(num_buckets)]
        self.duplicate_inserts = 0   # 收到重复登记的次数（重复块的直接证据）

    def _bucket_of(self, fp: str) -> int:
        """桶号 = 指纹首字节（0x00~0xFF）。任何均匀投影都可以，取最直白的一个。"""
        return int(fp[:2], 16) % self.num_buckets

    def insert(self, fp: str, location: int) -> bool:
        """登记指纹。已在册则拒绝（返回 False）——重复块只登记一次。"""
        bucket = self._buckets[self._bucket_of(fp)]
        if fp in bucket:
            self.duplicate_inserts += 1
            return False
        bucket[fp] = location
        return True

    def lookup(self, fp: str) -> int | None:
        """查指纹对应的位置；不在册返回 None。"""
        return self._buckets[self._bucket_of(fp)].get(fp)

    def contains(self, fp: str) -> bool:
        """指纹是否在册——去重写路径的"命中"判定就靠它。"""
        return fp in self._buckets[self._bucket_of(fp)]

    def stats(self) -> IndexStats:
        """条目数与桶占用分布（均匀性检验的原料）。"""
        hist = [len(b) for b in self._buckets]
        return IndexStats(entries=sum(hist), num_buckets=self.num_buckets,
                          used_buckets=sum(1 for h in hist if h > 0),
                          max_load=max(hist), histogram=hist)


def make_dataset(name: str, n_chunks: int, dup_rate: float,
                 seed: int) -> list[bytes]:
    """合成指定重复率的数据集：以概率 dup_rate 重放池中旧块，否则生成新块。

    注意：前缀 f"{name[:4]}-{i:05d}|" 恒为 11 字节——变长前缀会扰动
    rng.randbytes 的字节数，随机流就不再可复现（实验 14 的同款坑）。
    """
    rng = random.Random(seed)
    pool: list[bytes] = []
    chunks: list[bytes] = []
    for i in range(n_chunks):
        if pool and rng.random() < dup_rate:
            chunks.append(rng.choice(pool))          # 重复块：从池中重放
        else:
            head = f"{name[:4]}-{i:05d}|".encode()   # 恒 11 字节
            pool.append(head + rng.randbytes(CHUNK_SIZE - len(head)))
            chunks.append(pool[-1])
    return chunks


@dataclass
class DemoState:
    """演示终态：viz.py 与 verify 复用所需的全部状态。"""
    reports: list[DatasetReport]        # 三个数据集的对账单
    fp_values: list[int]                # 全部唯一指纹的数值（前 8 字节，分布图用）
    bucket_hist: list[int]              # 全局索引的 256 桶占用
    sample_fp: str                      # 一枚示例指纹（64 hex 全文）
    total_chunks: int
    total_hits: int
    total_unique: int


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：三种重复率数据集逐块算指纹、查索引，观察命中与桶分布。

    三个数据集共享同一张全局索引（真实去重系统只有一张指纹表）。
    verbose=False 时静默返回状态（viz.py 与 verify 消费同一剧本）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    index = FingerprintIndex()
    reports: list[DatasetReport] = []
    fp_values: list[int] = []
    sample_fp = ""
    plans = [("低重复 low", 180, 0.05), ("中重复 mid", 200, 0.50),
             ("高重复 high", 220, 0.90)]

    say("=" * 62)
    say("Fingerprint Index -- Demo Mode")
    say(f"  块大小 {CHUNK_SIZE // 1024}KB，SHA-256 指纹 64 hex，"
        f"哈希索引 {NUM_BUCKETS} 桶（固定种子 {SEED}）")
    say("=" * 62)

    for name, n, rate in plans:
        chunks = make_dataset(name, n, rate, seed=SEED + len(reports))
        hits = 0
        new_entries = 0
        first_dup_note = ""
        for pos, data in enumerate(chunks):
            fp = sha256_fingerprint(data)
            if index.contains(fp):                       # 命中：内容重复
                hits += 1
                if not first_dup_note:
                    owner = index.lookup(fp)
                    first_dup_note = (f"块 {pos} 与块 {owner} 内容相同，"
                                      f"指纹 {fp[:12]}... 命中，复用位置 {owner}")
            if index.insert(fp, pos):
                new_entries += 1
                fp_values.append(int(fp[:8], 16))        # 前 8 字节作数值
            if not sample_fp:
                sample_fp = fp
        s = index.stats()
        reports.append(DatasetReport(name, n, hits, new_entries,
                                     hits / n, s.entries))
        say(f"\n--- [{len(reports)}] {name}（{n} 块，目标重复率 {rate:.0%}）---")
        say(f"  重复命中 {hits} 块 / 新登记 {new_entries} 条"
            f" -> 实测重复率 {hits / n:.1%}")
        if first_dup_note:
            say(f"  首次命中: {first_dup_note}")
        say(f"  索引规模: {s.entries} 条 | 非空桶 {s.used_buckets}/{s.num_buckets}"
            f" | 单桶最大负载 {s.max_load}")

    total_chunks = sum(r.chunks for r in reports)
    total_hits = sum(r.dup_hits for r in reports)
    s = index.stats()
    say("\n--- [4] 全局索引总账 ---")
    say(f"  逻辑写入 {total_chunks} 块，唯一指纹 {s.entries} 条，"
        f"重复命中 {total_hits} 次")
    say(f"  256 桶占用: 非空 {s.used_buckets} 个，均值 "
        f"{s.entries / s.num_buckets:.2f} 条/桶，最大 {s.max_load} 条"
        f" —— SHA-256 均匀分布，桶间几乎不挤不空")
    say(f"  示例指纹: {sample_fp}")
    say("结论：指纹是内容的身份证——比对 64 字节指纹，代替比对 4KB 全块。")
    return DemoState(reports=reports, fp_values=fp_values,
                     bucket_hist=s.histogram, sample_fp=sample_fp,
                     total_chunks=total_chunks, total_hits=total_hits,
                     total_unique=s.entries)


if __name__ == "__main__":
    run_demo()
