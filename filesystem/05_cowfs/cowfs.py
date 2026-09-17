import os
import uuid
import copy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import Rectangle
import numpy as np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


@dataclass
class DataBlock:
    """数据块，支持引用计数"""
    data: str
    ref_count: int = 1
    block_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])


@dataclass
class FileNode:
    """文件节点，包含数据块引用"""
    name: str
    blocks: List[str]  # block_id 列表
    inode_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    version: int = 0


@dataclass
class Snapshot:
    """快照，保存某一时刻的文件系统状态"""
    name: str
    snapshot_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    files: Dict[str, FileNode] = field(default_factory=dict)  # 文件名 -> FileNode
    parent: Optional['Snapshot'] = None
    children: List['Snapshot'] = field(default_factory=list)


class COWFS:
    """Copy-on-Write 文件系统"""
    
    def __init__(self):
        self.blocks: Dict[str, DataBlock] = {}  # block_id -> DataBlock
        self.snapshots: Dict[str, Snapshot] = {}
        self.current_snapshot: Optional[Snapshot] = None
        self.snapshot_tree: List[Snapshot] = []
        self._init_snapshot("root")
    
    def _init_snapshot(self, name: str) -> Snapshot:
        """初始化快照"""
        snap = Snapshot(name=name, files={})
        self.snapshots[snap.snapshot_id] = snap
        self.snapshot_tree.append(snap)
        if self.current_snapshot is None:
            self.current_snapshot = snap
        return snap
    
    def create_file(self, name: str, data: str) -> bool:
        """创建文件"""
        if self.current_snapshot is None:
            return False
        
        if name in self.current_snapshot.files:
            print(f"[ERROR] File {name} already exists")
            return False
        
        # 分配数据块
        block_id = str(uuid.uuid4())[:8]
        self.blocks[block_id] = DataBlock(data=data)
        
        # 创建文件节点
        file_node = FileNode(name=name, blocks=[block_id])
        self.current_snapshot.files[name] = file_node
        
        print(f"[CREATE] File '{name}' created in snapshot '{self.current_snapshot.name}'")
        return True
    
    def write_file(self, name: str, data: str) -> bool:
        """修改文件（COW）"""
        if self.current_snapshot is None:
            return False
        
        if name not in self.current_snapshot.files:
            print(f"[ERROR] File {name} not found")
            return False
        
        file_node = self.current_snapshot.files[name]
        old_block_id = file_node.blocks[0]
        
        # 检查引用计数，决定是否复制
        if self.blocks[old_block_id].ref_count > 1:
            # 引用计数 > 1，需要 COW
            new_block_id = str(uuid.uuid4())[:8]
            self.blocks[new_block_id] = DataBlock(data=data)
            file_node.blocks = [new_block_id]
            self.blocks[old_block_id].ref_count -= 1
            print(f"[COW] Block {old_block_id} copied to {new_block_id} (ref_count: {self.blocks[old_block_id].ref_count})")
        else:
            # 引用计数 = 1，直接修改
            self.blocks[old_block_id].data = data
            print(f"[MODIFY] Block {old_block_id} modified directly (ref_count: {self.blocks[old_block_id].ref_count})")
        
        file_node.version += 1
        print(f"[WRITE] File '{name}' updated in snapshot '{self.current_snapshot.name}'")
        return True
    
    def snapshot(self, name: str) -> bool:
        """创建快照"""
        if self.current_snapshot is None:
            return False
        
        if name in [s.name for s in self.snapshot_tree]:
            print(f"[ERROR] Snapshot '{name}' already exists")
            return False
        
        # 创建新快照，深拷贝文件列表（COW 关键：每个快照有独立的 FileNode）
        new_snap = Snapshot(
            name=name,
            files={k: copy.deepcopy(v) for k, v in self.current_snapshot.files.items()}
        )
        
        # 更新引用计数
        for file_node in new_snap.files.values():
            for block_id in file_node.blocks:
                if block_id in self.blocks:
                    self.blocks[block_id].ref_count += 1
        
        # 建立父子关系
        new_snap.parent = self.current_snapshot
        self.current_snapshot.children.append(new_snap)
        
        self.snapshots[new_snap.snapshot_id] = new_snap
        self.snapshot_tree.append(new_snap)
        self.current_snapshot = new_snap
        
        print(f"[SNAPSHOT] Created snapshot '{name}' from '{new_snap.parent.name}'")
        return True
    
    def restore(self, snapshot_name: str) -> bool:
        """恢复快照"""
        for snap in self.snapshot_tree:
            if snap.name == snapshot_name:
                self.current_snapshot = snap
                print(f"[RESTORE] Restored to snapshot '{snapshot_name}'")
                return True
        print(f"[ERROR] Snapshot '{snapshot_name}' not found")
        return False
    
    def get_file_data(self, name: str) -> Optional[str]:
        """获取文件数据"""
        if self.current_snapshot is None:
            return None
        
        if name not in self.current_snapshot.files:
            return None
        
        file_node = self.current_snapshot.files[name]
        block_id = file_node.blocks[0]
        if block_id in self.blocks:
            return self.blocks[block_id].data
        return None
    
    def get_block_info(self) -> Dict:
        """获取块信息"""
        info = {}
        for block_id, block in self.blocks.items():
            info[block_id] = {
                'data': block.data,
                'ref_count': block.ref_count
            }
        return info
    
    def get_snapshot_tree(self) -> List[Tuple[str, str]]:
        """获取快照树（父子关系）"""
        tree = []
        for snap in self.snapshot_tree:
            if snap.parent:
                tree.append((snap.parent.name, snap.name))
        return tree
    
    def draw_snapshot_tree(self, filename: str = os.path.join(OUT_DIR, "snapshot_tree.png")):
        """绘制快照树和共享块图"""
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(16, 8))
        
        # 左图：快照树
        tree_edges = self.get_snapshot_tree()
        if tree_edges:
            import networkx as nx
            G = nx.DiGraph()
            for parent, child in tree_edges:
                G.add_edge(parent, child)
            
            pos = nx.spring_layout(G, seed=42, k=2)
            colors = []
            for node in G.nodes():
                if node == 'root':
                    colors.append('#FFD700')
                elif node.startswith('snap'):
                    colors.append('#87CEEB')
                else:
                    colors.append('#90EE90')
            
            nx.draw(G, pos, ax=ax1, with_labels=True, node_color=colors,
                   node_size=3000, font_size=10, font_weight='bold',
                   edge_color='gray', arrows=True, arrowsize=20)
            ax1.set_title("Snapshot Tree", fontsize=14, fontweight='bold')
        else:
            ax1.text(0.5, 0.5, "No snapshots", ha='center', va='center', fontsize=14)
            ax1.set_title("Snapshot Tree", fontsize=14, fontweight='bold')
        
        # 右图：数据块共享图
        block_info = self.get_block_info()
        if block_info:
            block_ids = list(block_info.keys())
            ref_counts = [info['ref_count'] for info in block_info.values()]
            
            # 创建热力图风格
            y_pos = np.arange(len(block_ids))
            colors_blocks = []
            for info in block_info.values():
                if info['ref_count'] > 2:
                    colors_blocks.append('#FF6B6B')  # 红色 - 高共享
                elif info['ref_count'] > 1:
                    colors_blocks.append('#FFD700')  # 金色 - 共享
                else:
                    colors_blocks.append('#90EE90')  # 绿色 - 唯一
            
            bars = ax2.barh(y_pos, ref_counts, color=colors_blocks, edgecolor='black')
            ax2.set_yticks(y_pos)
            ax2.set_yticklabels([f"Block {bid}" for bid in block_ids])
            ax2.set_xlabel("Reference Count", fontsize=12)
            ax2.set_title("Data Block Sharing", fontsize=14, fontweight='bold')
            
            # 添加数值标签
            for i, (bar, info) in enumerate(zip(bars, block_info.values())):
                ax2.text(bar.get_width() + 0.1, bar.get_y() + bar.get_height()/2,
                        f"'{info['data'][:10]}...'", va='center', fontsize=9)
            
            # 图例
            legend_elements = [
                mpatches.Patch(color='#90EE90', label='Unique (ref=1)'),
                mpatches.Patch(color='#FFD700', label='Shared (ref=2)'),
                mpatches.Patch(color='#FF6B6B', label='Highly Shared (ref>2)')
            ]
            ax2.legend(handles=legend_elements, loc='upper right')
        else:
            ax2.text(0.5, 0.5, "No data blocks", ha='center', va='center', fontsize=14)
            ax2.set_title("Data Block Sharing", fontsize=14, fontweight='bold')
        
        plt.suptitle("Copy-on-Write File System - Snapshot & Block Sharing", fontsize=16, fontweight='bold')
        plt.tight_layout()
        plt.savefig(filename, dpi=200, bbox_inches='tight')
        print(f"[SAVED] Snapshot tree saved to: {filename}")


