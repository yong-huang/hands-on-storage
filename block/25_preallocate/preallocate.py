"""
空间预分配与预留策略 — Preallocate vs Thin

同一个物理池上，卷的空间策略是一场对赌：EagerVolume 预分配创建时一次性占满
全部容量、写路径零分配动作，代价是没写的块也被占着——利用率天生低；ThinVolume
按需分配（实验 21 思想的自包含实现）零起步、首写才分配、利用率拉满，代价是每次
首写都要查池分配、超配下池可能被写穿。预留（reservation）是中间态：池再紧张，
带预留的关键卷仍能分配，无预留的先被拒——这就是 QoS。延迟用逻辑操作数口径。
"""

import random
from dataclasses import dataclass, field

BLOCK_SIZE = 4096
POOL_BLOCKS = 400       # 共享物理池容量（块）
LOAD_BLOCKS = 200       # 对比负载：写入 200 块


class PoolExhausted(Exception):
    """池空间不足（或预留保障挡住了无预留请求）。"""


@dataclass
class VolumeStats:
    writes: int = 0          # 逻辑写操作数
    allocs: int = 0          # 触发池分配动作的次数（thin 的写路径开销）
    direct_writes: int = 0   # 直接按偏移落位、无需分配的写入


class PhysicalPool:
    """共享物理池：已用集合 + 预留账本（reservation ledger）。"""

    def __init__(self, capacity: int = POOL_BLOCKS):
        self.capacity = capacity
        self._used: set[int] = set()
        self.reservations: dict[str, int] = {}   # 持有者 -> 未消费预留（块）

    @property
    def free(self) -> int:
        return self.capacity - len(self._used)

    @property
    def unused_reservation(self) -> int:
        return sum(self.reservations.values())

    def allocate(self, n: int = 1, backed_by: str | None = None) -> list[int]:
        """分配 n 个物理块。backed_by 走预留通道，否则受预留约束。"""
        if backed_by is not None:
            quota = self.reservations.get(backed_by, 0)
            if n > quota:
                raise PoolExhausted(f"预留 {backed_by} 余额 {quota} 块 < 请求 {n} 块")
            if self.free < n:
                raise PoolExhausted("物理池完全写满，预留也无法凭空变块")
            self.reservations[backed_by] = quota - n
        elif self.free - self.unused_reservation < n:
            # QoS 的来源：空闲块先偿付未消费的预留，无预留请求靠边站
            raise PoolExhausted(
                f"空闲 {self.free} 块中 {self.unused_reservation} 块已被预留保护")
        blocks = sorted(set(range(self.capacity)) - self._used)[:n]
        self._used.update(blocks)
        return blocks


class BaseVolume:
    """两策略共享的读写外壳：数据都记在 _storage，读语义完全一致。"""

    def __init__(self, pool: PhysicalPool, name: str, capacity: int):
        self.pool = pool
        self.name = name
        self.capacity = capacity
        self.stats = VolumeStats()
        self._storage: dict[int, bytes] = {}
        self._written: set[int] = set()

    def read(self, lbid: int) -> bytes:
        return self._storage.get(lbid, b'\x00' * BLOCK_SIZE)

    @property
    def written_blocks(self) -> int:
        return len(self._written)

    @staticmethod
    def _pad(data: bytes) -> bytes:
        return bytes(data[:BLOCK_SIZE]).ljust(BLOCK_SIZE, b'\x00')


class EagerVolume(BaseVolume):
    """预分配卷：创建时一次性占满全部容量，写路径零分配动作。"""

    def __init__(self, pool: PhysicalPool, name: str, capacity: int):
        super().__init__(pool, name, capacity)
        self._blocks = pool.allocate(capacity)   # 建卷即全占，哪怕一个块都不写

    def write(self, lbid: int, data: bytes) -> None:
        self.stats.writes += 1
        self._written.add(lbid)
        self.stats.direct_writes += 1            # 偏移 = _blocks[lbid]，直接落位
        self._storage[lbid] = self._pad(data)

    @property
    def occupied(self) -> int:
        return len(self._blocks)                 # 恒等于 capacity


class ThinVolume(BaseVolume):
    """精简卷：零起步，首写才向池分配；可选预留（reservation）做 QoS。"""

    def __init__(self, pool: PhysicalPool, name: str, capacity: int,
                 reservation: int = 0):
        super().__init__(pool, name, capacity)
        self.reservation = reservation
        self.reserved_used = 0
        if reservation:
            pool.reservations[name] = reservation
        self._map: dict[int, int] = {}           # 逻辑块 -> 物理块

    def write(self, lbid: int, data: bytes) -> None:
        self.stats.writes += 1
        if lbid not in self._map:                # 首写：触发一次物理分配
            backed = self.name if self.reserved_used < self.reservation else None
            self._map[lbid] = self.pool.allocate(1, backed_by=backed)[0]
            if backed:
                self.reserved_used += 1
            self.stats.allocs += 1
        self._written.add(lbid)
        self._storage[lbid] = self._pad(data)

    @property
    def occupied(self) -> int:
        return len(self._map)


@dataclass
class CompareScene:
    """对比实验状态：两套池卷、同一负载、逐写占用轨迹与 QoS 日志。"""
    load: list[tuple[int, bytes]] = field(default_factory=list)
    eager: EagerVolume | None = None
    thin: ThinVolume | None = None
    eager_trace: list[int] = field(default_factory=list)  # 写入进度 -> 池占用
    thin_trace: list[int] = field(default_factory=list)
    qos_log: list[tuple[str, str, bool]] = field(default_factory=list)


