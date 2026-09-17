# 05 · COW 写时复制：快照为什么几乎是免费的

> 前面几个实验的写入都是"拿旧块直接改"——可只要你敢改，历史就没了。
> 数据库快照、虚拟机回滚、ZFS 每小时快照，凭什么敢保证"过去"完好无损？
> 答案是 Copy-on-Write：**修改永不覆盖共享的数据，只生成新块**。本实验用
> 330 行 Python 把这件事的账本——引用计数——完整摆出来。

## 1. 为什么需要它

"快照"听起来很贵：给几百 GB 的卷拍个快照，怎么也得复制一会儿吧？COW 文件
系统的回答是：**只复制元数据，一个字节的数据都不动**。文件树结构拷一份，
所有数据块原样共享，靠每个块头上的 `ref_count` 记住"有几个快照钉着我"。

之后谁想改共享块，谁就付钱：分配新块、拷数据、把指针改过去——旧块完好。
这就是"写时复制"四个字的全部。理解它就理解了 ZFS/Btrfs 的快照、qcow2 的
链式镜像、Docker overlay2 的分层：全是同一本引用计数账。本实验动手维护这本账。

## 2. 总览：核心机制一图看懂

![数据块的一生](images/block_lifecycle.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/05_cowfs/images/block_lifecycle.html)
> （或本地打开 [`images/block_lifecycle.html`](images/block_lifecycle.html)）。

看图方法：盯住状态角标的 ref 值。块出生时 `ref=1`（独占，怎么写都行）；
`snapshot()` 把它推到 `ref>1`（共享，从此只读）；对共享块的写入触发 COW——
**新块出生接住新数据，旧块留守给快照**；最后一个引用释放后 ref=0，可回收。

一句话心智模型：**引用计数是共享的判决书——ref=1 随便写，ref>1 先复制再写。**

## 3. 快速开始

```bash
./cowfs.sh              # 一条龙：apply(快照+COW 演化) -> observe(出图) -> verify(断言) -> clean
./cowfs.sh verify       # 只跑断言：原地写 / COW 触发 / 快照回滚
./cowfs.sh observe      # 只出图：快照 DAG + 块引用计数分布
```

verify 步骤的真实输出（block id 每次运行随机，看 ref 变化规律）：

```
[PASS] 原地写: 无快照时二次写入，块数 2 -> 2，ref 仍为 1（零拷贝）
[PASS] 快照共享: snapshot 后被钉住的块 ref = 2
[PASS] COW 触发: 写共享块 -> 新块出生（ref=1），旧块数据原封不动
[PASS] 快照回滚: restore 后读回快照时刻的 'Version 2'，指针指回旧块
4/4 断言通过 —— COW 的账本分毫不差：改的是新块，历史纹丝不动
```

apply 重演演示剧本：两份文件 → snap1 → 改 doc1（触发 COW）→ snap2 → 改
doc2 → snap3 → 再改 doc1 → restore 回 snap3。observe 产出图（`output/`）：
`viz_dag.png` 左半是快照 DAG（root→snap1→snap2→snap3 的版本链），右半是
COW 决策流程；`viz_blocks.png` 按引用计数给所有块染色（绿=独占、橙=共享、
红=高度共享），一眼看出"快照越多共享越多"。

## 4. 核心概念

### 引用计数：共享世界的户口本

每个 `DataBlock` 带 `ref_count`：有几个快照/文件指着它。**快照创建 = 遍历
文件树给引用的块 +1**；COW 写入 = 旧块 -1、新块出生。计数就是块命运的唯一
依据，整个文件系统不需要知道"谁在共享"，只需要知道"几个人共享"。

验证方法：`./cowfs.sh verify` 第 2 条直接断言 snapshot 后 `ref == 2`。

### 原地写 vs COW 写：一个 if 的分野

`write_file` 先看目标块的 ref：`== 1` 直接改（快路径，零分配）；`> 1` 走
COW（分配新块 + 拷数据 + 指针改写 + 旧块 -1）。**ref=1 时旧块没有第二个人
在意，改了就是改了；ref>1 时旧块属于历史，动它就是篡改。**

### 快照：一次元数据的 deepcopy

`snapshot()` 深拷贝的是 `FileNode` 字典（文件→块指针的映射表），数据块本身
一个都不碰。所以快照成本 ≈ O(文件数)，与数据量无关——这就是"秒级快照 TB
卷"的来源。恢复更快：把 `current_snapshot` 指针一拨，读路径自然走旧版本。

易错点：快照之后**修改文件元数据**（如块指针）只影响当前快照的 FileNode
副本，各快照互不干扰——深拷贝元数据正是为了这个隔离。

