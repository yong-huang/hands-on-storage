# 05 · COW 写时复制：快照为什么几乎是免费的

> 快照（snapshot，某一时刻的只读版本视图）听起来很贵，COW 文件系统的
> 回答是：只复制元数据，一个字节的数据都不动。本实验用约 330 行 Python
> 把这件事的账本——引用计数——完整摆出来，读完你将能解释 ZFS 每小时
> 快照、虚拟机回滚、Docker 镜像分层凭什么敢保证"过去"完好无损。

## Background

给几百 GB 的卷做快照，最直接的做法是"写前全量拷贝"：拍快照时把整卷数据
复制一份。这样历史确实安全，但每次快照都是 O(数据量) 的时间和空间——
想每小时拍一次的生产环境，成本完全不可接受。

另一个相关痛点：只要敢"拿旧块直接改"，历史就没了。改坏一条配置想回退，
发现旧数据早被覆盖，这时的"备份"若也是全量的，同样又慢又占空间。

COW（Copy-on-Write，写时复制）的回答：**修改永不覆盖共享的数据，只生成
新块**。文件树结构拷一份（元数据，即描述数据组织的数据），所有数据块
原样共享，靠每个块头上的引用计数记住"有几个快照钉着我"。

之后谁想改共享块，谁就分配新块、拷数据、把指针改过去——旧块完好。
ZFS/Btrfs 的快照、qcow2 的链式镜像、Docker overlay2 的分层，用的都是
同一本账。

## What

**定义**：COW 文件系统是一种"以共享块 + 写时复制实现快照"的文件系统：
每个数据块带引用计数（ref_count，记录有几个快照/文件指着它），ref=1
可原地改，ref>1 必须先复制出新块再改。

可以把引用计数想象成会议室的签到表：独占的房间（ref=1）随便重新布置；
共用的房间（ref>1）谁想改布置，就得另开一间新房间，原房间留给其他使用者。

但和会议室不同的是：这里的房间退完不会自动清理，引用归零的块要靠后台
GC（garbage collection，垃圾回收：巡检并回收无主数据的后台过程）收走。

![数据块的一生](images/block_lifecycle.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/05_cowfs/images/block_lifecycle.html)
> （或本地打开 [`images/block_lifecycle.html`](images/block_lifecycle.html)）。

看图方法：盯住状态角标的 ref 值。块出生时 `ref=1`（独占，怎么写都行）；
`snapshot()` 把它推到 `ref>1`（共享，从此只读）；对共享块的写入触发
COW——**新块出生接住新数据，旧块留守给快照**；最后一个引用释放后
ref=0，可回收。

一句话心智模型：**引用计数是共享的判决书——ref=1 随便写，ref>1 先复制
再写。**

## When to Use

什么场景在用 COW：

- **数据库与文件服务的定时快照**：ZFS 每小时快照、卷备份——秒级完成、
  空间只随"被改掉的数据"增长；
- **虚拟机与容器镜像**：qcow2 链式镜像、Docker overlay2 分层，镜像层
  就是 ref>1 的共享块世界，可写层只存差异；
- **版本化存储**：快照树天然支持分叉，分叉 + 各自 COW 就是 Git 分支模型
  的存储版。

何时不适用：写一次读多次、从不回滚的数据（报表产物、日志归档）不需要
快照语义；随机小写极密集且空间敏感的场景要掂量——每次写都触发复制，
写放大（write amplification，实际写入量远大于业务数据量）明显。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| COW 快照 | 块级共享 + 写时复制，秒级 | 需要频繁快照、快速回滚 |
| 全量拷贝 | 复制整个数据集 | 数据量小、快照频率低 |
| WAL 日志 | 记录"怎么改"，重放恢复 | 数据库主存储的崩溃一致性 |
| overlay 分层 | 只读层 + 可写层叠加 | 镜像多实例共享、改动少 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 `filesystem/` 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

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

apply 重演演示剧本：两份文件 → snap1 → 改 doc1（触发 COW）→ snap2 →
改 doc2 → snap3 → 再改 doc1 → restore 回 snap3。

observe 产出图（`output/`）：`viz_dag.png` 左半是快照 DAG、右半是 COW
决策流程；`viz_blocks.png` 按引用计数给块染色（绿=独占、橙=共享、
红=高度共享），一眼看出"快照越多共享越多"。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `create_file(name, data)` | 新建文件，数据写入全新块（ref=1） |
| `write_file(name, data)` | ref=1 原地写；ref>1 触发 COW |
| `snapshot(name)` | 深拷贝文件树元数据，生成只读版本 |
| `restore(name)` | 把当前视图指回某个快照 |
| `get_block_info()` | 查看每块的数据与 ref_count |

