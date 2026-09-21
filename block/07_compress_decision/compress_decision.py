"""
压缩决策引擎 — Compressibility Detection Engine

项目 7：写盘前判断数据块是否值得压缩。
- 熵分析：计算 Shannon 信息熵（每字节 bit 数），熵太高=近似随机，压缩无益
- 采样检测：对块头部 1KB 用 zlib 实际压一下看压缩比，比熵更贴近真实收益
- 决策规则：先看熵粗筛（>阈值直接放弃），再采样压缩比细判
在 6 种数据类型上评估决策准确率。

用法: python3 compress_decision.py   # 对 6 类 × 24 块跑两级决策，打印准确率报告
      （可视化在 viz.py，或 ./compress_decision.sh observe）
"""

import math
import os
import random
import struct
import zlib
from collections import Counter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

BLOCK_SIZE = 4096
SAMPLE_SIZE = 1024            # 采样压缩用多少字节
H_CEIL = 6.0                  # 熵高于此视为不可压缩（粗筛）
RATIO_THRESHOLD = 0.85        # 采样压缩比阈值：≤0.85 才值得压


def shannon_entropy(data):
    """Shannon 熵：每字节 bit 数，范围 0~8。"""
    if not data:
        return 0.0
    counts = Counter(data)
    n = len(data)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def sample_compress_ratio(data):
    """对头部 SAMPLE_SIZE 字节做 zlib 快压，返回压缩后/原始比。"""
    sample = data[:SAMPLE_SIZE]
    comp = zlib.compress(sample)
    return len(comp) / max(len(sample), 1)


def compressibility_detect(data):
    """两阶段决策。返回 (compress: bool, entropy, sample_ratio, reason)。"""
    h = shannon_entropy(data)
    if h > H_CEIL:
        return False, h, None, f"熵 {h:.2f} bit/字节 > {H_CEIL}，近似随机数据"
    r = sample_compress_ratio(data)
    if r <= RATIO_THRESHOLD:
        return True, h, r, f"熵 {h:.2f} 且采样压缩比 {r:.2f}，收益足够"
    return False, h, r, f"熵 {h:.2f} 但采样压缩比 {r:.2f}，收益不足"


# ============================================================
# 数据生成（自包含，6 种类型）
# ============================================================

def gen_zero(rng):
    return bytes(BLOCK_SIZE)


def gen_text(rng):
    s = (b"The quick brown fox jumps over the lazy dog. "
         b"Pack my box with five dozen liquor jugs.\n")
    return (s * 60)[:BLOCK_SIZE]


def gen_log(rng):
    mods = ['storage', 'compression', 'dedup', 'snapshot']
    ops = ['read', 'write', 'flush', 'trim']
    lines = []
    for _ in range(48):
        lines.append(f'{{"ts":"2026-08-12 10:00:{rng.randrange(60):02d}.'
                     f'{rng.randrange(1000):03d}","mod":"{rng.choice(mods)}",'
                     f'"op":"{rng.choice(ops)}","blk":{rng.randrange(2560)}}}')
    return ("\n".join(lines) + "\n").encode()[:BLOCK_SIZE]


def gen_struct(rng):
    return struct.pack('>Q', (rng.randrange(4) << 40)) * 512


def gen_random(rng):
    return rng.randbytes(BLOCK_SIZE)


def gen_precomp(rng):
    return zlib.compress(rng.randbytes(BLOCK_SIZE))


TYPES = [
    ('全零块', gen_zero),
    ('重复文本', gen_text),
    ('JSON 日志', gen_log),
    ('二进制记录', gen_struct),
    ('随机数据', gen_random),
    ('已压缩数据', gen_precomp),
]

# 各类的理想决策（用于评估准确率）
GROUND_TRUTH = {
    '全零块': True, '重复文本': True, 'JSON 日志': True,
    '二进制记录': True, '随机数据': False, '已压缩数据': False,
}


def run_demo(verbose: bool = True) -> tuple[list, int, int]:
    """对 6 类 × 24 块跑两级压缩决策；verbose=False 时静默。

    返回 (results, agree, total)：results 为 [(类型, 决策, 熵, 采样比)]
    列表，agree/total 为与 GROUND_TRUTH 一致的命中数与总块数，
    viz.py 复用同一组结果出图。
    """
    def say(msg):
        if verbose:
            print(msg)

    say("=" * 60)
    say("Compressibility Detection -- Demo Mode")
    say(f"  Sample size: {SAMPLE_SIZE}B | entropy ceil: {H_CEIL} "
        f"| ratio threshold: {RATIO_THRESHOLD}\n")

    results = []    # (type, decision, entropy, ratio)
    agree = total = 0
    rng = random.Random(2026)

    for tname, gen in TYPES:
        for _ in range(24):
            block = gen(rng)
            dec, h, r, reason = compressibility_detect(block)
            results.append((tname, dec, h, r))
            total += 1
            agree += (dec == GROUND_TRUTH[tname])

    say(f"  决策准确率：{agree}/{total} = {agree / total:.1%}\n")
    say(f"  {'类型':<10} {'平均熵(bits)':>12} {'平均采样比':>10} {'压缩决策':>8}")
    agg = {}
    for tname, dec, h, r in results:
        agg.setdefault(tname, []).append((dec, h, r))
    for tname, items in agg.items():
        avg_h = sum(x[1] for x in items) / len(items)
        ratios = [x[2] for x in items if x[2] is not None]
        avg_r = (sum(ratios) / len(ratios)) if ratios else float('nan')
        n_yes = sum(1 for x in items if x[0])
        r_str = f"{avg_r:.3f}" if ratios else "--  "
        say(f"  {tname:<8} {avg_h:>12.2f} {r_str:>10} "
            f"{'YES' if n_yes > len(items) // 2 else 'NO':>8} ({n_yes}/24)")

    return results, agree, total


if __name__ == "__main__":
    run_demo()
