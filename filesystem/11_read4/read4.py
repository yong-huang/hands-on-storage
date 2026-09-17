"""11_read4 —— Buffered I/O：read4 问题家族与跨调用 buffer

教学目标：底层 I/O 接口一次只给 4 字节（read4），怎么在上面实现"精确读 n
字节"？两版答案：
  v1 read_n(buf, n)   单次调用：贪心循环 read4，末次截断
  v2 Read4Buffer      可多次调用：内部 buffer 记住多读的尾巴，跨调用续读
外加 PeekingIterator：在"只能向前"的流上实现偷看一步。

这正是 os.read(2) / socket.recv() 的 partial read 世界：
返回值 <= 请求值是常态，buffer 管理是应用层的责任。

运行：python read4.py
"""
from __future__ import annotations

CHUNK = 4


def read4(file: bytes, pos: int, buf: list[str]) -> int:
    """底层接口：从 file[pos:] 最多读 4 字节进 buf，返回实际读取数"""
    chunk = file[pos:pos + CHUNK]
    buf.extend(chunk.decode("latin-1"))
    return len(chunk)


def read_n(file: bytes, pos: int, n: int) -> tuple[str, int]:
    """v1 单次调用：贪心读满 n 或 EOF；返回 (文本, 新 pos)"""
    out: list[str] = []
    buf: list[str] = []
    total = 0
    while total < n:
        got = read4(file, pos, buf)
        if got == 0:
            break                                   # EOF
        pos += got
        take = min(got, n - total)                  # 末次截断
        out.extend(buf[:take])
        total += take
        buf.clear()
    return "".join(out), pos


class Read4Buffer:
    """v2 跨调用版：内部 buffer 保存 read4 多读的尾巴"""

    def __init__(self, file: bytes):
        self.file = file
        self.pos = 0
        self.buf4: list[str] = []                   # 内部残留（0..3 字节）

    def read(self, n: int) -> str:
        out: list[str] = []
        # 1) 先吃内部残留
        take = min(len(self.buf4), n)
        out.extend(self.buf4[:take])
        del self.buf4[:take]
        n -= take
        # 2) 再整块取新数据
        while n > 0:
            got = read4(self.file, self.pos, self.buf4)
            if got == 0:
                break
            self.pos += got
            take = min(got, n)
            out.extend(self.buf4[:take])
            del self.buf4[:take]
            n -= take
        return "".join(out)


class PeekingIterator:
    """在只向前的迭代器上实现 peek：缓存下一个元素"""

    def __init__(self, it):
        self._it = iter(it)
        self._next = next(self._it, None)
        self._has = self._next is not None

    def peek(self):
        if not self._has:
            raise StopIteration
        return self._next

    def next(self):
        if not self._has:
            raise StopIteration
        val = self._next
        self._next = next(self._it, None)
        self._has = self._next is not None
        return val

    def has_next(self) -> bool:
        return self._has


def demo():
    file = b"ABCDEFGH"
    print("=" * 56)
    print(f"底层流: {file!r}（read4 每次最多 4 字节）")

    # v1：各种 n 的单次调用
    for n in (0, 3, 5, 8, 99):
        text, _ = read_n(file, 0, n)
        print(f"[v1] read_n(n={n:>2}) -> {text!r}")

    # v2：跨调用，注意 5 字节请求留下的内部残留
    r = Read4Buffer(file)
    a = r.read(5)
    b = r.read(5)
    print(f"[v2] 两次 read(5): {a!r} + {b!r} "
          f"（内部 buffer 缓冲 read4 多读的尾巴）")
    print("[v2] 残留检查: 第三次 read 返回", repr(r.read(5)))

    # peeking
    it = PeekingIterator([1, 2, 3])
    seq = []
    while it.has_next():
        seq.append(it.peek())       # 偷看
        seq.append(it.next())       # 消费
    print(f"[pk] peek+next 序列: {seq}（peek 不消耗元素）")


if __name__ == "__main__":
    demo()
