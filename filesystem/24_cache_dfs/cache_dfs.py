"""24_cache_dfs —— Alluxio 风格缓存层：Master 路由 + Worker 缓存 + UFS

教学目标：三层读路径（Alluxio 架构的最小模型）：
  Client -> Master（块位置元数据）-> Worker（缓存层，LRU 上限）
                                    -> 未命中 -> UFS（底层文件系统）加载并填充
测量：命中率随访问模式（随机/热点）的演化，LRU 逐出的行为。

运行：python cache_dfs.py
"""
from __future__ import annotations

import random
from collections import OrderedDict
from dataclasses import dataclass, field

random.seed(42)


class UFS:
    """底层文件系统：慢（每次 10ms 单位），计数访问"""

    def __init__(self):
        self.blocks = {f"blk-{i}": f"data-{i}" for i in range(100)}
        self.reads = 0
        self.cost_ms = 0.0

    def load(self, blk: str) -> str:
        self.reads += 1
        self.cost_ms += 10.0
        return self.blocks[blk]


class Worker:
    """缓存层：LRU OrderedDict，容量有限，命中快（0.1ms 单位）"""

    def __init__(self, name: str, capacity: int, ufs: UFS):
        self.name = name
        self.capacity = capacity
        self.cache: OrderedDict[str, str] = OrderedDict()
        self.ufs = ufs
        self.hits = 0
        self.misses = 0
        self.evictions = 0
        self.cost_ms = 0.0

    def read(self, blk: str) -> str:
        if blk in self.cache:                     # 命中：LRU 挪到队尾
            self.cache.move_to_end(blk)
            self.hits += 1
            self.cost_ms += 0.1
            return self.cache[blk]
        self.misses += 1
        val = self.ufs.load(blk)                  # 未命中：回源加载
        self.cost_ms += 10.0
        while len(self.cache) >= self.capacity:   # LRU 逐出队首
            self.cache.popitem(last=False)
            self.evictions += 1
        self.cache[blk] = val
        return val


@dataclass
class Master:
    """块位置元数据：块 -> worker 的映射（Alluxio Master 的最小职责）"""
    workers: list[Worker] = field(default_factory=list)
    lookups: int = 0

    def register(self, w: Worker) -> None:
        self.workers.append(w)

    def route(self, blk: str, client_worker: str) -> Worker:
        """优先客户端所在 worker（本地命中），否则任一 worker"""
        self.lookups += 1
        local = next(w for w in self.workers if w.name == client_worker)
        return local


def run_workload(workers: list[Worker], master: Master, pattern: str,
                 n_reads: int = 2000) -> dict:
    random.seed(42)
    local = master.route("blk-0", "worker-1")
    for i in range(n_reads):
        if pattern == "uniform":
            blk = f"blk-{random.randrange(100)}"
        else:                                     # hotspot: 80% 集中 20 块
            blk = (f"blk-{random.randrange(20)}"
                   if random.random() < 0.8
                   else f"blk-{20 + random.randrange(80)}")
        local.read(blk)
    total_hits = sum(w.hits for w in workers)
    total = total_hits + sum(w.misses for w in workers)
    return {"pattern": pattern, "hit_rate": total_hits / total,
            "ufs_reads": local.ufs.reads,
            "cost_ms": local.cost_ms,
            "evictions": local.evictions}


def demo():
    print("=" * 60)
    print("[场景] 1 Worker 容量 30 块，UFS 100 块，2000 次读")

    ufs = UFS()
    w1 = Worker("worker-1", capacity=30, ufs=ufs)
    master = Master(); master.register(w1)
    r1 = run_workload([w1], master, "uniform")
    print(f"均匀分布读: 命中率 {r1['hit_rate']:.1%} | 回源 {r1['ufs_reads']} 次"
          f" | 逐出 {r1['evictions']} | 总耗时 {r1['cost_ms']:.0f}ms")

    ufs2 = UFS()
    w2 = Worker("worker-1", capacity=30, ufs=ufs2)
    master2 = Master(); master2.register(w2)
    r2 = run_workload([w2], master2, "hotspot")
    print(f"热点分布读: 命中率 {r2['hit_rate']:.1%} | 回源 {r2['ufs_reads']} 次"
          f" | 逐出 {r2['evictions']} | 总耗时 {r2['cost_ms']:.0f}ms")
    print(f"[对比] 热点让同样 30 块的缓存价值放大 "
          f"{r2['hit_rate'] / r1['hit_rate']:.1f} 倍——缓存爱热点")

    # 命中 vs 回源的单次成本
    print(f"[成本] 命中 0.1ms/次 vs 回源 10ms/次（100 倍）——"
          f"命中率的幂律杠杆")


if __name__ == "__main__":
    demo()
