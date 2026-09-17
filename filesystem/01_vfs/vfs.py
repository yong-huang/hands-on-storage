import os
import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Tuple
import networkx as nx
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


@dataclass
class Inode:
    """VFS inode representing file or directory metadata"""

    # 20260809:
    # 除了file、dir和symlink，Linux和macOS还支持：
    # - type='char'    # 字符设备（/dev/tty）
    # - type='block'   # 块设备（/dev/sda）
    # - type='fifo'    # 命名管道（mkfifo）
    # - type='socket'  # 套接字（/var/run/docker.sock）

    # 从操作系统设计角度来看，file、dir 和 symlink 定义了文件系统的数据模型：
    # - file：存储实际数据。
    # - dir：建立命名空间和层级结构。
    # - symlink：提供灵活的路径引用。
    # 而块设备、字符设备、套接字、管道这四种特殊文件，定义的是通信模型和硬件访问模型，它们在概念上属于“设备”和“IPC（进程间通信）”的范畴，而不是“文件存储”的范畴。

    type: str          # 'file' or 'dir' or 'symlink'
    size: int
    permissions: str
    pointers: List[int] = field(default_factory=list)

    # 20260809:
    # field(default_factory=...)：这是 Python 的 dataclasses.field() 函数，用于定义数据类字段的特殊行为。
    # default_factory 表示每次创建实例时，都会调用这个工厂函数生成一个新的默认值（而不是所有实例共享同一个默认值）。

    # lambda: uuid.uuid4().int & 0xFFFFFFFF：
    # - uuid.uuid4()：生成一个随机的 UUID（通用唯一标识符），例如 '123e4567-e89b-12d3-a456-426614174000'。
    # - .int：将 UUID 转换为一个 128 位的大整数。
    # - & 0xFFFFFFFF：按位与操作，取这个 128 位整数的低 32 位。

    inode_id: int = field(default_factory=lambda: uuid.uuid4().int & 0xFFFFFFFF)

    def __hash__(self):
        return hash(self.inode_id)

    def __eq__(self, other):
        return isinstance(other, Inode) and self.inode_id == other.inode_id


@dataclass
class Dentry:
    """Directory entry for building directory tree"""
    name: str
    inode: Inode
    parent: Optional['Dentry'] = None
    children: Dict[str, 'Dentry'] = field(default_factory=dict)
    is_symlink: bool = False
    symlink_target: Optional[str] = None
    is_mount: bool = False
    mounted_source: Optional[str] = None

    def add_child(self, dentry: 'Dentry'):
        self.children[dentry.name] = dentry
        dentry.parent = self

    def get_child(self, name: str) -> Optional['Dentry']:
        return self.children.get(name)

    def get_path(self) -> str:
        if self.parent is None:
            return "/"
        parts = []
        cur = self  
        # 20260809: 不断向上查询parent
        while cur.parent is not None:
            parts.append(cur.name)
            cur = cur.parent
        return "/" + "/".join(reversed(parts))


