"""
零块检测与未映射优化 — Zero Block Detection

VM 镜像和新建 LUN 里零块遍地都是：新建文件区、数据库空闲页……这些块
的 4KB 全是 b'\\x00'，为它们分配物理空间纯属浪费。零块检测在写入路径上
加一道便宜的闸门：判定为全零的块记为未映射（unmapped），0 字节物理
占用；读未映射块时补全零返回——数据语义不变，物理占用大减。

判定口径两档：any() 单趟短路（非零块碰到第一个非零字节立即返回，零块
必须扫满全块）vs 全零指纹比对（与 SHA-256(b'\\x00'×4096) 常量比对，
固定一趟 + 一次哈希，写路径本来就算校验和时顺手完成）。节省口径只有
一条等式：saved_bytes == 零块数 × 块大小，一个字节都不多报。

用法: python3 zero_block.py   # 构造稀疏场景，对比"检测 vs 不检测"的物理占用
"""

import hashlib
import random
from dataclasses import dataclass, field

BLOCK_SIZE = 4096  # 4KB per block
ZERO_BLOCK = b'\x00' * BLOCK_SIZE  # 全零块常量：判定基准与读路径补零共用


@dataclass
class RegionSpec:
    """一个稀疏场景区域：块数 + 掺入全零块的比例。"""
    name: str
    blocks: int
    zero_ratio: float
    note: str = ""


# 演示场景：三类真实世界里零块遍地的地方，掺零率 30%~60%
REGIONS = [
    RegionSpec("新建文件区", 40, 0.60, "刚创建还没写，几乎全是空气"),
    RegionSpec("数据库空闲页", 40, 0.50, "行删了页还在，填零空闲"),
    RegionSpec("热数据区", 40, 0.30, "活跃写入，零块较少"),
]


@dataclass
class BlockSlot:
    """数据集中的一个块：带 ground truth 标签（is_zero）供对账。"""
    index: int
    region: str
    is_zero: bool          # 生成时已知真值，用于验证零误判
    data: bytes


@dataclass
class StoreStats:
    total_blocks: int = 0      # 收到的写入总数
    zero_blocks: int = 0       # 判为零块的数目
    physical_blocks: int = 0   # 实际分配的物理块数
    saved_bytes: int = 0       # 节省的物理字节 == zero_blocks * block_size


class ZeroBlockDetector:
    """零块判定器：主口径 any() 单趟短路，备选口径全零指纹比对。"""

    def __init__(self, block_size: int = BLOCK_SIZE):
        self.block_size = block_size
        # 全零常量指纹：模块加载时算一次，之后只做字符串比对
        self.zero_fingerprint = hashlib.sha256(b'\x00' * block_size).hexdigest()
        self.checks = 0  # 判定次数（演示统计）

    def is_zero(self, block: bytes) -> bool:
        """主口径：any() 单趟短路——非零块碰到首非零字节立即判非零，零块扫满。"""
        self.checks += 1
        return not any(block)

    def is_zero_fingerprint(self, block: bytes) -> bool:
        """备选口径：整块 SHA-256 与全零常量指纹比对（固定扫满 + 一次哈希）。"""
        self.checks += 1
        return hashlib.sha256(block).hexdigest() == self.zero_fingerprint

    def short_circuit_depth(self, block: bytes) -> int:
        """any() 口径的理论扫描深度：非零块=首非零字节位置+1，零块=整块。"""
        for i, b in enumerate(block):
            if b:
                return i + 1
        return len(block)


class ZeroAwareStore:
    """零块感知的写入路径：零块记为未映射，0 字节物理占用。"""

    def __init__(self, detector: ZeroBlockDetector | None = None,
                 block_size: int = BLOCK_SIZE):
        self.detector = detector or ZeroBlockDetector(block_size)
        self.block_size = self.detector.block_size
        self._physical: dict[int, bytes] = {}   # 实际占用的物理块
        self._unmapped: set[int] = set()        # 记账为零、无物理块的逻辑块
        self.stats = StoreStats()

    def write_block(self, index: int, data: bytes) -> bool:
        """写入一块。返回是否分配了物理空间（False = 零块未映射）。"""
        block = bytes(data[:self.block_size]).ljust(self.block_size, b'\x00')
        self.stats.total_blocks += 1
        if self.detector.is_zero(block):
            if index in self._physical:       # 覆盖写零：旧物理块一并释放
                self.stats.physical_blocks -= 1
            self._physical.pop(index, None)
            self._unmapped.add(index)
            self.stats.zero_blocks += 1
            self.stats.saved_bytes += self.block_size
            return False
        self._physical[index] = block
        self._unmapped.discard(index)
        self.stats.physical_blocks += 1
        return True

    def read_block(self, index: int) -> bytes:
        """读一块。未映射（零块）路径补全零返回——语义与非零块无差别。"""
        return self._physical.get(index, ZERO_BLOCK[:self.block_size])

    @property
    def physical_bytes(self) -> int:
        return self.stats.physical_blocks * self.block_size


