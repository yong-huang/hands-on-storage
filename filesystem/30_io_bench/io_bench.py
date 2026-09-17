"""30_io_bench —— 磁盘 I/O 基准：顺序/随机 x 块大小矩阵

教学目标：真盘实测四个数字——IOPS、吞吐、平均延迟、P99——并观察两个
经典规律：
  1. 顺序 >> 随机（HDD 相差百倍，SSD 相差数倍，OS 页缓存参与其中）
  2. 块越大吞吐越高、IOPS 越低——带宽与寻址的取舍

诚实边界：写入后统一 fsync，绕不开 OS 页缓存对读的加速；macOS 上
fdatasync 等价 fsync（对照 mini-store 系列 01 的 F_FULLFSYNC 讨论）。
数字看比例与量级，绝对值随机器漂移。

运行：python io_bench.py
"""
from __future__ import annotations

import os
import random
import tempfile
import time

random.seed(42)
FILE_MB = 64
BLOCKS = [4 * 1024, 64 * 1024, 1024 * 1024]     # 4KB / 64KB / 1MB


def make_file(path: str) -> None:
    random_data = random.randbytes(FILE_MB * 1024 * 1024)
    with open(path, "wb") as f:
        f.write(random_data)
        f.flush()
        os.fsync(f.fileno())


def bench_read(path: str, block: int, random_io: bool,
               seconds: float = 2.0) -> dict:
    size = os.path.getsize(path)
    max_off = size - block
    count, total_bytes, latencies = 0, 0, []
    with open(path, "rb", buffering=0) as f:
        deadline = time.perf_counter() + seconds
        while time.perf_counter() < deadline:
            off = random.randrange(0, max_off) if random_io else \
                (count * block) % (size - block)
            t0 = time.perf_counter()
            f.seek(off)
            data = f.read(block)
            lat = time.perf_counter() - t0
            if not data:
                break
            count += 1
            total_bytes += len(data)
            latencies.append(lat)
    iops = count / seconds
    mbps = total_bytes / seconds / 1024 / 1024
    lats = sorted(latencies)
    return {"block": block, "random": random_io, "iops": iops,
            "mbps": mbps, "avg_ms": sum(lats) / len(lats) * 1000,
            "p99_ms": lats[int(len(lats) * 0.99)] * 1000}


def demo():
    fd, path = tempfile.mkstemp(prefix="io_bench_", suffix=".bin")
    os.close(fd)
    try:
        print(f"[准备] {FILE_MB}MB 测试文件（含 fsync）...")
        make_file(path)
        print(f"{'模式':<10} {'块':>7} {'IOPS':>9} {'吞吐MB/s':>9} "
              f"{'avg ms':>8} {'p99 ms':>8}")
        print("-" * 58)
        results = []
        for rnd in (False, True):
            for blk in BLOCKS:
                r = bench_read(path, blk, rnd)
                results.append(r)
                mode = "random" if rnd else "sequential"
                print(f"{mode:<10} {blk//1024:>5}KB {r['iops']:>9.0f} "
                      f"{r['mbps']:>9.1f} {r['avg_ms']:>8.2f} "
                      f"{r['p99_ms']:>8.2f}")
        seq_1m = next(r for r in results
                      if not r["random"] and r["block"] == BLOCKS[-1])
        rnd_4k = next(r for r in results
                      if r["random"] and r["block"] == BLOCKS[0])
        print(f"\n[规律1] 顺序 1MB vs 随机 4KB 吞吐: "
              f"{seq_1m['mbps']:.0f} vs {rnd_4k['mbps']:.0f} MB/s"
              f"（{seq_1m['mbps']/rnd_4k['mbps']:.1f}x）")
        print(f"[规律2] 顺序读: 4KB 的 IOPS 是 1MB 的 "
              f"{results[0]['iops']/seq_1m['iops']:.0f} 倍，"
              f"但吞吐只有 {results[0]['mbps']/seq_1m['mbps']:.1f} 倍"
              f"——IOPS 与吞吐的取舍")
        print("[OK] 全部模式实测完成（数字看比例，绝对值随机器漂移）")
    finally:
        os.unlink(path)


if __name__ == "__main__":
    demo()
