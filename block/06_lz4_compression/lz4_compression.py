"""
LZ4 风格压缩算法模拟 — LZ4-style Lossless Compression

项目 6：块级压缩的核心——LZ4（LZ77 变体）。
实现一个自包含的 LZ4 块格式 codec：
- 滑动窗口 + 哈希表匹配（字典匹配）
- Token 编码（字面量长度 << 4 | 匹配长度-4）
- 长度溢出(>=15)用扩展字节编码
- 偏移量 2 字节小端
最后用 6 种真实感数据（零块/文本/日志/结构化/随机/已压缩）
验证无损 round-trip，并统计压缩率差异。

用法: python3 lz4_compression.py   # 压 6 类数据 × 24 块，打印往返验证与压缩率报告
      （可视化在 viz.py，或 ./lz4_compression.sh observe）
"""

import os
import random
import struct
import sys
import zlib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

BLOCK_SIZE = 4096        # 4KB logical block
WINDOW_SIZE = 64 * 1024  # LZ4 滑动窗口（64KB，与 LZ4 一致的最大距离）
MIN_MATCH = 4            # 最小匹配长度
MAX_MATCH = 273          # 4 + 255 + 15（LZ4 最大匹配长度）
TABLE_SIZE = 1 << 16     # 哈希表大小


class LZ4Codec:
    """自包含的 LZ4 块格式压缩/解压器（简化但格式兼容）。"""

    def __init__(self):
        self._mask = TABLE_SIZE - 1

    # ---------------- 压缩 ----------------
    def compress(self, data: bytes) -> bytes:
        n = len(data)
        out = bytearray()
        table = [0] * TABLE_SIZE  # 哈希 → 位置+1（0 表示空）
        anchor = 0
        i = 0

        while i <= n - MIN_MATCH:
            h = self._hash(data, i)
            cand = table[h]
            table[h] = i + 1
            match_len = 0
            if cand and i - cand + 1 <= WINDOW_SIZE:
                mpos = cand - 1
                limit = min(n - i, MAX_MATCH)
                while data[mpos + match_len] == data[i + match_len]:
                    match_len += 1
                    if match_len >= limit:
                        break
                if match_len < MIN_MATCH:
                    match_len = 0

            if match_len:
                self._emit_match(out, data, anchor, i, match_len, i - mpos)
                i += match_len
                anchor = i
            else:
                i += 1

        # 尾部最后一段字面量（token 高 nibble=长度，低 nibble=0）
        lit_len = n - anchor
        if lit_len >= 15:
            out.append(0xF0)
            self._ext_encode(out, lit_len - 15)
        else:
            out.append(lit_len << 4)
        out += data[anchor:]
        return bytes(out)

    def _emit_match(self, out, data, anchor, pos, match_len, dist):
        lit_len = pos - anchor
        mp = match_len - MIN_MATCH
        out.append((15 if lit_len >= 15 else lit_len) << 4
                   | (15 if mp >= 15 else mp))
        if lit_len >= 15:
            self._ext_encode(out, lit_len - 15)
        out += data[anchor:pos]
        out.append(dist & 0xFF)          # LZ4：offset 在 match 长度扩展字节之前
        out.append((dist >> 8) & 0xFF)
        if mp >= 15:
            self._ext_encode(out, mp - 15)

    @staticmethod
    def _ext_encode(out, length):
        while length >= 255:
            length -= 255
            out.append(255)
        out.append(length)

    def _hash(self, data, pos):
        return ((data[pos] * 2654435761
                 ^ data[pos + 1] * 2246822519
                 ^ data[pos + 2] * 3266489917
                 ^ data[pos + 3]) & self._mask)

    # ---------------- 解压 ----------------
    def decompress(self, data: bytes) -> bytes:
        out = bytearray()
        i, n = 0, len(data)
        while i < n:
            token = data[i]
            i += 1
            lit_len = token >> 4
            if lit_len == 15:
                lit_len += self._read_ext(data, i)
                i = self._idx
            out += data[i:i + lit_len]
            i += lit_len
            if i >= n:
                break  # 最后一段字面量，结束

            dist = data[i] | (data[i + 1] << 8)
            i += 2
            mlen = token & 0x0F
            if mlen == 15:
                mlen += self._read_ext(data, i)
                i = self._idx
            mlen += MIN_MATCH

            start = len(out) - dist
            for _ in range(mlen):
                out.append(out[start])
                start += 1
        return bytes(out)

    def _read_ext(self, data, i):
        total = self._idx = 0
        while True:
            b = data[i]
            i += 1
            total += b
            if b != 255:
                break
        self._idx = i
        return total


