"""08_indirect_blocks —— 大文件支持：直接块与多级间接索引

教学目标：inode 里 fixed 大小的指针数组怎么指着任意大的文件？答案是间接块：
一级间接块本身是一个"存指针的数据块"，二级/三级逐层套娃。ext4 的大文件
定位全靠这套多级索引。

模型：BLOCK_SIZE=256B，指针 4B → 每块存 64 个指针。
布局：direct[4] + 一级间接 ×1 + 二级间接 ×1 + 三级间接 ×1
容量：4 + 64 + 64*64 + 64*64*64 个块

运行：python indirect_blocks.py
"""
from __future__ import annotations

BLOCK_SIZE = 256
PTR_SIZE = 4                                  # 每个块号用 4 字节存
PTRS_PER_BLOCK = BLOCK_SIZE // PTR_SIZE       # 64 个指针/间接块

DIRECT_N = 4                                  # 4 个直接指针
MAX_BLOCKS = DIRECT_N \
    + PTRS_PER_BLOCK \
    + PTRS_PER_BLOCK ** 2 \
    + PTRS_PER_BLOCK ** 3                     # 总容量（块）


class Inode:
    """多级索引 inode：direct 数组 + 三个间接指针"""

    def __init__(self):
        self.direct: list[int | None] = [None] * DIRECT_N
        self.l1: int | None = None            # 一级间接块号
        self.l2: int | None = None            # 二级
        self.l3: int | None = None            # 三级
        self.size = 0

    # ---- 定位：逻辑块号 -> 物理块号（教学核心） ----
    def map_block(self, idx: int, disk: dict[int, bytes]) -> int:
        """把第 idx 个逻辑块翻译成物理块号；间接块缺失时按需分配"""
        if idx < DIRECT_N:
            return self._ensure(self.direct, idx, disk)
        idx -= DIRECT_N
        if idx < PTRS_PER_BLOCK:                                   # 一级
            blk = self._ensure_meta(self, "l1", disk)
            return self._ensure_table(blk, idx, disk)
        idx -= PTRS_PER_BLOCK
        per = PTRS_PER_BLOCK
        if idx < per * per:                                        # 二级
            l2 = self._ensure_meta(self, "l2", disk)
            tbl = self._ensure_meta_at(l2, idx // per, disk)
            return self._ensure_table(tbl, idx % per, disk)
        idx -= per * per
        if idx < per ** 3:                                         # 三级
            l3 = self._ensure_meta(self, "l3", disk)
            mid = self._ensure_meta_at(l3, idx // (per * per), disk)
            tbl = self._ensure_meta_at(mid, (idx // per) % per, disk)
            return self._ensure_table(tbl, idx % per, disk)
        raise ValueError("file too large")

    # ---- 元数据/数据块的按需分配助手 ----
    def _ensure(self, arr, i, disk):
        if arr[i] is None:
            arr[i] = self._alloc(disk)
        return arr[i]

    def _ensure_meta(self, obj, attr, disk):
        v = getattr(obj, attr)
        if v is None:
            v = self._alloc_meta(disk)
            setattr(obj, attr, v)
        return v

    def _ensure_meta_at(self, blk, slot, disk):
        tbl = self._table(blk, disk)
        if tbl[slot] is None:
            tbl[slot] = self._alloc_meta(disk)
            disk[blk] = _pack(tbl)
        return tbl[slot]

    def _ensure_table(self, blk, slot, disk):
        tbl = self._table(blk, disk)
        if tbl[slot] is None:
            tbl[slot] = self._alloc_data(disk)
            disk[blk] = _pack(tbl)
        return tbl[slot]

    def _table(self, blk, disk):
        return _unpack(disk[blk])

    def _alloc(self, disk):
        no = self._next(disk)
        disk[no] = bytes(BLOCK_SIZE)
        return no

    def _alloc_meta(self, disk):
        no = self._next(disk)
        disk[no] = _pack([None] * PTRS_PER_BLOCK)   # 元数据块全空指针
        return no

    _alloc_data = _alloc

    @staticmethod
    def _next(disk) -> int:
        global _NEXT
        _NEXT += 1
        return _NEXT


_NEXT = 100


def _pack(tbl) -> bytes:
    out = b"".join(b"\xff\xff\xff\xff" if v is None
                   else int(v).to_bytes(PTR_SIZE, "little") for v in tbl)
    return out


def _unpack(buf: bytes):
    out = []
    for i in range(0, len(buf), PTR_SIZE):
        v = int.from_bytes(buf[i:i + PTR_SIZE], "little")
        out.append(None if v == 0xFFFFFFFF else v)
    return out


def write(inode: Inode, disk: dict, data: bytes) -> int:
    """写 data：逐块定位（需要间接块就现场建），返回写入字节数"""
    n = 0
    while n < len(data):
        idx = (inode.size + n) // BLOCK_SIZE
        phys = inode.map_block(idx, disk)
        off = (inode.size + n) % BLOCK_SIZE
        chunk = data[n:n + BLOCK_SIZE - off]
        disk[phys] = bytes(disk[phys])[:off] + chunk + \
            bytes(disk[phys])[off + len(chunk):]
        n += len(chunk)
    inode.size += n
    return n


def read(inode: Inode, disk: dict, size: int = -1) -> bytes:
    want = inode.size if size < 0 else min(size, inode.size)
    out = b""
    for idx in range((want + BLOCK_SIZE - 1) // BLOCK_SIZE):
        phys = inode.map_block(idx, disk)
        out += disk[phys]
    return out[:want]


def stats(inode: Inode, disk: dict) -> dict:
    """统计占用的元数据块/数据块数——除数据本身的另一门空间账"""
    data_blocks = (inode.size + BLOCK_SIZE - 1) // BLOCK_SIZE
    per = PTRS_PER_BLOCK
    meta = 0
    if inode.l1 is not None:
        meta += 1
    if inode.l2 is not None:
        meta += 1 + sum(1 for v in _unpack(disk[inode.l2]) if v is not None)
    if inode.l3 is not None:
        mid = [v for v in _unpack(disk[inode.l3]) if v is not None]
        meta += 1 + len(mid)
        meta += sum(len([1 for w in _unpack(disk[m]) if w is not None])
                    for m in mid)
    return {"data": data_blocks, "meta": meta,
            "capacity": MAX_BLOCKS * BLOCK_SIZE}


def _data_ids(inode: Inode, disk: dict):
    ids = set(v for v in inode.direct if v is not None)
    per = PTRS_PER_BLOCK
    for attr, depth in (("l1", 1), ("l2", 2), ("l3", 3)):
        root = getattr(inode, attr)
        if root is None:
            continue
        frontier = [root]
        for _ in range(depth):
            nxt = []
            for b in frontier:
                nxt += [v for v in _unpack(disk[b]) if v is not None]
            frontier = nxt
        ids |= set(frontier)
    return ids


def demo():
    disk: dict[int, bytes] = {}
    inode = Inode()
    print(f"模型：{BLOCK_SIZE}B 块 / {PTR_SIZE}B 指针 -> 每间接块 "
          f"{PTRS_PER_BLOCK} 个指针")
    total = MAX_BLOCKS * BLOCK_SIZE
    print(f"容量公式：{DIRECT_N} + {PTRS_PER_BLOCK} + {PTRS_PER_BLOCK**2}"
          f" + {PTRS_PER_BLOCK**3} 块 = {MAX_BLOCKS} 块 = {total:,} B"
          f"（{total/1024/1024:.0f} MB）")

    sizes = [500, 20_000, 500_000, 3_000_000]
    for s in sizes:
        global _NEXT
        _NEXT = 100
        disk.clear()
        node = Inode()
        payload = bytes(i % 251 for i in range(s))
        write(node, disk, payload)
        assert read(node, disk) == payload
        st = stats(node, disk)
        level = ("直接" if s <= DIRECT_N * BLOCK_SIZE else
                 "一级" if s <= (DIRECT_N + PTRS_PER_BLOCK) * BLOCK_SIZE else
                 "二级" if s <= (DIRECT_N + PTRS_PER_BLOCK +
                                 PTRS_PER_BLOCK**2) * BLOCK_SIZE else "三级")
        print(f"写 {s:>9,}B -> 数据块 {st['data']:>3}，元数据块 {st['meta']:>2}"
              f"，最深用到 {level}间接，读回校验一致")
    print("[OK] 四档规模写入读回全部逐字节一致")


if __name__ == "__main__":
    demo()
