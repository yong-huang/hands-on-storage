import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.colors import LinearSegmentedColormap
from typing import List, Optional, Tuple
import random
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


class DiskBlockManager:
    """磁盘块管理器，使用位图管理块分配"""
    
    def __init__(self, total_blocks: int = 256, strategy: str = 'first_fit'):
        """
        初始化磁盘块管理器
        
        Args:
            total_blocks: 总块数
            strategy: 分配策略 ('first_fit', 'best_fit', 'worst_fit')
        """
        self.total_blocks = total_blocks
        self.strategy = strategy
        # 20260809: 核心数据结构就是这个bitmap
        # 位图: 1表示已占用, 0表示空闲
        self.bitmap = np.zeros(total_blocks, dtype=np.int8)
        # 记录分配历史用于可视化
        self.history = []
        # 预分配一些块模拟已有数据
        self._initialize_with_fragmentation()
    
    def _initialize_with_fragmentation(self):
        """初始化位图，模拟一些已分配的块产生碎片"""
        # 随机分配约30%的块来模拟碎片
        num_allocated = int(self.total_blocks * 0.3)
        indices = np.random.choice(self.total_blocks, num_allocated, replace=False)
        for idx in indices:
            self.bitmap[idx] = 1
        self.history.append(self.bitmap.copy())

    # 202608009:
    # 空闲块查找算法，具体来说是顺序扫描（线性扫描）算法，常用于内存管理或磁盘空间管理中的空闲区域探测。

    # 它的目的是遍历一个位图（bitmap），找出所有连续为 0（代表空闲）的区间，并记录每个区间的起始位置、结束位置和长度。
    # 步骤	操作
    # 1	从索引 0 开始顺序遍历 bitmap
    # 2	遇到 0 时，记录起始位置 start
    # 3	继续向后扫描，直到遇到 1（已占用）或到达末尾
    # 4	记录结束位置 end，计算长度，将 [start, end, length] 加入结果列表
    # 5	跳过已占用的块（值为 1 的位置），继续扫描

    # 应用场景
    # - 内存分配器（如操作系统的伙伴系统或简单分页管理）——查找可用的连续内存页
    # - 文件系统——查找磁盘上的空闲块以分配新文件
    # - 数据库存储引擎——查找空闲页或段

    # 算法复杂度
    # - 时间复杂度：O(n)，其中 n 为 total_blocks，只需要一次遍历
    # - 空间复杂度：O(k)，k 为找到的空闲区域数量（用于存储结果）

    # 如果对性能要求更高，可以考虑：
    # - 跳表/空闲链表：维护一个空闲块链表，分配/释放时 O(1) 更新，避免每次 O(n) 扫描
    # - 红黑树/区间树：按起始地址组织空闲区间，支持快速查找合适大小的块
    # 但当前这种线性扫描方式实现简单，在块数量不大或扫描频率不高的场景下完全够用。
    
    def _find_free_regions(self) -> List[List[int]]:
        """查找所有空闲块区间"""
        free_regions = []
        i = 0
        while i < self.total_blocks:
            if self.bitmap[i] == 0:
                start = i
                while i < self.total_blocks and self.bitmap[i] == 0:
                    i += 1
                end = i - 1
                # 记录起始块、结束块、长度
                free_regions.append([start, end, end - start + 1])
            else:
                i += 1
        return free_regions
    
    def allocate(self, size: int) -> Optional[List[int]]:
        """
        分配指定大小的连续块
        
        Returns:
            分配的块索引列表，如果分配失败返回None
        """
        if size <= 0:
            return None
        if size > self.total_blocks:
            return None
        
        free_regions = self._find_free_regions()
        
        # 根据策略选择最合适的区域
        selected_region = None

        # 20260809:
        # 三种内存/磁盘块分配策略：

        # 1. First Fit（首次适应）
        # 选择第一个足够大的空闲区域就停止搜索
        # 优点: 分配速度快，只需扫描到第一个符合条件的区域即可
        # 缺点: 容易产生大量小碎片（在已分配的块之前）

        # 2. Best Fit（最佳适应）
        # 选择最小的足够大的空闲区域（浪费最少）
        # 优点: 最小化外部碎片，保留大块连续空间
        # 缺点: 需要扫描所有空闲区域才能找到最优解；容易产生大量极小的"垃圾块"

        # 3. Worst Fit（最差适应）
        # 选择最大的空闲区域进行分配
        # 优点: 保留较小的连续块，避免产生极小的碎片
        # 缺点: 容易产生大量中等大小的碎片；浪费大块的头部空间

        # 在实际操作系统中，First Fit 和 Best Fit 更常用；Linux 的 buddy system 分配器更接近 First Fit 的思想。
        
        if self.strategy == 'first_fit':
            # 首次适应：选择第一个足够大的空闲区域
            for region in free_regions:
                if region[2] >= size:
                    selected_region = region
                    break
        
        elif self.strategy == 'best_fit':
            # 最佳适应：选择最小的足够大的空闲区域
            best_region = None
            min_size = float('inf')
            for region in free_regions:
                if region[2] >= size and region[2] < min_size:
                    min_size = region[2]
                    best_region = region
            selected_region = best_region
        
        elif self.strategy == 'worst_fit':
            # 最差适应：选择最大的空闲区域
            worst_region = None
            max_size = -1
            for region in free_regions:
                if region[2] >= size and region[2] > max_size:
                    max_size = region[2]
                    worst_region = region
            selected_region = worst_region
        
        if selected_region is None:
            return None
        
        # 分配块
        start = selected_region[0]
        allocated_blocks = list(range(start, start + size))
        for idx in allocated_blocks:
            self.bitmap[idx] = 1
        
        self.history.append(self.bitmap.copy())
        return allocated_blocks
    
    def free(self, blocks: List[int]) -> bool:
        """释放指定的块"""
        try:
            for idx in blocks:
                if 0 <= idx < self.total_blocks and self.bitmap[idx] == 1:
                    self.bitmap[idx] = 0
            self.history.append(self.bitmap.copy())
            return True
        except:
            return False
    
    def get_free_space(self) -> int:
        """获取空闲块总数"""
        return np.sum(self.bitmap == 0)
    
    def get_used_space(self) -> int:
        """获取已使用块总数"""
        return np.sum(self.bitmap == 1)
    
    def get_fragmentation_score(self) -> float:
        """计算碎片化程度 (0-1之间)"""
        free_blocks = np.where(self.bitmap == 0)[0]
        if len(free_blocks) == 0:
            return 0.0
        
        # 计算空闲块区间数
        regions = 0
        i = 0
        while i < len(free_blocks):
            if i == 0 or free_blocks[i] != free_blocks[i-1] + 1:
                regions += 1
            i += 1
        
        # 碎片程度 = 空闲区间数 / 总空闲块数
        return regions / len(free_blocks) if len(free_blocks) > 0 else 0.0
    
    def draw_heatmap(self, title: str = "Disk Block Allocation Heatmap", filename: str = None):
        if filename is None:
            filename = os.path.join(OUT_DIR, f"disk_heatmap_{self.strategy}_{int(np.random.rand()*10000)}.png")
        """绘制磁盘块位图热力图并保存"""
        fig, axes = plt.subplots(2, 1, figsize=(16, 8), gridspec_kw={'height_ratios': [3, 1]})
        
        # 主热力图 - 使用彩色方案
        ax1 = axes[0]

        # 20260809: 后边会用这个matrix来画图
        # 将位图重塑为二维矩阵 (16x16)
        matrix = self.bitmap.reshape(16, 16)
        
        # 创建自定义彩色映射: 空闲=浅绿色, 已分配=深红色
        colors = ['#90EE90', '#DC143C']  # 浅绿 -> 深红
        cmap = LinearSegmentedColormap.from_list('custom', colors, N=2)
        
        im = ax1.imshow(matrix, cmap=cmap, aspect='auto', interpolation='nearest')
        ax1.set_title(f"Disk Block Allocation - {title}", fontsize=16, fontweight='bold')
        ax1.set_xlabel("Block Column", fontsize=12)
        ax1.set_ylabel("Block Row", fontsize=12)
        
        # 添加网格线
        ax1.set_xticks(np.arange(-0.5, 16, 1), minor=True)
        ax1.set_yticks(np.arange(-0.5, 16, 1), minor=True)
        ax1.grid(which='minor', color='white', linestyle='-', linewidth=1.5, alpha=0.7)
        
        # 在单元格中添加数值
        for i in range(16):
            for j in range(16):
                value = matrix[i, j]
                color = 'white' if value == 1 else 'black'
                ax1.text(j, i, str(int(value)), ha='center', va='center', 
                        color=color, fontsize=8, fontweight='bold')
        
        # 图例
        legend_elements = [
            mpatches.Patch(color='#90EE90', label='Free (0)'),
            mpatches.Patch(color='#DC143C', label='Allocated (1)')
        ]
        ax1.legend(handles=legend_elements, loc='upper right', fontsize=11)
        
        # 统计信息
        ax2 = axes[1]
        stats = [
            f"Total: {self.total_blocks} blocks",
            f"Used: {self.get_used_space()} ({self.get_used_space()/self.total_blocks*100:.1f}%)",
            f"Free: {self.get_free_space()} ({self.get_free_space()/self.total_blocks*100:.1f}%)",
            f"Strategy: {self.strategy.replace('_', ' ').title()}",
            f"Fragmentation: {self.get_fragmentation_score():.3f}"
        ]
        ax2.axis('off')
        ax2.text(0.05, 0.5, ' | '.join(stats), fontsize=12, verticalalignment='center',
                 bbox=dict(boxstyle='round', facecolor='#F0F0F0', edgecolor='gray', alpha=0.8))
        
        plt.suptitle("Disk Block Management - Bitmap Visualization", fontsize=18, fontweight='bold', color='#2C3E50')
        plt.tight_layout()
        
        # 保存图片
        plt.savefig(filename, dpi=200, bbox_inches='tight')
        print(f"[SAVED] Heatmap saved to: {filename}")

        return filename


