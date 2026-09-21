"""
块设备模拟器 — Block Device Simulator

模拟块设备的本质：固定大小块的线性地址空间。
支持按块读写、块状态追踪（FREE/WRITTEN/DIRTY）、稀疏存储、I/O 统计。

核心概念:
- 块设备: 所有 I/O 以固定大小块为单位（如 4KB）
- 线性地址空间: 块编号 0, 1, 2, ... N-1
- 读/写: read_block(block_id) / write_block(block_id, data)
- 状态追踪: FREE / WRITTEN / DIRTY
- 底层存储: 稀疏字典模拟——只存写过的块，未写入读全零
  （qcow2/VMDK 等虚拟磁盘格式的核心思路）

用法: python3 block_device.py   # 跑一遍演示剧本，打印设备统计报告
"""

import hashlib
import random
from dataclasses import dataclass
from enum import Enum

BLOCK_SIZE = 4096       # 4KB per block (typical HDD/SSD)
DEVICE_SIZE = 10 * 1024 * 1024  # 10MB total
NUM_BLOCKS = DEVICE_SIZE // BLOCK_SIZE  # 2560 blocks


class BlockState(Enum):
    FREE = 0
    WRITTEN = 1
    DIRTY = 2  # modified since last flush


@dataclass
class BlockMeta:
    state: BlockState = BlockState.FREE
    write_count: int = 0
    read_count: int = 0
    checksum: str = ""  # SHA-256 of data


class BlockDevice:
    """Simulate a block device with fixed-size blocks."""

    def __init__(self, num_blocks: int = NUM_BLOCKS,
                 block_size: int = BLOCK_SIZE):
        self.num_blocks = num_blocks
        self.block_size = block_size
        self.total_size = num_blocks * block_size

        # Block metadata
        self.meta: list[BlockMeta] = [BlockMeta() for _ in range(num_blocks)]

        # 真实块设备（SSD/HDD）总是存满数据，但模拟器使用 `dict` 实现稀疏存储——
        # 只保存实际写入过的块，未写入的块读取时返回全零。
        # 这在模拟 10GB+ 设备时节省内存，也是 qcow2、VMDK 等虚拟磁盘格式的核心思路。
        self._storage: dict[int, bytes] = {}

        # I/O log
        self.io_log: list[dict] = []

    def read_block(self, block_id: int) -> bytes:
        """Read a block. Returns zeros for unwritten blocks."""
        if block_id < 0 or block_id >= self.num_blocks:
            raise ValueError(f"Block {block_id} out of range [0, {self.num_blocks})")

        self.meta[block_id].read_count += 1
        data = self._storage.get(block_id, b'\x00' * self.block_size)
        self.io_log.append({
            "op": "read", "block": block_id, "size": self.block_size,
            "hit": block_id in self._storage,
        })
        return data

    def write_block(self, block_id: int, data: bytes) -> None:
        """Write data to a block. Zero-length data handled as zero-fill."""
        if block_id < 0 or block_id >= self.num_blocks:
            raise ValueError(f"Block {block_id} out of range [0, {self.num_blocks})")

        # Pad or truncate to block_size
        if len(data) < self.block_size:
            data = data + b'\x00' * (self.block_size - len(data))
        else:
            data = data[:self.block_size]

        self._storage[block_id] = data
        meta = self.meta[block_id]
        meta.state = BlockState.WRITTEN
        meta.write_count += 1
        meta.checksum = hashlib.sha256(data).hexdigest()[:16]

        self.io_log.append({
            "op": "write", "block": block_id, "size": len(data),
            "checksum": meta.checksum,
        })

    def mark_dirty(self, block_id: int) -> None:
        """Mark a written block as dirty (modified)."""
        if self.meta[block_id].state == BlockState.WRITTEN:
            self.meta[block_id].state = BlockState.DIRTY

    def free_block(self, block_id: int) -> None:
        """Free a block (mark as FREE, remove storage)."""
        if 0 <= block_id < self.num_blocks:
            self.meta[block_id].state = BlockState.FREE
            self._storage.pop(block_id, None)

    def stats(self) -> dict:
        free = sum(1 for m in self.meta if m.state == BlockState.FREE)
        written = sum(1 for m in self.meta if m.state == BlockState.WRITTEN)
        dirty = sum(1 for m in self.meta if m.state == BlockState.DIRTY)
        total_writes = sum(m.write_count for m in self.meta)
        total_reads = sum(m.read_count for m in self.meta)
        used_bytes = (written + dirty) * self.block_size
        return {
            "total_blocks": self.num_blocks,
            "free_blocks": free,
            "written_blocks": written,
            "dirty_blocks": dirty,
            "used_pct": (self.num_blocks - free) / self.num_blocks * 100,
            "used_bytes": used_bytes,
            "total_writes": total_writes,
            "total_reads": total_reads,
        }

    def allocate_block(self) -> int:
        """Find and return the first free block (FIFO)."""
        for i, m in enumerate(self.meta):
            if m.state == BlockState.FREE:
                return i
        raise RuntimeError("No free blocks available")


