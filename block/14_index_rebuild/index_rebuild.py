"""
索引重建与恢复 — Index Rebuild & Recovery

去重系统的核心账本是指纹索引：dict[SHA-256 指纹 → 块位置]，但它是
纯内存结构——进程崩溃的瞬间就清零了。本实验演示崩溃恢复的核心定理：
**磁盘数据自证**——指纹是从数据算出来的，扫描全盘逐块重算一遍，
索引永远可以重建。索引只是缓存，数据才是事实。

核心概念:
- 内容寻址: 块以 SHA-256(data) 为指纹，指纹即身份
- 索引是缓存: fp → block_id 的映射丢失不丢数据
- 篡改检测: 落盘时随数据写入校验指纹，重建时重算不符即报告

用法: python3 index_rebuild.py   # 写入 -> 崩溃 -> 重建 -> 校验 -> 恢复去重
"""

import hashlib
import random
import time
from dataclasses import dataclass

CHUNK_SIZE = 4096      # 数据块 4KB（与真实去重块大小同量级）
BASE_WRITES = 300      # 第一阶段：300 笔全新区块，把存储堆到 300 块
REPLAY_WRITES = 200    # 第二阶段：200 笔写入，约 75% 重复引用旧块
SEED = 42              # 固定随机种子，输出可复现


def sha256_hex(data: bytes) -> str:
    """数据块的 SHA-256 指纹"""
    return hashlib.sha256(data).hexdigest()


@dataclass
class BlockRecord:
    """磁盘上的块记录：数据 + 落盘时算好的校验指纹（篡改检测的依据）"""
    data: bytes
    fp: str


class BlockStore:
    """块存储：模拟磁盘——数据与校验指纹一起持久化，崩溃不丢"""

    def __init__(self) -> None:
        self._disk: dict[int, BlockRecord] = {}
        self._next_id: int = 0

    def put(self, data: bytes) -> int:
        block_id = self._next_id
        self._next_id += 1
        self._disk[block_id] = BlockRecord(data=data, fp=sha256_hex(data))
        return block_id

    def get(self, block_id: int) -> bytes:
        return self._disk[block_id].data

    def corrupt(self, block_id: int) -> None:
        """模拟静默损坏/篡改：改数据，但落盘的校验指纹不动——重建时必现形"""
        rec = self._disk[block_id]
        bad = bytearray(rec.data)
        bad[0] ^= 0xFF
        rec.data = bytes(bad)

    def __len__(self) -> int:
        return len(self._disk)

    def items(self):
        """按块编号有序返回 (block_id, record)，保证重建顺序确定"""
        return sorted(self._disk.items())


@dataclass
class DedupStats:
    """去重写入统计"""
    writes: int = 0
    hits: int = 0
    misses: int = 0


class DedupWriter:
    """去重写入：先查索引，命中直接复用旧块；未命中才落盘并登记指纹"""

    def __init__(self, store: BlockStore, index: dict[str, int]) -> None:
        self.store = store
        self.index = index
        self.stats = DedupStats()

    def write(self, data: bytes) -> int:
        fp = sha256_hex(data)
        self.stats.writes += 1
        if fp in self.index:
            self.stats.hits += 1
            return self.index[fp]
        block_id = self.store.put(data)
        self.index[fp] = block_id
        self.stats.misses += 1
        return block_id


class IndexRebuilder:
    """崩溃恢复器：扫描块存储，逐块重算 SHA-256 指纹，重建指纹索引"""

    def __init__(self, store: BlockStore) -> None:
        self.store = store
        self.progress: list[tuple[int, int, int, int]] = []  # (扫描,入索引,篡改,μs)
        self.tampered: list[int] = []  # 数据与落盘校验指纹不符的块

    def rebuild(self, progress_cb=None) -> dict[str, int]:
        """全盘扫描重建索引；篡改块被检出、报告并排除在索引之外"""
        index: dict[str, int] = {}
        self.progress.clear()
        self.tampered.clear()
        t0 = time.perf_counter()
        total = len(self.store)
        for i, (block_id, rec) in enumerate(self.store.items(), start=1):
            fp = sha256_hex(rec.data)          # 关键：指纹从数据重算
            if fp != rec.fp:                   # 与落盘校验指纹不符 → 篡改
                self.tampered.append(block_id)
            else:
                index[fp] = block_id
            if progress_cb:
                progress_cb(i, total, len(index), len(self.tampered))
            self.progress.append((i, len(index), len(self.tampered),
                                  int((time.perf_counter() - t0) * 1e6)))
        return index


