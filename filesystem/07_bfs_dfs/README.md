# 07 · 目录树遍历：队列与栈决定遍历性格

> MinFS 的 `ls` 一层一层往下翻目录——但如果要"列出整棵树"或"找出最大的那个
> 文件"，就得把整棵树走一遍。走法有两种：**队列驱动的 BFS**（一层扫完再下层）
> 和**栈驱动的 DFS**（一头扎到底再回头）。`find` 的默认观感与 `-depth`、
> 拷贝目录时先拷哪层，本质都是这对选择。

## 1. 为什么需要它

目录树是文件系统的骨架，"遍历"是骨架上的第一类高频动作：全文检索（BFS 先扫
浅层大目录）、递归删除（DFS 到底再删父）、`du` 统计（后序遍历）。选错走法
不只是顺序难看——删除场景用 BFS 会先删父目录，孩子全成孤儿；缓存预热用 DFS
会把一条路径全部拉进缓存而冷落其余大目录。

本实验用 40 行核心代码把两种遍历写出来，并在同一棵固定随机树（种子 42）
上验证它们的**性格差异**与**完备性**：顺序不同，集合相同。

## 2. 总览：核心机制一图看懂

![两种遍历](images/traversal.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/07_bfs_dfs/images/traversal.html)
> （或本地打开 [`images/traversal.html`](images/traversal.html)）。

看图方法：同一个根目录，两种数据结构分岔——FIFO 队列 `popleft()` 让先入队的
先展开，天然按层推进；LIFO 栈 `pop()` 让最新发现的孩子先下潜。两条路访问的
是**同一集合**，差别只在顺序。

一句话心智模型：**队列给层序，栈给深度——数据结构决定遍历性格。**

## 3. 快速开始

```bash
./bfs_dfs.sh              # 一条龙：apply(遍历) -> observe(出图) -> verify(断言) -> clean
./bfs_dfs.sh verify       # 只跑断言：分层单调 / 首链到底 / 完备 / 局部性
```

apply 的真实输出（树 20 个节点，种子 42）：

```
--- BFS 层序（队列）前 12 个 ---
  dir1 -> file1.txt -> dir2 -> dir3 -> file2.txt -> dir4 -> file6.txt -> dir6 ...

--- DFS 先序（栈）前 12 个 ---
  dir1 -> file1.txt -> dir2 -> file2.txt -> dir3 -> dir4 -> file3.txt -> dir5 ...

[BFS 性质] level 序列单调不减: True
[共性] 两者访问的节点集合相同: True
```

verify 步骤的真实输出：

```
[PASS] BFS 分层单调: level 序列全程不减——find 不带 -depth 的默认观感
[PASS] DFS 首链到底: 第二个访问的节点是根的直接孩子（沿链下潜）
[PASS] 完备性: 两种遍历访问同一集合、各节点恰好一次
[PASS] 局部性: DFS 相邻父子对 8 处 >= BFS 的 4 处（深优先的'局部性'来源）
4/4 断言通过 —— 队列给层序，栈给深度，数据结构决定遍历性格
```

observe 产出图（`output/viz_traversal.png`）：同一棵树并排两幅，节点编号 =
访问次序，色圈深浅 = 先后。左图编号沿水平层扫过，右图编号沿最左链下潜。

## 4. 核心概念

### BFS：队列的层序世界

`deque.popleft()` 的 FIFO 语义保证"第 k 层全部出队后，第 k+1 层才开始"。
验证方法：给每个节点标注深度，断言 BFS 序列的 level 值**单调不减**——
这是层序的数学定义，也是最常用的正确性检查。

### DFS：栈的深度世界

`list.pop()` 的 LIFO 语义让"最新发现的孩子"优先展开。孩子要**倒序入栈**
才能让首个孩子先出栈（先序）。DFS 的天然副产物是**局部性**：父子节点在
访问序列里紧挨着——`rm -rf` 沿途删除就是吃这个红利。

验证方法：统计访问序列里"相邻父子对"的密度，DFS 显著高于 BFS。

### 完备性：顺序不同，集合相同

两种遍历都是"每节点恰好一次"的全覆盖遍历。这一点用 `id()` 集合相等来断言——
顺序可以吵，覆盖不能输。

易错点：图要打 visited 标记防环，树不用（父指针唯一，天然无环）。目录树
若有硬链接形成环呢？——不会，硬链接只对文件，目录硬链接被 Unix 禁止（实验 01）。

## 5. 关键代码

```python
def bfs(root):
    order, queue = [], deque([root])
    while queue:
        node = queue.popleft()        # 队头出：层的来源
        order.append(node)
        queue.extend(node.children)   # 孩子进队尾
    return order

def dfs(root):
    order, stack = [], [root]
    while stack:
        node = stack.pop()            # 栈顶弹：深度的来源
        order.append(node)
        stack.extend(reversed(node.children))  # 倒序入栈 = 首孩先出
    return order
```

坑清单：

- DFS 忘了 `reversed()`，遍历会变成"从最右孩子开始"——先序性质悄悄反转；
- 递归写法在深目录（嵌套上万层）会爆 Python 栈（默认 1000 层），显式栈不炸；
- BFS/DFS 只保证**访问**顺序，输出的排序（`os.scandir` 顺序、字典序）是
  另一件事——`find | sort` 的 sort 是你加的，不是遍历给的。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── bfs_dfs.sh                         # 主演示脚本：apply/observe/verify/clean
├── bfs_dfs.py                         # 核心：建树 + BFS/DFS + 性质检查
├── viz.py                             # 独立可视化：遍历顺序标注的树形对比
├── images/
│   ├── traversal.workflow.json        # 图源（Typed JSON IR）
│   ├── traversal.html                 # 交互版流程图
│   └── traversal.svg                  # 双主题矢量版（README 内嵌）
└── output/
    └── viz_traversal.png              # observe：两种遍历顺序对比图
```

## 7. 深入要点

**Q：`find` 默认是 BFS 还是 DFS？**
DFS（先序）。GNU find 沿目录深度下潜；`-depth` 选项切换为后序（先文件后
目录）——这正是 `find -depth -type d -exec rmdir` 能安全删空目录的原因。

**Q：`du` 为什么必须后序遍历？**
目录大小 = 所有孩子大小之和，必须先知道孩子的才能算父亲的——后序遍历是
"汇总型"计算的标配。前序遍历算 `du` 只能靠事后累加哈希表。

**Q：超大树遍历如何不卡死？**
三招：迭代器化（`os.scandir` 惰性展开，按需出下一个）、剪枝（prune 不关心
的子树，如 `.git`）、并发化（worker pool 吃 BFS 队列，天然并行——DFS 的栈
不好拆）。`fd`、`ripgrep` 的快，一半来自并行 BFS + 剪枝。

**Q：分布式文件系统的"遍历"呢？**
一层跨网络就是一跳 RPC。HDFS 的 `ls -R` 做成迭代式 BFS：NameNode 按批返回
目录项，客户端驱动队列——层序在这里还是容错的（单批失败重试，不影响已收层）。

## 8. 总结

本实验用最小的代码把"遍历性格"讲透：**队列给层序，栈给深度，集合相同**。
选择遍历 = 选择你对顺序与局部性的偏好。

下一篇 [08_indirect_blocks](../08_indirect_blocks/README.md)：树的深度有了，
文件的"深度"呢？——一个 2KB 以上的大文件，inode 怎么够指着它：间接块与
多级索引。
