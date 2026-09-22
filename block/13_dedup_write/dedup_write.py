"""
去重写入路径 — Dedup Write Path

指纹索引（实验 11）负责认块，引用计数（实验 12）负责管生死——本实验把
两者串成一条完整的去重写入路径：写请求按 4KB 定长切块，逐块算 SHA-256
指纹查索引：命中 -> 引用 +1 直接复用物理块；未命中 -> 存储新块并登记
指纹。读路径完全不变：LBA->PBA 映射表照常工作，上层永远感知不到底下
少存了多少份数据。

核心概念:
- 定长切块: 流式数据切成 4KB 块，末块补零——去重的最小粒度
- 查-决-写: 查指纹 -> 命中引用 / 未命中存储，一次决策决定物理 I/O
- 命中率与空间节省: 逻辑写入 vs 物理落盘的差额，就是省下的空间
- 无损不变量: 逻辑读回 == 原始数据，去重只省空间不改内容

用法: python3 dedup_write.py   # 三种重复率数据集写入，对比命中率与空间节省
"""

import hashlib
import random
from dataclasses import dataclass, field

CHUNK_SIZE = 4096   # 4KB 定长切块
SEED = 42           # 固定随机种子，输出可复现


def sha256_fingerprint(data: bytes) -> str:
    """数据块的 SHA-256 指纹（同实验 11）。"""
    return hashlib.sha256(data).hexdigest()


@dataclass
class DedupStats:
    """去重写入统计：逻辑/物理两本账。"""
    logical_chunks: int = 0        # 逻辑块数（上层以为写了这么多）
    logical_bytes: int = 0         # 逻辑字节数
    physical_chunks: int = 0       # 物理块数（实际落盘）
    hits: int = 0                  # 命中数（引用 +1）
    misses: int = 0                # 未命中数（存储 + 登记）

    @property
    def hit_rate(self) -> float:
        """命中率 = 命中 / 逻辑块。"""
        return self.hits / self.logical_chunks if self.logical_chunks else 0.0

    @property
    def space_saving(self) -> float:
        """空间节省 = 1 - 物理/逻辑。"""
        return (1 - self.physical_chunks / self.logical_chunks
                if self.logical_chunks else 0.0)


@dataclass
class RunReport:
    """一个数据集的写入对账单（供 viz/verify 消费）。"""
    name: str
    dup_target: float                                    # 目标重复率
    decisions: list[int] = field(default_factory=list)   # 逐块决策：0 未命中 1 命中
    stats: DedupStats = field(default_factory=DedupStats)


class DedupWriter:
    """去重写入：切块 -> 算指纹 -> 查索引 -> 命中引用 / 未命中存储。"""

    def __init__(self) -> None:
        self.index: dict[str, int] = {}     # 指纹 -> PBA（实验 11 的账本）
        self.refcount: dict[int, int] = {}  # PBA -> 引用数（实验 12 的账本）
        self.store: dict[int, bytes] = {}   # PBA -> 数据（模拟物理盘）
        self.lba_map: list[int] = []        # 逻辑块号 -> PBA（读路径映射表）
        self.decisions: list[int] = []      # 逐块决策流水（与 lba_map 对齐）
        self.next_pba = 0
        self.stats = DedupStats()

    def _store_new(self, chunk: bytes) -> int:
        """未命中路径：落盘新块并登记指纹，ref=1（独占出生）。"""
        pba = self.next_pba
        self.next_pba += 1
        self.store[pba] = chunk
        self.index[sha256_fingerprint(chunk)] = pba
        self.refcount[pba] = 1
        return pba

    def write(self, data: bytes) -> list[int]:
        """一笔写请求：定长切块，逐块 命中引用 / 未命中存储。

        返回本笔各逻辑块拿到的 PBA 列表（写路径的出口）。
        """
        pbas: list[int] = []
        for off in range(0, len(data), CHUNK_SIZE):
            chunk = data[off:off + CHUNK_SIZE]
            if len(chunk) < CHUNK_SIZE:               # 末块补零到 4KB
                chunk = chunk.ljust(CHUNK_SIZE, b"\x00")
            fp = sha256_fingerprint(chunk)
            if fp in self.index:                      # 命中：引用 +1，零物理 I/O
                pba = self.index[fp]
                self.refcount[pba] += 1
                self.stats.hits += 1
                decision = 1
            else:                                     # 未命中：存储 + 登记
                pba = self._store_new(chunk)
                self.stats.misses += 1
                decision = 0
            self.lba_map.append(pba)
            self.decisions.append(decision)
            pbas.append(pba)
            self.stats.logical_chunks += 1
            self.stats.logical_bytes += CHUNK_SIZE
        self.stats.physical_chunks = self.next_pba
        return pbas

    def read(self, lba: int) -> bytes:
        """读路径不变：映射表照常工作，去重对上层透明。"""
        return self.store[self.lba_map[lba]]