class VFS:
    def __init__(self):
        self.root_inode = Inode(type='dir', size=4096, permissions='rwxr-xr-x')
        self.root_dentry = Dentry(name='', inode=self.root_inode)
        self.inode_map: Dict[int, Inode] = {self.root_inode.inode_id: self.root_inode}
        self.dentry_map: Dict[str, Dentry] = {'/': self.root_dentry}

    # 20260809:
    # 输入："/home/user/file1.txt"
    #     ↓
    # 检查：是否以 "/" 开头？ → 是
    #     ↓
    # 检查：是否是根路径 "/"？ → 否
    #     ↓
    # 分割：["home", "user", "file1.txt"]
    #     ↓
    # 遍历：
    # cur = root_dentry
    # part = "home" → cur = root.children["home"]
    # part = "user" → cur = home.children["user"]
    # part = "file1.txt" → cur = user.children["file1.txt"]
    #     ↓
    # 返回：cur (Dentry 对象)

    def _resolve_path(self, path: str) -> Optional[Dentry]:
        if not path.startswith('/'):
            raise ValueError("Path must start with /")
        if path == '/':
            return self.root_dentry
        parts = path.strip('/').split('/')
        cur = self.root_dentry
        for part in parts:
            if part == '':
                continue
            child = cur.get_child(part)
            if child is None:
                return None
            cur = child
        return cur

    def _get_parent_dentry(self, path: str) -> Tuple[Optional[Dentry], str]:
        if path == '/':
            return None, ''
        parent_path, name = os.path.split(path.rstrip('/'))
        if parent_path == '':
            parent_path = '/'
        parent = self._resolve_path(parent_path)
        return parent, name

    def mkdir(self, path: str, permissions: str = 'rwxr-xr-x'):
        parent, name = self._get_parent_dentry(path)
        if parent is None:
            raise FileNotFoundError("Parent directory not found")
        if name in parent.children:
            raise FileExistsError("Directory entry already exists")
        inode = Inode(type='dir', size=4096, permissions=permissions)
        self.inode_map[inode.inode_id] = inode

        # 20260809: Dentry本身也是要有Inode的
        dentry = Dentry(name=name, inode=inode, parent=parent)
        parent.add_child(dentry)
        self.dentry_map[dentry.get_path()] = dentry

    def touch(self, path: str, permissions: str = 'rw-r--r--'):
        parent, name = self._get_parent_dentry(path)
        if parent is None:
            raise FileNotFoundError("Parent directory not found")
        if name in parent.children:
            raise FileExistsError("File already exists")
        inode = Inode(type='file', size=0, permissions=permissions)
        self.inode_map[inode.inode_id] = inode
        dentry = Dentry(name=name, inode=inode, parent=parent)

        # 20260809: 
        # 无论是touch文件还是目录，都会调用parent.add_child(dentry)
        # 在 VFS 的设计中：
        # - Dentry（Directory Entry）：只负责命名空间管理。它存储文件名、父目录引用、子节点映射，以及路径解析相关的信息（如 is_symlink、mounted_source）。
        # - Inode（Index Node）：才真正区分文件类型。它包含 type='file' | 'dir' | 'symlink' 等元数据，还有文件大小、权限等信息。
        
        # 这种职责分离的设计是 Unix/Linux 文件系统的关键特性之一！在真实 Linux/Unix 系统中也是这样的：
        # - Dentry → 文件名到 inode 的映射（存储在目录项中）
        # - Inode → 文件实际属性 + 指向磁盘数据块的指针

        parent.add_child(dentry)
        self.dentry_map[dentry.get_path()] = dentry

    def ln(self, target_path: str, link_path: str, symbolic: bool = False):
        target = self._resolve_path(target_path)
        if target is None:
            raise FileNotFoundError(f"Target {target_path} not found")
        parent, name = self._get_parent_dentry(link_path)
        if parent is None:
            raise FileNotFoundError("Link parent directory not found")
        if name in parent.children:
            raise FileExistsError("Link name already exists")

        # 20260809:
        # symbolic 参数决定创建的链接类型：
        # - symbolic=True：创建符号链接（soft link）。此时会创建一个类型为 'symlink' 的 inode，并在 Dentry 中标记 is_symlink=True 和 symlink_target=target_path。访问该链接时会解析到目标路径的内容。
        # - symbolic=False：创建硬链接（hard link）。此时直接复用目标文件的 inode（共享同一个 inode_id），Dentry 标记为普通文件类型，没有 symlink_target。

        # 在 Linux/Unix 中：
        # - 符号链接是"快捷方式"，有自己的 inode，指向另一个路径字符串。
        # - 硬链接是直接引用同一 inode，多个文件名指向相同数据块。

        if symbolic:
            inode = Inode(type='symlink', size=len(target_path), permissions='lrwxrwxrwx')
            self.inode_map[inode.inode_id] = inode
            dentry = Dentry(name=name, inode=inode, parent=parent,
                            is_symlink=True, symlink_target=target_path)
        else:
            dentry = Dentry(name=name, inode=target.inode, parent=parent, is_symlink=False)
        parent.add_child(dentry)
        self.dentry_map[dentry.get_path()] = dentry

    def mount(self, source_path: str, mount_point: str):
        source = self._resolve_path(source_path)
        if source is None:
            raise FileNotFoundError(f"Source {source_path} not found")
        if source.inode.type != 'dir':
            raise ValueError("Source must be a directory")
        mount_parent, name = self._get_parent_dentry(mount_point)
        if mount_parent is None:
            raise FileNotFoundError("Mount parent directory not found")
        if name not in mount_parent.children:
            raise FileNotFoundError(f"Mount point {mount_point} not found")
        mount_dentry = mount_parent.get_child(name)
        if mount_dentry.inode.type != 'dir':
            raise ValueError("Mount point must be a directory")

        # 20260809:
        # inode 引用共享：mount_point 下的内容被"覆盖"，现在指向 source_path 目录的 inode。
        # 这意味着访问 /home/user/mountpoint/... 时，实际读取的是 /data/... 的内容（因为它们的 inode 相同）。
        # 标记元数据：设置 is_mount=True 和 mounted_source，用于在可视化图中显示紫色节点并标注来源路径。
        # 没有真正的文件系统挂载操作：这里只是 VFS 内存模型中的逻辑关联，不是 Linux/Unix 的 mount() 系统调用（不会修改 /proc/mounts、不会影响其他进程）。

        mount_dentry.inode = source.inode
        mount_dentry.is_mount = True
        mount_dentry.mounted_source = source_path

    def build_graph(self) -> nx.DiGraph:
        G = nx.DiGraph()

        inode_ref_count: Dict[int, int] = {}
        for dentry in self.dentry_map.values():
            inode_id = dentry.inode.inode_id
            inode_ref_count[inode_id] = inode_ref_count.get(inode_id, 0) + 1

        for path, dentry in self.dentry_map.items():
            if dentry.is_symlink:
                color = 'orange'
                label = dentry.name + (f" -> {dentry.symlink_target}" if dentry.symlink_target else "")
            elif dentry.inode.type == 'dir':
                if dentry.is_mount:
                    color = 'purple'
                    label = f"{dentry.name} (mount: {dentry.mounted_source})"
                else:
                    color = 'lightgreen'
                    label = dentry.name if dentry.name else '/'
            else:
                if inode_ref_count.get(dentry.inode.inode_id, 1) > 1:
                    color = 'pink'
                    label = f"{dentry.name} (inode:{dentry.inode.inode_id & 0xFFFF})"
                else:
                    color = 'lightblue'
                    label = dentry.name

            G.add_node(path,
                       label=label,
                       color=color,
                       inode_id=dentry.inode.inode_id,
                       is_symlink=dentry.is_symlink,
                       type=dentry.inode.type,
                       is_mount=dentry.is_mount)

        for path, dentry in self.dentry_map.items():
            if dentry.parent is not None:
                parent_path = dentry.parent.get_path()
                if parent_path in self.dentry_map:
                    G.add_edge(parent_path, path, is_symlink=dentry.is_symlink)

        return G

    def draw(self, filename: str = os.path.join(OUT_DIR, "vfs_tree.png")):
        G = self.build_graph()
        
        # Calculate hierarchy levels
        root_path = '/'
        levels = {root_path: 0}
        for path, dentry in self.dentry_map.items():
            if path != root_path and dentry.parent:
                parent_path = dentry.parent.get_path()
                if parent_path in levels:
                    levels[path] = levels[parent_path] + 1
                else:
                    levels[path] = 0
        
        # Group nodes by level
        max_level = max(levels.values()) if levels else 0
        level_nodes = [[] for _ in range(max_level + 1)]
        for path, level in levels.items():
            level_nodes[level].append(path)
        
        # Assign positions for each level
        pos = {}
        for level, nodes in enumerate(level_nodes):
            num_nodes = len(nodes)
            for i, node in enumerate(nodes):
                x = (i - (num_nodes - 1) / 2) * 2.5
                y = -level * 2.0
                pos[node] = (x, y)
        
        plt.figure(figsize=(16, 10))

        node_colors = [data['color'] for _, data in G.nodes(data=True)]
        labels = {node: data['label'] for node, data in G.nodes(data=True)}

        nx.draw_networkx_nodes(G, pos, node_color=node_colors, node_size=3000,
                               alpha=0.9, edgecolors='black', linewidths=1.5)
        nx.draw_networkx_labels(G, pos, labels, font_size=9, font_weight='bold')

        edge_colors = []
        edge_styles = []
        for u, v, data in G.edges(data=True):
            if data.get('is_symlink', False):
                edge_styles.append('dashed')
                edge_colors.append('red')
            else:
                edge_styles.append('solid')
                edge_colors.append('gray')

        nx.draw_networkx_edges(G, pos, edge_color=edge_colors,
                               style=edge_styles, width=2.0, arrows=True,
                               arrowsize=18, arrowstyle='->')

        legend_elements = [
            mpatches.Patch(color='lightgreen', label='Directory'),
            mpatches.Patch(color='lightblue', label='Regular File'),
            mpatches.Patch(color='pink', label='Hard Link (shared inode)'),
            mpatches.Patch(color='orange', label='Symbolic Link'),
            mpatches.Patch(color='purple', label='Mount Point'),
            plt.Line2D([0], [0], color='gray', linestyle='-', linewidth=2, label='Regular Edge'),
            plt.Line2D([0], [0], color='red', linestyle='--', linewidth=2, label='Symbolic Link Edge'),
        ]
        plt.legend(handles=legend_elements, loc='upper left', bbox_to_anchor=(1, 1), fontsize=11)

        plt.title("VFS Virtual File System Directory Tree", fontsize=18, fontweight='bold')
        plt.axis('off')
        plt.tight_layout()
        plt.savefig(filename, dpi=200, bbox_inches='tight')


if __name__ == "__main__":
    vfs = VFS()

    vfs.mkdir("/home", "rwxr-xr-x")
    vfs.mkdir("/home/user", "rwxr-xr-x")
    vfs.touch("/home/user/file1.txt", "rw-r--r--")
    vfs.touch("/home/user/file2.log", "rw-r--r--")
    vfs.mkdir("/data", "rwxr-xr-x")
    vfs.touch("/data/notes.md", "rw-r--r--")

    vfs.ln("/home/user/file1.txt", "/home/user/file1_hardlink.txt", symbolic=False)
    vfs.ln("/home/user/file1.txt", "/data/file1_another_hardlink.txt", symbolic=False)

    vfs.ln("/home/user/file2.log", "/home/user/file2_softlink.log", symbolic=True)

    vfs.mkdir("/home/user/mountpoint", "rwxr-xr-x")
    vfs.mount("/data", "/home/user/mountpoint")

    print("Drawing VFS directory tree...")
    vfs.draw(os.path.join(OUT_DIR, "vfs_tree.png"))
    print("Graph saved as vfs_tree.png")