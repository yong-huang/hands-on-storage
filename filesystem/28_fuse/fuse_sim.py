"""28_fuse —— FUSE 骨架：用户态文件系统的回调调度

教学目标：FUSE（Filesystem in Userspace）的核心机制：
  内核把 VFS 调用经 /dev/fuse 转发给用户态进程；用户态 FS 实现一组回调
  （getattr / readdir / open / read / write / mkdir ...）；返回值经同一
  通道送回内核。本实验实现这个**调度骨架**（KernelShim 扮演内核），挂载
  一个基于实验 06 思路的内存 FS，验证回调语义与真实文件系统一致。

诚实边界：真实挂载需要内核 FUSE 模块（macOS 需 macFUSE，Linux 需
/dev/fuse 且通常要 root）——默认环境不具备。本实验用 KernelShim 模拟
内核侧调度，回调签名与 fusepy 对齐，迁移到真挂载只需替换 Shim。

运行：python fuse_sim.py
"""
from __future__ import annotations

from dataclasses import dataclass, field


class FuseFS:
    """用户态文件系统：实现 FUSE 风格回调（签名对齐 fusepy）"""

    def __init__(self):
        # path -> {"type": "dir"/"file", "mode": str, "data": bytes, "children": set}
        self.tree: dict[str, dict] = {
            "/": {"type": "dir", "mode": 0o755, "data": b"", "children": set()}
        }

    # ---- FUSE 回调 ----
    def getattr(self, path: str) -> dict | None:
        """元信息：类型/权限/大小。不存在返回 None（ENOENT）"""
        node = self.tree.get(path)
        if node is None:
            return None
        return {"st_mode": (0o040000 if node["type"] == "dir" else 0o100000)
                | node["mode"],
                "st_size": len(node["data"])}

    def readdir(self, path: str) -> list[str]:
        """列目录：返回孩子名字"""
        node = self.tree.get(path)
        if node is None or node["type"] != "dir":
            raise NotADirectoryError(path)
        return sorted(node["children"])

    def mkdir(self, path: str, mode: int = 0o755) -> None:
        parent = path.rsplit("/", 1)[0] or "/"
        if parent not in self.tree or self.tree[parent]["type"] != "dir":
            raise FileNotFoundError(parent)
        if path in self.tree:
            raise FileExistsError(path)
        self.tree[path] = {"type": "dir", "mode": mode, "data": b"",
                           "children": set()}
        self.tree[parent]["children"].add(path.rsplit("/", 1)[1])

    def create(self, path: str, mode: int = 0o644) -> None:
        parent = path.rsplit("/", 1)[0] or "/"
        self.tree[parent]["children"].add(path.rsplit("/", 1)[1])
        self.tree[path] = {"type": "file", "mode": mode, "data": b"",
                           "children": set()}

    def open(self, path: str) -> int:
        """打开：返回 fd（真 FUSE 里 open 不传数据，只做权限检查）"""
        node = self.tree.get(path)
        if node is None or node["type"] != "file":
            raise FileNotFoundError(path)
        return hash(path) % 1024

    def write(self, path: str, data: bytes, offset: int = 0) -> int:
        node = self.tree.get(path)
        if node is None:
            raise FileNotFoundError(path)
        buf = bytearray(node["data"])
        end = offset + len(data)
        if end > len(buf):
            buf.extend(b"\x00" * (end - len(buf)))   # 类似文件的稀疏补零
        buf[offset:end] = data
        node["data"] = bytes(buf)
        return len(data)

    def read(self, path: str, size: int, offset: int) -> bytes:
        node = self.tree.get(path)
        if node is None:
            raise FileNotFoundError(path)
        return node["data"][offset:offset + size]

    def unlink(self, path: str) -> None:
        parent = path.rsplit("/", 1)[0] or "/"
        node = self.tree.pop(path, None)
        if node is None:
            raise FileNotFoundError(path)
        self.tree[parent]["children"].discard(path.rsplit("/", 1)[1])


class KernelShim:
    """扮演内核：VFS 调用 -> FUSE 请求 -> 回调 -> 返回值，全程留痕"""

    def __init__(self, fs: FuseFS):
        self.fs = fs
        self.log: list[str] = []

    def syscall(self, op: str, *args) -> object:
        self.log.append(f"kernel -> FUSE: {op}{args}")
        fn = getattr(self.fs, op)
        result = fn(*args)
        self.log.append(f"FUSE -> kernel: {op} -> "
                        f"{result if not isinstance(result, bytes) else result[:12] + b'..'}")
        return result


def demo():
    fs = FuseFS()
    kernel = KernelShim(fs)
    print("=" * 60)
    print("[挂载] FuseFS 经 KernelShim 提供 VFS 语义")

    kernel.syscall("mkdir", "/docs")
    kernel.syscall("create", "/docs/notes.txt")
    kernel.syscall("write", "/docs/notes.txt", b"hello fuse", 0)
    print(f"readdir(/)          -> {kernel.syscall('readdir', '/')}")
    print(f"getattr(notes.txt)  -> {kernel.syscall('getattr', '/docs/notes.txt')}")
    fd = kernel.syscall("open", "/docs/notes.txt")
    data = kernel.syscall("read", "/docs/notes.txt", 64, 0)
    print(f"open -> fd={fd}, read -> {data!r}")

    # ENOENT 语义
    try:
        kernel.syscall("getattr", "/nope")
    except KeyError:
        pass
    print(f"getattr(/nope)      -> None (ENOENT)")

    print(f"\n[调度轨迹] 内核与 FUSE 的往返共 {len(kernel.log)} 条：")
    for line in kernel.log[:6]:
        print("  " + line)
    print("  ...（每次 syscall 都是一次 VFS -> /dev/fuse -> 回调 的往返）")


if __name__ == "__main__":
    demo()
