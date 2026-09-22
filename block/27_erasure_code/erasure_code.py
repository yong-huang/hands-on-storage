"""
纠删码（EC）核心实现 — Reed-Solomon Erasure Code on GF(2^8)

纯 Python 教学版 RS 纠删码：EC(k=4, m=2) 把 4 个数据块编成 6 个分片，
任意丢 ≤2 片都能从幸存的任意 4 片解出原数据——50% 冗余换来与 3 副本
（200% 冗余）相同的 2 片容错。

核心概念:
- GF(2^8) 伽罗瓦域: 本原多项式 0x11D，加法 = XOR，乘除法查 log/exp 表
- Cauchy 校验矩阵: 编码矩阵 G = [I_k; C]，任意 k 行子矩阵满秩（可逆），
  这是"任丢 m 片可恢复"的数学保证
- encode: 校验片 P_j = XOR_i( C[j][i] × D_i )（系统性编码，数据片原样保留）
- recover: 幸存 k 片给出 k 个线性方程 -> 高斯消元解出 D -> 重算丢失片
- 诚实边界: 纯 Python 教学实现，KB 级数据；性能与 ISA-L/Liberation 差数量级

用法: python3 erasure_code.py   # 编码 -> 丢 2 片 -> 恢复 -> 15 种组合全验
"""

import hashlib
import itertools
import random
import time
from dataclasses import dataclass

PRIM = 0x11D        # GF(2^8) 本原多项式 x^8+x^4+x^3+x^2+1
BLOCK_SIZE = 64     # 数据块定长 64B（教学演示，控制在 KB 级）
K, M = 4, 2         # EC(4,2)：4 数据块 + 2 校验块

# ------------------------------------------------------------
# GF(2^8) 伽罗瓦域：预先建好乘法表与 log/exp 表
# ------------------------------------------------------------
GF_EXP = [0] * 512
GF_LOG = [0] * 256
GF_MUL = [[0] * 256 for _ in range(256)]


def _build_gf_tables() -> None:
    x = 1
    for i in range(255):
        GF_EXP[i] = x
        GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= PRIM
    for i in range(255, 512):
        GF_EXP[i] = GF_EXP[i - 255]
    for a in range(256):
        for b in range(256):
            GF_MUL[a][b] = 0 if a == 0 or b == 0 else GF_EXP[GF_LOG[a] + GF_LOG[b]]


_build_gf_tables()


def gf_add(a: int, b: int) -> int:
    return a ^ b


def gf_mul(a: int, b: int) -> int:
    return GF_MUL[a][b]


