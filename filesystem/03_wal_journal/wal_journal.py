import time
import uuid
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from enum import Enum
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import Rectangle
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


class TransactionStatus(Enum):
    ACTIVE = "active"
    COMMITTED = "committed"
    ABORTED = "aborted"
    PENDING = "pending"


@dataclass
class LogRecord:
    """日志记录"""
    transaction_id: str
    operation: str  # 'write' or 'commit' or 'abort'
    block_id: Optional[int] = None
    old_data: Optional[str] = None
    new_data: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    status: TransactionStatus = TransactionStatus.ACTIVE


class Journal:
    """预写日志管理器"""
    
    def __init__(self):
        self.logs: List[LogRecord] = []
        self.transactions: Dict[str, List[LogRecord]] = {}
        self.data_store: Dict[int, str] = {}  # 模拟磁盘数据
        self.transaction_status: Dict[str, TransactionStatus] = {}
        self.recovery_needed = False
        self.current_txn = None
    
    def begin(self) -> str:
        """开始一个新事务"""
        txn_id = str(uuid.uuid4())[:8]
        self.transaction_status[txn_id] = TransactionStatus.ACTIVE
        self.transactions[txn_id] = []
        self.current_txn = txn_id
        print(f"[BEGIN] Transaction {txn_id} started")
        return txn_id
    
    def write(self, txn_id: str, block_id: int, data: str) -> bool:
        """写操作：先写日志，后写数据"""
        if txn_id not in self.transaction_status:
            print(f"[ERROR] Transaction {txn_id} not found")
            return False
        
        if self.transaction_status[txn_id] != TransactionStatus.ACTIVE:
            print(f"[ERROR] Transaction {txn_id} is not active")
            return False
        
        # 获取旧数据（用于回滚）
        old_data = self.data_store.get(block_id, None)
        
        # 创建日志记录
        log = LogRecord(
            transaction_id=txn_id,
            operation='write',
            block_id=block_id,
            old_data=old_data,
            new_data=data
        )
        
        # 写入日志（预写日志）
        self.logs.append(log)
        self.transactions[txn_id].append(log)
        
        # 写入数据（实际写操作）
        self.data_store[block_id] = data
        
        print(f"[WRITE] Txn {txn_id}: Block {block_id} = '{data}' (old: '{old_data}')")
        return True
    
    def commit(self, txn_id: str) -> bool:
        """提交事务"""
        if txn_id not in self.transaction_status:
            print(f"[ERROR] Transaction {txn_id} not found")
            return False
        
        if self.transaction_status[txn_id] != TransactionStatus.ACTIVE:
            print(f"[ERROR] Transaction {txn_id} is not active")
            return False
        
        # 创建提交日志记录
        commit_log = LogRecord(
            transaction_id=txn_id,
            operation='commit',
            status=TransactionStatus.COMMITTED
        )
        self.logs.append(commit_log)
        self.transactions[txn_id].append(commit_log)
        self.transaction_status[txn_id] = TransactionStatus.COMMITTED
        
        print(f"[COMMIT] Transaction {txn_id} committed")
        return True
    
    def rollback(self, txn_id: str) -> bool:
        """回滚事务：撤销所有写操作"""
        if txn_id not in self.transaction_status:
            print(f"[ERROR] Transaction {txn_id} not found")
            return False
        
        if self.transaction_status[txn_id] == TransactionStatus.COMMITTED:
            print(f"[ERROR] Cannot rollback committed transaction {txn_id}")
            return False
        
        # 从后往前回滚
        for log in reversed(self.transactions.get(txn_id, [])):
            if log.operation == 'write':
                # 恢复旧数据
                if log.old_data is not None:
                    self.data_store[log.block_id] = log.old_data
                    print(f"[ROLLBACK] Restored block {log.block_id} = '{log.old_data}'")
                else:
                    if log.block_id in self.data_store:
                        del self.data_store[log.block_id]
                        print(f"[ROLLBACK] Removed block {log.block_id}")
        
        # 创建回滚日志
        abort_log = LogRecord(
            transaction_id=txn_id,
            operation='abort',
            status=TransactionStatus.ABORTED
        )
        self.logs.append(abort_log)
        self.transactions[txn_id].append(abort_log)
        self.transaction_status[txn_id] = TransactionStatus.ABORTED
        
        print(f"[ROLLBACK] Transaction {txn_id} rolled back")
        return True
    
    def simulate_crash(self):
        """模拟系统崩溃"""
        print("\n" + "=" * 50)
        print("[CRASH] System crashed! Simulating crash...")
        print("=" * 50 + "\n")
        self.recovery_needed = True
        
        # 保存当前数据状态作为崩溃点
        self.crash_data = self.data_store.copy()
        self.crash_logs = self.logs.copy()
        
        # 清空内存数据（模拟丢失）
        self.data_store.clear()
    
    def recover(self) -> bool:
        """从日志恢复：重放已提交的事务，回滚未提交的"""
        if not self.recovery_needed:
            print("[RECOVER] No recovery needed")
            return True
        
        print("\n" + "=" * 50)
        print("[RECOVER] Starting recovery from journal...")
        print("=" * 50)
        
        # 分析日志，找出提交和未提交的事务
        committed_txns = set()
        active_txns = set()
        
        for log in self.logs:
            if log.operation == 'commit':
                committed_txns.add(log.transaction_id)
            elif log.operation == 'write':
                active_txns.add(log.transaction_id)
        
        # 已提交的事务
        for log in self.logs:
            if log.operation == 'write' and log.transaction_id in committed_txns:
                self.data_store[log.block_id] = log.new_data
                print(f"[REDO] Txn {log.transaction_id}: Block {log.block_id} = '{log.new_data}'")
        
        # 未提交的事务：回滚
        for log in self.logs:
            if log.operation == 'write' and log.transaction_id not in committed_txns:
                if log.transaction_id in self.transactions:
                    # 回滚写入
                    for write_log in reversed(self.transactions.get(log.transaction_id, [])):
                        if write_log.operation == 'write':
                            if write_log.old_data is not None:
                                self.data_store[write_log.block_id] = write_log.old_data
                                print(f"[UNDO] Txn {log.transaction_id}: Restored block {write_log.block_id} = '{write_log.old_data}'")
                            else:
                                if write_log.block_id in self.data_store:
                                    del self.data_store[write_log.block_id]
                                    print(f"[UNDO] Txn {log.transaction_id}: Removed block {write_log.block_id}")
                    self.transaction_status[log.transaction_id] = TransactionStatus.ABORTED
                    print(f"[UNDO] Transaction {log.transaction_id} rolled back during recovery")
        
        self.recovery_needed = False
        print("\n[RECOVER] Recovery complete!")
        return True
    
    def get_status(self) -> Dict:
        """获取当前状态"""
        return {
            'total_logs': len(self.logs),
            'active_txns': [tid for tid, status in self.transaction_status.items() 
                          if status == TransactionStatus.ACTIVE],
            'committed_txns': [tid for tid, status in self.transaction_status.items() 
                            if status == TransactionStatus.COMMITTED],
            'aborted_txns': [tid for tid, status in self.transaction_status.items() 
                           if status == TransactionStatus.ABORTED],
            'data_store': self.data_store
        }
    
    def draw_journal_diagram(self, title: str = "Journal Log Sequence", filename: Optional[str] = None):
        """绘制日志序列图并保存"""
        fig, axes = plt.subplots(2, 1, figsize=(16, 10))
        
        # 主图：事务和日志序列
        ax1 = axes[0]
        
        # 收集所有事务
        txns = list(self.transactions.keys())
        if not txns:
            ax1.text(0.5, 0.5, "No transactions to display", 
                    ha='center', va='center', transform=ax1.transAxes)
            plt.tight_layout()
            if filename:
                plt.savefig(filename, dpi=200, bbox_inches='tight')
            return
        
        # 绘制时间线
        y_positions = {}
        for i, txn in enumerate(txns):
            y_positions[txn] = -i * 1.5
        
        # 颜色映射
        status_colors = {
            TransactionStatus.ACTIVE: '#FFD700',
            TransactionStatus.COMMITTED: '#90EE90',
            TransactionStatus.ABORTED: '#FF6B6B',
            TransactionStatus.PENDING: '#87CEEB'
        }
        
        # 绘制每个事务的日志记录
        max_time = 0
        
        for txn_id, logs in self.transactions.items():
            y = y_positions[txn_id]
            status = self.transaction_status.get(txn_id, TransactionStatus.PENDING)
            color = status_colors.get(status, '#CCCCCC')
            
            # 绘制事务行
            ax1.axhline(y=y, color='gray', linewidth=0.5, alpha=0.3)
            
            # 绘制日志记录
            for j, log in enumerate(logs):
                x = j * 1.2
                if log.operation == 'write':
                    rect = Rectangle((x - 0.4, y - 0.4), 0.8, 0.8, 
                                   facecolor='#87CEEB', edgecolor='black', alpha=0.8)
                    ax1.add_patch(rect)
                    ax1.text(x, y, f"W{log.block_id}", ha='center', va='center', fontsize=8)
                elif log.operation == 'commit':
                    rect = Rectangle((x - 0.4, y - 0.4), 0.8, 0.8,
                                   facecolor='#90EE90', edgecolor='black', alpha=0.8)
                    ax1.add_patch(rect)
                    ax1.text(x, y, "C", ha='center', va='center', fontsize=8, fontweight='bold')
                elif log.operation == 'abort':
                    rect = Rectangle((x - 0.4, y - 0.4), 0.8, 0.8,
                                   facecolor='#FF6B6B', edgecolor='black', alpha=0.8)
                    ax1.add_patch(rect)
                    ax1.text(x, y, "A", ha='center', va='center', fontsize=8, fontweight='bold')
                
                max_time = max(max_time, x)
            
            # 事务标签
            label = f"{txn_id} ({status.value})"
            if status == TransactionStatus.COMMITTED:
                label += " ✓"
            elif status == TransactionStatus.ABORTED:
                label += " ✗"
            ax1.text(-0.8, y, label, ha='right', va='center', fontsize=9, fontweight='bold')
        
        ax1.set_xlim(-1.5, max_time + 1.5)
        ax1.set_ylim(-len(txns) * 1.5 - 0.5, 1)
        ax1.set_xlabel("Log Sequence", fontsize=12)
        ax1.set_ylabel("Transactions", fontsize=12)
        ax1.set_title(f"Journal Log Sequence - {title}", fontsize=14, fontweight='bold')
        ax1.set_xticks([])
        ax1.grid(True, alpha=0.2)
        
        # 图例
        legend_elements = [
            mpatches.Patch(color='#87CEEB', label='Write Operation'),
            mpatches.Patch(color='#90EE90', label='Committed'),
            mpatches.Patch(color='#FF6B6B', label='Aborted'),
            mpatches.Patch(color='#FFD700', label='Active (In Progress)')
        ]
        ax1.legend(handles=legend_elements, loc='upper right', fontsize=10)
        
        # 第二张图：数据状态
        ax2 = axes[1]
        ax2.axis('off')
        
        # 显示数据存储状态
        data_text = "Data Store Status:\n" + "\n".join([f"  Block {k}: '{v}'" for k, v in sorted(self.data_store.items())])
        
        if self.data_store:
            ax2.text(0.05, 0.5, data_text, fontsize=10, verticalalignment='center',
                    bbox=dict(boxstyle='round', facecolor='#F0F0F0', edgecolor='gray'))
        else:
            ax2.text(0.5, 0.5, "Data store is empty", ha='center', va='center',
                    fontsize=12, style='italic')
        
        # 添加恢复状态
        if hasattr(self, 'recovery_needed') and self.recovery_needed:
            ax2.text(0.5, 0.85, "⚠️  Recovery Needed - System Crashed!", 
                    ha='center', fontsize=12, color='red', fontweight='bold',
                    transform=ax2.transAxes)
        else:
            ax2.text(0.5, 0.85, "✓ System Stable", 
                    ha='center', fontsize=12, color='green', fontweight='bold',
                    transform=ax2.transAxes)
        
        plt.suptitle("Write-Ahead Logging (WAL) Journal Visualization", fontsize=16, fontweight='bold')
        plt.tight_layout()
        
        # 保存图片
        if filename is None:
            filename = os.path.join(OUT_DIR, f"journal_{title.replace(' ', '_')}.png")
        plt.savefig(filename, dpi=200, bbox_inches='tight')
        print(f"[SAVED] Diagram saved to: {filename}")

        return filename


