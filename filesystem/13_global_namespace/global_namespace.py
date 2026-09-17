"""13_global_namespace —— 分布式命名空间：把多个后端挂成一棵全局树

教学目标：Alluxio / HDFS / S3FS 的共同起点是一棵"统一命名空间"：
用户面对唯一的 / 目录树，背后可能是本地盘、对象存储、另一个集群。
挂载（mount）把"路径前缀"映射到"后端存储"，解析时按最长前缀路由。

运行：python global_namespace.py
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Backend:
    """底层存储：一个键值命名空间（用 dict 模拟）"""
    name: str
    kind: str                      # local / s3 / hdfs
    objects: set[str] = field(default_factory=set)

    def put(self, key: str) -> None:
        self.objects.add(key)

    def has(self, key: str) -> bool:
        return key in self.objects

    def list(self, prefix: str) -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))


class GlobalNamespace:
    """全局命名空间：挂载表（前缀 -> 后端）+ 最长前缀路由"""

    def __init__(self):
        self.mounts: list[tuple[str, Backend]] = []   # 保持插入序，匹配取最长

    def mount(self, prefix: str, backend: Backend) -> None:
        if not prefix.startswith("/"):
            raise ValueError("mount point must be absolute")
        if any(self._prefix_of(p) == prefix for p, _ in self.mounts):
            raise ValueError(f"mount conflict at {prefix}")
        self.mounts.append((prefix, backend))
        self.mounts.sort(key=lambda m: -len(m[0]))    # 长前缀优先

    def umount(self, prefix: str) -> None:
        self.mounts = [(p, b) for p, b in self.mounts if p != prefix]

    def _prefix_of(self, p: str) -> str:
        return p

    def _route(self, path: str) -> tuple[Backend, str]:
        """最长前缀路由：/s3/a/b.txt -> (s3 后端, 'a/b.txt')"""
        for prefix, backend in self.mounts:
            if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
                rel = path[len(prefix):].lstrip("/")
                return backend, rel
        raise KeyError(f"path not under any mount: {path}")

    def ls(self, path: str = "/") -> list[str]:
        """列出目录：直接命中的挂载点也算目录项"""
        if path == "/":
            tops = {p.rstrip("/").split("/")[1] for p, _ in self.mounts
                    if p != "/" and p.count("/") >= 1}
            return sorted(tops)
        backend, rel = self._route(path)
        prefix = "" if path.endswith("/") else rel
        base = f"{prefix}/" if prefix else ""
        names = set()
        for key in backend.list(base):
            rest = key[len(base):]
            if rest:
                names.add(rest.split("/")[0] + ("/" if "/" in rest else ""))
        return sorted(names)

    def exists(self, path: str) -> bool:
        try:
            backend, rel = self._route(path)
        except KeyError:
            return False
        return rel != "" and backend.has(rel)

    def put(self, path: str) -> None:
        backend, rel = self._route(path)
        if rel == "":
            raise ValueError("cannot put onto a mount point")
        backend.put(rel)


def demo():
    ns = GlobalNamespace()
    local = Backend("local-ssd", "local")
    s3 = Backend("bucket-a", "s3")
    hdfs = Backend("warehouse", "hdfs")
    for key in ("data/2026/09/x.parquet", "data/2026/09/y.parquet"):
        s3.put(key)
    for key in ("user/alice/job1.out", "user/bob/job2.out"):
        hdfs.put(key)
    local.put("tmp/scratch-1.txt")

    ns.mount("/", local)          # 根挂本地（默认后端）
    ns.mount("/s3", s3)
    ns.mount("/warehouse", hdfs)

    print("=" * 56)
    print("挂载表: / -> local-ssd, /s3 -> bucket-a, /warehouse -> warehouse")
    print(f"ls /           -> {ns.ls('/')}")
    print(f"ls /s3         -> {ns.ls('/s3')}")
    print(f"ls /s3/data/2026/09 -> {ns.ls('/s3/data/2026/09')}")
    print(f"ls /warehouse  -> {ns.ls('/warehouse')}")
    ns.put("/warehouse/user/alice/job3.out")     # 写入被路由到 hdfs 后端
    print(f"put 后端验证: warehouse.objects "
          f"= {sorted(hdfs.objects)[-1]}")
    print(f"exists /s3/data/2026/09/x.parquet -> {ns.exists('/s3/data/2026/09/x.parquet')}")

    # 最长前缀：/s3/private 挂到另一个后端时，/s3/a 不受影响
    cold = Backend("glacier", "s3")
    cold.put("cold/file.txt")
    ns.mount("/s3/private", cold)
    b, _ = ns._route("/s3/private/cold/file.txt")
    print(f"最长前缀路由: /s3/private/cold/file.txt -> {b.name}")
    b2, _ = ns._route("/s3/data/2026/09/x.parquet")
    print(f"短前缀回退:   /s3/data/... -> {b2.name}")


if __name__ == "__main__":
    demo()