def run_demo(verbose: bool = True) -> CompareScene:
    """演示剧本：同一负载跑两策略 -> 对比表 -> 超配 -> QoS 预留保障。

    返回对比场景状态（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    rng = random.Random(42)   # 统一负载：随机 200 块，数据伪随机可复现
    positions = sorted(rng.sample(range(POOL_BLOCKS), LOAD_BLOCKS))
    scene = CompareScene(load=[(p, rng.randbytes(BLOCK_SIZE)) for p in positions])
    say("=" * 62)
    say(f"空间预分配与预留策略 -- 物理池 {POOL_BLOCKS} 块 x 2 套，统一负载写 {LOAD_BLOCKS} 块")

    pool_e, pool_t = PhysicalPool(), PhysicalPool()
    scene.eager = EagerVolume(pool_e, "eager-vol", POOL_BLOCKS)
    scene.thin = ThinVolume(pool_t, "thin-vol", POOL_BLOCKS)
    scene.eager_trace.append(pool_e.capacity - pool_e.free)
    scene.thin_trace.append(pool_t.capacity - pool_t.free)
    create_e, create_t = scene.eager.occupied, scene.thin.occupied  # 建卷时点
    for pos, data in scene.load:
        scene.eager.write(pos, data)
        scene.thin.write(pos, data)
        scene.eager_trace.append(pool_e.capacity - pool_e.free)
        scene.thin_trace.append(pool_t.capacity - pool_t.free)

    e, t = scene.eager.stats, scene.thin.stats
    say("\n--- [1] 同一负载跑两策略（写 200 块 / 卷容量 400 块）---")
    say(f"  {'指标':<18}{'Eager 预分配':>14}{'Thin 按需':>12}")
    say(f"  {'创建时物理占用':<16}{create_e:>11} 块{create_t:>9} 块")
    say(f"  {'写路径分配动作':<16}{e.allocs:>11} 次{t.allocs:>9} 次")
    say(f"  {'期末物理占用':<18}{scene.eager.occupied:>11} 块{scene.thin.occupied:>9} 块")
    say(f"  {'空间利用率(写/占)':<15}{scene.eager.written_blocks / scene.eager.occupied:>13.0%}"
        f"{scene.thin.written_blocks / scene.thin.occupied:>11.0%}")

    ghost = ThinVolume(pool_t, "ghost-vol", POOL_BLOCKS)
    say("\n--- [2] 超配视角（thin 的红利与风险）---")
    say(f"  池 T 再挂一个零写入的 ghost 卷：虚拟合计 {scene.thin.capacity + ghost.capacity} 块"
        f" > 物理 {pool_t.capacity} 块，超配 {(scene.thin.capacity + ghost.capacity) / pool_t.capacity:.1f}x；"
        f"池 E 想挂第二个 eager 卷？剩余 {pool_e.free} 块，挂不上")

    say("\n--- [3] QoS 预留保障（池 Q 容量 400 块）---")
    pool_q = PhysicalPool()
    EagerVolume(pool_q, "critical-eager", 150)
    bulk, filler = ThinVolume(pool_q, "bulk-a", POOL_BLOCKS), ThinVolume(pool_q, "filler", POOL_BLOCKS)
    crit = ThinVolume(pool_q, "critical-thin", POOL_BLOCKS, reservation=30)
    plain = ThinVolume(pool_q, "plain", POOL_BLOCKS)
    for i in range(170):                         # bulk-a 写满 0..169 号逻辑块
        bulk.write(i, f"bulk-{i}".encode())
    for i in range(50):                          # filler 占 170..219（预留保护下仍可写）
        filler.write(170 + i, b"\x01")
    scene.qos_log.append(("eager 建卷 150 块 + bulk-a 写 170 块 + filler 写 50 块",
                          f"池剩 {pool_q.free} 块（{pool_q.free / POOL_BLOCKS:.1%} 空闲）", True))
    for vol, lbid, tag in ((crit, 245, "critical-thin（预留 30 块）"),
                           (plain, 246, "plain（无预留）")):
        try:
            vol.write(lbid, b"qos-probe")
            scene.qos_log.append((f"{tag} 写新块",
                                  f"成功，剩余预留 {pool_q.reservations.get(vol.name, 0)} 块", True))
        except PoolExhausted as exc:
            scene.qos_log.append((f"{tag} 写新块", f"拒绝：{exc}", False))
    for act, detail, ok in scene.qos_log:
        say(f"  [{'OK ' if ok else 'DENY'}] {act} -> {detail}")

    mismatch = sum(1 for pos, _ in scene.load if scene.eager.read(pos) != scene.thin.read(pos))
    spare = next(i for i in range(POOL_BLOCKS) if i not in {p for p, _ in scene.load})
    say("\n--- [4] 读回一致性 ---")
    say(f"  200 个已写块比对不一致 {mismatch} 处；未写块 #{spare} 双双读全零；"
        f"结论：eager 分配 {e.allocs} 次利用率 {scene.eager.written_blocks / scene.eager.occupied:.0%}，"
        f"thin 分配 {t.allocs} 次利用率 {scene.thin.written_blocks / scene.thin.occupied:.0%}，"
        f"预留保住了关键卷的分配")
    return scene


if __name__ == "__main__":
    run_demo()
