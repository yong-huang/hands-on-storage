# 10 · fsck：让三张账本重新互相对得上

> 实验 03 的 WAL 出现之前，文件系统崩溃后唯一补救手段是**停机全量对账**——
> 这就是 fsck。它没有魔法：目录项表、inode 表、块表，三张账本逐条核对，
> 把 nlink 算错的、块被双重认领的、无人认领的孤儿统统揪出来。本实验注入
> 三类经典错误，让 fsck 一一抓获并修复。

## 1. 为什么需要它

崩溃可能把写盘顺序打乱：改了 inode 的 nlink 却没来得及改目录项、把同一块
分配给了两个文件、数据块写了但目录项丢了。这些"半件事"积累起来就是
**账实不符**——不修复，轻则空间泄漏（块没人用也没人回收），重则数据被
另一个文件覆盖（块双重引用）。

fsck 的世界观很简单：**账本之间互相是对方的证据**。目录项说"这个文件叫
这个名"，inode 表说"它有这些块"，块表说"这些块在用"——三方口供一致的
才算健康。本实验复刻这套对账逻辑，五条断言全部真机验证。

## 2. 总览：核心机制一图看懂

![fsck 对账流水线](images/fsck_scan.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/10_fsck/images/fsck_scan.html)
> （或本地打开 [`images/fsck_scan.html`](images/fsck_scan.html)）。

看图方法：fsck 沿一条主通道跑三趟对账——**nlink 对账**（inode 字段 vs
目录项实数）、**块归属对账**（每块至多一个 inode）、**孤儿处置**（无主
inode 挂到 lost+found）。全部通过即"三账本一致"。

一句话心智模型：**fsck 不懂数据，只懂账本——它修复的是"指认关系"，
不是内容。**

## 3. 快速开始

```bash
./fsck.sh              # 一条龙：apply(扫描) -> observe(出图) -> verify(断言) -> clean
./fsck.sh verify       # 只跑断言：全发现 / 只读语义 / 修复闭环 / 零误报
```

apply 的真实输出（种子 42 的崩溃现场：3 处注入错误）：

```
[scan] 只读检查（fsck -n 语义）
  E1 inode#3: nlink字段=1 实际引用=2
  E2 块#14: 同时属于 inode#4 和 inode#5
  E3 孤儿 inode#6（块 16，内容可能完好）

[fix] 修复模式（fsck -y 语义）
  E1 inode#3: nlink字段=1 实际引用=2 -> 已修正
  E2 块#14: 同时属于 inode#4 和 inode#5 -> 副本一致，inode#较者改为复制块
  E3 孤儿 inode#6（块 16，内容可能完好） -> 已挂到 /lost+found/ino6

[verify] 修复后三账本一致: True
```

verify 步骤的真实输出：

```
[PASS] 全发现: E1(nlink 错) / E2(块双引用) / E3(孤儿 inode) 各 1 处
[PASS] 只读语义: fsck -n 不改动任何账本
[PASS] 修复闭环: nlink 对齐 / 块无双引用 / 无孤儿 / 无泄漏块
[PASS] lost+found: 孤儿 inode#6 挂回命名空间，块引用原样保留
[PASS] 零误报: 干净账本扫描报告为空
5/5 断言通过 —— fsck 的全部工作：让三张账本重新互相对得上
```

observe 产出图（`output/viz_fsck.png`）：左图是三类错误修复前后的对比柱状
图（红=发现，绿=清零），右图是块账本对账的示意（双重引用拆分 + 孤儿回收）。

## 4. 核心概念

### E1：nlink 字段 vs 目录项实数

inode 里存着 `nlink`，但"有几个目录项指着我"只有目录项表知道。崩溃可能
让两边不同步——fsck 以**目录项实数为准**重写字段（数据没有二义性，引用
关系才是一等证据）。

验证方法：verify 第 1 条断言注入的 nlink 错位被精确报出；第 3 条断言修复
后 `nlink == 目录项数` 全表成立。

### E2：块的双重引用

两个 inode 都声称拥有块 14——照单全收就会互踩数据。真实 fsck 的处置是
**各复制一份**（两份内容都保住）或**清掉可信度低的一侧引用**。本实验采用
复制语义：给后认领者分配新块。

### E3：孤儿 inode 与 lost+found

