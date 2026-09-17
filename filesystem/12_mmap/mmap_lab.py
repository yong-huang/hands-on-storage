"""12_mmap_lab —— mmap 内存映射文件：把文件"变成"内存

教学目标：read/write 是"搬运"数据（内核态与用户态之间拷贝），mmap 是
"共用"数据——把文件直接映射进进程地址空间，指针一动就是文件内容。
本实验用标准库 mmap 回答三个问题：
  1. 改内存 == 改文件？（flush 语义与 page cache 的关系）
  2. mmap 读与 read() 读，性能差在哪、为什么？
  3. 随机访问大文件时，mmap 的优势从哪来？

诚实边界：本实验在 macOS 上运行，测量含页缓存效应；文档说明的 F_FULLFSYNC
级别持久性不在本实验讨论范围（对照 mini-store 系列 01）。

运行：python mmap_lab.py
"""
from __future__ import annotations

import mmap
import os
import random
import tempfile
import time

random.seed(42)
SIZE = 8 * 1024 * 1024          # 8MB 的实验文件
BLOCK = 4096


def make_temp_file() -> str:
    """生成 8MB 伪随机内容文件（确定性种子）"""
    fd, path = tempfile.mkstemp(prefix="mmap_lab_", suffix=".bin")
    with os.fdopen(fd, "wb") as f:
        f.write(bytes(random.randrange(256) for _ in range(4096)) * (SIZE // 4096))
    return path


def demo_mutability(path: str) -> None:
    """问题 1：改内存就是改文件（共享同一份页缓存）"""
    with open(path, "r+b") as f:
        with mmap.mmap(f.fileno(), 0) as mm:
            assert mm[:5] == mm[0:5]
            mm[0:5] = b"HELLO"                      # "写内存"
            mm.flush()                               # 建议内核回写脏页
        f.seek(0)
        head = f.read(5)                             # 另一个通道读文件
    assert head == b"HELLO"
    print(f"[1] 改内存 == 改文件: mmap 写入 {head!r}，read 通道读到同样内容")


def demo_read_perf(path: str) -> tuple[float, float]:
    """问题 2：顺序读两者接近；差距在随机访问"""
    data = open(path, "rb").read()
    offsets = random.sample(range(0, SIZE - BLOCK, BLOCK), 500)  # 三方共用同一组偏移

    t0 = time.perf_counter()
    acc = 0
    for off in offsets:
        acc += data[off]                             # 已整体读入内存的基线
    t_memcpy = time.perf_counter() - t0

    t0 = time.perf_counter()
    with open(path, "rb") as f:
        acc2 = 0
        for off in offsets:
            f.seek(off)
            acc2 += f.read(BLOCK)[0]                 # 每次 seek+read：两个系统调用
    t_rw = time.perf_counter() - t0

    t0 = time.perf_counter()
    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            acc3 = 0
            for off in offsets:
                acc3 += mm[off]                      # 指针访问：零系统调用
    t_mmap = time.perf_counter() - t0
    assert acc == acc2 == acc3
    print(f"[2] 500 次随机 4KB 访问: seek+read {t_rw*1000:6.2f}ms | "
          f"mmap {t_mmap*1000:6.2f}ms | 纯内存切片 {t_memcpy*1000:6.2f}ms")
    print(f"    seek+read 每次两个系统调用；mmap 只有缺页，无系统调用")
    return t_rw, t_mmap


def demo_zero_copy_scan(path: str) -> float:
    """问题 3：全文件检索，mmap 免拷贝直接在页缓存上跑"""
    t0 = time.perf_counter()
    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            hits = mm.find(b"\xde\xad\xbe\xef")
    t_mmap = time.perf_counter() - t0

    t0 = time.perf_counter()
    with open(path, "rb") as f:
        data = f.read()                              # 先整体拷一份 8MB
        hits2 = data.find(b"\xde\xad\xbe\xef")
    t_copy = time.perf_counter() - t0
    assert hits == hits2
    print(f"[3] 8MB 全文查找: read-all {t_copy*1000:6.2f}ms（含 8MB 拷贝）| "
          f"mmap {t_mmap*1000:6.2f}ms（零拷贝）")
    return t_mmap


def demo():
    path = make_temp_file()
    try:
        print("=" * 56)
        demo_mutability(path)
        demo_read_perf(path)
        demo_zero_copy_scan(path)
        print("[OK] 三问全部验证（性能数字看量级与比例，机器不同数值不同）")
    finally:
        os.unlink(path)


if __name__ == "__main__":
    demo()