@dataclass
class SparseScene:
    """演示状态：数据集 + 走过零块路径的存储 + 不检测策略的占用基数。"""
    dataset: list[BlockSlot] = field(default_factory=list)
    store: ZeroAwareStore | None = None
    naive_bytes: int = 0    # 不检测策略：所有块都分配的物理占用

    @property
    def zero_blocks(self) -> int:
        return sum(1 for s in self.dataset if s.is_zero)

    @property
    def zero_ratio(self) -> float:
        return self.zero_blocks / len(self.dataset) if self.dataset else 0.0


def build_dataset(seed: int = 42) -> list[BlockSlot]:
    """按场景配方构造稀疏数据集：掺 30%~60% 全零块，位置随机但种子固定。"""
    rng = random.Random(seed)
    dataset: list[BlockSlot] = []
    index = 0
    for region in REGIONS:
        zero_count = round(region.blocks * region.zero_ratio)
        zero_positions = set(rng.sample(range(region.blocks), zero_count))
        for j in range(region.blocks):
            if j in zero_positions:
                data = b'\x00' * BLOCK_SIZE
                is_zero = True
            else:
                data = rng.randbytes(BLOCK_SIZE)
                while not any(data):          # 理论上到不了这里：保证非零真值
                    data = rng.randbytes(BLOCK_SIZE)
                is_zero = False
            dataset.append(BlockSlot(index, region.name, is_zero, data))
            index += 1
    return dataset


def run_demo(verbose: bool = True) -> SparseScene:
    """演示剧本：构造稀疏场景 -> 零块路径写入 -> 对比两种写入策略的物理占用。

    返回场景状态（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    scene = SparseScene(dataset=build_dataset())
    detector = ZeroBlockDetector()
    scene.store = ZeroAwareStore(detector)

    say("=" * 62)
    say("零块检测与未映射优化 -- 演示剧本")
    say(f"  块大小 {BLOCK_SIZE // 1024}KB，场景：VM 镜像 / 新建 LUN 式稀疏数据")
    say("=" * 62)

    say("\n--- [1] 数据集构成（掺零率 30%~60%）---")
    for region in REGIONS:
        z = sum(1 for s in scene.dataset if s.region == region.name and s.is_zero)
        say(f"  {region.name}: {region.blocks} 块, 零块 {z} "
            f"({z / region.blocks:.0%})  # {region.note}")
    say(f"  合计: {len(scene.dataset)} 块, 零块 {scene.zero_blocks} "
        f"({scene.zero_ratio:.1%})")

    say("\n--- [2] 零块路径写入（零块 -> 未映射，0 字节物理占用）---")
    for slot in scene.dataset:
        scene.store.write_block(slot.index, slot.data)
    st = scene.store.stats
    say(f"  写入 {st.total_blocks} 块 -> 零块 {st.zero_blocks} 个未映射, "
        f"物理块 {st.physical_blocks} 个")
    say(f"  物理占用 {scene.store.physical_bytes // 1024}KB, "
        f"节省 {st.saved_bytes // 1024}KB ({st.saved_bytes / (st.total_blocks * BLOCK_SIZE):.1%})")

    say("\n--- [3] 检测 vs 不检测：物理占用对比 ---")
    naive_kb = st.total_blocks * BLOCK_SIZE // 1024
    smart_kb = scene.store.physical_bytes // 1024
    say(f"  不检测：{st.total_blocks} 块全部分配   -> {naive_kb}KB")
    say(f"  检测  ：{st.physical_blocks} 块实际分配   -> {smart_kb}KB")
    say(f"  差额   ：{st.zero_blocks} 块 x 4KB       = {st.saved_bytes // 1024}KB")

    say("\n--- [4] 读路径语义：未映射块补全零返回 ---")
    z0 = next(s for s in scene.dataset if s.is_zero)
    read_back = scene.store.read_block(z0.index)
    say(f"  读零块 {z0.index}: {'全零 OK' if read_back == ZERO_BLOCK else '异常'}"
        f"（物理层没有它，{len(scene.store._physical)} 个物理块背着全部数据）")

    depths = [detector.short_circuit_depth(s.data) for s in scene.dataset]
    say("\n--- [5] 判定口径取舍：any() 单趟 vs 全零指纹 ---")
    say(f"  any()  ：平均扫描 {sum(depths) / len(depths):.0f} 字节/块"
        f"（非零块首非零字节即短路，零块扫满 4096）")
    say(f"  指纹   ：固定扫描 4096 字节/块 + 一次 SHA-256"
        f"（写路径顺带算校验和时才占优）")
    say(f"  判定总次数：{detector.checks}")
    return scene


if __name__ == "__main__":
    run_demo()
