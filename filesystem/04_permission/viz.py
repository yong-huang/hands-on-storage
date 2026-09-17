"""文件权限可视化：权限矩阵 + 权限位分解 + ACL 访问判定流程"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np

from permission import User, File, Permission

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")   # 运行产物（PNG）统一写到这里
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    # ---- 构建演示数据 ----
    root = User('root', uid=0, gid=0, groups=[])
    alice = User('alice', uid=1000, gid=100, groups=[100, 200])
    bob = User('bob', uid=1001, gid=100, groups=[100])
    charlie = User('charlie', uid=1002, gid=200, groups=[200])
    dave = User('dave', uid=1003, gid=300, groups=[])

    files = [
        File('/etc/passwd', owner_uid=0, owner_gid=0, permissions={'owner': 6, 'group': 4, 'others': 4}),
        File('/home/alice/doc.txt', owner_uid=1000, owner_gid=100,
             permissions={'owner': 6, 'group': 4, 'others': 0}),
        File('/shared/project', owner_uid=1000, owner_gid=100,
             permissions={'owner': 7, 'group': 6, 'others': 5}),
        File('/var/log/syslog', owner_uid=0, owner_gid=0,
             permissions={'owner': 6, 'group': 4, 'others': 0}),
    ]

    users = [root, alice, bob, charlie, dave]
    operations = ['read', 'write', 'execute']

    # ---- Fig 1: 权限矩阵热力图 ----
    fig1, axes1 = plt.subplots(2, 2, figsize=(16, 12))
    axes1 = axes1.flatten()

    perm_cmap = np.array([[0.85, 0.27, 0.16],  # denied - red
                          [0.33, 0.66, 0.43]])  # allowed - green

    for fidx, file in enumerate(files):
        ax = axes1[fidx]
        matrix = np.zeros((len(users), len(operations)))

        for uidx, user in enumerate(users):
            for oidx, op in enumerate(operations):
                allowed = file.check_permission(user, op)
                matrix[uidx, oidx] = 1.0 if allowed else 0.0

        # 绘制
        for uidx in range(len(users)):
            for oidx in range(len(operations)):
                color = perm_cmap[int(matrix[uidx, oidx])]
                rect = plt.Rectangle((oidx, len(users) - 1 - uidx), 1, 1,
                                      facecolor=color, edgecolor='white', linewidth=2)
                ax.add_patch(rect)
                symbol = '✓' if matrix[uidx, oidx] else '✗'
                ax.text(oidx + 0.5, len(users) - 1 - uidx + 0.5, symbol,
                        ha='center', va='center', fontsize=16,
                        color='white', fontweight='bold')

        ax.set_xlim(-0.5, len(operations) + 1.5)
        ax.set_ylim(-0.5, len(users) + 0.5)

        # 行列标签
        ax.set_xticks([i + 0.5 for i in range(len(operations))])
        ax.set_xticklabels([op.upper() for op in operations], fontsize=10)
        ax.set_yticks([len(users) - 1 - i + 0.5 for i in range(len(users))])
        ax.set_yticklabels([f'{u.name} (uid={u.uid})' for u in users], fontsize=9)

        # 标题
        perm_str = file.get_permission_string()
        octal = file.get_octal_string()
        ax.set_title(f'{file.name}\n{perm_str}  ({octal})', fontsize=10, fontweight='bold')

    # 全局图例
    fig1.legend(
        handles=[mpatches.Patch(color=perm_cmap[1], label='Granted'),
                 mpatches.Patch(color=perm_cmap[0], label='Denied')],
        loc='lower center', ncol=2, fontsize=12,
        bbox_to_anchor=(0.5, -0.02), framealpha=0.9)

    fig1.suptitle('Unix File Permission Matrix', fontsize=16, fontweight='bold', y=1.02)
    fig1.tight_layout()
    fig1.savefig(os.path.join(OUT_DIR, 'viz_matrix.png'), dpi=150, bbox_inches='tight')

    # ---- Fig 2: 权限位分解图 (rwx 二进制) ----
    fig2, (ax2a, ax2b) = plt.subplots(1, 2, figsize=(16, 7))

    # 左: 单个文件的权限位分解
    sample_file = files[2]  # /shared/project rwxrw-r-x
    categories = ['owner', 'group', 'others']
    bits_labels = ['r', 'w', 'x']
    cat_colors = ['#4c72b0', '#55a868', '#c44e52']

    for ci, cat in enumerate(categories):
        perm_val = file.get_perm_bits(cat)
        for bi, bit_label in enumerate(bits_labels):
            bit_val = (perm_val >> (2 - bi)) & 1
            x = ci * 4 + bi
            color = cat_colors[ci] if bit_val else '#dddddd'
            rect = plt.Rectangle((x, 0), 0.8, 1, facecolor=color,
                                  edgecolor='white', linewidth=2)
            ax2a.add_patch(rect)
            ax2a.text(x + 0.4, 0.5, bit_label if bit_val else '-',
                      ha='center', va='center', fontsize=20,
                      color='white' if bit_val else '#999', fontweight='bold')
            # 位值
            ax2a.text(x + 0.4, -0.3, str(bit_val),
                      ha='center', va='center', fontsize=9, color='gray')

        # 分类标签
        ax2a.text(ci * 4 + 1, 1.3, cat.upper(), ha='center', fontsize=11,
                  fontweight='bold', color=cat_colors[ci])
        # 数值
        ax2a.text(ci * 4 + 1, -0.9, str(file.get_perm_bits(cat)),
                  ha='center', fontsize=14, fontweight='bold', color=cat_colors[ci])

    ax2a.set_xlim(-0.5, 12)
    ax2a.set_ylim(-1.2, 2)
    ax2a.axis('off')
    ax2a.set_title(f'Permission Bits: {file.name}\n{file.get_permission_string()} = '
                  f'o{file.get_octal_string()}', fontsize=12, fontweight='bold')

    # 右: 所有文件的权限对比柱状图
    x_pos = np.arange(len(files))
    width = 0.2
    for ci, cat in enumerate(categories):
        vals = [f.get_perm_bits(cat) for f in files]
        short_names = [f.name.split('/')[-1] for f in files]
        bars = ax2b.bar(x_pos + (ci - 1) * width, vals, width,
                        label=cat, color=cat_colors[ci], edgecolor='white')
        for bar, val in zip(bars, vals):
            ax2b.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.1,
                      str(val), ha='center', fontsize=8)

    ax2b.set_xticks(x_pos)
    ax2b.set_xticklabels([f.name.split('/')[-1] for f in files], fontsize=9, rotation=15)
    ax2b.set_ylabel('Permission Bits Value')
    ax2b.set_title('Permission Bits by Category')
    ax2b.set_ylim(0, 8)
    ax2b.legend()
    ax2b.grid(axis='y', alpha=0.3)

    fig2.tight_layout()
    fig2.savefig(os.path.join(OUT_DIR, 'viz_bits.png'), dpi=150)

    # ---- Fig 3: ACL 访问判定流程图 ----
    fig3, ax3 = plt.subplots(figsize=(16, 9))
    ax3.set_xlim(-1, 11)
    ax3.set_ylim(-1, 10)
    ax3.axis('off')

    def draw_decision_box(ax, x, y, w, h, text, color='#4c72b0'):
        box = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                              boxstyle="round,pad=0.1",
                              facecolor=color, edgecolor='white', linewidth=2)
        ax.add_patch(box)
        ax.text(x, y, text, ha='center', va='center', fontsize=10,
                color='white', fontweight='bold')

    def draw_arrow(ax, x1, y1, x2, y2, label=''):
        ax.annotate('', xy=(x2, y2), xytext=(x1, y1),
                     arrowprops=dict(arrowstyle='->', color='#666', lw=2))
        if label:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            ax.text(mx + 0.15, my, label, fontsize=9, color='#555', fontstyle='italic')

    # 流程
    draw_decision_box(ax3, 2, 9, 3, 0.8, 'request(user, file, op)')
    draw_arrow(ax3, 3.5, 8.6, 2, 8.0, '')

    draw_decision_box(ax3, 2, 7.5, 3, 0.8, 'user.uid == 0?', '#c44e52')
    draw_arrow(ax3, 0.5, 7.5, 0.5, 6.5, 'Yes')
    draw_decision_box(ax3, 0.5, 6, 2, 0.7, 'GRANT\n(root)', '#55a868')

    draw_arrow(ax3, 3.5, 7.5, 5.5, 7.5, 'No')
    draw_decision_box(ax3, 7, 7.5, 3, 0.8, 'user.uid == owner?', '#c44e52')
    draw_arrow(ax3, 5.5, 7.1, 5.5, 6.5, 'Yes')
    draw_decision_box(ax3, 5.5, 6, 2.2, 0.7, 'Check owner bits', '#4c72b0')

    draw_arrow(ax3, 8.5, 7.5, 8.5, 6.5, 'No')
    draw_decision_box(ax3, 8.5, 7.5, 0, 0, '')  # skip

    # group check
    draw_arrow(ax3, 7, 7.1, 7, 5.5, 'No')
    draw_decision_box(ax3, 7, 5, 3, 0.8, 'user.gid == file.gid\nor in groups?', '#c44e52')
    draw_arrow(ax3, 5.5, 5, 5.5, 4, 'Yes')
    draw_decision_box(ax3, 5.5, 3.5, 2.2, 0.7, 'Check group bits', '#4c72b0')

    draw_arrow(ax3, 8.5, 4.6, 8.5, 3.5, 'No')
    draw_decision_box(ax3, 8.5, 3, 2, 0.7, 'Check others bits', '#4c72b0')

    # 结果
    draw_decision_box(ax3, 3, 1.5, 2.5, 0.7, 'GRANT', '#55a868')
    draw_decision_box(ax3, 6.5, 1.5, 2.5, 0.7, 'DENY', '#c44e52')
    draw_decision_box(ax3, 10, 3, 1.5, 0.7, '', '#c44e52')

    # arrows to results
    for sx in [5.5, 8.5]:
        draw_arrow(ax3, sx, 3.1, 3.5, 1.9, 'match')
        draw_arrow(ax3, sx, 3.1, 7, 1.9, 'no match')

    # 位权说明
    ax3.add_patch(mpatches.FancyBboxPatch(
        (9, 0.5), 1.8, 4, boxstyle="round,pad=0.1",
        facecolor='#f9f9f9', edgecolor='#ddd'))
    ax3.text(9.9, 4.2, 'Bit Values', ha='center', fontsize=10, fontweight='bold')
    bit_info = [('r', '4'), ('w', '2'), ('x', '1')]
    for i, (b, v) in enumerate(bit_info):
        y = 3.5 - i * 0.8
        ax3.text(9.5, y, f'{b} = {v}', fontsize=10, fontfamily='monospace', color='#555')

    ax3.set_title('Unix Permission Access Check Flow', fontsize=15,
                 fontweight='bold', pad=15)
    fig3.tight_layout()
    fig3.savefig(os.path.join(OUT_DIR, 'viz_acl_flow.png'), dpi=150)

    print("Saved: viz_matrix.png, viz_bits.png, viz_acl_flow.png")


if __name__ == '__main__':
    main()
