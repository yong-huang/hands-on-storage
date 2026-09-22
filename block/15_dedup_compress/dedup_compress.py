"""
去重与压缩协同 — Dedup + Compress Pipeline

省空间有两件武器：去重（相同块只存一份）和压缩（把块压小）。
两者都烧 CPU，顺序是铁律：**去重先于压缩**——指纹命中的块引用
+1 直接短路返回，重复块不值得花一分钱 CPU 去压缩。本实验实现
DedupCompressPipeline：切块 → 去重闸门 → 未命中块才 zlib 压缩落
盘，并用"压缩调用次数 == 未命中块数"证明闸门真的在工作。

核心概念:
- 切块: 字节流按固定 4KB 切块，块是去重与压缩的共同单位
- 去重闸门: SHA-256 指纹命中 → refs+1 短路返回（0 次压缩调用）
- 压缩兜底: 只有未命中块才 zlib 压缩，节省按 原始-压缩后 记账
- 策略对比: 仅去重 / 仅压缩 / 先去重再压缩，联合策略占用最小

用法: python3 dedup_compress.py   # 三种策略跑同一数据集，输出对比表
"""

import hashlib
import random
import zlib
from dataclasses import dataclass, field

CHUNK_SIZE = 4096      # 块大小：去重与压缩的共同单位
ZLIB_LEVEL = 6         # zlib 默认档位
TOTAL_CHUNKS = 160     # 数据集总块数（含重复）
BASE_UNIQUE = 100      # 打底唯一块数
SEED = 42


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class StoredChunk:
    """落盘的块：只存压缩后字节，原始大小留给记账"""
    block_id: int
    fp: str
    raw_size: int        # 原始字节
    data: bytes          # 落盘字节（压缩后 / 或原样）
    compressed: bool
    refs: int = 1        # 去重命中 +1


@dataclass
class PipelineStats:
    """两阶段精确记账：去重省多少、压缩省多少、压缩被调用了几次"""
    raw_bytes: int = 0          # 写入的原始字节
    chunks: int = 0             # 切出的块数
    hits: int = 0               # 去重命中块数
    misses: int = 0             # 未命中块数
    dedup_savings: int = 0      # 去重节省 = 命中块原始字节（免存储）
    compress_calls: int = 0     # zlib.compress 调用次数（闸门的证据）
    compress_savings: int = 0   # 压缩节省 = Σ(未命中块 原始 - 落盘)，可为负
    stored_bytes: int = 0       # 落盘字节合计

    @property
    def saving_ratio(self) -> float:
        """合计节省率 =（去重节省 + 压缩节省）/ 原始字节"""
        return ((self.dedup_savings + self.compress_savings)
                / self.raw_bytes if self.raw_bytes else 0.0)


class DedupCompressPipeline:
    """去重 + 压缩协同流水线（两个开关可分别关闭以对比策略）"""

    def __init__(self, dedup: bool = True, compress: bool = True) -> None:
        self.dedup_on = dedup
        self.compress_on = compress
        self.index: dict[str, StoredChunk] = {}
        self.manifest: list[str] = []      # 写入顺序的指纹清单（无损读回用）
        self.stats = PipelineStats()

    def write(self, data: bytes) -> int:
        """切块 → 去重闸门 → 未命中块压缩落盘，返回写入的块数"""
        for off in range(0, len(data), CHUNK_SIZE):
            self._write_chunk(data[off:off + CHUNK_SIZE])
        return (len(data) + CHUNK_SIZE - 1) // CHUNK_SIZE

    def _write_chunk(self, chunk: bytes) -> None:
        s = self.stats
        s.raw_bytes += len(chunk)
        s.chunks += 1
        self.manifest.append(sha256_hex(chunk))
        fp = self.manifest[-1]

        # ---- 去重闸门：命中 → 引用+1，短路返回，压缩一次都不调用 ----
        if self.dedup_on and fp in self.index:
            self.index[fp].refs += 1
            s.hits += 1
            s.dedup_savings += len(chunk)
            return

        # ---- 未命中块：压缩兜底（闸门关闭时每块都压） ----
        if self.compress_on:
            cdata = zlib.compress(chunk, ZLIB_LEVEL)
            s.compress_calls += 1
        else:
            cdata = chunk
        s.misses += 1
        s.compress_savings += len(chunk) - len(cdata)
        s.stored_bytes += len(cdata)
        self.index[fp] = StoredChunk(
            block_id=len(self.index), fp=fp, raw_size=len(chunk),
            data=cdata, compressed=self.compress_on)

    def read(self) -> bytes:
        """按写入顺序读回全部数据：解压 + 拼接（无损验证用）"""
        out = []
        for fp in self.manifest:
            c = self.index[fp]
            out.append(zlib.decompress(c.data) if c.compressed else c.data)
        return b"".join(out)


