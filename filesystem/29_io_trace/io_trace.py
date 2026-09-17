"""29_io_trace —— I/O 操作追踪：audit hook 与操作热力图

教学目标：一个程序的文件 I/O 行为（动了哪些文件、什么操作、多少次）是
性能分析与安全审计的基础数据。本实验用 Python 3.8+ 的 **sys.addaudithook**
——语言级的系统调用观测点——追踪一段演示负载的全部 open/read/write 事件，
聚合成「文件 x 操作」矩阵并输出热力图数据。

诚实边界：strace/fs_usage 追的是真系统调用，macOS 上受 SIP 保护；
audit hook 追的是 Python 层的等价事件（open/os.read/os.write 都会触发），
语义对照、零特权、跨平台。

运行：python io_trace.py
"""
from __future__ import annotations

import os
import random
import sys
import tempfile
from collections import Counter

random.seed(42)


class IOTracer:
    """audit hook 收集器：event=='open' 时记录路径与意图"""

    def __init__(self):
        self.events: Counter = Counter()          # (basename, op) -> count
        self.raw: list[tuple[str, str]] = []
        self._hook = None

    def start(self) -> None:
        def hook(event, args):
            if event == "open":
                path, mode, flags = args
                path = str(path)
                if path.startswith(tempfile.gettempdir()) \
                        or "trace_demo" in path:
                    m = str(mode)
                    op = ("read" if m == "r" else
                          "write" if m == "w" else
                          "append" if m == "a" else f"mode:{m or 'flags'}")
                    base = os.path.basename(path) or "/"
                    self.events[(base, op)] += 1
                    self.raw.append((base, op))
        self._hook = hook
        sys.addaudithook(hook)

    def stop(self) -> None:
        # audit hook 无法移除（设计如此），置空引用即可
        self._hook = None


def demo_workload(tmpdir: str) -> None:
    """演示负载：三个文件，不同读写配比"""
    files = {os.path.join(tmpdir, name): 0
             for name in ("trace_demo_a.log", "trace_demo_b.log",
                          "trace_demo_c.dat")}
    for f in files:
        with open(f, "w") as fh:
            fh.write("seed")
    ops = [("a", "read")] * 5 + [("b", "read")] * 3 + [("b", "write")] * 2 \
        + [("c", "write")] * 4
    random.shuffle(ops)
    for name, kind in ops:
        path = os.path.join(tmpdir, f"trace_demo_{name}"
                            f"{'.dat' if name == 'c' else '.log'}")
        if kind == "read":
            with open(path) as fh:
                fh.read()
        else:
            with open(path, "a") as fh:
                fh.write("+1")


def as_matrix(events: Counter) -> tuple[list[str], list[str], list[list[int]]]:
    """计数器 -> 矩阵（文件 x 操作）"""
    files = sorted({f for f, _ in events})
    ops = sorted({o for _, o in events})
    return files, ops, [[events.get((f, o), 0) for o in ops] for f in files]


def demo():
    print("=" * 60)
    tmpdir = tempfile.mkdtemp(prefix="io_trace_")
    tracer = IOTracer()
    tracer.start()
    demo_workload(tmpdir)

    files, ops, matrix = as_matrix(tracer.events)
    print(f"[捕获] 共 {len(tracer.raw)} 次 open 事件（audit hook 实时观测）")
    print(f"\n{'file':<20} " + "  ".join(f"{o:>5}" for o in ops))
    for f, row in zip(files, matrix):
        print(f"{f:<20} " + "  ".join(f"{v:>5}" for v in row))

    # 热力图数据落盘（viz.py 复用）
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "output", "trace_matrix.txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        fh.write(",".join(files) + "\n" + ",".join(ops) + "\n")
        for row in matrix:
            fh.write(",".join(map(str, row)) + "\n")
    print(f"\n[SAVED] 矩阵数据 -> {out}")
    print("[OK] audit hook = Python 世界的 strace：零特权、跨平台、可编程")


if __name__ == "__main__":
    demo()
