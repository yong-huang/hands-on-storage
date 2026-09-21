"""
FIO 风格基准测试工具 — FIO-style Storage Benchmark

模拟块设备的性能测试：顺序/随机读写 × 不同块大小 × 不同队列深度，
输出 IOPS、吞吐量、延迟分布等指标（参考 fio 的衡量口径）。

核心概念:
- IOPS: 每秒 I/O 操作数 = ops / 总耗时
- 吞吐量: 每秒传输字节 = IOPS × 块大小
- 队列深度(QD): 同时在途的 I/O 数，决定设备能利用多少并行度
- 延迟分布: 单次 I/O 的服务时间分布（平均/百分位）

设备模型:
- 每次 I/O 的服务时间 = 基础延迟 + 传输时间 + 随机抖动
- 随机访问有寻道惩罚（延迟 ×3）
- 设备并行能力有限（parallel_units）：QD 超过它后 IOPS 不再增长（瓶颈）
- 注意：IOPS 来自解析延迟模型，不是真盘测量——教学口径与 fio 对齐，
  绝对数值不代表任何真实硬件

用法: python3 benchmark.py   # 跑全矩阵基准，打印 IOPS/延迟报告
"""

import random

import numpy as np

BLOCK_SIZES = [4 * 1024, 64 * 1024]     # 4K / 64K
QUEUE_DEPTHS = [1, 2, 4, 8, 16]         # 队列深度扫描
NUM_OPS = 2000                          # 每次运行的采样操作数
PATTERNS = [("seq", "read"), ("seq", "write"),
            ("rand", "read"), ("rand", "write")]


class BenchDevice:
    """模拟块设备：给单次 I/O 算出一个服务时间（毫秒）。"""

    def __init__(self, parallel_units: int = 4):
        self.parallel_units = parallel_units          # 设备并行能力

    def service(self, rw: str, random_access: bool, block_size: int) -> float:
        base = {'read': 0.08, 'write': 0.12}[rw]      # ms，顺序访问基础延迟
        if random_access:
            base *= 3                                  # 随机寻道惩罚
        transfer = (block_size / 4096) * 0.015         # 每 4KB 的传输时间
        lat = random.gauss(base + transfer, base * 0.25)
        return max(0.01, lat)                          # ms


class Benchmark:
    """FIO 风格基准测试：跑一种模式，输出 IOPS/吞吐量/延迟。"""

    def __init__(self, device: BenchDevice):
        self.device = device
        self.results = []    # [{...}] 每个 run 一条

    def run(self, mode: str, rw: str, block_size: int, qd: int,
            num_ops: int = NUM_OPS) -> dict:
        """执行一次基准测试。mode: 'seq'/'rand'；rw: 'read'/'write'。"""
        random_access = mode == 'rand'
        latencies = [self.device.service(rw, random_access, block_size)
                     for _ in range(num_ops)]
        # 队列深度提供并发：可重叠执行的操作数 = min(QD, 设备并行度)
        parallel = min(qd, self.device.parallel_units)
        total_ms = sum(latencies) / parallel            # 总耗时（重叠）
        total_s = total_ms / 1000.0
        iops = num_ops / total_s
        lat_sorted = sorted(latencies)
        res = {
            "mode": mode, "rw": rw, "block_size": block_size, "qd": qd,
            "iops": iops,
            "throughput_mib": iops * block_size / (1024 * 1024),
            "lat_mean": np.mean(latencies),
            "lat_p50": lat_sorted[len(lat_sorted) // 2],
            "lat_p99": lat_sorted[int(len(lat_sorted) * 0.99)],
            "latencies": latencies,
        }
        self.results.append(res)
        return res

    def summary(self) -> dict:
        """四种模式在 QD=4、4K 下的延迟统计。"""
        return {r["mode"] + "-" + r["rw"]: r for r in self.results
                if r["block_size"] == 4096 and r["qd"] == 4}


def run_all() -> Benchmark:
    """跑满负载矩阵：2 块大小 × 4 模式 × 5 队列深度。"""
    random.seed(11)
    dev = BenchDevice(parallel_units=4)
    bench = Benchmark(dev)
    for bs in BLOCK_SIZES:
        for mode in ("seq", "rand"):
            for rw in ("read", "write"):
                for qd in QUEUE_DEPTHS:
                    bench.run(mode, rw, bs, qd)
    return bench


def print_report(bench: Benchmark):
    print("========== 基准测试报告（IOPS，块大小 4K）==========")
    print("  队列深度 : " + "  ".join(f"{qd:>8d}" for qd in QUEUE_DEPTHS))
    for mode in ("seq", "rand"):
        for rw in ("read", "write"):
            row = [r["iops"] for r in bench.results
                   if r["block_size"] == 4096 and r["mode"] == mode
                   and r["rw"] == rw]          # 追加顺序即 QD 升序
            label = f"{mode}-{rw}"
            print(f"  {label:8}: " + "  ".join(f"{v:8.0f}" for v in row))
    print("\n========== 延迟（QD=4，4K，单位 ms）==========")
    s = bench.summary()
    print(f"  {'模式':10} {'平均':>8} {'p50':>8} {'p99':>8}")
    for k, r in s.items():
        print(f"  {k:10} {r['lat_mean']:8.3f} {r['lat_p50']:8.3f} {r['lat_p99']:8.3f}")
    print("\n  队列深度 > 设备并行度(4) 后，IOPS 增速放缓 → 设备并行瓶颈")


if __name__ == "__main__":
    bench = run_all()
    print_report(bench)