def make_dataset(name: str, n_chunks: int, dup_rate: float,
                 seed: int) -> bytes:
    """合成指定重复率的写入流：前缀恒 10 字节 + 随机体，重放产生重复。"""
    rng = random.Random(seed)
    pool: list[bytes] = []
    stream = bytearray()
    for i in range(n_chunks):
        if pool and rng.random() < dup_rate:
            stream += rng.choice(pool)               # 重复块
        else:
            head = f"{name[:3]}-{i:05d}|".encode()   # 恒 10 字节
            blk = head + rng.randbytes(CHUNK_SIZE - len(head))
            pool.append(blk)
            stream += blk
    return bytes(stream)


@dataclass
class DemoState:
    """演示终态：viz.py 与 verify 消费同一剧本的全部状态。"""
    reports: list[RunReport]


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：低/中/高三种重复率数据集分别写入，对比命中率与空间节省。

    每个数据集用全新 writer（独立去重域）；verbose=False 静默返回状态。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    plans = [("低重复 low", 180, 0.05), ("中重复 mid", 200, 0.50),
             ("高重复 high", 220, 0.90)]
    reports: list[RunReport] = []

    say("=" * 66)
    say("Dedup Write Path -- Demo Mode")
    say(f"  4KB 定长切块，SHA-256 指纹查索引；命中引用 +1 / 未命中落盘"
        f"（种子 {SEED}）")
    say("=" * 66)

    for name, n, rate in plans:
        writer = DedupWriter()
        data = make_dataset(name, n, rate, seed=SEED + len(reports) * 100)
        writer.write(data)
        reports.append(RunReport(name, rate, list(writer.decisions),
                                 writer.stats))
        s = writer.stats
        say(f"\n--- [{len(reports)}] {name}（{n} 块，目标重复率 {rate:.0%}）---")
        say(f"  逻辑写入 {s.logical_chunks} 块（{s.logical_bytes // 1024}KB）"
            f"-> 物理落盘 {s.physical_chunks} 块"
            f"（{s.physical_chunks * CHUNK_SIZE // 1024}KB）")
        say(f"  命中 {s.hits} / 未命中 {s.misses} -> 命中率 {s.hit_rate:.1%}，"
            f"空间节省 {s.space_saving:.1%}")
        shared = sum(1 for r in writer.refcount.values() if r > 1)
        say(f"  共享块 {shared} 个（ref>1，最大 ref="
            f"{max(writer.refcount.values())}）")

    say("\n--- [4] 三档对比总表 ---")
    say(f"  {'数据集':<12} {'逻辑块':>6} {'物理块':>6} {'命中':>5} "
        f"{'命中率':>8} {'空间节省':>8}")
    for r in reports:
        s = r.stats
        say(f"  {r.name:<12} {s.logical_chunks:>6} {s.physical_chunks:>6} "
            f"{s.hits:>5} {s.hit_rate:>7.1%} {s.space_saving:>7.1%}")
    total_l = sum(r.stats.logical_chunks for r in reports)
    total_p = sum(r.stats.physical_chunks for r in reports)
    say(f"  合计: 逻辑 {total_l} 块 -> 物理 {total_p} 块，"
        f"省 {100 * (1 - total_p / total_l):.1f}%")
    say("结论：命中即引用、未命中才落盘；重复率越高，物理盘越凉，读路径照旧。")
    return DemoState(reports=reports)


if __name__ == "__main__":
    run_demo()
