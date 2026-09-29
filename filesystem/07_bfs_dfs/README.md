# 07 · 目录树遍历：队列与栈决定遍历性格

> `ls` 只翻一层目录；要"列出整棵树"或"找出最大的文件"，就得把整棵树走
> 一遍。走法只有两种性格：队列驱动的广度优先、栈驱动的深度优先。本实验
> 用 40 行核心代码在同一棵树上对比二者——读完你将能解释 `find` 的默认
> 观感、`du` 为什么必须后序、以及删目录为什么不能先删父。

## Background

目录树是文件系统的骨架，"遍历"（把每个节点都访问一遍）是骨架上第一类
高频动作：全文检索、递归删除、磁盘用量统计，全是遍历换了件衣服。

随手写的走法会撞墙。递归删除若先删父目录，孩子全成孤儿，删除半途而废；
缓存预热若沿着一条路径全部拉进内存，其余大目录还是冷的。走法选错，不只
是访问顺序难看，功能直接出错。

计算机给这类"走完整棵树"的问题准备了两个经典答案：用**队列**（先进先出
的等待队伍）驱动的一层一层横向扫，和用**栈**（后进先出的堆叠）驱动的
一头扎到底再回头。本实验把它们写在同一棵固定随机树上，验证性格差异与
完备性——顺序不同，集合相同。

## What

**定义**：BFS（Breadth-First Search，广度优先搜索）是用队列驱动的遍历：
第 k 层全部访问完才进第 k+1 层；DFS（Depth-First Search，深度优先搜索）
是用栈驱动的遍历：最新发现的孩子优先下潜，走到底再回头。

可以把两种走法想象成参观一座展馆：BFS 是按楼层扫——这一层每个展厅看完
再上楼；DFS 是顺着一条动线走到底，到头再折回岔路口换一条。但和逛展馆
不同的是：遍历要求"每点恰好一次"且必须走完，所以要靠队列/栈这份"待访
问清单"兜底——清单漏了节点，就违反完备性。

![两种遍历](images/traversal.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/07_bfs_dfs/images/traversal.html)
> （或本地打开 [`images/traversal.html`](images/traversal.html)）。

看图方法：同一个根目录，两种数据结构分岔——队列 `popleft()`（队头出队）
让先入队的先展开，天然按层推进；栈 `pop()`（栈顶弹出）让最新发现的孩子
先下潜。两条路访问的是**同一集合**，差别只在顺序。

一句话心智模型：**队列给层序，栈给深度——数据结构决定遍历性格。**

## When to Use

什么任务选哪种走法：

- **全文检索、缓存预热**：浅层目录最大最热，BFS 先扫浅层，前 n 个结果
  覆盖最有价值的部分；
- **递归删除**：`rm -rf` 走 DFS，先删干净孩子再删父目录——顺序反了会
  留下孤儿节点；
- **磁盘用量统计（`du`）**：目录大小是孩子之和，必须后序遍历（先算完
  所有孩子，才能算父亲）。

何时不适用：只看一层的操作（单目录 `ls`）用不着遍历算法；数据不是树而
是一般图时，要额外打 visited 标记防环——目录树是特例，父指针唯一天然
无环（目录硬链接被 Unix 禁止，见 [01_vfs](../01_vfs/README.md)）。

同类遍历对比：

| 走法 | 差异 | 什么时候选它 |
|---|---|---|
| BFS 层序 | 逐层推进，浅层优先 | 检索、预热、按层批处理 |
| DFS 先序 | 先父后孩子，沿链下潜 | `find` 默认、复制目录结构 |
| DFS 后序 | 先孩子后父 | `du` 统计、安全删除 |
| 并行 BFS | worker 池吃同一个队列 | 超大树提速（`fd`、ripgrep 的路子） |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 `filesystem/` 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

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