def run_simulation():
    """运行WAL日志模拟"""
    print("=" * 60)
    print("WRITE-AHEAD LOGGING (WAL) SIMULATION")
    print("=" * 60)
    
    journal = Journal()
    
    # 场景1: 正常事务
    print("\n--- SCENARIO 1: Normal Transaction ---")
    txn1 = journal.begin()
    journal.write(txn1, 1, "Hello")
    journal.write(txn1, 2, "World")
    journal.commit(txn1)
    
    # 场景2: 事务回滚
    print("\n--- SCENARIO 2: Transaction Rollback ---")
    txn2 = journal.begin()
    journal.write(txn2, 3, "Data1")
    journal.write(txn2, 4, "Data2")
    journal.rollback(txn2)
    
    # 场景3: 模拟崩溃和恢复
    print("\n--- SCENARIO 3: Crash and Recovery ---")
    txn3 = journal.begin()
    journal.write(txn3, 5, "Important")
    journal.write(txn3, 6, "Data")
    # 不提交，模拟未完成的事务
    
    txn4 = journal.begin()
    journal.write(txn4, 7, "Critical")
    journal.write(txn4, 8, "Info")
    journal.commit(txn4)
    
    # 显示当前状态
    print("\n" + "=" * 50)
    print("CURRENT STATE BEFORE CRASH:")
    print(f"Data store: {journal.data_store}")
    status = journal.get_status()
    print(f"Transactions: Committed={len(status['committed_txns'])}, "
          f"Active={len(status['active_txns'])}, "
          f"Aborted={len(status['aborted_txns'])}")
    
    # 绘制日志序列图并保存
    print("\n[Saving] Drawing before crash diagram...")
    journal.draw_journal_diagram("Before_Crash", os.path.join(OUT_DIR, "journal_before_crash.png"))
    
    # 模拟崩溃
    journal.simulate_crash()
    
    # 显示崩溃后状态
    print("\nSTATE AFTER CRASH (memory cleared):")
    print(f"Data store: {journal.data_store}")
    
    # 恢复
    journal.recover()
    
    # 显示恢复后状态
    print("\n" + "=" * 50)
    print("FINAL STATE AFTER RECOVERY:")
    print(f"Data store: {journal.data_store}")
    status = journal.get_status()
    print(f"Transactions: Committed={len(status['committed_txns'])}, "
          f"Active={len(status['active_txns'])}, "
          f"Aborted={len(status['aborted_txns'])}")
    
    # 绘制恢复后的日志序列图并保存
    print("\n[Saving] Drawing after recovery diagram...")
    journal.draw_journal_diagram("After_Recovery", os.path.join(OUT_DIR, "journal_after_recovery.png"))
    
    return journal


if __name__ == "__main__":
    journal = run_simulation()
    print("\n" + "=" * 60)
    print("Simulation Complete!")
    print("Images saved:")
    print("  - journal_before_crash.png")
    print("  - journal_after_recovery.png")