# ============================================================
# Demo
# ============================================================

def run_demo(verbose: bool = True) -> BlockDevice:
    """演示剧本：顺序写 -> 随机写 -> 读回 -> 脏标记/释放 -> 统计。

    返回演完剧本的设备（viz.py 复用同一状态出图）；verbose=False 时静默。
    """
    def say(msg: str):
        if verbose:
            print(msg)

    dev = BlockDevice(NUM_BLOCKS, BLOCK_SIZE)

    say("=" * 60)
    say("Block Device Simulator -- Demo Mode")
    say(f"  Block size: {BLOCK_SIZE} bytes ({BLOCK_SIZE // 1024}KB)")
    say(f"  Device size: {DEVICE_SIZE // 1024 // 1024}MB ({NUM_BLOCKS} blocks)")
    say("=" * 60)

    # 1) Sequential write pattern
    say("\n--- [1] Sequential Write (blocks 0-9) ---")
    for i in range(10):
        data = f"Sequential data block {i:04d}".encode()
        dev.write_block(i, data)
    say(f"  Stats: {dev.stats()['used_pct']:.1f}% used")

    # 2) Random write pattern
    say("\n--- [2] Random Write (20 blocks, scattered) ---")
    random.seed(42)
    target_blocks = random.sample(range(10, NUM_BLOCKS), 20)
    for bid in target_blocks:
        data = f"Random data block {bid:04d}".encode()
        dev.write_block(bid, data)
    say(f"  Stats: {dev.stats()['used_pct']:.1f}% used")

    # 3) Read back some blocks
    say("\n--- [3] Read Back (blocks 0, 3, 5) ---")
    for bid in [0, 3, 5]:
        data = dev.read_block(bid)
        text = data[:30].rstrip(b'\x00').decode('utf-8', errors='replace')
        hit = "HIT (from storage)" if bid in dev._storage else "MISS (zero-fill)"
        say(f"  Block {bid}: '{text}...' [{hit}]")

    # 4) Mark some dirty, free some
    say("\n--- [4] Mark dirty + Free ---")
    for i in [2, 4, 6]:
        dev.mark_dirty(i)
    dev.free_block(7)
    dev.free_block(8)
    say(f"  Stats: {dev.stats()['used_pct']:.1f}% used, "
        f"{dev.stats()['dirty_blocks']} dirty")

    # 5) Print I/O summary
    say(f"\n--- [5] Device Statistics ---")
    s = dev.stats()
    say(f"  Total blocks: {s['total_blocks']}")
    say(f"  Free:  {s['free_blocks']}")
    say(f"  Written: {s['written_blocks']}")
    say(f"  Dirty: {s['dirty_blocks']}")
    say(f"  Used:  {s['used_pct']:.1f}% ({s['used_bytes'] // 1024}KB)")
    say(f"  I/O:   {s['total_writes']} writes, {s['total_reads']} reads")
    say(f"  Storage file: {len(dev._storage)} non-zero blocks on disk")

    return dev


if __name__ == "__main__":
    run_demo()
