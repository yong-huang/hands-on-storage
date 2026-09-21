"""
压缩块打包 — Compressed Block Packing

项目 8：压缩后的数据块往往远小于物理块（4KB 文本压完 ~300B），
单独存会浪费大量元数据与空间。Packer 把多个压缩块凑进一个物理卷
（extent），用虚拟索引 (logical_id → 卷号/偏移/长度) 定位。

用法: python3 packing.py   # 220 个混合块打包 + 解包验证，打印统计报告
"""

import random
import zlib

BLOCK_SIZE = 4096
PHYSICAL_SIZE = 32 * 1024   # 物理卷大小 32KB
SLOT_META = 8               # 每个槽位索引占 8B：blk_id(2)+offset(4)+len(2)


class Packer:
    """把压缩块顺序打包进固定大小物理卷，不满卷不封存。"""

    def __init__(self, physical_size=PHYSICAL_SIZE):
        self.physical_size = physical_size
        self.containers = []      # [{'data': bytearray, 'slots': [(id,off,sz)]}]
        self.index = {}           # blk_id -> (container_idx, offset, size)
        self._data = None         # 当前卷的负载
        self._slots = None        # 当前卷的槽位
        self._used = 0

    def add_block(self, blk_id, raw):
        data = zlib.compress(raw, level=6)
        if len(data) > self.physical_size:
            raise ValueError(f"压缩后 {len(data)}B 超过物理卷大小")
        if self._data is None or self._used + len(data) > self.physical_size:
            self._close()                      # 装不下 → 封存当前卷
            self._data = bytearray()
            self._slots = []
            self._used = 0
        self.index[blk_id] = (len(self.containers), self._used, len(data))
        self._slots.append((blk_id, self._used, len(data)))
        self._data += data
        self._used += len(data)

    def _close(self):
        if self._data is not None:
            self.containers.append({'data': bytes(self._data), 'slots': self._slots})

    def finalize(self):
        self._close()
        return self.containers

    def unpack(self, blk_id):
        """按索引取回原始数据（验证用）。"""
        cidx, off, sz = self.index[blk_id]
        return zlib.decompress(self.containers[cidx]['data'][off:off + sz])

    @property
    def slot_cost(self):
        return sum(len(c['slots']) for c in self.containers) * SLOT_META


# ============================================================
# 数据生成：3 种可压缩度，模拟真实混合负载
# ============================================================

def make_block(i):
    rng = random.Random(1000 + i)
    if i % 5 < 3:                       # 60% 高可压缩文本
        s = (b"The quick brown fox jumps over the lazy dog. "
             b"Pack my box with five dozen liquor jugs.\n") * 50
        return (s * 4)[:BLOCK_SIZE]
    if i % 5 == 3:                      # 20% 中等 JSON 日志
        mods = ['storage', 'dedup', 'snapshot']
        lines = [f'{{"ts":20260812{i:04d},"mod":"{rng.choice(mods)}",'
                 f'"op":"write","blk":{rng.randrange(2560)}}}' for _ in range(60)]
        return ("\n".join(lines) + "\n").encode()[:BLOCK_SIZE]
    return rng.randbytes(BLOCK_SIZE)    # 20% 随机（不可压缩）


def run_demo(verbose: bool = True) -> Packer:
    """演示剧本：220 个混合块 → 压缩打包 → 解包验证 → 统计。

    返回封存完毕的 Packer（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    say("=" * 60)
    say("Compressed Block Packing -- Demo Mode")
    say(f"  Physical volume: {PHYSICAL_SIZE // 1024}KB | block: {BLOCK_SIZE // 1024}KB\n")

    n_blocks = 220
    packer = Packer()
    raw_total = 0
    for i in range(n_blocks):
        raw = make_block(i)
        packer.add_block(i, raw)
        raw_total += len(raw)
    containers = packer.finalize()

    errors = sum(1 for i in range(n_blocks)
                 if packer.unpack(i) != make_block(i))

    payload_total = sum(len(c['data']) for c in containers)
    used_phys = len(containers) * PHYSICAL_SIZE
    free_total = used_phys - payload_total
    ratio = raw_total / payload_total

    say(f"  逻辑块：{n_blocks} × 4KB = {raw_total / 1024:.0f}KB 原始数据")
    say(f"  打包后负载：{payload_total / 1024:.0f}KB（压缩率 {ratio:.2f}x）")
    say(f"  物理卷数：{len(containers)} 个（每个 {PHYSICAL_SIZE // 1024}KB，"
        f"共 {used_phys / 1024:.0f}KB）")
    say(f"  末尾卷浪费：{free_total / 1024:.0f}KB "
        f"({free_total / used_phys * 100:.0f}%)")
    say(f"  索引开销：{packer.slot_cost}B（{SLOT_META}B/槽 × "
        f"{n_blocks}槽）")
    say(f"  空间节省：{1 - payload_total / raw_total:.1%}")
    say(f"  解包验证错误：{errors}")

    return packer


if __name__ == "__main__":
    run_demo()
