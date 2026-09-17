import os
import numpy as np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.colors import LinearSegmentedColormap
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional
from enum import Enum


class Permission(Enum):
    READ = 4
    WRITE = 2
    EXECUTE = 1
    NONE = 0


class User:
    def __init__(self, name: str, uid: int, gid: int, groups: List[int] = None):
        self.name = name
        self.uid = uid
        self.gid = gid
        self.groups = groups or [gid]


@dataclass
class File:
    name: str
    owner_uid: int
    owner_gid: int
    permissions: Dict[str, int]  # 'owner': rwx bits, 'group': rwx bits, 'other': rwx bits
    inode: int = None
    
    def __post_init__(self):
        self.inode = hash(self.name) % 10000
    
    def get_perm_bits(self, user_type: str) -> int:
        """获取指定用户类型的权限位"""
        return self.permissions.get(user_type, 0)
    
    def check_permission(self, user: User, operation: str) -> bool:
        """检查用户是否有权限执行操作"""
        # root 特权门：uid=0 绕过整条判定链（对应内核 CAP_DAC_OVERRIDE，
        # 与本实验 viz.py 的 ACL 判定流程图一致）
        if user.uid == 0:
            return True
        # 确定用户类型
        if user.uid == self.owner_uid:
            user_type = 'owner'
        elif user.gid == self.owner_gid or (user.groups and self.owner_gid in user.groups):
            user_type = 'group'
        else:
            user_type = 'other'
        
        perm_bits = self.get_perm_bits(user_type)
        
        # 操作映射
        op_bits = {
            'read': Permission.READ.value,
            'write': Permission.WRITE.value,
            'execute': Permission.EXECUTE.value
        }
        
        return (perm_bits & op_bits.get(operation, 0)) != 0
    
    def chmod_symbolic(self, mode: str) -> bool:
        """符号模式 chmod: u+rwx, g-w, o=r, a+x 等"""
        try:
            parts = mode.split(',')
            for part in parts:
                part = part.strip()
                if '+' in part:
                    who, perms = part.split('+')
                    self._add_permission(who, perms)
                elif '-' in part:
                    who, perms = part.split('-')
                    self._remove_permission(who, perms)
                elif '=' in part:
                    who, perms = part.split('=')
                    self._set_permission(who, perms)
            return True
        except:
            return False
    
    def chmod_octal(self, oct_str: str) -> bool:
        """八进制模式 chmod: 755, 644 等"""
        try:
            if oct_str.startswith('0'):
                oct_val = int(oct_str, 8)
            else:
                oct_val = int(oct_str, 8)
            
            owner_bits = (oct_val >> 6) & 0x7
            group_bits = (oct_val >> 3) & 0x7
            other_bits = oct_val & 0x7
            
            self.permissions['owner'] = owner_bits
            self.permissions['group'] = group_bits
            self.permissions['other'] = other_bits
            return True
        except:
            return False
    
    def _add_permission(self, who: str, perms: str):
        users = self._parse_who(who)
        for user in users:
            for p in perms:
                if p == 'r':
                    self.permissions[user] |= Permission.READ.value
                elif p == 'w':
                    self.permissions[user] |= Permission.WRITE.value
                elif p == 'x':
                    self.permissions[user] |= Permission.EXECUTE.value
    
    def _remove_permission(self, who: str, perms: str):
        users = self._parse_who(who)
        for user in users:
            for p in perms:
                if p == 'r':
                    self.permissions[user] &= ~Permission.READ.value
                elif p == 'w':
                    self.permissions[user] &= ~Permission.WRITE.value
                elif p == 'x':
                    self.permissions[user] &= ~Permission.EXECUTE.value
    
    def _set_permission(self, who: str, perms: str):
        users = self._parse_who(who)
        for user in users:
            bits = 0
            for p in perms:
                if p == 'r':
                    bits |= Permission.READ.value
                elif p == 'w':
                    bits |= Permission.WRITE.value
                elif p == 'x':
                    bits |= Permission.EXECUTE.value
            self.permissions[user] = bits
    
    def _parse_who(self, who: str) -> List[str]:
        if who == 'u':
            return ['owner']
        elif who == 'g':
            return ['group']
        elif who == 'o':
            return ['other']
        elif who == 'a':
            return ['owner', 'group', 'other']
        else:
            return ['owner', 'group', 'other']
    
    def chown(self, uid: int = None, gid: int = None):
        if uid is not None:
            self.owner_uid = uid
        if gid is not None:
            self.owner_gid = gid
    
    def get_permission_string(self) -> str:
        perm_map = {4: 'r', 2: 'w', 1: 'x', 0: '-'}
        result = []
        for user_type in ['owner', 'group', 'other']:
            bits = self.permissions.get(user_type, 0)
            for bit in [4, 2, 1]:
                if bits & bit:
                    result.append(perm_map[bit])
                else:
                    result.append('-')
        return ''.join(result)
    
    def get_octal_string(self) -> str:
        owner = self.permissions.get('owner', 0)
        group = self.permissions.get('group', 0)
        other = self.permissions.get('other', 0)
        return f"{owner:o}{group:o}{other:o}"