def run_demo():
    """运行演示"""
    print("=" * 60)
    print("COPY-ON-WRITE FILESYSTEM DEMO")
    print("=" * 60)
    
    fs = COWFS()
    
    print("\n--- Creating files ---")
    fs.create_file("doc1.txt", "Version 1: Hello World")
    fs.create_file("doc2.txt", "Version 1: Important Data")
    
    print("\n--- Current block info ---")
    for bid, info in fs.get_block_info().items():
        print(f"  Block {bid}: ref_count={info['ref_count']}, data='{info['data']}'")
    
    print("\n--- Creating snapshot 'snap1' ---")
    fs.snapshot("snap1")
    
    print("\n--- Modifying doc1.txt (COW should occur) ---")
    fs.write_file("doc1.txt", "Version 2: Modified Hello")
    
    print("\n--- Block info after modification ---")
    for bid, info in fs.get_block_info().items():
        print(f"  Block {bid}: ref_count={info['ref_count']}, data='{info['data']}'")
    
    print("\n--- Creating snapshot 'snap2' ---")
    fs.snapshot("snap2")
    
    print("\n--- Modifying doc2.txt in new snapshot ---")
    fs.write_file("doc2.txt", "Version 2: Modified Important Data")
    
    print("\n--- Block info after second modification ---")
    for bid, info in fs.get_block_info().items():
        print(f"  Block {bid}: ref_count={info['ref_count']}, data='{info['data']}'")
    
    print("\n--- Creating more snapshots ---")
    fs.snapshot("snap3")
    fs.write_file("doc1.txt", "Version 3: Final Update")
    
    print("\n--- Block info final state ---")
    for bid, info in fs.get_block_info().items():
        print(f"  Block {bid}: ref_count={info['ref_count']}, data='{info['data']}'")
    
    print("\n--- Snapshot tree ---")
    for parent, child in fs.get_snapshot_tree():
        print(f"  {parent} -> {child}")
    
    print("\n--- Checking file in different snapshots ---")
    fs.restore("root")
    print(f"  root doc1.txt: {fs.get_file_data('doc1.txt')}")
    
    fs.restore("snap1")
    print(f"  snap1 doc1.txt: {fs.get_file_data('doc1.txt')}")
    
    fs.restore("snap2")
    print(f"  snap2 doc1.txt: {fs.get_file_data('doc1.txt')}")
    
    fs.restore("snap3")
    print(f"  snap3 doc1.txt: {fs.get_file_data('doc1.txt')}")
    
    print("\n" + "=" * 50)
    print("Drawing snapshot tree and block sharing...")
    fs.draw_snapshot_tree(os.path.join(OUT_DIR, "cowfs_snapshot_tree.png"))


if __name__ == "__main__":
    run_demo()
    print("\n" + "=" * 60)
    print("Demo Complete!")
    print("Image saved: cowfs_snapshot_tree.png")