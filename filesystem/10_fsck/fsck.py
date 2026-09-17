"""10_fsck —— 文件系统一致性检查：fsck 的五项对账

教学目标：崩溃（实验 03 的 WAL 之前的世界）会留下三类账实不符：
  E1 inode 引用计数错：nlink 字段 != 实际指向它的目录项数
  E2 数据块双重引用：两个 inode 的块表里有同一个块号
  E3 孤儿 inode：块在用，却没有任何目录项指向它
fsck 的全部工作就是三张表互相对账：目录项表、inode 表、块表。

运行：python fsck.py
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

random.seed(42)


@dataclass
class FsState:
    """三张账本：目录项 / inode / 块"""
    dentries: dict[str, int] = field(default_factory=dict)   # 路径 -> inode 号
    inodes: dict[int, dict] = field(default_factory=dict)    # 号 -> {nlink, blocks}
    blocks: set[int] = field(default_factory=set)            # 已分配块号


def build_dirty_fs() -> FsState:
    """构造一个带三类错误的文件系统（模拟崩溃后的现场）"""
    fs = FsState()
    # 健康文件
    fs.inodes[1] = {"nlink": 1, "blocks": {10, 11}}
    fs.dentries["/docs"] = 1
    fs.inodes[2] = {"nlink": 2, "blocks": {12}}
    fs.dentries["/a.txt"] = 2
    fs.dentries["/a-link.txt"] = 2
    fs.blocks |= {10, 11, 12}
    # E1: nlink 字段说 1，实际两个目录项指着
    fs.inodes[3] = {"nlink": 1, "blocks": {13}}
    fs.dentries["/dup1.txt"] = 3
    fs.dentries["/dup2.txt"] = 3
    fs.blocks.add(13)
    # E2: 块 14 被 inode 4 和 5 同时引用
    fs.inodes[4] = {"nlink": 1, "blocks": {14}}
    fs.inodes[5] = {"nlink": 1, "blocks": {14, 15}}
    fs.dentries["/f4"] = 4
    fs.dentries["/f5"] = 5
    fs.blocks |= {14, 15}
    # E3: 孤儿 inode 6（崩溃丢失目录项）
    fs.inodes[6] = {"nlink": 0, "blocks": {16}}
    fs.blocks.add(16)
    return fs


def fsck(fs: FsState, fix: bool = False) -> list[str]:
    """三项对账；fix=True 时执行修复，返回发现/修复报告"""
    report: list[str] = []

    # ---- Pass 1: inode 引用计数 vs 目录项实数 ----
    ref_count: dict[int, int] = {}
    for ino in fs.dentries.values():
        ref_count[ino] = ref_count.get(ino, 0) + 1
    for ino, meta in fs.inodes.items():
        actual = ref_count.get(ino, 0)
        if meta["nlink"] != actual:
            report.append(f"E1 inode#{ino}: nlink字段={meta['nlink']} "
                          f"实际引用={actual}"
                          + (f" -> 已修正" if fix else ""))
            if fix:
                meta["nlink"] = actual

    # ---- Pass 2: 数据块双重引用 ----
    owner: dict[int, int] = {}
    for ino, meta in sorted(fs.inodes.items()):
        for blk in sorted(meta["blocks"]):
            if blk in owner:
                report.append(f"E2 块#{blk}: 同时属于 inode#{owner[blk]} "
                              f"和 inode#{ino}"
                              + (" -> 副本一致，inode#较者改为复制块" if fix else ""))
                if fix:
                    new_blk = max(fs.blocks) + 1
                    meta["blocks"].discard(blk)
                    meta["blocks"].add(new_blk)
                    fs.blocks.add(new_blk)      # 真实 fsck 会复制或清引用
            else:
                owner[blk] = ino

    # ---- Pass 3: 孤儿 inode（无目录项引用）----
    for ino, meta in sorted(fs.inodes.items()):
        if ref_count.get(ino, 0) == 0 and ino not in fs.dentries.values():
            blocks = ",".join(map(str, sorted(meta["blocks"])))
            if fix:
                name = f"/lost+found/ino{ino}"
                fs.dentries[name] = ino
                meta["nlink"] = 1
            report.append(f"E3 孤儿 inode#{ino}（块 {blocks}，内容可能完好）"
                          + f" -> 已挂到 {name}" if fix else
                          f"E3 孤儿 inode#{ino}（块 {blocks}，内容可能完好）")

    # ---- Pass 4: 块表 vs inode 块引用的差集 ----
    referenced = set()
    for meta in fs.inodes.values():
        referenced |= meta["blocks"]
    lost = fs.blocks - referenced
    if lost:
        report.append(f"E4 已分配但无人引用的块: {sorted(lost)}"
                      + (" -> 已回收" if fix else ""))
        if fix:
            fs.blocks -= lost
    return report


def healthy(fs: FsState) -> bool:
    """修复后的不变量：三张账本两两一致"""
    ref_count: dict[int, int] = {}
    for ino in fs.dentries.values():
        ref_count[ino] = ref_count.get(ino, 0) + 1
    for ino, meta in fs.inodes.items():
        if meta["nlink"] != ref_count.get(ino, 0):
            return False
    owner: dict[int, int] = {}
    for ino, meta in fs.inodes.items():
        for blk in meta["blocks"]:
            if blk in owner:
                return False
            owner[blk] = ino
    referenced = set()
    for meta in fs.inodes.values():
        referenced |= meta["blocks"]
    return referenced == fs.blocks


def demo():
    print("=" * 56)
    print("[scan] 只读检查（fsck -n 语义）")
    for line in fsck(build_dirty_fs(), fix=False):
        print("  " + line)
    fs = build_dirty_fs()
    print("\n[fix] 修复模式（fsck -y 语义）")
    for line in fsck(fs, fix=True):
        print("  " + line)
    print(f"\n[verify] 修复后三账本一致: {healthy(fs)}")


if __name__ == "__main__":
    demo()