def draw_permission_heatmap(files: List[File], users: List[User],
                           operations: List[str] = ['read', 'write', 'execute'],
                           filename: str = os.path.join(OUT_DIR, "permission_heatmap.png")):
    """绘制文件权限热力图并保存"""
    fig, axes = plt.subplots(1, len(files), figsize=(len(files) * 5, 6))
    
    if len(files) == 1:
        axes = [axes]
    
    for idx, file in enumerate(files):
        ax = axes[idx]
        
        # 构建权限矩阵: 用户 x 操作
        data = []
        user_labels = []
        
        for user in users:
            row = []
            user_labels.append(f"{user.name}\n(uid:{user.uid})")
            for op in operations:
                allowed = file.check_permission(user, op)
                row.append(1 if allowed else 0)
            data.append(row)
        
        data_array = np.array(data)
        
        colors = ['#FF6B6B', '#90EE90']
        cmap = LinearSegmentedColormap.from_list('perm_cmap', colors, N=2)
        
        im = ax.imshow(data_array, cmap=cmap, aspect='auto', vmin=0, vmax=1)
        
        ax.set_xticks(range(len(operations)))
        ax.set_yticks(range(len(users)))
        ax.set_xticklabels([op.capitalize() for op in operations])
        ax.set_yticklabels(user_labels)
        
        ax.set_xticks(np.arange(-0.5, len(operations), 1), minor=True)
        ax.set_yticks(np.arange(-0.5, len(users), 1), minor=True)
        ax.grid(which='minor', color='black', linestyle='-', linewidth=1)
        
        for i in range(len(users)):
            for j in range(len(operations)):
                value = data_array[i, j]
                text = '✓' if value == 1 else '✗'
                color = 'white' if value == 1 else 'black'
                ax.text(j, i, text, ha='center', va='center', color=color, fontsize=12, fontweight='bold')
        
        perm_str = file.get_permission_string()
        oct_str = file.get_octal_string()
        ax.set_title(f"{file.name}\n{perm_str} ({oct_str})", fontsize=12, fontweight='bold')
        ax.set_xlabel("Operations", fontsize=10)
        ax.set_ylabel("Users", fontsize=10)
    
    legend_elements = [
        mpatches.Patch(color='#90EE90', label='Allowed (✓)'),
        mpatches.Patch(color='#FF6B6B', label='Denied (✗)')
    ]
    plt.legend(handles=legend_elements, loc='upper right', bbox_to_anchor=(1.15, 1.0))
    
    plt.suptitle("File Permission Heatmap\n(Green=Allowed, Red=Denied)", fontsize=16, fontweight='bold')
    plt.tight_layout()
    
    # 保存图片
    plt.savefig(filename, dpi=200, bbox_inches='tight')
    print(f"[SAVED] Permission heatmap saved to: {filename}")

    return filename