# ============================================================
# 数据生成：6 种真实感块
# ============================================================

def make_zero_blocks(n):
    return [b'\x00' * BLOCK_SIZE for _ in range(n)]


def make_text_blocks(n):
    """重复段落文本：高度可压缩。"""
    para = ("The quick brown fox jumps over the lazy dog. "
            "Pack my box with five dozen liquor jugs. "
            "How vexingly quick daft zebras jump!\n") * 20
    return [((para * 3)[:BLOCK_SIZE]).encode() for _ in range(n)]


def make_log_blocks(n):
    """JSON 风格日志：模板+枚举字段，中等可压缩。"""
    rng = random.Random(42)
    mods = ['storage', 'compression', 'dedup', 'snapshot', 'replication']
    ops = ['read', 'write', 'flush', 'trim']
    lines = []
    for _ in range(60):
        t = f"[2026-08-12 10:00:{rng.randrange(60):02d}.{rng.randrange(1000):03d}]"
        lines.append(f'{{"ts": "{t}", "module": "{rng.choice(mods)}", '
                     f'"op": "{rng.choice(ops)}", "block": {rng.randrange(2560)}, '
                     f'"latency_ms": {rng.random() * 3:.3f}}}')
    blob = ("\n".join(lines) + "\n").encode()
    return [(blob * 8)[:BLOCK_SIZE] for _ in range(n)]


def make_struct_blocks(n):
    """固定格式二进制记录：字段级重复。"""
    rng = random.Random(7)
    blob = bytearray()
    for _ in range(96):
        blob += struct.pack('>IHHQI', rng.randrange(10), rng.randrange(3),
                            rng.randrange(5), rng.randrange(1000),
                            rng.randrange(50))
    return [(bytes(blob) * 2)[:BLOCK_SIZE] for _ in range(n)]


def make_random_blocks(n):
    """真随机：不可压缩。"""
    rng = random.Random(1)
    return [rng.randbytes(BLOCK_SIZE) for _ in range(n)]


def make_compressed_blocks(n):
    """已压缩数据（zlib 输出 ≈ 随机）：不可压缩。"""
    rng = random.Random(9)
    return [zlib.compress(rng.randbytes(4096)) for _ in range(n)]


TYPES = [
    ('全零块', make_zero_blocks, 24),
    ('重复文本', make_text_blocks, 24),
    ('结构化日志', make_log_blocks, 24),
    ('二进制记录', make_struct_blocks, 24),
    ('随机数据', make_random_blocks, 24),
    ('已压缩数据', make_compressed_blocks, 24),
]


def run_demo(verbose: bool = True) -> list[tuple]:
    """压缩 6 类数据 × 24 块并验证无损往返；verbose=False 时静默。

    返回 results 列表 [(类型, 序号, 原始大小, 压缩后大小, 压缩率)]，
    viz.py 复用同一组结果出图。发现往返错误时以退出码 1 终止。
    """
    def say(msg):
        if verbose:
            print(msg)

    say("=" * 60)
    say("LZ4-Style Compression -- Demo Mode")
    say(f"  Block size: {BLOCK_SIZE} bytes | Window: {WINDOW_SIZE // 1024}KB\n")

    codec = LZ4Codec()
    results = []   # (type, index, orig, comp, ratio)
    errors = 0

    for tname, gen, cnt in TYPES:
        for idx, block in enumerate(gen(cnt)):
            comp = codec.compress(block)
            back = codec.decompress(comp)
            if back != block:
                errors += 1
                say(f"  !! round-trip FAILED: {tname}#{idx}")
            ratio = len(comp) / BLOCK_SIZE if BLOCK_SIZE else 1.0
            results.append((tname, idx, BLOCK_SIZE, len(comp), ratio))

    say(f"  Round-trip errors: {errors}")
    if errors:
        sys.exit(1)

    # 每类型聚合
    say(f"\n  {'类型':<12} {'原始(MB)':>9} {'压缩后(KB)':>10} {'平均压缩率':>10}")
    agg = {}
    for r in results:
        agg.setdefault(r[0], []).append(r[3])
    for tname, sizes in agg.items():
        total_o = sum(r[2] for r in results if r[0] == tname)
        total_c = sum(sizes)
        say(f"  {tname:<10} {total_o / 1024 / 1024:>9.2f}{total_c / 1024:>11.0f} "
            f"{total_o / total_c:>9.2f}x")

    return results


if __name__ == "__main__":
    run_demo()
