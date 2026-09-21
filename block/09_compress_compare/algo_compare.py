"""
块级压缩性能分析 — Compression Ratio vs Throughput

项目 9：压缩不是免费的——压得越狠通常越慢。对比多种压缩算法的
「压缩率」(ratio = 原始/压缩后) 与「吞吐量」(MB/s)，画 Pareto 前沿：
没有任何算法同时比它压缩率更高且更快，就落在前沿上。

算法组：LZ4(极快), LZ4-HC(高压缩), ZSTD-1, ZSTD-19, GZIP-1, GZIP-9
注：Snappy 因与 SnapPy 库模块名冲突无法引入，用 LZ4 替代其"快速阵营"位。

用法: python3 algo_compare.py   # 4MB×3 数据集×6 算法实测，打印对比表
"""

import random
import time
import zlib

import lz4.block
import zstandard

DATA_SIZE = 4 * 1024 * 1024   # 每类数据集 4MB
BEST_OF = 3                   # 每格取 3 次最优


# ============================================================
# 数据集：文本 / JSON 日志 / 随机
# ============================================================

def make_text():
    s = (b"The quick brown fox jumps over the lazy dog. "
         b"Pack my box with five dozen liquor jugs. "
         b"How vexingly quick daft zebras jump!\n") * 200
    return (s * 500)[:DATA_SIZE]


def make_log():
    rng = random.Random(3)
    mods = ['storage', 'compression', 'dedup', 'snapshot', 'replication']
    ops = ['read', 'write', 'flush', 'trim', 'mount']
    lines = []
    while len(lines) < 30000:
        lines.append(f'{{"ts":20260812,"mod":"{rng.choice(mods)}",'
                     f'"op":"{rng.choice(ops)}","blk":{rng.randrange(1 << 20)},'
                     f'"lat":{rng.random() * 4:.3f}}}')
    return ("\n".join(lines) + "\n").encode()[:DATA_SIZE]


def make_random():
    rng = random.Random(7)
    return rng.randbytes(DATA_SIZE)


DATASETS = [('文本', make_text()), ('JSON 日志', make_log()),
            ('随机数据', make_random())]


# ============================================================
# 算法注册表
# ============================================================

def c_lz4(data):
    return lz4.block.compress(data, compression=0)


def c_lz4hc(data):
    return lz4.block.compress(data, compression=9)


def c_zstd1(data):
    return zstandard.ZstdCompressor(level=1).compress(data)


def c_zstd19(data):
    return zstandard.ZstdCompressor(level=19).compress(data)


def c_gzip1(data):
    return zlib.compress(data, level=1)


def c_gzip9(data):
    return zlib.compress(data, level=9)


ALGOS = [
    ('LZ4', '#e74c3c', c_lz4),
    ('LZ4-HC', '#e67e22', c_lz4hc),
    ('ZSTD-1', '#3498db', c_zstd1),
    ('ZSTD-19', '#2c3e50', c_zstd19),
    ('GZIP-1', '#27ae60', c_gzip1),
    ('GZIP-9', '#145a32', c_gzip9),
]

DECOMPRESSORS = {
    'LZ4': lz4.block.decompress,
    'LZ4-HC': lz4.block.decompress,
    'ZSTD-1': zstandard.ZstdDecompressor().decompress,
    'ZSTD-19': zstandard.ZstdDecompressor().decompress,
    'GZIP-1': zlib.decompress,
    'GZIP-9': zlib.decompress,
}


def benchmark(data, fn):
    """best-of-N 计时，返回吞吐 MB/s 与压缩率。"""
    best = float('inf')
    for _ in range(BEST_OF):
        t0 = time.perf_counter()
        comp = fn(data)
        best = min(best, time.perf_counter() - t0)
    return len(data) / best / 1e6, len(data) / max(len(comp), 1)


def pareto_frontier(points):
    """返回不被任何点同时(压缩率,吞吐)支配的点集合。"""
    front = []
    for p in points:
        r, t = p[2], p[3]
        dominated = any(
            q[2] >= r and q[3] >= t and (q[2] > r or q[3] > t)
            for q in points if q is not p)
        if not dominated:
            front.append(p)
    front.sort(key=lambda p: (p[2], p[3]))
    return front


def run_demo(verbose: bool = True):
    """对 3 类数据集 × 6 算法实测 (压缩率, 吞吐) 并做 round-trip 验证。

    返回 (points, errors)：points 为 (数据集, 算法, 压缩率, 吞吐) 列表，
    errors 为 round-trip 错误数；verbose=False 时静默（viz.py 复用）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    say("=" * 60)
    say("Compression Ratio vs Throughput -- Demo Mode")
    say(f"  数据集：{DATA_SIZE // 1024 // 1024}MB × 3 类 | 每格 best-of-{BEST_OF}\n")

    points = []      # (dataset, alg, ratio, throughput)
    errors = 0
    for dname, data in DATASETS:
        for alg, color, fn in ALGOS:
            comp = fn(data)
            tput, ratio = benchmark(data, fn)
            back = DECOMPRESSORS[alg](comp)
            if back != data:
                errors += 1
            points.append((dname, alg, ratio, tput))

    say(f"  round-trip 验证错误：{errors}\n")
    say(f"  {'算法':<9} {'数据集':<10} {'压缩率':>7} {'吞吐(MB/s)':>11}")
    for dname, alg, ratio, tput in points:
        say(f"  {alg:<8} {dname:<8} {ratio:>7.2f} {tput:>11.0f}")

    return points, errors


if __name__ == "__main__":
    run_demo()
