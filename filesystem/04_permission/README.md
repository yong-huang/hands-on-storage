# 04 · 文件权限：9 个位撑起的访问控制

> Linux 没有为权限发明复杂结构——9 个二进制位加一条一次比对就出结果的
> 判定链，就是 `rwxr-x---`、`chmod 755`、`Operation not permitted` 的
> 全部原理。本实验用纯 Python 复刻这套 UGO 模型（User/Group/Other，按
> 属主、属组、其他人三类身份判权），读完你将能把任何一次 Permission
> denied 在纸上推演出来。

## Background

多人共用一台机器时，两件事必须同时成立：文件各归其主，又要有受控的共享
——组里的人能看，外人不行。早期大型机（mainframe，集中服务多用户的大型
计算机）的做法是给每份资源维护一张集中式访问控制表，谁来访问就查表比对；
表本身成为新的负担：文件一多，表的规模和一致性都难维护。

Unix 在 1971 年给出的方案朴素到令人惊讶：每个文件只记录**属主 uid、
属组 gid**（uid 即用户编号，gid 即组编号），再配上三组**读/写/执行**位；
任何访问来了，按"你是谁"三选一挑出一组位，做一个按位与（bitwise AND，
两个数逐位比较、两边都为 1 才得 1），判定结束。

这套设计跑了 50 多年没换过骨架：容器、云盘、CI（Continuous Integration，
持续集成服务）的权限问题，最终都会落到这 9 个位上。理解它，`Permission
denied` 就不再是玄学，而是可以在纸上推演的位运算题。

## What

**定义**：UGO 权限模型是一种访问控制（决定谁有权做什么操作）机制：每个
文件记录属主与属组，配 owner/group/other 三组 rwx 位；访问请求先定身份
（三选一），再用一个位与运算放行或拒绝。

可以把 UGO 想象成一栋楼的三级门禁：先确认你是房东（owner）、家庭成员
（group）还是访客（other），然后只看你这一类的三个开关——能看（r）、
能改（w）、能进（x）。但和现实门禁不同的是：这里三类身份不叠加权限，
判定你是哪一类后，另外两类的开关对你完全不存在。

位权 4/2/1，一张表读懂所有组合：

| 八进制 | 二进制 | 字符串 | 含义 |
|--------|--------|--------|------|
| 4 | 100 | `r--` | 只读 |
| 2 | 010 | `-w-` | 只写 |
| 6 | 110 | `rw-` | 读写 |
| 5 | 101 | `r-x` | 读+执行（目录=可进入） |
| 7 | 111 | `rwx` | 全权 |

`chmod 755` 不是魔法数字，是三组八进制位的拼接：owner=7、group=5、
other=5。

![UGO 判定链](images/ugo_decision.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/04_permission/images/ugo_decision.html)
> （或本地打开 [`images/ugo_decision.html`](images/ugo_decision.html)）。

看图方法：请求到达后三连问——**是 root（uid=0）吗？是属主吗？在属组里
吗？**三问过后选中 owner/group/other 三选一的权限位，`perm_bits &
op_bit` 非零放行、为零拒绝。整条链没有循环、没有回溯，一次判定 O(1)
（耗时与文件数量无关）。

一句话心智模型：**先定身份（三选一），再对位（一个与运算）——权限不是
查表，是挑一组位。**

## When to Use

什么场景在跟这 9 个位打交道：

- **排查 Permission denied**：把身份、三位开关、操作位写在纸上过一遍
  判定链，多数疑难一分钟出结果；
- **给协作组发权限**：`644`（组只读）还是 `640`（组可读、外人无任何权）
  的取舍，就是 group/other 两组位的取舍；
- **安全加固**：私钥 `chmod 600`、网站目录 `755`，都是"最小权限"在
  这套模型上的表达。

何时不适用：单用户机器或一次性脚本产物，默认权限通常已够用；需要"某个
特定用户可读"这类细粒度控制时，9 个位不够表达，应使用 ACL（Access
Control List，访问控制列表，在 UGO 之上按用户逐条授权的扩展机制）。

同类机制对比：

| 机制 | 差异 | 什么时候选它 |
|---|---|---|
| UGO 9 位 | 身份三选一 + 位与，O(1) | 绝大多数常规场景的默认选择 |
| ACL | 按用户/组逐条授权 | "指定某人可读"这类细粒度需求 |
| SUID/Sticky | 特殊行为位（以属主身份执行等） | 可执行程序、共享目录 |
| capabilities | 把 root 特权拆成细粒度零件 | 容器等需要收窄特权的场景 |

## Quick Start