### 快照树：版本历史的 DAG

快照的 parent/children 关系构成有向无环图。本实验演示的是线性链
（root→snap1→snap2→snap3），但结构上支持分叉——分叉 + 各自 COW，就是
Git 分支模型的存储版。

## 5. 关键代码

```python
def write_file(self, name, data):
    node = current_snapshot.files[name]
    old_block_id = node.blocks[0]
    if self.blocks[old_block_id].ref_count > 1:
        # COW：新块接住新数据，旧块留给历史
        new_block_id = self._alloc_block()
        self.blocks[new_block_id] = DataBlock(data=data)
        node.blocks = [new_block_id]
        self.blocks[old_block_id].ref_count -= 1
    else:
        # ref=1：没有别人在场，原地写
        self.blocks[old_block_id].data = data
    node.version += 1
```

坑清单：

- COW 的钱花在**分配与拷贝**，不是删除——旧块 ref 只是 -1，不会立即回收；
  真实系统靠后台 GC 扫 ref=0 的块（本实验用 `get_block_info()` 观察）；
- 快照后忘记 COW 直接原地写，是这类文件系统最致命的 bug——历史被静默篡改，
  verify 第 3 条断言就是给这个坑立的岗哨；
- 本教学实现的一个诚实边界：`snapshot()` 会把 current 切到新快照，而写路径
  **原地修改"当前"快照的 FileNode**——拍完快照继续在它上面写，快照内容会跟着
  变。想保住快照，先 `restore("root")` 再写（verify 就是这么做的）；ZFS/Btrfs
  把快照层做成严格只读，从根上杜绝这一类问题；
- `ref_count` 必须与 FileNode 的增删严格同步，少减一次就是永久泄漏（块永远
  ref>0，GC 永远收不走）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                            # 本文档
├── cowfs.sh                             # 主演示脚本：apply/observe/verify/clean
├── cowfs.py                             # 核心：DataBlock/FileNode/Snapshot/COWFS
├── viz.py                               # 独立可视化：快照 DAG + COW 流程 + 块共享
├── images/
│   ├── block_lifecycle.lifecycle.json   # 图源（Typed JSON IR）
│   ├── block_lifecycle.html             # 交互版状态机
│   └── block_lifecycle.svg              # 双主题矢量版（README 内嵌）
└── output/                              # 运行产物（./cowfs.sh 生成）
    ├── cowfs_snapshot_tree.png          # apply：快照树 + 块共享热力图
    ├── viz_dag.png                      # observe：快照 DAG + COW 决策流程
    └── viz_blocks.png                   # observe：块引用计数分布
```

## 7. 深入要点

**Q：快照会不会越攒越占空间？**
只占"被改掉的数据"的空间。共享块永远只存一份；每个 COW 新块额外占一份。
空间增速 = 写入量，不是快照数 × 卷大小——这是 COW 与"全量备份"的本质区别。

**Q：ref=1 就一定可以原地写吗？**
本实验的实现里可以。真实系统还要考虑：崩溃一致性（配合实验 03 的 WAL 写
日志）、校验和（mini-store 06）、压缩/去重层可能让 ref 语义更复杂。教学
模型抓住了主干：**共享判决只看引用计数**。

**Q：为什么不用"写前全量拷贝"实现快照？**
可以但昂贵：O(数据量) 的时间和空间。COW 把成本推迟到"真正发生写入的那一块"，
且只付一次。这是惰性求值在存储系统的教科书级应用。

**Q：COW、日志、影子分页是什么关系？**
三种"不覆盖旧数据"的流派：WAL 记录"怎么改"（重放得到新状态），影子分页
维护整棵影子树，COW 以块粒度复制新版本。ZFS 合体了 COW + WAL（intent log），
SQLite 的 journal_mode=WAL 则是 WAL 思想在页层面的实现。

**Q：Docker 镜像的层和本实验的快照像在哪？**
overlay2 的 lowerdir 是只读共享块（ref>1 的世界），容器的写时复制发生在
upperdir——镜像 100 份容器共享，可写层只存差异。把 `snapshot()` 换成
`docker run`，账本逻辑一模一样。

## 8. 总结

本实验用一本引用计数账解释了快照为什么近乎免费：**元数据随时拷，数据靠
共享，写入触发复制**。COW 是"永不篡改历史"的工程化——代价被精确推迟到
每一次真实写入。

下一篇 [06_minfs](../06_minfs/README.md)：把前面所有零件装回一台整机——
superblock、inode 表、位图、数据区，16KB 里跑一个真正的文件系统。