## How It Works

**账本：引用计数。** 每个 `DataBlock` 带 `ref_count`：有几个快照/文件
指着它。快照创建 = 遍历文件树给引用到的块 +1；COW 写入 = 旧块 -1、新块
出生。

整个文件系统不需要知道"谁在共享"，只需要知道"几个人共享"——verify
第 2 条断言 `ref == 2` 直接验证这本账。

**快照：一次元数据的 deepcopy。** `snapshot()` 深拷贝的是 `FileNode`
字典（文件 → 块指针的映射表），数据块一个都不碰。快照成本 ≈ O(文件数)，
与数据量无关——这就是"秒级快照 TB 卷"的来源。恢复更快：把当前指针一拨，
读路径自然走旧版本。

**原地写 vs COW 写：一个 if 的分野。**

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

为什么这样写：ref=1 时旧块没有第二个人在意，改了就是改了（verify 第 1
条的零拷贝快路径）；ref>1 时旧块属于历史，动它就是篡改，必须复制。

verify 第 3 条断言检查"新块出生、旧块数据原封不动"，就是给这个坑立的
岗哨。COW 后旧块只是 -1 不会立刻回收，ref=0 的块留给 GC。

**快照树：版本历史的 DAG。** 快照的 parent/children 关系构成有向无环图
（DAG，directed acyclic graph，节点间有方向、不成环的图）。本实验演示
线性链 root→snap1→snap2→snap3，结构上支持分叉。

verify 第 4 条的 restore 能力，正是回滚到链上任意节点的表现。

## Pitfalls & Q&A

踩坑清单：

- **快照后忘记 COW、直接原地写**：这是 COW 文件系统最致命的 bug——
  历史被静默篡改，且无报错；
- **`ref_count` 必须与文件的增删严格同步**：少减一次就是永久泄漏（块
  永远 ref>0，GC 永远收不走）；
- **本教学实现的一个诚实边界**：`snapshot()` 会把当前视图切到新快照，
  而写路径原地修改"当前"快照的 FileNode——拍完快照继续在它上面写，
  快照内容会跟着变。想保住快照，先 `restore("root")` 再写；ZFS/Btrfs
  把快照层做成严格只读，从根上杜绝这类问题。

深入问答：

**Q：快照会不会越攒越占空间？**
只占"被改掉的数据"的空间。共享块永远只存一份；每个 COW 新块额外占一份。
空间增速 = 写入量，不是快照数 × 卷大小——这是 COW 与全量备份的本质区别。

**Q：ref=1 就一定可以原地写吗？**
本实验的实现里可以。真实系统还要考虑三件事：崩溃一致性（配合日志，见
[03_wal_journal](../03_wal_journal/README.md)）、校验和（数据的"指纹"，
发现静默损坏）、压缩/去重（相同内容只存一份）——都会改变 ref 的语义。

校验和的工程实现见 mini-store 系列的
[06_scrub 实验](../../mini-store/labs/06_scrub/README.md)。

**Q：为什么不用"写前全量拷贝"实现快照？**
可以但昂贵：O(数据量) 的时间和空间。COW 把成本推迟到"真正发生写入的
那一块"，且只付一次——这是惰性求值（lazy evaluation，把开销推迟到真正
需要时才付）在存储系统的教科书级应用。

**Q：COW、日志、影子分页是什么关系？**
三种"不覆盖旧数据"的流派：WAL 记录"怎么改"（重放得到新状态），影子分页
维护整棵影子树，COW 以块粒度复制新版本。ZFS 合体了 COW + WAL（intent
log），SQLite 的 journal_mode=WAL 是 WAL 思想在页层面的实现。

**Q：Docker 镜像的层和本实验的快照像在哪？**
overlay2 的 lowerdir 是只读共享块（ref>1 的世界），容器的写时复制发生在
upperdir——镜像 100 份容器共享，可写层只存差异。把 `snapshot()` 换成
`docker run`，账本逻辑一模一样。

把 COW 快照装进一台完整文件系统，见
[06_minfs](../06_minfs/README.md)；块设备层的 COW 快照实验见
[block/16_cow_snapshot](../../block/16_cow_snapshot/README.md)。