def run_demo():
    """运行权限管理演示"""
    print("=" * 60)
    print("FILE PERMISSION AND ACCESS CONTROL DEMO")
    print("=" * 60)
    
    # 创建用户
    users = [
        User("root", 0, 0),
        User("alice", 1000, 1000),
        User("bob", 1001, 1001),
        User("charlie", 1002, 1000),
        User("dave", 1003, 1002),
    ]
    
    # 创建文件
    file1 = File(
        name="file1.txt",
        owner_uid=1000,
        owner_gid=1000,
        permissions={
            'owner': Permission.READ.value | Permission.WRITE.value,
            'group': Permission.READ.value,
            'other': Permission.NONE.value
        }
    )
    
    file2 = File(
        name="file2.sh",
        owner_uid=1000,
        owner_gid=1000,
        permissions={
            'owner': Permission.READ.value | Permission.WRITE.value | Permission.EXECUTE.value,
            'group': Permission.READ.value | Permission.EXECUTE.value,
            'other': Permission.READ.value
        }
    )
    
    print("\n--- INITIAL PERMISSIONS ---")
    for file in [file1, file2]:
        print(f"{file.name}: {file.get_permission_string()} ({file.get_octal_string()})")
    
    print("\n--- PERMISSION CHECKS ---")
    for user in users:
        print(f"\nUser: {user.name} (uid:{user.uid}, gid:{user.gid})")
        for file in [file1, file2]:
            print(f"  {file.name}:")
            for op in ['read', 'write', 'execute']:
                allowed = file.check_permission(user, op)
                status = "✓ ALLOWED" if allowed else "✗ DENIED"
                print(f"    {op}: {status}")
    
    print("\n" + "=" * 50)
    print("CHMOD DEMONSTRATION")
    print("=" * 50)
    
    print("\n[1] Symbolic mode: u+wx")
    file1.chmod_symbolic("u+wx")
    print(f"file1.txt: {file1.get_permission_string()} ({file1.get_octal_string()})")
    
    print("\n[2] Symbolic mode: g+r")
    file1.chmod_symbolic("g+r")
    print(f"file1.txt: {file1.get_permission_string()} ({file1.get_octal_string()})")
    
    print("\n[3] Symbolic mode: o=r")
    file1.chmod_symbolic("o=r")
    print(f"file1.txt: {file1.get_permission_string()} ({file1.get_octal_string()})")
    
    print("\n[4] Octal mode: 755")
    file2.chmod_octal("755")
    print(f"file2.sh: {file2.get_permission_string()} ({file2.get_octal_string()})")
    
    print("\n[5] Octal mode: 644")
    file2.chmod_octal("644")
    print(f"file2.sh: {file2.get_permission_string()} ({file2.get_octal_string()})")
    
    print("\n" + "=" * 50)
    print("CHOWN DEMONSTRATION")
    print("=" * 50)
    
    print("\nBefore chown:")
    print(f"file1.txt: owner={file1.owner_uid}, group={file1.owner_gid}")
    
    file1.chown(uid=1001, gid=1001)
    print("\nAfter chown(uid=1001, gid=1001):")
    print(f"file1.txt: owner={file1.owner_uid}, group={file1.owner_gid}")
    
    print("\n--- PERMISSION CHECKS AFTER CHOWN ---")
    for user in users:
        print(f"\nUser: {user.name} (uid:{user.uid}, gid:{user.gid})")
        allowed = file1.check_permission(user, 'read')
        status = "✓ ALLOWED" if allowed else "✗ DENIED"
        print(f"  file1.txt read: {status}")
    
    print("\n" + "=" * 50)
    print("DRAWING PERMISSION HEATMAP...")
    print("=" * 50)
    
    # 创建演示文件
    demo_files = [
        File(
            name="private.txt",
            owner_uid=1000,
            owner_gid=1000,
            permissions={'owner': 7, 'group': 0, 'other': 0}
        ),
        File(
            name="shared.txt",
            owner_uid=1000,
            owner_gid=1000,
            permissions={'owner': 7, 'group': 5, 'other': 4}
        ),
        File(
            name="public.txt",
            owner_uid=1000,
            owner_gid=1000,
            permissions={'owner': 7, 'group': 7, 'other': 7}
        ),
        File(
            name="readonly.txt",
            owner_uid=1000,
            owner_gid=1000,
            permissions={'owner': 4, 'group': 4, 'other': 4}
        ),
    ]
    
    # 绘制并保存热力图
    draw_permission_heatmap(demo_files, users[:3], filename=os.path.join(OUT_DIR, "permission_heatmap.png"))
    
    # 额外绘制一个不同用户组合的图
    print("\n[SAVING] Additional heatmap with different users...")
    demo_users = [
        User("alice", 1000, 1000),
        User("bob", 1001, 1001),
        User("charlie", 1002, 1000),
    ]
    draw_permission_heatmap(demo_files[:2], demo_users, filename=os.path.join(OUT_DIR, "permission_heatmap_extra.png"))


if __name__ == "__main__":
    run_demo()
    print("\n" + "=" * 60)
    print("Demo Complete!")
    print("Images saved:")
    print("  - permission_heatmap.png")
    print("  - permission_heatmap_extra.png")