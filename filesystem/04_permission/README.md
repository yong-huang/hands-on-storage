# 04 · 文件权限：9 个位撑起的访问控制

> 数据能存能恢复了，还差最后一道门：**谁有权碰它？** Linux 没有为权限发明任何
> 复杂结构——就是 9 个二进制位加一条 O(1) 判定链。`ls -l` 里的 `rwxr-x---`、
> `chmod 755`、`Operation not permitted`，全部力量都来自这三个位权 4/2/1。
> 本实验把这条判定链拆到每一位。

## 1. 为什么需要它

多用户系统的根本矛盾：所有人共享一块磁盘，但文件必须各归其主。Unix 1971 年
给出的方案朴素到令人惊讶——每个文件记录**属主 uid、属组 gid**，再配上三组
**读/写/执行**位；任何访问来了，按"你是谁"三选一挑出一组位，做个按位与，
完事。

这个设计跑了 50 多年没换过骨架：容器、云盘、CI 的权限问题，最终都会落到这
9 个位上。理解它，`Permission denied` 就不再是玄学，而是可以在纸上推演的
位运算题。本实验纯 Python 复刻这套 UGO 模型，连 `chmod u+x` 的符号模式
解析器都一并实现。

## 2. 总览：核心机制一图看懂

![UGO 判定链](images/ugo_decision.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/04_permission/images/ugo_decision.html)
> （或本地打开 [`images/ugo_decision.html`](images/ugo_decision.html)）。

看图方法：请求到达后三连问——**是 root 吗？（uid=0 直通）是属主吗？在属组
里吗？**三问过后选中 owner/group/other 三选一的权限位，`perm_bits & op_bit`
非零放行、为零拒绝。整条链没有循环、没有回溯，一次判定 O(1)。

一句话心智模型：**先定身份（三选一），再对位（一个与运算）——权限不是查
表，是挑一组位。**

## 3. 快速开始

```bash
./permission.sh              # 一条龙：apply(演示场景) -> observe(矩阵热力图) -> verify(断言) -> clean
./permission.sh verify       # 只跑断言：root 直通 / 三类身份 / chmod 两种模式
```

verify 步骤的真实输出：

```
[PASS] root 直通: uid=0 对 000 权限的文件照样 write —— 特权位压过一切
[PASS] owner 判定: 属主 alice 对 640 文件可读写、不可执行
[PASS] group 判定: bob（主组 1000）可读不可写
[PASS] supplemental group: charlie 主组不符，但附加组里有 1000 → 按组判定
[PASS] other 判定: dave 与文件毫无关系 → 全部拒绝
[PASS] chmod 644: 'rw-r--r--' <-> 644 双向换算一致
[PASS] chmod u+x 符号模式: 644 -> 744，只动了 owner 的执行位
7/7 断言通过 —— UGO 判定链与两种 chmod 模式全部符合 Unix 语义
```

observe 步骤产出图（`output/`）：`viz_matrix.png` 是 4 个典型文件 × 5 个用户
× 3 种操作的判定矩阵热力图（绿=允许/红=拒绝，一眼看出 644 与 640 的差别）；
`viz_bits.png` 把 9 个位逐位展开；`viz_acl_flow.png` 是判定链流程图。

## 4. 核心概念

### 位权 4/2/1：一张表读懂所有组合

| 八进制 | 二进制 | 字符串 | 含义 |
|--------|--------|--------|------|
| 4 | 100 | `r--` | 只读 |
| 2 | 010 | `-w-` | 只写 |
| 6 | 110 | `rw-` | 读写 |
| 5 | 101 | `r-x` | 读+执行（目录=可进入） |
| 7 | 111 | `rwx` | 全权 |

`chmod 755` 不是魔法数字，是三组八进制位的拼接：owner=7、group=5、other=5。

### UGO 三选一：只取一类，不看下一类

uid 等于属主 → **只看** owner 三位（哪怕 owner 是 `---`，也不落到 group）；
不在属主位就查属组（主组 + 附加组）；再不行落 other。**命中即停**是这套模型
最常见的翻车点：把属主位改成 `---` 想挡自己，结果连 root 以外所有人都挡了。

验证方法：`./permission.sh verify` 第 2~5 条断言把五类身份逐一钉死。

