import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.colors import LinearSegmentedColormap
from typing import List, Optional, Dict
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


# 常量定义
BLOCK_SIZE = 256          # 每个数据块 256 字节
TOTAL_BLOCKS = 64         # 总共 64 个数据块
INODE_COUNT = 16          # 最多 16 个 inode
DIRECT_BLOCKS = 8         # 每个 inode 直接块指针数
SUPERBLOCK_BLOCKS = 1     # superblock 占 1 块
INODE_TABLE_BLOCKS = 2    # inode table 占 2 块
INODE_BITMAP_BLOCKS = 1   # inode 位图占 1 块
DATA_BITMAP_BLOCKS = 1    # 数据块位图占 1 块
DATA_START = SUPERBLOCK_BLOCKS + INODE_BITMAP_BLOCKS + DATA_BITMAP_BLOCKS + INODE_TABLE_BLOCKS  # 数据区起始块号


# inode 结构: [type, size, link_count, direct_blocks(8)]
# type: 0=free, 1=file, 2=directory


class Superblock:
    """超级块：记录文件系统的全局元信息"""

    def __init__(self):
        self.magic = 0x4D696E46  # "MinF"
        self.total_blocks = TOTAL_BLOCKS
        self.inode_count = INODE_COUNT
        self.free_blocks = TOTAL_BLOCKS - DATA_START
        self.free_inodes = INODE_COUNT - 1  # 减去根目录占用的一个
        self.data_start = DATA_START
        self.mounted = False

    def info(self) -> str:
        return (f"MinFS Superblock [magic=0x{self.magic:08X}] "
                f"blocks={self.total_blocks} inodes={self.inode_count} "
                f"free_blocks={self.free_blocks} free_inodes={self.free_inodes}")


class Inode:
    """inode：记录一个文件或目录的元信息"""

    def __init__(self, ino: int):
        self.ino = ino
        self.type = 0          # 0=free, 1=file, 2=directory
        self.size = 0          # 文件大小（字节）
        self.link_count = 0    # 硬链接数
        self.direct = [-1] * DIRECT_BLOCKS  # 直接块指针，-1 表示未使用

    def allocate_block(self, block_no: int) -> bool:
        """为 inode 分配一个直接块"""
        for i in range(DIRECT_BLOCKS):
            if self.direct[i] == -1:
                self.direct[i] = block_no
                return True
        return False  # 直接块已满

    def used_blocks(self) -> List[int]:
        """返回已分配的块号列表"""
        return [b for b in self.direct if b != -1]