def simulate_allocation_strategies():
    """模拟三种分配策略并展示结果"""
    strategies = ['first_fit', 'best_fit', 'worst_fit']
    results = {}
    saved_files = []
    
    for strategy in strategies:
        print(f"\n=== Simulating {strategy.replace('_', ' ').title()} Strategy ===")
        
        # 重新初始化管理器
        manager = DiskBlockManager(total_blocks=256, strategy=strategy)
        
        # 模拟分配和释放操作
        allocations = []
        
        # 分配一些随机大小的块
        for i in range(20):
            size = random.randint(1, 8)
            blocks = manager.allocate(size)
            if blocks:
                allocations.append(blocks)
                print(f"Allocated {size} blocks: {blocks[:3]}...")
            else:
                print(f"Failed to allocate {size} blocks")
        
        # 释放一部分
        if len(allocations) > 5:
            for i in range(len(allocations) // 3):
                if i < len(allocations):
                    blocks_to_free = allocations.pop(0)
                    manager.free(blocks_to_free)
                    print(f"Freed blocks: {blocks_to_free[:3]}...")
        
        # 继续分配
        for i in range(10):
            size = random.randint(1, 6)
            blocks = manager.allocate(size)
            if blocks:
                allocations.append(blocks)
        
        # 计算最终统计
        used = manager.get_used_space()
        free = manager.get_free_space()
        frag = manager.get_fragmentation_score()
        
        results[strategy] = {
            'used': used,
            'free': free,
            'fragmentation': frag,
            'manager': manager
        }
        
        print(f"Used: {used}, Free: {free}, Fragmentation: {frag:.3f}")
        
        # 绘制热力图并保存
        filename = os.path.join(OUT_DIR, f"disk_heatmap_{strategy}.png")
        manager.draw_heatmap(f"{strategy.replace('_', ' ').title()} (Frag: {frag:.3f})", filename)
        saved_files.append(filename)
    
    # 比较三种策略并保存
    fig, ax = plt.subplots(figsize=(12, 6))
    strategies_names = [s.replace('_', ' ').title() for s in strategies]
    frag_scores = [results[s]['fragmentation'] for s in strategies]
    
    # 使用渐变色柱状图
    colors_bar = ['#3498DB', '#2ECC71', '#E74C3C']
    bars = ax.bar(strategies_names, frag_scores, color=colors_bar, edgecolor='black', linewidth=1.5)
    ax.set_ylabel("Fragmentation Score", fontsize=13, fontweight='bold')
    ax.set_title("Fragmentation Comparison by Allocation Strategy", fontsize=16, fontweight='bold')
    ax.set_ylim(0, max(frag_scores) * 1.2)
    ax.grid(axis='y', alpha=0.3)
    
    # 添加数值标签
    for bar, score in zip(bars, frag_scores):
        height = bar.get_height()
        ax.text(bar.get_x() + bar.get_width()/2., height + 0.02,
                f'{score:.3f}', ha='center', va='bottom', fontsize=12, fontweight='bold')
    
    # 添加策略说明
    strategy_descriptions = {
        'first_fit': 'Quick allocation,\nmay create more fragmentation',
        'best_fit': 'Minimizes waste,\nreduces fragmentation',
        'worst_fit': 'Maximizes block size,\nmay increase fragmentation'
    }
    
    for i, strategy in enumerate(strategies):
        ax.text(i, -0.05, strategy_descriptions[strategy], 
                ha='center', va='top', fontsize=9, style='italic', 
                transform=ax.get_xaxis_transform())
    
    plt.tight_layout()
    
    # 保存比较图
    comparison_filename = os.path.join(OUT_DIR, "fragmentation_comparison.png")
    plt.savefig(comparison_filename, dpi=200, bbox_inches='tight')
    print(f"[SAVED] Comparison chart saved to: {comparison_filename}")
    saved_files.append(comparison_filename)

    return results, saved_files


def run_interactive_demo():
    """交互式演示，让用户选择策略和操作"""
    print("\n" + "=" * 60)
    print("INTERACTIVE DISK BLOCK MANAGEMENT DEMO")
    print("=" * 60)
    
    # 让用户选择策略
    print("\nSelect allocation strategy:")
    print("1. First Fit")
    print("2. Best Fit")
    print("3. Worst Fit")
    
    choice = input("Enter choice (1-3): ").strip()
    strategy_map = {'1': 'first_fit', '2': 'best_fit', '3': 'worst_fit'}
    strategy = strategy_map.get(choice, 'first_fit')
    
    manager = DiskBlockManager(total_blocks=256, strategy=strategy)
    print(f"\nInitialized with {strategy.replace('_', ' ').title()} strategy")
    
    while True:
        print("\n" + "-" * 40)
        print(f"Used: {manager.get_used_space()}/{manager.total_blocks} blocks")
        print(f"Fragmentation: {manager.get_fragmentation_score():.3f}")
        print("\nCommands:")
        print("  a <size>  - Allocate blocks")
        print("  f <start> <end> - Free blocks")
        print("  d         - Draw heatmap and save")
        print("  q         - Quit")
        
        cmd = input("> ").strip().split()
        if not cmd:
            continue
        
        if cmd[0].lower() == 'q':
            break
        elif cmd[0].lower() == 'd':
            filename = os.path.join(OUT_DIR, f"interactive_heatmap_{strategy}_{int(time.time())}.png")
            manager.draw_heatmap(f"{strategy.replace('_', ' ').title()} - Interactive Demo", filename)
        elif cmd[0].lower() == 'a' and len(cmd) >= 2:
            try:
                size = int(cmd[1])
                blocks = manager.allocate(size)
                if blocks:
                    print(f"Allocated {size} blocks: {blocks[:5]}{'...' if len(blocks) > 5 else ''}")
                else:
                    print(f"Failed to allocate {size} blocks (not enough contiguous space)")
            except ValueError:
                print("Invalid size")
        elif cmd[0].lower() == 'f' and len(cmd) >= 3:
            try:
                start = int(cmd[1])
                end = int(cmd[2])
                blocks = list(range(start, end + 1))
                if manager.free(blocks):
                    print(f"Freed blocks {start}-{end}")
                else:
                    print("Failed to free blocks")
            except ValueError:
                print("Invalid block range")
        else:
            print("Invalid command")


if __name__ == "__main__":
    import time
    
    print("Disk Block Management Simulation")
    print("=" * 40)

    # 20260809:
    # 确保了随机数生成器的确定性。具体效果如下：
    # - random.randint(): 使用 Python 标准库的 random 模块，设置种子后每次运行会得到相同的序列。例如在模拟中分配的块大小会完全一致。
    # - np.random.choice(): 用于初始化碎片时（第 47-50 行），设置了 NumPy 的种子，确保每次运行时选择的随机索引相同。
    
    # 可重复性: 设置种子后：
    # - 第一次运行 → 分配块 A, B, C...
    # - 第二次运行 → 同样分配块 A, B, C...（完全相同的碎片分布）
    
    # 设置随机种子以获得可重复结果
    random.seed(42)
    np.random.seed(42)
    
    # 询问是否运行交互式演示
    print("\n1. Run automatic simulation (all strategies)")
    print("2. Run interactive demo")
    
    mode = input("Select mode (1-2): ").strip()
    
    if mode == '2':
        run_interactive_demo()
    else:
        # 运行模拟
        results, saved_files = simulate_allocation_strategies()
        
        print("\n" + "=" * 40)
        print("Simulation Complete!")
        print("\nSummary:")
        for strategy, data in results.items():
            print(f"  {strategy.replace('_', ' ').title()}:")
            print(f"    Used: {data['used']}, Free: {data['free']}")
            print(f"    Fragmentation: {data['fragmentation']:.3f}")
        
        print("\n" + "=" * 40)
        print("Images saved:")
        for f in saved_files:
            print(f"  - {f}")