块在用、nlink=0、没有目录项——多半是"数据已写、目录项未落盘"的崩溃遗产。
内容可能完好，所以不能直接回收：**挂到 `/lost+found`**，让用户自己认领。
这比"宁可错杀"的回收温柔得多，也是 fsck 修复人性的地方。

### 只读模式：先看后动手

`fsck -n` 只报告不修改——本实验用"修复前后快照逐字段相等"来断言这一点
（verify 第 2 条）。生产纪律同理：**先 -n 看清单，再决定 -y**。

## 5. 关键代码

```python
def fsck(fs, fix=False):
    # Pass1: 目录项实数为准，重写 nlink
    ref_count = Counter(fs.dentries.values())
    for ino, meta in fs.inodes.items():
        actual = ref_count.get(ino, 0)
        if meta["nlink"] != actual:
            report(f"E1 inode#{ino}: {meta['nlink']} != {actual}")
            if fix:
                meta["nlink"] = actual
    # Pass2: 每块至多一个 inode；后来者复制新块
    owner = {}
    for ino, meta in sorted(fs.inodes.items()):
        for blk in sorted(meta["blocks"]):
            if blk in owner and fix:
                new = max(fs.blocks) + 1
                meta["blocks"].discard(blk); meta["blocks"].add(new)
                fs.blocks.add(new)
            else:
                owner[blk] = ino
    # Pass3: 无主 inode 挂回 /lost+found
    ...
```

坑清单：

- fsck **必须在文件系统离线时跑**——在线对账等于边查账边改账，本实验的
  "只读语义"在生产里对应 `umount` 纪律；
- E2 的"复制"策略要求块内容可读才有意义；若块本身损坏（bit rot），修复
  要升级为"标记坏块 + 从副本/校验恢复"（mini-store 06 的 scrub 接力棒）；
- 日志式文件系统（ext4）让 fsck 退化为"重放日志，秒级完成"——全量对账
  只留给没有日志的老系统，这正是实验 03 存在的意义。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                         # 本文档
├── fsck.sh                           # 主演示脚本：apply/observe/verify/clean
├── fsck.py                           # 核心：三账本模型 + 四趟对账 + 修复
├── viz.py                            # 独立可视化：修复对比 + 块账本示意
├── images/
│   ├── fsck_scan.workflow.json       # 图源（Typed JSON IR）
│   ├── fsck_scan.html                # 交互版流程图
│   └── fsck_scan.svg                 # 双主题矢量版（README 内嵌）
└── output/
    └── viz_fsck.png                  # observe：修复前后对比图
```

## 7. 深入要点

**Q：为什么 fsck 要扫全盘而不能只查崩溃时的那几个块？**
因为它没有"哪里被写过"的记录（那正是日志的职责）。全量对账是**没有日志
时的兜底代价**——TB 级盘上动辄小时级，这也是日志式文件系统普及的动机。

**Q：E2 里两个 inode 的数据不一样怎么办？**
复制策略保住两份内容，让用户自己认领；"清引用"策略则要赌哪边是对的。
fsck 的哲学是**保守**：宁可把可疑物挂到 lost+found，也不静默销毁。

**Q：孤儿 inode 的内容能恢复成"原来的文件名"吗？**
不能——名字只存在于目录项，目录项丢了名字就没了。lost+found 里那些
`#23841` 就是"无名氏"：内容在，身份要用户自己认。

**Q：泄漏块（已分配但无人引用）也是错误吗？**
是，但无害级别：只是空间永远不再被分配，等于漏记账。E4 遍回收之——本
实验的 Pass4 顺手处理了它，修复后 `referenced == blocks` 才算平账。

**Q：分布式存储里 fsck 对应什么？**
数据校验巡检 + 副本差集补齐（mini-store 的 scrub 与 healer）：对账单位从
"块归属"升级为"副本一致"，修复动作从"复制块"升级为"从存活副本补齐"。
思想同源：**用冗余的账本互相对质**。

## 8. 总结

本实验复刻了前日志时代的兜底手段：三张账本、四趟对账、三类经典错误。
fsck 的价值不在聪明，而在**穷尽**——每个引用都问一句"你的证人呢"。

下一篇 [11_read4](../11_read4/README.md)：账本对齐了，换个视角看 I/O 本身——
read4 问题家族：buffer 管理与 partial read，一次读四个字节的修行。