诚实预期：遍历顺序由数据结构决定，但**展示顺序是另一回事**——真实工具
（`find`、`os.scandir`）的输出还叠加了文件系统返回顺序或排序，与本实验
的固定随机树不会逐字一致。

observe 产出图（`output/viz_traversal.png`）：同一棵树并排两幅，节点
编号 = 访问次序，色圈深浅 = 先后。左图编号沿水平层扫过，右图编号沿最左
链下潜。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `build_random_tree()` | 生成固定随机目录树（种子控制形状） |
| `bfs(root)` | 队列遍历，返回层序列表 |
| `dfs(root, pre_order)` | 栈遍历，先序/后序可选 |
| `level_of(root, node)` | 算节点深度，用于层序校验 |

## How It Works

两种遍历各只有几行，性格全由数据结构决定：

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

**BFS：队列的层序世界。** FIFO（First In First Out，先进先出）保证
"第 k 层全部出队后，第 k+1 层才开始"。层序的数学定义就是"深度序列单调
不减"——apply 输出里 `[BFS 性质] level 序列单调不减: True` 是最常用的
正确性检查。

**DFS：栈的深度世界。** LIFO（Last In First Out，后进先出）让最新发现的
孩子优先展开。孩子要**倒序入栈**，首个孩子才能先出栈——这就是
`reversed()` 的作用，verify 第 2 条断言"第二个访问的是根的直接孩子"
钉死了这一点。

DFS 的天然副产物是**局部性**（locality，父子在访问序列里紧挨着）：
`rm -rf` 沿途删除、拷贝目录时的连续访问，吃的就是这个红利——verify
第 4 条数出 DFS 相邻父子对 8 处，BFS 只有 4 处。

**完备性：顺序可以吵，覆盖不能输。** 两种遍历都是"每节点恰好一次"，用
`id()`（Python 对象的唯一标识）集合相等来断言——apply 输出最后一行
`节点集合相同: True` 就是这条。

## Pitfalls & Q&A

踩坑清单：

- **DFS 忘了 `reversed()`**：遍历会变成"从最右孩子开始"，先序性质悄悄
  反转，且不报任何错；
- **递归写法在深目录会爆栈**：Python 默认递归深度约 1000 层，嵌套上万层
  的目录直接炸；显式栈的写法不炸；
- **把"访问顺序"当"输出顺序"**：BFS/DFS 只保证访问顺序，`find | sort`
  的排序是 sort 给的，不是遍历给的。

深入问答：

**Q：`find` 默认是 BFS 还是 DFS？**
DFS（先序）。GNU find 沿目录深度下潜；`-depth` 选项切换为后序（先文件后
目录）——这正是 `find -depth -type d -exec rmdir` 能安全删空目录的原因：
孩子先于父亲被删。

**Q：`du` 为什么必须后序遍历？**
目录大小 = 所有孩子大小之和，必须先知道孩子的才能算父亲的——后序遍历是
"汇总型"计算的标配；前序遍历算 `du` 只能靠事后累加哈希表。

**Q：超大树遍历如何不卡死？**
三招：迭代器化（`os.scandir` 惰性展开，按需产出下一个）、剪枝（prune，
跳过不关心的子树，如 `.git`）、并发化（worker pool，一组线程吃同一个
BFS 队列——天然并行；DFS 的栈不好拆）。

`fd`、ripgrep 的快，一半来自并行 BFS + 剪枝。

**Q：分布式文件系统的"遍历"呢？**
一层跨网络就是一跳 RPC（Remote Procedure Call，远程过程调用）。HDFS 的
`ls -R` 做成迭代式 BFS：NameNode（HDFS 存放目录树元数据的主节点）按批
返回目录项，客户端驱动队列。

层序在这里还是容错的：单批失败重试，不影响已收到的层。

树的深度之外，文件的"深度"——一个 2KB 以上的大文件 inode 怎么够指着
它——见 [08_indirect_blocks](../08_indirect_blocks/README.md) 的间接块与
多级索引。