class MinFS:
    """
    极简文件系统 MinFS

    磁盘布局:
    [Superblock(1)] [Inode Bitmap(1)] [Data Bitmap(1)] [Inode Table(2)] [Data Blocks(59)]

    支持操作: mkfs, ls, mkdir, touch, open/read/write/close, stat
    """

    def __init__(self):
        self.superblock = Superblock()
        self.inodes: List[Inode] = [Inode(i) for i in range(INODE_COUNT)]
        self.data_bitmap = np.zeros(TOTAL_BLOCKS, dtype=np.int8)  # 数据块位图
        self.data_blocks: Dict[int, bytearray] = {}  # block_no -> data
        self.directories: Dict[int, Dict[str, int]] = {}  # ino -> {name: child_ino}
        self.open_files: Dict[str, dict] = {}  # fd -> {inode, offset, mode}
        self._next_fd = 0
        self._op_log: List[str] = []  # 操作日志，用于可视化

    # ---- 格式化 ----

    def mkfs(self):
        """格式化文件系统"""
        self.superblock = Superblock()
        self.superblock.mounted = True
        self.inodes = [Inode(i) for i in range(INODE_COUNT)]
        self.data_bitmap = np.zeros(TOTAL_BLOCKS, dtype=np.int8)

        # 预留元数据块
        for b in range(DATA_START):
            self.data_bitmap[b] = 1

        self.data_blocks = {}
        self.directories = {}
        self.open_files = {}
        self._next_fd = 0
        self._op_log = []

        # 创建根目录 (inode 0)
        root = self.inodes[0]
        root.type = 2  # directory
        root.link_count = 1
        root.size = 0
        self.superblock.free_inodes = INODE_COUNT - 1

        # 根目录分配一个数据块存储目录项
        block_no = self._alloc_block()
        root.allocate_block(block_no)
        self.directories[0] = {}
        self.data_blocks[block_no] = bytearray(BLOCK_SIZE)

        self._log("mkfs", f"formatted, data_start={DATA_START}")
        print(f"[MinFS] mkfs done. {self.superblock.info()}")

    # ---- 块分配 ----

    def _alloc_block(self) -> int:
        """分配一个空闲数据块"""
        for b in range(DATA_START, TOTAL_BLOCKS):
            if self.data_bitmap[b] == 0:
                self.data_bitmap[b] = 1
                self.superblock.free_blocks -= 1
                self.data_blocks[b] = bytearray(BLOCK_SIZE)
                return b
        raise RuntimeError("No free blocks")

    def _free_block(self, block_no: int):
        """释放一个数据块"""
        if block_no >= DATA_START and self.data_bitmap[block_no] == 1:
            self.data_bitmap[block_no] = 0
            self.superblock.free_blocks += 1
            if block_no in self.data_blocks:
                del self.data_blocks[block_no]

    def _alloc_inode(self, type_: int) -> int:
        """分配一个空闲 inode"""
        for ino in range(INODE_COUNT):
            if self.inodes[ino].type == 0:
                self.inodes[ino].type = type_
                self.inodes[ino].link_count = 1
                self.inodes[ino].size = 0
                self.superblock.free_inodes -= 1
                return ino
        raise RuntimeError("No free inodes")

    # ---- 目录操作 ----

    def ls(self, path: str = "/") -> List[str]:
        """列出目录内容"""
        ino = self._resolve_path(path)
        if ino is None or self.inodes[ino].type != 2:
            print(f"[MinFS] ls: '{path}' is not a directory")
            return []
        entries = self.directories.get(ino, {})
        names = sorted(entries.keys())
        for name in names:
            child_ino = entries[name]
            child_type = "dir" if self.inodes[child_ino].type == 2 else f"{self.inodes[child_ino].size}B"
            print(f"  {name}  ({child_type})")
        self._log("ls", path)
        return names

    def mkdir(self, path: str):
        """创建目录"""
        parts = path.strip("/").split("/")
        if not parts or parts == [""]:
            print("[MinFS] mkdir: root already exists")
            return
        parent_ino = 0
        for i, name in enumerate(parts):
            entries = self.directories.get(parent_ino, {})
            if name in entries:
                parent_ino = entries[name]
                if self.inodes[parent_ino].type != 2:
                    print(f"[MinFS] mkdir: '{name}' is not a directory")
                    return
            else:
                if i != len(parts) - 1:
                    print(f"[MinFS] mkdir: parent '{'/'.join(parts[:i+1])}' does not exist")
                    return
                # 创建新目录
                new_ino = self._alloc_inode(2)
                block_no = self._alloc_block()
                self.inodes[new_ino].allocate_block(block_no)
                self.directories[new_ino] = {}
                self.data_blocks[block_no] = bytearray(BLOCK_SIZE)

                entries[name] = new_ino
                self._log("mkdir", path)
                print(f"[MinFS] mkdir: created '{path}' (inode={new_ino})")
                return
        print(f"[MinFS] mkdir: '{path}' already exists")

    def _resolve_path(self, path: str) -> Optional[int]:
        """解析路径，返回对应的 inode 号"""
        parts = path.strip("/").split("/")
        if not parts or parts == [""]:
            return 0
        ino = 0
        for name in parts:
            entries = self.directories.get(ino, {})
            if name not in entries:
                return None
            ino = entries[name]
        return ino

    # ---- 文件操作 ----

    def touch(self, path: str):
        """创建空文件"""
        parts = path.strip("/").split("/")
        if len(parts) < 1:
            print("[MinFS] touch: invalid path")
            return
        parent_ino = 0
        for i, name in enumerate(parts):
            entries = self.directories.get(parent_ino, {})
            if name in entries:
                if i == len(parts) - 1:
                    print(f"[MinFS] touch: '{path}' already exists")
                    return
                parent_ino = entries[name]
            else:
                if i != len(parts) - 1:
                    print(f"[MinFS] touch: parent '{'/'.join(parts[:i+1])}' does not exist")
                    return
                new_ino = self._alloc_inode(1)
                entries[name] = new_ino
                self._log("touch", path)
                print(f"[MinFS] touch: created '{path}' (inode={new_ino})")
                return

    def open(self, path: str, mode: str = "r") -> Optional[str]:
        """打开文件，返回文件描述符"""
        ino = self._resolve_path(path)
        if ino is None:
            if mode == "r":
                print(f"[MinFS] open: '{path}' not found")
                return None
            # 创建新文件
            parts = path.strip("/").split("/")
            parent_ino = 0
            for i, name in enumerate(parts[:-1]):
                entries = self.directories.get(parent_ino, {})
                if name not in entries:
                    print(f"[MinFS] open: parent dir not found")
                    return None
                parent_ino = entries[name]
            new_ino = self._alloc_inode(1)
            self.directories[parent_ino][parts[-1]] = new_ino
            ino = new_ino
            self._log("create", path)

        fd = f"fd:{self._next_fd}"
        self._next_fd += 1
        self.open_files[fd] = {"inode": ino, "offset": 0, "mode": mode, "path": path}
        self._log("open", f"{path} -> {fd} ({mode})")
        return fd

    def write(self, fd: str, data: bytes) -> int:
        """写入数据到文件，返回写入字节数"""
        if fd not in self.open_files:
            print("[MinFS] write: invalid fd")
            return 0
        if self.open_files[fd]["mode"] == "r":
            print("[MinFS] write: file opened read-only")
            return 0

        inode = self.inodes[self.open_files[fd]["inode"]]
        offset = self.open_files[fd]["offset"]
        written = 0

        for byte in data:
            # 计算当前字节所在的块和块内偏移
            global_offset = offset + written
            block_index = global_offset // BLOCK_SIZE
            block_offset = global_offset % BLOCK_SIZE

            # 需要新块？
            if block_index >= len(inode.used_blocks()):
                new_block = self._alloc_block()
                if not inode.allocate_block(new_block):
                    print("[MinFS] write: no more direct blocks")
                    break
            block_no = inode.used_blocks()[block_index]
            self.data_blocks[block_no][block_offset] = byte
            written += 1

        inode.size = max(inode.size, offset + written)
        self.open_files[fd]["offset"] += written
        self._log("write", f"{fd} {written}B")
        return written

    def read(self, fd: str, size: int = -1) -> bytes:
        """从文件读取数据"""
        if fd not in self.open_files:
            print("[MinFS] read: invalid fd")
            return b""
        inode = self.inodes[self.open_files[fd]["inode"]]
        offset = self.open_files[fd]["offset"]
        if size == -1:
            size = inode.size - offset
        size = min(size, inode.size - offset)
        if size <= 0:
            return b""

        result = bytearray()
        for i in range(size):
            global_offset = offset + i
            block_index = global_offset // BLOCK_SIZE
            block_offset = global_offset % BLOCK_SIZE
            blocks = inode.used_blocks()
            if block_index < len(blocks):
                result.append(self.data_blocks[blocks[block_index]][block_offset])

        self.open_files[fd]["offset"] += len(result)
        self._log("read", f"{fd} {len(result)}B")
        return bytes(result)

    def close(self, fd: str):
        """关闭文件"""
        if fd in self.open_files:
            self._log("close", fd)
            del self.open_files[fd]
            print(f"[MinFS] close: {fd}")

    def stat(self, path: str):
        """显示文件/目录的元信息"""
        ino = self._resolve_path(path)
        if ino is None:
            print(f"[MinFS] stat: '{path}' not found")
            return
        inode = self.inodes[ino]
        type_str = {0: "free", 1: "file", 2: "directory"}[inode.type]
        print(f"  inode: {ino}")
        print(f"  type:  {type_str}")
        print(f"  size:  {inode.size} bytes")
        print(f"  links: {inode.link_count}")
        print(f"  blocks: {inode.used_blocks()}")

    # ---- 日志 ----

    def _log(self, op: str, detail: str):
        self._op_log.append(f"{op}: {detail}")

    def print_log(self):
        print("\n--- Operation Log ---")
        for entry in self._op_log:
            print(f"  {entry}")

    # ---- 可视化 ----

    def draw_layout(self, filename: str = os.path.join(OUT_DIR, "minfs_layout.png")):
        """绘制磁盘布局图"""
        fig, axes = plt.subplots(2, 1, figsize=(16, 10),
                                 gridspec_kw={'height_ratios': [3, 1.2]})

        # --- 上半部分：磁盘布局条 ---
        ax1 = axes[0]
        layout = np.zeros(TOTAL_BLOCKS, dtype=np.int8)

        # 标记元数据区域
        layout[0:1] = 1            # Superblock
        layout[1:2] = 2            # Inode Bitmap
        layout[2:3] = 3            # Data Bitmap
        layout[3:5] = 4            # Inode Table

        # 标记已分配的数据块（区分文件和目录）
        for ino in range(INODE_COUNT):
            inode = self.inodes[ino]
            if inode.type == 1:     # file
                for b in inode.used_blocks():
                    layout[b] = 5
            elif inode.type == 2:   # directory
                for b in inode.used_blocks():
                    layout[b] = 6

        # 颜色映射
        color_map = {
            0: '#F5F5F5',  # 空闲 - 浅灰
            1: '#E74C3C',  # Superblock - 红
            2: '#F39C12',  # Inode Bitmap - 橙
            3: '#F39C12',  # Data Bitmap - 橙
            4: '#3498DB',  # Inode Table - 蓝
            5: '#2ECC71',  # File data - 绿
            6: '#9B59B6',  # Directory data - 紫
        }
        labels = {
            0: 'Free', 1: 'Superblock', 2: 'Inode Bitmap', 3: 'Data Bitmap',
            4: 'Inode Table', 5: 'File Data', 6: 'Dir Data'
        }

        for b in range(TOTAL_BLOCKS):
            ax1.add_patch(plt.Rectangle((b, 0), 1, 1,
                          facecolor=color_map[layout[b]], edgecolor='white', linewidth=1.5))

        # 区域标注
        annotations = [
            (0, 1, "SB", '#E74C3C'),
            (1, 2, "IBmap", '#F39C12'),
            (2, 3, "DBmap", '#F39C12'),
            (3, 5, "InodeTbl", '#3498DB'),
        ]
        for start, end, label, color in annotations:
            mid = (start + end) / 2
            ax1.text(mid, 0.5, label, ha='center', va='center',
                     fontsize=8, fontweight='bold', color='white')

        # 标注数据块号
        for b in range(DATA_START, TOTAL_BLOCKS):
            ax1.text(b + 0.5, 0.5, str(b), ha='center', va='center',
                     fontsize=6, color='#666666')

        ax1.set_xlim(-0.5, TOTAL_BLOCKS + 0.5)
        ax1.set_ylim(-0.2, 1.3)
        ax1.set_title("MinFS Disk Layout", fontsize=16, fontweight='bold', color='#2C3E50')
        ax1.set_xlabel("Block Number")
        ax1.set_yticks([])
        ax1.set_xticks(range(0, TOTAL_BLOCKS, 4))

        # 图例
        legend_patches = [mpatches.Patch(facecolor=color_map[v], edgecolor='white',
                         label=labels[v]) for v in sorted(labels.keys())]
        ax1.legend(handles=legend_patches, loc='upper right', ncol=7, fontsize=9)

        # --- 下半部分：inode 表 ---
        ax2 = axes[1]
        ax2.axis('off')
        ax2.set_xlim(0, 10)
        ax2.set_ylim(0, INODE_COUNT + 2)

        ax2.text(0.5, INODE_COUNT + 1.2, "Inode Table", fontsize=13, fontweight='bold',
                 color='#2C3E50')

        headers = ["Ino", "Type", "Size", "Blocks", "Links"]
        col_x = [0.3, 1.5, 3.5, 5.5, 7.5]
        for i, h in enumerate(headers):
            ax2.text(col_x[i], INODE_COUNT + 0.3, h, fontsize=9, fontweight='bold', color='#555')

        for ino in range(INODE_COUNT):
            inode = self.inodes[ino]
            y = INODE_COUNT - ino
            type_str = {0: "-", 1: "FILE", 2: "DIR"}[inode.type]
            bg_color = '#E8F5E9' if inode.type == 2 else '#FFF3E0' if inode.type == 1 else '#FAFAFA'

            ax2.add_patch(plt.Rectangle((0, y - 0.4), 9.5, 0.8,
                          facecolor=bg_color, edgecolor='#DDD', linewidth=0.5))
            ax2.text(col_x[0], y, str(ino), fontsize=8, va='center')
            ax2.text(col_x[1], y, type_str, fontsize=8, va='center')
            ax2.text(col_x[2], y, f"{inode.size}B", fontsize=8, va='center')
            ax2.text(col_x[3], y, str(inode.used_blocks()), fontsize=8, va='center')
            ax2.text(col_x[4], y, str(inode.link_count), fontsize=8, va='center')

        # 统计信息
        ax2.text(0.5, -0.5, self.superblock.info(), fontsize=9, color='#666',
                 style='italic')

        plt.tight_layout()
        plt.savefig(filename, dpi=200, bbox_inches='tight')
        print(f"[SAVED] Layout saved to: {filename}")