def make_mixed_dataset() -> list[bytes]:
    """合成混合数据集：文本/JSON 日志（可压）+ 随机（不可压）+ 约 30% 重复"""
    rng = random.Random(SEED)
    chunks: list[bytes] = []

    def text_chunk(i: int) -> bytes:
        words = ["storage", "dedup", "compress", "block", "index", "snapshot"]
        body = " ".join(rng.choice(words) for _ in range(600))
        return f"txt-{i:03d}|{body}".encode()[:CHUNK_SIZE].ljust(CHUNK_SIZE, b".")

    def json_chunk(i: int) -> bytes:
        lines = [f'{{"ts":{1700000000 + rng.randint(0, 99999)},'
                 f'"lvl":"INFO","msg":"req-{rng.randint(0, 500)}"}}'
                 for _ in range(48)]
        return "\n".join(lines).encode()[:CHUNK_SIZE].ljust(CHUNK_SIZE, b" ")

    def rand_chunk(i: int) -> bytes:
        return rng.randbytes(CHUNK_SIZE)

    makers = [text_chunk, json_chunk, rand_chunk]
    pool: list[bytes] = []
    for i in range(BASE_UNIQUE):                       # 100 个唯一块打底
        c = makers[i % 3](i)                           # 文本:JSON:随机 = 1:1:1 轮转
        pool.append(c)
        chunks.append(c)
    j = BASE_UNIQUE
    while len(chunks) < TOTAL_CHUNKS:                  # 其余 60 块：80% 重复
        if rng.random() < 0.8:
            chunks.append(rng.choice(pool))
        else:
            c = makers[j % 3](j)
            pool.append(c)
            chunks.append(c)
            j += 1
    return chunks


@dataclass
class StrategyResult:
    """一种策略跑完的完整结果"""
    name: str
    dedup: bool
    compress: bool
    stats: PipelineStats
    lossless: bool


@dataclass
class DemoState:
    """演示终态：viz.py 重建出图所需的全部状态"""
    dataset: list[bytes]
    results: list[StrategyResult] = field(default_factory=list)


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：同一混合数据集分别用三种策略写入，输出空间对比表。

    verbose=False 时静默返回状态（viz.py 与 verify 复用同一剧本）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    chunks = make_mixed_dataset()
    dataset = b"".join(chunks)
    seen: dict[str, int] = {}
    for c in chunks:
        seen[sha256_hex(c)] = seen.get(sha256_hex(c), 0) + 1
    dup_chunks = sum(n - 1 for n in seen.values())   # 重复块数 = 总数 - 唯一数
    dup_rate = dup_chunks * CHUNK_SIZE / len(dataset)

    strategies = [
        ("仅去重", True, False),
        ("仅压缩", False, True),
        ("先去重再压缩", True, True),
    ]

    say("=" * 66)
    say("Dedup + Compress Pipeline -- Demo Mode")
    say(f"  数据集 {len(chunks)} 块 × {CHUNK_SIZE // 1024}KB = "
        f"{len(dataset) // 1024}KB（文本/JSON 日志/随机 混合，重复率 {dup_rate:.1%}）")
    say("=" * 66)

    state = DemoState(dataset=chunks)
    say("\n--- 空间占用对比（字节） ---")
    say(f"  {'策略':<10}{'原始':>9}{'落盘':>9}{'去重省':>9}{'压缩省':>9}{'节省率':>8}{'压缩调用':>8}")
    say("  " + "-" * 62)
    for name, d, c in strategies:
        pipe = DedupCompressPipeline(dedup=d, compress=c)
        for chunk in chunks:
            pipe.write(chunk)
        lossless = pipe.read() == dataset
        s = pipe.stats
        state.results.append(StrategyResult(name, d, c, s, lossless))
        say(f"  {name:<10}{s.raw_bytes:>9,}{s.stored_bytes:>9,}"
            f"{s.dedup_savings:>9,}{s.compress_savings:>9,}"
            f"{s.saving_ratio:>7.1%}{s.compress_calls:>8}")

    joint = state.results[2]
    alone = min(r.stats.stored_bytes for r in state.results[:2])
    say("\n--- 联合策略的闸门证据 ---")
    say(f"  未命中块 {joint.stats.misses} 块，压缩调用 {joint.stats.compress_calls} 次"
        f" -> {'相等 ✓ 压缩只作用于未命中块' if joint.stats.misses == joint.stats.compress_calls else '不等 ✗'}")
    say(f"  命中块 {joint.stats.hits} 块全部短路返回，引用计数 +1，0 次压缩")
    say(f"  联合落盘 {joint.stats.stored_bytes:,}B ≤ 两种单独策略最小值 {alone:,}B")
    say(f"  三种策略读回数据均无损：{'、'.join('✓' if r.lossless else '✗' for r in state.results)}")
    say("\n结论：去重先于压缩——重复块不值得花 CPU，未命中块才轮到 zlib。")

    return state


if __name__ == "__main__":
    run_demo()
