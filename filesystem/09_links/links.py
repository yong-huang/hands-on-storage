"""09_links —— 硬链接与符号链接：引用计数、悬空、跨文件系统

教学目标：实验 01 建立 Dentry/Inode 模型时碰过链接；本实验把链接当主角，
钉死三个工程事实：
  1. 硬链接 = 同一 inode 的引用计数 +1，删除是"卸名"不是"删除"
  2. 符号链接 = 独立 inode 存路径字符串，目标删除后悬空（dangling）
  3. 硬链接不能跨文件系统、不能指目录；软链两者皆可

运行：python links.py
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Inode:
    fsid: str                      # 所属文件系统（跨文件系统判定的依据）
    kind: str                      # 'file' | 'dir' | 'symlink'
    data: str = ""                 # 文件内容 / 软链的目标路径
    nlink: int = 1                 # 硬链接计数

    @property
    def tag(self) -> str:
        return f"#{id(self) % 1000:03d}({self.fsid})"


class FS:
    """一个极简文件系统：名字 -> inode 的平面命名空间"""

    def __init__(self, name: str):
        self.name = name
        self.names: dict[str, Inode] = {}

    def touch(self, path: str, data: str = "") -> Inode:
        ino = Inode(self.name, "file", data)
        self.names[path] = ino
        return ino

    def mkdir(self, path: str) -> Inode:
        ino = Inode(self.name, "dir", "<dir>")
        self.names[path] = ino
        return ino

    def link(self, target: str, new: str) -> Inode:
        """硬链接：同一文件系统内，给 inode 再挂一个名字"""
        ino = self.names.get(target)
        if ino is None:
            raise FileNotFoundError(target)
        if ino.kind == "dir":
            raise IsADirectoryError(f"hardlink to dir forbidden: {target}")
        if ino.fsid != self.name:
            raise OSError(f"EXDEV: cross-fs hardlink: {target}")
        self.names[new] = ino
        ino.nlink += 1
        return ino

    def symlink(self, target_path: str, new: str) -> Inode:
        """符号链接：全新 inode，内容是路径字符串——跨 fs 也照存"""
        ino = Inode(self.name, "symlink", data=target_path)
        self.names[new] = ino
        return ino

    def unlink(self, path: str) -> None:
        """删除 = 卸名：nlink-1；到 0 才真正释放"""
        ino = self.names.pop(path)
        ino.nlink -= 1

    def resolve(self, path: str, _depth: int = 0) -> Inode | None:
        """解析路径：遇到 symlink 就取出路径串，重定向再走一遍"""
        if _depth > 8:
            raise OSError("ELOOP: too many symlink levels")
        ino = self.names.get(path)
        if ino is None or ino.kind != "symlink":
            return ino
        target = ino.data
        if target.startswith("/"):
            return self.resolve(target, _depth + 1)        # 绝对路径重定向
        base = path.rsplit("/", 1)[0]
        return self.resolve(f"{base}/{target}".replace("//", "/"),
                            _depth + 1)                    # 相对路径重定向

    def is_dangling(self, path: str) -> bool:
        ino = self.names.get(path)
        return ino is not None and ino.kind == "symlink" \
            and self.resolve(path) is None


def demo():
    root = FS("rootfs")
    print("=" * 56)

    # 1) 硬链接：引用计数
    f = root.touch("/a.txt", "payload")
    h = root.link("/a.txt", "/b.txt")
    assert f is h
    print(f"[1] 硬链接后 nlink=2: {f.tag} -> {root.names['/a.txt'].nlink}")
    root.unlink("/a.txt")
    print(f"    unlink /a.txt 后 nlink=1，/b.txt 仍可读:"
          f" {root.resolve('/b.txt').data!r}")
    print(f"    (数据还活着，因为 inode 的 nlink 没到 0)")

    # 2) 软链与悬空
    s = root.symlink("/b.txt", "/alias.txt")
    print(f"[2] 符号链接 {s.tag} 内容={s.data!r}（独立 inode，nlink={s.nlink}）")
    root.unlink("/b.txt")                    # 数据此时 nlink 0，真释放
    print(f"    删除目标 /b.txt 后：alias.txt 悬空? "
          f"{root.is_dangling('/alias.txt')}")

    # 3) 软链指向目录合法 + ELOOP 防环
    d = root.mkdir("/dir")
    root.symlink("/dir", "/dir-link")
    root.symlink("/loop-b", "/loop-a")
    root.symlink("/loop-a", "/loop-b")
    print(f"[3] 软链指目录 OK: /dir-link 解析 -> {root.resolve('/dir-link').kind}")
    try:
        root.resolve("/loop-a")
    except OSError as e:
        print(f"    软链自环: resolve(/loop-a) -> {e}")

    # 4) 硬链接的两大禁手
    usb = FS("usbfat")
    u = usb.touch("/disk.img", "USB-DATA")
    try:
        root.link("/disk.img", "/from-usb")
    except OSError as e:
        print(f"[4] 跨文件系统硬链接 -> {e}")
    try:
        root.link("/dir", "/dir-hard")
    except IsADirectoryError:
        print(f"    目录硬链接 -> IsADirectoryError（会造出环，Unix 禁止）")
    _ = u
    print("[OK] 四组事实全部按 Unix 语义发生")


if __name__ == "__main__":
    demo()
