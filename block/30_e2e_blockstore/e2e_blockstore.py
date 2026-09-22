"""
端到端块存储 BlockStore — 系列收官：一台整机装下 01-29 的全部主题

写 I/O 管线（每次 write 依次通过）:
  write(lba, data)
    -> 零块检测   全零块只记未映射，不占物理空间（Thin Provisioning）
    -> 去重闸门   SHA-256 指纹索引，命中引用 +1，物理只存一份
    -> 压缩落盘   未命中块 zlib 压缩后写入
    -> 卷映射     lba -> 物理块指纹；覆盖写先释放旧引用（COW 语义）
  snapshot()/rollback()  COW：快照钉住引用 +1，写从不原地改共享块
  replicate              3 节点同步复制，hash(fp) % N 定主副本
  fail_node()/heal()     故障注入读走幸存节点；heal 用幸存者整卷重建

纯内存模拟：逻辑时钟（每次写 +1）推进，无 sleep/socket；metrics()
返回仪表板 dict：逻辑写/物理写、去重率、压缩率、零块率、空间节省、
写放大、副本健康度。

用法: python3 e2e_blockstore.py   # 混合负载 -> 仪表板 -> 快照/回滚 -> 故障演练
"""

import hashlib
import itertools
import random
import zlib
from dataclasses import dataclass, field

BLOCK_SIZE = 4096                      # 逻辑块大小（与实验 01 同口径）
ZERO_BLOCK = b"\x00" * BLOCK_SIZE
N_NODES = 3                            # 存储节点数（同步 3 副本）
LBA_SPACE = 64                         # 卷的 LBA 空间
HOME_LBAS = 40                         # 稳定热数据区（重复写锚在自家 home）
PHASE1_OPS = 400                       # 阶段 1：混合负载写操作数
PHASE2_OPS = 120                       # 阶段 2：快照后的继续写（覆盖为主）


def _pad(data: bytes) -> bytes:
    """pad/truncate 到整块——写多少都占一整个逻辑块。"""
    return data[:BLOCK_SIZE].ljust(BLOCK_SIZE, b"\x00")