### root 特权：唯一无视位的人

uid=0 绕过整条判定链（内核的 `CAP_DAC_OVERRIDE`）。这就是为什么误删配置后
总是"sudo 才救得回来"——特权位写在能力里，不在文件上。

### 两种 chmod：殊途同归的位运算

八进制模式 `chmod_octal('644')` 用移位拆出三组：`(v>>6)&7 / (v>>3)&7 / v&7`；
符号模式 `chmod_symbolic('u+x')` 解析 `who op perms` 三段式，`+` 用 `|=`、
`-` 用 `&=~`、`=` 直接赋值。底层同宗，只是给人看的语法不同。

## 5. 关键代码

```python
def check_permission(self, user, operation):
    if user.uid == self.owner_uid:            # 第一问：属主？
        user_type = 'owner'
    elif user.gid == self.owner_gid or \
         (user.groups and self.owner_gid in user.groups):   # 第二问：属组？
        user_type = 'group'
    else:
        user_type = 'other'                   # 第三问落空：其他人
    perm_bits = self.get_perm_bits(user_type)
    return (perm_bits & OP_BITS[operation]) != 0   # 一个与运算定生死
```

坑清单：

- 目录的 `x` 位是"进入/遍历"权：只给 `r` 不给 `x`，能列目录名却进不去；
- `cp` 新文件的权限来自 umask 掩码，不是"继承源文件"——`cp -p` 才保留；
- 现代系统的 ACL/SUID/Sticky 是在这 9 位之上的补丁，先把位模型吃透再上路。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                          # 本文档
├── permission.sh                      # 主演示脚本：apply/observe/verify/clean
├── permission.py                      # 核心：User/File + chmod/chown + 判定链
├── viz.py                             # 独立可视化：判定矩阵/位分解/流程图
├── images/
│   ├── ugo_decision.workflow.json     # 图源（Typed JSON IR）
│   ├── ugo_decision.html              # 交互版流程图
│   └── ugo_decision.svg               # 双主题矢量版（README 内嵌）
└── output/                            # 运行产物（./permission.sh 生成）
    ├── permission_heatmap.png         # apply：基础权限热力图
    ├── permission_heatmap_extra.png   # apply：更多用户的热力图
    ├── viz_matrix.png                 # observe：4 文件 × 5 用户判定矩阵
    ├── viz_bits.png                   # observe：9 位逐位分解
    └── viz_acl_flow.png               # observe：判定链流程图
```

## 7. 深入要点

**Q：为什么判定链是 O(1) 还要抱怨性能？**
单文件判定确实 O(1)，但真实路径是 `/a/b/c`——每一级目录都要过一次判定链。
内核用 dentry cache（实验 01 的路标缓存）把"每次遍历都判一遍"摊薄。

**Q：`chmod 777` 到底错在哪？**
它把"写"位给了 other——写意味着改内容、改元数据、（对目录）增删文件。最小
权限原则下，写永远应该按组精确发放，777 是"我不知道谁要访问"的白色认输。

**Q：删除文件需要什么权限？**
**目录的写权限**，不是文件的。删除 = 改目录项（实验 01 的"删路标"），文件
本身只是被动卸名。所以只读文件也可能被删掉——只要装它的目录可写。

**Q：为什么这套模型简单却能撑 50 年？**
判定的对象（9 个位）与判定的规则（三选一 + 位与）都不可变，可组合、可缓存、
可跨文件系统搬运。后来的 ACL 扩展保持向后兼容——简单的东西才有这种进化力。

**Q：容器里的 root 是真 root 吗？**
容器内 uid=0 在自己的 namespace 里走"root 直通"这扇门，但内核用 capabilities
细粒度收权（没有 `CAP_NET_ADMIN` 就配不了网）。判定链的形态没变，只是"特权"
被拆成了可拆卖的零件。

## 8. 总结

本实验证明了权限系统的优雅来自克制：9 个位、一条三选一的判定链、一个与
运算，构成了多用户世界的全部秩序。位权 4/2/1 从 1971 年一路用到了云时代。

下一篇 [05_cowfs](../05_cowfs/README.md)：权限管住了"谁"，COW 管住的是"何时"
——写时复制与快照，让修改永远不破坏历史。