def make_dataset() -> list[bytes]:
    """合成混合数据集：300 个唯一块打底，再补 200 笔 75% 重复的写入"""
    rng = random.Random(SEED)

    def payload(i: int) -> bytes:
        # 头部恒为 11 字节（"chunk-NNNNN|"），randbytes 字节数不得变——随机流才稳定
        return f"chunk-{i:05d}|".encode() + rng.randbytes(CHUNK_SIZE - 11)

    writes: list[bytes] = []
    pool: list[bytes] = []
    for i in range(BASE_WRITES):                    # 第一阶段：全新块
        pool.append(payload(i))
        writes.append(pool[-1])
    for _ in range(REPLAY_WRITES):
        if pool and rng.random() < 0.75:            # 第二阶段：75% 重复
            writes.append(rng.choice(pool))
        else:
            pool.append(payload(len(pool) + REPLAY_WRITES))
            writes.append(pool[-1])
    return writes


@dataclass
class DemoState:
    """演示终态：viz.py 重建出图所需的全部状态"""
    store: BlockStore
    index_before: dict[str, int]   # 崩溃前索引快照（对账基准）
    index_after: dict[str, int]    # 重建完成瞬间冻结的快照
    rebuilder: IndexRebuilder      # 进度采样在 rebuilder.progress
    phase1: DedupStats             # 崩溃前写入统计
    recovery: DedupStats           # 重建后恢复写入统计
    replay_total: int
    new_total: int
    elapsed_s: float = 0.0


def run_demo(verbose: bool = True) -> DemoState:
    """演示剧本：写入 -> 崩溃丢索引 -> 全盘重建 -> 逐条对账 -> 恢复去重写入。

    verbose=False 时静默返回状态（viz.py 与 verify 复用同一剧本）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    dataset = make_dataset()
    store = BlockStore()
    index: dict[str, int] = {}
    writer = DedupWriter(store, index)

    say("=" * 62)
    say("Index Rebuild & Recovery -- Demo Mode")
    say(f"  块大小 {CHUNK_SIZE // 1024}KB，写入 {len(dataset)} 笔（固定种子 {SEED}）")
    say("=" * 62)

    # [1] 正常去重写入
    for data in dataset:
        writer.write(data)
    say(f"\n--- [1] 去重写入 {writer.stats.writes} 笔 ---")
    say(f"  落盘 {len(store)} 块 | 命中 {writer.stats.hits} 笔"
        f"（{writer.stats.hits / writer.stats.writes:.1%}）| 新写 {writer.stats.misses} 笔")
    say(f"  索引 {len(index)} 条 -> 指纹 -> 块号，纯内存账本")

    # [2] 模拟崩溃：内存索引整体丢失
    index_before = dict(index)      # 对账基准：崩溃前快照
    index.clear()
    say("\n--- [2] 崩溃！内存索引清零 ---")
    say(f"  索引 {len(index_before)} 条瞬间蒸发；磁盘 {len(store)} 块原封不动")

    # [3] 全盘扫描重建
    rebuilder = IndexRebuilder(store)
    t0 = time.perf_counter()
    index_after = rebuilder.rebuild()
    elapsed = time.perf_counter() - t0
    say("\n--- [3] 全盘扫描重建索引 ---")
    say(f"  扫描 {len(store)} 块，重算 {len(store)} 个 SHA-256 指纹，"
        f"耗时 {elapsed * 1000:.2f}ms"
        f"（{len(store) / max(elapsed, 1e-9):,.0f} 块/秒，内存模拟）")
    say(f"  重建索引 {len(index_after)} 条，检出篡改块 {len(rebuilder.tampered)} 个")

    # [4] 与崩溃前索引逐条比对
    index_rebuilt = dict(index_after)   # 冻结重建完成瞬间（恢复写入还会继续长）
    same = sum(1 for fp, bid in index_before.items() if index_after.get(fp) == bid)
    extra = len(index_after) - sum(1 for fp in index_after if fp in index_before)
    say("\n--- [4] 一致性校验：重建索引 vs 崩溃前快照 ---")
    say(f"  逐条比对 {len(index_before)} 条：一致 {same}，"
        f"丢失 {len(index_before) - same}，多出 {extra}")

    # [5] 恢复正常去重写入
    recovery = DedupWriter(store, index_after)
    replay = dataset[-60:]                       # 重放最后 60 笔（全是已存块）
    for data in replay:
        recovery.write(data)
    replay_total = len(replay)
    fresh = [f"fresh-{i}".encode().ljust(CHUNK_SIZE, b".") for i in range(3)]
    for data in fresh:                           # 新数据照常未命中落盘
        recovery.write(data)
    new_total = len(fresh)
    say("\n--- [5] 恢复正常去重写入 ---")
    say(f"  重放已存 {replay_total} 笔：命中 {recovery.stats.hits}"
        f"/{replay_total}（去重语义完好）")
    say(f"  写入全新 {new_total} 笔：未命中 {new_total} 笔照常落盘，"
        f"存储增至 {len(store)} 块")
    say("\n结论：索引丢了不可怕——数据在盘上，指纹就能重新长出来。")

    return DemoState(store=store, index_before=index_before,
                     index_after=index_rebuilt, rebuilder=rebuilder,
                     phase1=writer.stats, recovery=recovery.stats,
                     replay_total=replay_total, new_total=new_total,
                     elapsed_s=elapsed)


if __name__ == "__main__":
    run_demo()