class BlockStore:
    """端到端块存储：零块检测 + 去重 + 压缩 + COW 快照 + 三副本。"""

    def __init__(self, n_nodes: int = N_NODES):
        self.n_nodes = n_nodes
        self.nodes: list[dict[str, bytes]] = [{} for _ in range(n_nodes)]
        self.alive: list[bool] = [True] * n_nodes
        self.refs: dict[str, int] = {}       # 指纹 -> 引用计数（lba 引用 + 快照钉）
        self.pinned: set[str] = set()        # 被快照钉住的指纹
        self.lba_map: dict[int, str] = {}    # 卷映射：lba -> 指纹
        self.snapshots: dict[str, dict[int, str]] = {}
        self.clock = 0                       # 逻辑时钟：每次写 +1
        self.stats = {
            "write_ops": 0, "zero_writes": 0, "dedup_hits": 0, "unique": 0,
            "overwrites": 0, "cow_keeps": 0, "raw_unique_bytes": 0,
            "phys_bytes": 0, "replica_bytes": 0, "snapshots": 0,
        }

    # ---- 写管线 --------------------------------------------------
    def write(self, lba: int, data: bytes) -> str:
        """写一个 LBA：零块检测 -> 去重 -> 压缩 -> 卷映射。返回走的路径。"""
        self.clock += 1
        self.stats["write_ops"] += 1
        data = _pad(data)

        if data == ZERO_BLOCK:                       # ① 零块：不映射不占空间
            self.stats["zero_writes"] += 1
            self._unmap(lba)
            return "zero"

        fp = hashlib.sha256(data).hexdigest()[:16]   # ② 去重闸门
        if fp in self.refs:                          # 命中：引用 +1，物理不重存
            self.stats["dedup_hits"] += 1
            path = "dedup"
        else:                                        # ③ 未命中：压缩 + 同步复制
            blob = zlib.compress(data, 6)
            self.stats["unique"] += 1
            self.stats["raw_unique_bytes"] += BLOCK_SIZE
            self.stats["phys_bytes"] += len(blob)
            replicas = sum(self.alive)
            for i in range(self.n_nodes):
                if self.alive[i]:
                    self.nodes[i][fp] = blob         # 简化：全活节点各存一份
            self.stats["replica_bytes"] += len(blob) * replicas
            path = "compress"

        old = self.lba_map.get(lba)                  # ④ 卷映射（COW 语义）
        if old is not None and old != fp:
            self.stats["overwrites"] += 1
            self.refs[old] -= 1                      # 释放旧引用；被快照钉住的
            if old in self.pinned:                   #   块靠钉引用继续存活——
                self.stats["cow_keeps"] += 1         #   写从不原地改共享块
            self._prune(old)
        if old != fp:
            self.lba_map[lba] = fp
            self.refs[fp] = self.refs.get(fp, 0) + 1
        return path

    def read(self, lba: int) -> bytes:
        """读一个 LBA：映射表直取；未映射读全零；主副本故障走幸存节点。"""
        fp = self.lba_map.get(lba)
        if fp is None:
            return ZERO_BLOCK
        primary = int(fp, 16) % self.n_nodes         # 简化一致性哈希定主
        order = [primary] + [i for i in range(self.n_nodes) if i != primary]
        for i in order:
            if self.alive[i] and fp in self.nodes[i]:
                return zlib.decompress(self.nodes[i][fp])
        raise RuntimeError(f"块 {fp} 在所有存活节点上均不可读")

    def _unmap(self, lba: int) -> None:
        old = self.lba_map.pop(lba, None)
        if old is not None:
            self.refs[old] -= 1
            self._prune(old)

    def _prune(self, fp: str) -> None:
        """引用归零才真正回收物理块（各节点的数据一并删除）。"""
        if self.refs.get(fp, 0) <= 0:
            self.refs.pop(fp, None)
            for nd in self.nodes:
                nd.pop(fp, None)

    # ---- 快照：COW ------------------------------------------------
    def snapshot(self, label: str = "snap") -> str:
        """快照 = 卷映射的一份拷贝 + 把引用到的块全部钉住（引用 +1）。"""
        sid = f"{label}@t{self.clock}"
        snap = dict(self.lba_map)
        for fp in set(snap.values()):
            self.refs[fp] += 1
            self.pinned.add(fp)
        self.snapshots[sid] = snap
        self.stats["snapshots"] += 1
        return sid

    def rollback(self, sid: str) -> int:
        """回滚：释放当前映射的引用，恢复快照映射；钉保留可重复回滚。"""
        snap = self.snapshots[sid]
        for fp in self.lba_map.values():
            self.refs[fp] -= 1
        self.lba_map = dict(snap)
        for fp in set(snap.values()):
            self.refs[fp] += 1
        for fp in list(self.refs):
            self._prune(fp)
        return len(self.lba_map)

    # ---- 复制与故障 ------------------------------------------------
    def fail_node(self, node_id: int) -> None:
        """故障注入：节点标记死亡，读/写自动避开它。"""
        self.alive[node_id] = False

    def heal(self, node_id: int) -> int:
        """补齐：用幸存节点整卷重建故障节点，返回重建块数。"""
        src = next(i for i in range(self.n_nodes) if i != node_id)
        self.nodes[node_id] = dict(self.nodes[src])
        self.alive[node_id] = True
        return len(self.nodes[node_id])

    # ---- 仪表板 ----------------------------------------------------
    def metrics(self) -> dict:
        """仪表板 dict：各比率手算可对账（verify 用）。"""
        s = self.stats
        ops, zeros = s["write_ops"], s["zero_writes"]
        logical = ops - zeros                        # 非零逻辑写块数
        logical_bytes = logical * BLOCK_SIZE
        naive_bytes = ops * BLOCK_SIZE               # 无优化基线
        saving = {"zero": zeros * BLOCK_SIZE,
                  "dedup": s["dedup_hits"] * BLOCK_SIZE,
                  "compress": s["raw_unique_bytes"] - s["phys_bytes"]}
        return {
            "clock": self.clock,
            "write_ops": ops,
            "logical_writes": logical,
            "physical_chunks": len(self.refs),
            "dedup_rate": s["dedup_hits"] / logical if logical else 0.0,
            "zero_rate": zeros / ops if ops else 0.0,
            "compress_ratio": (s["raw_unique_bytes"] / s["phys_bytes"]
                               if s["phys_bytes"] else 1.0),
            "naive_bytes": naive_bytes,
            "actual_bytes": s["phys_bytes"],
            "space_saved_pct": 1 - s["phys_bytes"] / naive_bytes if naive_bytes else 0.0,
            "saving": saving,
            "logical_bytes": logical_bytes,
            "replica_bytes": s["replica_bytes"],
            "write_amp": s["replica_bytes"] / logical_bytes if logical_bytes else 0.0,
            "replica_health": f"{sum(self.alive)}/{self.n_nodes}",
            "overwrites": s["overwrites"],
            "cow_keeps": s["cow_keeps"],
            "snapshots": s["snapshots"],
        }