def gf_div(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError("GF(2^8) 除数不能为 0")
    if a == 0:
        return 0
    return GF_EXP[(GF_LOG[a] - GF_LOG[b]) % 255]


def gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError("GF(2^8) 0 没有逆元")
    return GF_EXP[(255 - GF_LOG[a]) % 255]


class ErasureCode:
    """RS 纠删码 EC(k, m)：Cauchy 系统编码 + 高斯消元恢复。"""

    def __init__(self, k: int = K, m: int = M):
        self.k, self.m = k, m
        # Cauchy 矩阵 C[j][i] = 1/(x_j ^ y_i)，x={0..m-1}, y={m..m+k-1} 互异
        # 数学保证：任意 k 行子矩阵满秩 => 任丢 ≤m 片可恢复
        self.parity = [[gf_inv(j ^ (m + i)) for i in range(k)] for j in range(m)]
        # 编码矩阵 G = [I_k; C]，共 k+m 行
        self.g = [[1 if r == c else 0 for c in range(k)] for r in range(k)]
        self.g += self.parity

    def encode(self, blocks: list[bytes]) -> list[bytes]:
        """k 个数据块 -> k+m 个分片（前 k 片即原数据，系统性编码）。"""
        assert len(blocks) == self.k
        blocks = [b.ljust(BLOCK_SIZE, b"\x00")[:BLOCK_SIZE] for b in blocks]
        shards = list(blocks)
        for row in self.parity:                      # P_j = XOR_i C[j][i]·D_i
            out = bytearray(BLOCK_SIZE)
            for i, blk in enumerate(blocks):
                coef = row[i]
                for pos in range(BLOCK_SIZE):
                    out[pos] ^= gf_mul(coef, blk[pos])
            shards.append(bytes(out))
        return shards

    def recover(self, present: dict[int, bytes], lost: list[int]) -> list[bytes]:
        """从幸存片恢复丢失片。要求 len(present) >= k，否则明确拒绝。"""
        if len(present) < self.k:
            raise ValueError(
                f"不可恢复：幸存 {len(present)} 片 < k={self.k}"
                f"（丢了 {self.k + self.m - len(present)} 片，超过 m={self.m} 上限）")
        rows = sorted(present)[:self.k]              # 任取 k 个幸存片
        data = self._solve([self.g[r] for r in rows],
                           [present[r] for r in rows])
        rebuilt = self.encode(data)
        return [rebuilt[i] for i in lost]

    def _solve(self, mat: list[list[int]], shards: list[bytes]) -> list[bytes]:
        """GF 高斯消元：解 mat·D = shards，返回 k 个数据块。"""
        n = self.k
        a = [row[:] + [1 if i == j else 0 for j in range(n)] for i, row in
             enumerate(mat)]                          # 增广 [M | I] -> [I | M^-1]
        for col in range(n):
            piv = next(r for r in range(col, n) if a[r][col] != 0)
            a[col], a[piv] = a[piv], a[col]
            inv = gf_inv(a[col][col])
            a[col] = [gf_mul(inv, v) for v in a[col]]
            for r in range(n):
                if r != col and a[r][col]:
                    f = a[r][col]
                    a[r] = [gf_add(v, gf_mul(f, w)) for v, w in zip(a[r], a[col])]
        cols = []
        for pos in range(BLOCK_SIZE):                # 每个字节位置解一个 n 元方程
            col = [0] * n
            for i in range(n):
                acc = 0
                for j in range(n):
                    acc ^= gf_mul(a[i][n + j], shards[j][pos])
                col[i] = acc
            cols.append(col)
        return [bytes(col[i] for col in cols) for i in range(n)]  # 逐块拼回

    def submatrix_invertible(self, rows: list[int]) -> bool:
        """检查 G 的任意 k 行子矩阵是否满秩（Cauchy 性质抽查用）。"""
        mat = [self.g[r] for r in rows]
        a = [row[:] for row in mat]
        for col in range(self.k):
            piv = next((r for r in range(col, self.k) if a[r][col] != 0), None)
            if piv is None:
                return False
            a[col], a[piv] = a[piv], a[col]
            inv = gf_inv(a[col][col])            # 归一化主元为 1，再消元
            a[col] = [gf_mul(inv, v) for v in a[col]]
            for r in range(self.k):
                if r != col and a[r][col]:
                    f = a[r][col]
                    a[r] = [gf_add(v, gf_mul(f, w)) for v, w in zip(a[r], a[col])]
        return all(a[i][i] == 1 for i in range(self.k))


@dataclass
class ECState:
    """演示终态，viz.py 复用出图。"""
    ec: ErasureCode
    data_blocks: list[bytes]
    shards: list[bytes]
    sample_lost: list[int]        # 抽样演示丢的片号
    rebuilt: dict[int, bytes]     # 该组合恢复出的片
    combos_ok: int                # 全组合恢复成功数
    enc_mb_s: float               # 纯 Python 编码吞吐（诚实基准）


# ============================================================
# Demo
# ============================================================

def run_demo(verbose: bool = True) -> ECState:
    """演示剧本：编码 6 片 -> 随机丢 2 片 -> 恢复 -> C(6,2)=15 组合全验。

    verbose=False 静默返回 ECState（viz.py 复用同一状态出图）。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    random.seed(42)
    ec = ErasureCode(K, M)

    # 1) 编码：4 个数据块 -> 6 片
    say("=" * 62)
    say(f"Erasure Code EC({K},{M}) on GF(2^8) -- Demo Mode (prim=0x{PRIM:X})")
    say(f"  条带 = {K} 数据块 × {BLOCK_SIZE}B = {K * BLOCK_SIZE}B，"
        f"编码成 {K + M} 片")
    say("=" * 62)
    data_blocks = [f"D{i}:apple-{i:03d}".ljust(BLOCK_SIZE, ".")
                   .encode() for i in range(K)]
    shards = ec.encode(data_blocks)
    say("\n--- [1] encode: 4 数据块 + 2 校验块 ---")
    for i, s in enumerate(shards):
        kind = "数据" if i < K else "校验"
        say(f"  分片{i} [{kind}] {len(s)}B "
            f"sha16={hashlib.sha256(s).hexdigest()[:8]} 头12B={s[:12]!r}")

    # 2) 无丢失 roundtrip
    say("\n--- [2] 无丢失: decode(encode(x)) == x ---")
    assert shards[:K] == data_blocks
    say(f"  前 {K} 片与原数据逐字节一致: True")

    # 3) 随机丢 2 片 -> 恢复
    sample_lost = sorted(random.sample(range(K + M), 2))
    present = {i: s for i, s in enumerate(shards) if i not in sample_lost}
    rebuilt_list = ec.recover(present, sample_lost)
    rebuilt = dict(zip(sample_lost, rebuilt_list))
    ok = all(rebuilt[i] == shards[i] for i in sample_lost)
    say(f"\n--- [3] 丢 2 片 {sample_lost} -> 从 {sorted(present)} 恢复 ---")
    say(f"  恢复出的片与原片逐字节一致: {ok}")

    # 4) 全组合 C(6,2)=15
    say("\n--- [4] 全组合验证: C(6,2)=15 种丢 2 片组合 ---")
    combos_ok = 0
    for lost in itertools.combinations(range(K + M), 2):
        pres = {i: s for i, s in enumerate(shards) if i not in lost}
        got = ec.recover(pres, list(lost))
        combos_ok += all(got[j] == shards[i]
                         for j, i in enumerate(lost))
    say(f"  15 种组合全部恢复且数据一致: {combos_ok == 15}（{combos_ok}/15）")

    # 5) 丢 3 片 -> 明确拒绝
    say("\n--- [5] 丢 3 片 -> 超出 m=2，明确拒绝 ---")
    try:
        ec.recover({i: shards[i] for i in range(3)}, [3, 4, 5])
    except ValueError as e:
        say(f"  ValueError: {e}")

    # 6) 冗余开销对比
    say("\n--- [6] 3 副本 vs EC(4,2)：同样容 2 份，冗余差 4 倍 ---")
    say("  3 副本 : 冗余 200%，存 1B 花 3B，空间效率 33.3%")
    say("  EC(4,2): 冗余  50%，存 1B 花 1.5B，空间效率 66.7%")
    say("  代价: EC 恢复 1 块要读 4 片 + GF 运算；副本恢复只需照抄 1 份")

    # 7) 纯 Python 吞吐（诚实基准）
    n = 300
    t0 = time.perf_counter()
    for _ in range(n):
        ec.encode(data_blocks)
    dt = time.perf_counter() - t0
    enc_mb_s = n * K * BLOCK_SIZE / dt / 1024 / 1024
    say(f"\n--- [7] 纯 Python 编码吞吐（诚实基准）---")
    say(f"  {n} 条带 × 256B: {enc_mb_s:.2f} MB/s —— 教学实现，"
        f"与 ISA-L(GB/s 级) 差 3 个数量级以上")
    return ECState(ec, data_blocks, shards, sample_lost, rebuilt,
                   combos_ok, enc_mb_s)


if __name__ == "__main__":
    run_demo()