# ---- 演示 ----

def demo():
    """运行 MinFS 完整演示"""
    fs = MinFS()
    fs.mkfs()

    # 创建目录结构
    print("\n=== 创建目录 ===")
    fs.mkdir("/home")
    fs.mkdir("/home/docs")
    fs.mkdir("/home/code")
    fs.mkdir("/tmp")

    # 创建文件
    print("\n=== 创建文件 ===")
    fs.touch("/README.md")
    fs.touch("/home/docs/notes.txt")

    # 写入文件
    print("\n=== 写入 README.md ===")
    fd = fs.open("/README.md", "w")
    fs.write(fd, b"MinFS - A Minimal File System\n")
    fs.write(fd, b"Supports: mkfs, mkdir, touch, open, read, write, close, ls, stat\n")
    fs.write(fd, b"Disk layout: [SB][IBmap][DBmap][InodeTbl][Data...]\n")
    fs.close(fd)

    print("\n=== 写入 notes.txt ===")
    fd = fs.open("/home/docs/notes.txt", "w")
    fs.write(fd, b"Filesystem notes:\n")
    fs.write(fd, b"- Superblock stores metadata\n")
    fs.write(fd, b"- Inode stores file metadata\n")
    fs.write(fd, b"- Data blocks store actual content\n")
    fs.close(fd)

    # 写入一个需要多块的大文件
    print("\n=== 写入大文件 (跨块) ===")
    fd = fs.open("/home/code/big.bin", "w")
    big_data = bytes([i % 256 for i in range(600)])  # 超过 2 个 block
    fs.write(fd, big_data)
    fs.close(fd)

    # 读取文件
    print("\n=== 读取 README.md ===")
    fd = fs.open("/README.md", "r")
    content = fs.read(fd)
    print(content.decode())
    fs.close(fd)

    # 列目录
    print("\n=== ls / ===")
    fs.ls("/")
    print("\n=== ls /home ===")
    fs.ls("/home")
    print("\n=== ls /home/docs ===")
    fs.ls("/home/docs")

    # stat
    print("\n=== stat /README.md ===")
    fs.stat("/README.md")
    print("\n=== stat /home/code/big.bin ===")
    fs.stat("/home/code/big.bin")

    # 操作日志
    fs.print_log()

    # 绘制磁盘布局
    print("\n=== 磁盘布局可视化 ===")
    fs.draw_layout(os.path.join(OUT_DIR, "minfs_layout.png"))


if __name__ == "__main__":
    demo()