@dataclass
class E2EState:
    """演示剧本终态——viz.py 复用出图。"""
    m1: dict                                   # 阶段 1 仪表板
    m2: dict                                   # 故障演练后仪表板
    node_chunks: dict[str, list[int]] = field(default_factory=dict)
    failed_node: int = 0
    sentinel_lba: int = 0
    sentinel_v1: str = ""                      # 快照点指纹
    sentinel_v2: str = ""                      # 覆盖写后指纹
    rollback_ok: bool = False
    failover_readable: int = 0
    heal_chunks: int = 0


def _fmt_mb(n: int) -> str:
    return f"{n / 1024:.0f}KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.2f}MB"


def print_dashboard(m: dict, title: str, say) -> None:
    say(f"\n--- 仪表板：{title} ---")
    say(f"  逻辑写操作    {m['write_ops']} 次（非零 {m['logical_writes']} / "
        f"零块 {m['write_ops'] - m['logical_writes']}），覆盖写 {m['overwrites']} 次")
    say(f"  物理块        {m['physical_chunks']} 个唯一指纹"
        f"（< 逻辑写 {m['logical_writes']}，重复数据只存一份）")
    say(f"  去重率        {m['dedup_rate']:.1%}   零块率 {m['zero_rate']:.1%}"
        f"   压缩率 {m['compress_ratio']:.2f}x")
    say(f"  空间节省      {m['space_saved_pct']:.1%}（无优化基线 "
        f"{_fmt_mb(m['naive_bytes'])} → 实际落盘 {_fmt_mb(m['actual_bytes'])}）")
    say(f"    分解        零块 -{_fmt_mb(m['saving']['zero'])} / "
        f"去重 -{_fmt_mb(m['saving']['dedup'])} / "
        f"压缩 -{_fmt_mb(m['saving']['compress'])}（三项相加恰与基线对账）")
    say(f"  写放大        {m['write_amp']:.2f}x（3 副本压缩后字节 / 逻辑写字节）  "
        f"副本健康度 {m['replica_health']}，快照 {m['snapshots']} 个，"
        f"COW 保块 {m['cow_keeps']} 次")