前置：Python ≥ 3.12 与 matplotlib/numpy/networkx（在 `filesystem/` 目录执行
`bash scripts/load_resources.sh` 一次性装好）。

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

诚实预期：这是纯内存模型，验证的是判定逻辑本身；真实内核还有 SELinux
（Linux 的强制访问安全模块，在 UGO 之上再加策略层）等更上层的检查，
这里不涉及。

observe 步骤产出图（`output/`）：`viz_matrix.png` 是 4 个典型文件 × 5 个
用户 × 3 种操作的判定矩阵热力图（绿=允许/红=拒绝，一眼看出 644 与 640
的差别）；`viz_bits.png` 把 9 个位逐位展开；`viz_acl_flow.png` 是判定链
流程图。

核心接口速览：

| 接口 | 作用 |
|---|---|
| `check_permission(user, op)` | 三选一定身份，位与判定 |
| `chmod_octal('644')` | 八进制模式：移位拆出三组位 |
| `chmod_symbolic('u+x')` | 符号模式：解析 who/op/perms 三段式 |
| `chown(uid, gid)` | 改属主/属组 |

## How It Works

判定链从头走一遍，这是整个模型唯一需要理解的函数：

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

为什么这样写：`elif` 串成"命中即停"——uid 等于属主就**只看** owner 三位，
哪怕 owner 是 `---` 也不落到 group。这是这套模型最常见的翻车点：把属主位
改成 `---` 想挡自己，结果连 root 以外所有人都挡了。verify 第 2~5 条断言
把五类身份逐一钉死。

**root 特权**：uid=0 绕过整条判定链（内核的 `CAP_DAC_OVERRIDE` 能力位）。
这就是为什么误删配置后总是"sudo 才救得回来"——特权写在用户能力里，
不在文件上。verify 第 1 条"root 直通"断言的就是这个。

**两种 chmod，殊途同归的位运算。** 八进制模式 `chmod_octal('644')` 用
移位拆出三组：`(v>>6)&7 / (v>>3)&7 / v&7`；符号模式 `chmod_symbolic
('u+x')` 解析 `who op perms` 三段式。

符号模式的算子：`+` 用 `|=`（置 1）、`-` 用 `&=~`（清 0）、`=` 直接赋值。
底层同宗，只是给人看的语法不同——verify 第 6、7 条分别验证两种模式。

你在 Quick Start 输出里看到的"charlie 主组不符、附加组命中"，来自第二问
的 `or` 分支：属组判定查主组 + 附加组（supplemental group，用户额外加入
的组）两个来源。

## Pitfalls & Q&A

踩坑清单：

- **目录的 `x` 位是"进入/遍历"权**：只给 `r` 不给 `x`，能列出目录名却
  进不去里面的文件；
- **`cp` 新文件的权限来自 umask**（新建文件的默认权限掩码），不是继承
  源文件——要保留原权限得用 `cp -p`；
- **现代扩展都是这 9 位之上的补丁**：ACL/SUID/Sticky 先放一边，把位模型
  吃透再上路。

深入问答：

**Q：判定链是 O(1)，为什么还有性能问题？**
单文件判定确实 O(1)，但真实路径是 `/a/b/c`——每一级目录都要过一次判定
链。内核用 dentry cache（路标缓存，见
[01_vfs](../01_vfs/README.md)）把"每次遍历都判一遍"摊薄。

**Q：`chmod 777` 到底错在哪？**
它把"写"位给了 other——写意味着改内容、改元数据（描述数据属性的数据，
如大小、属主）、（对目录）增删文件。最小权限原则下，写永远应按组精确
发放；777 是"我不知道谁要访问"的白色认输。

**Q：删除文件需要什么权限？**
**目录的写权限**，不是文件的。删除 = 改目录项（摘掉一个名字，见
[01_vfs](../01_vfs/README.md)），文件本身只是被动卸名。所以只读文件也
可能被删掉——只要装它的目录可写。

**Q：这套模型简单，凭什么撑 50 年？**
判定的对象（9 个位）与判定的规则（三选一 + 位与）都不可变，因此可组合、
可缓存、可跨文件系统搬运；后来的 ACL 扩展保持向后兼容。

**Q：容器里的 root 是真 root 吗？**
容器内 uid=0 在自己的 namespace（隔离出的独立编号空间）里走"root 直通"
这扇门，但内核用 capabilities（把 root 特权拆成可单独授予的细粒度能力）
收权——没有 `CAP_NET_ADMIN` 就配不了网。

判定链的形态没变，只是"特权"被拆成了零件。

权限管住"谁"，COW 管住"何时"——修改如何不破坏历史，见
[05_cowfs](../05_cowfs/README.md)。