def run_demo(verbose: bool = True) -> E2EState:
    """演示剧本：混合负载 -> 仪表板 -> 快照/继续写/回滚 -> 故障注入/heal。"""
    def say(msg: str):
        if verbose:
            print(msg)

    random.seed(42)
    store = BlockStore()
    say("=" * 62)
    say("E2E BlockStore -- Demo Mode（纯内存模拟 · 逻辑时钟）")
    say(f"  卷 {LBA_SPACE} LBA × {BLOCK_SIZE // 1024}KB | {N_NODES} 节点同步 3 副本 |"
        f" 管线: 零块->去重->压缩->COW->复制")
    say("=" * 62)

    # 负载发生器：40 块"稳定热数据"（重复写到自家 home LBA，去重全接住），
    # 动态区（LBA 40-63）承担 20% 零块与 40% 随机块的覆盖写；固定 home 是刻意的：
    # 覆盖写会清掉池子指纹的引用、物理块被回收，去重率被抖动稀释（踩过的坑）。
    pool = [bytes(random.getrandbits(8) for _ in
                  range(random.randint(200, BLOCK_SIZE))) for _ in range(HOME_LBAS)]
    uniq = itertools.count(1)                  # 全新随机块的唯一序号

    def payload_fresh() -> bytes:
        head = f"fresh-{next(uniq)}-{random.getrandbits(64)}".encode()
        return head + bytes(random.getrandbits(8)
                            for _ in range(random.randint(400, BLOCK_SIZE - 24)))
    def one_op(dup_p: float, zero_p: float) -> None:
        r = random.random()
        if r < dup_p:                     # 重复写：热数据原样写回 home
            idx = random.randrange(HOME_LBAS)
            store.write(idx, pool[idx])
        elif r < dup_p + zero_p:          # 零块：动态区随机位置
            store.write(random.randrange(HOME_LBAS, LBA_SPACE), b"")
        else:                             # 全新随机块：动态区
            store.write(random.randrange(HOME_LBAS, LBA_SPACE), payload_fresh())

    # ---- 阶段 1：混合负载 ----
    say(f"\n--- [1] 混合负载 {PHASE1_OPS} 次写（40% 重复 / 20% 零块 / 40% 随机覆盖） ---")
    for _ in range(PHASE1_OPS):
        one_op(0.40, 0.20)
    m1 = store.metrics()
    print_dashboard(m1, "阶段 1：混合负载写完", say)

    # ---- 阶段 2：快照 -> 继续写 -> 回滚 ----
    say(f"\n--- [2] 打快照 -> 继续写 {PHASE2_OPS} 次 -> 回滚验证 ---")
    sentinel = HOME_LBAS + 5              # 动态区的哨兵 LBA
    store.write(sentinel, b"pre-snapshot payload " + b"a" * 200)
    snap_id = store.snapshot("snap-1")
    v1 = hashlib.sha256(store.read(sentinel)).hexdigest()[:16]
    for _ in range(PHASE2_OPS):
        one_op(0.55, 0.20)
    store.write(sentinel, b"post-snapshot payload " + b"x" * 200)  # 快照后覆盖哨兵
    v2 = hashlib.sha256(store.read(sentinel)).hexdigest()[:16]
    store.rollback(snap_id)
    v_back = hashlib.sha256(store.read(sentinel)).hexdigest()[:16]
    rollback_ok = v_back == v1
    say(f"  快照 {snap_id} 钉住 {len(store.snapshots[snap_id])} 个 LBA 的映射；"
        f"LBA-{sentinel} 指纹 {v1} -> {v2}（覆盖写），回滚后 {v_back} -> "
        f"{'一致' if rollback_ok else '不一致'}")

    # ---- 阶段 3：故障注入与补齐 ----
    say(f"\n--- [3] fail_node(1) -> 全量可读验证 -> heal 补齐 ---")
    normal_counts = [len(nd) for nd in store.nodes]
    store.fail_node(1)
    readable = 0
    for lba in range(LBA_SPACE):
        fp, data = store.lba_map.get(lba), store.read(lba)
        if hashlib.sha256(data).hexdigest()[:16] == fp or \
                (fp is None and data == ZERO_BLOCK):
            readable += 1
    failed_counts = [len(nd) if a else 0 for nd, a in zip(store.nodes, store.alive)]
    say(f"  node-1 故障：{readable}/{LBA_SPACE} 个 LBA 读回校验通过"
        f"（主副本所在节点 dead 时读路径自动换幸存节点）")
    healed = store.heal(1)
    healed_counts = [len(nd) for nd in store.nodes]
    say(f"  heal(1)：从幸存节点重建 {healed} 个块，三节点块数 "
        f"{healed_counts}（与故障前 {normal_counts} 一致）")
    m2 = store.metrics()
    print_dashboard(m2, "故障演练后（副本重新健康）", say)

    return E2EState(
        m1=m1, m2=m2,
        node_chunks={"正常": normal_counts, "node-1 故障": failed_counts,
                     "heal 补齐": healed_counts},
        failed_node=1, sentinel_lba=sentinel, sentinel_v1=v1, sentinel_v2=v2,
        rollback_ok=rollback_ok, failover_readable=readable, heal_chunks=healed,
    )


if __name__ == "__main__":
    run_demo()
