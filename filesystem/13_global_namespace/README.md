# 13 · 分布式命名空间：一棵树，多个后端

> 从这一篇起进入分布式。第一个问题不是数据放哪，而是**名字放哪**：用户
> 面对Unique 的 `/` 目录树，背后可能是本地盘、S3、另一个 HDFS 集群。
> Alluxio 的统一命名空间、HDFS 的联邦、rclone 的远程挂载，核心都是同一套
> 机制：**挂载表 + 最长前缀路由**。50 行代码讲清楚。

## 1. 为什么需要它

存储系统一旦超过一台机器，"把所有文件放一个命名空间"就撞上两堵墙：单机
装不下、异构存储要共存。工程答案出奇地朴素——**树还是那棵树，只是某些
子树的"地皮"换了**：`/warehouse` 下的路径由 HDFS 后端接客，`/s3/data` 归
S3 后端，其余回落到根挂载的本地盘。用户完全不感知后端差异。

这套抽象的价值在于组合：缓存层可以挡在任何子树前（Alluxio 挂 UFS）、
迁移可以只动一个挂载点、联邦命名空间可以横向加块设备。理解挂载表 +
最长前缀，等于拿到了所有"统一命名空间"产品的钥匙。

## 2. 总览：核心机制一图看懂

![统一命名空间](images/unified_ns.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/13_global_namespace/images/unified_ns.html)
> （或本地打开 [`images/unified_ns.html`](images/unified_ns.html)）。

看图方法：所有请求先到路由器；它拿着路径在挂载表里**从最长前缀开始匹配**
——`/s3/...` 交给 bucket-a，`/warehouse/...` 交给 warehouse，其余回落根
挂载 local-ssd。深挂载只遮蔽自己的子树。

一句话心智模型：**挂载表是"路径前缀 → 后端"的字典，路由就是查这个字典，
最长前缀赢。**

## 3. 快速开始

```bash
./global_namespace.sh              # 一条龙：apply(挂载+路由) -> observe(出图) -> verify(断言) -> clean
./global_namespace.sh verify       # 只跑断言：路由唯一 / 冲突 / 卸载 / 边界
```

apply 的真实输出：

```
挂载表: / -> local-ssd, /s3 -> bucket-a, /warehouse -> warehouse
ls /           -> ['s3', 'warehouse']
ls /s3/data/2026/09 -> ['x.parquet', 'y.parquet']
最长前缀路由: /s3/private/cold/file.txt -> glacier
短前缀回退:   /s3/data/... -> bucket-a
```

verify 步骤的真实输出：

```
[PASS] 路由唯一: 三个挂载点的路径各自落到正确后端
[PASS] 最长前缀: /s3/private 命中深层挂载，/s3/data 不受影响
[PASS] 写入落点: put 落在 warehouse 后端，其他后端零污染
[PASS] 冲突/卸载: 重复挂载点被拒；卸载后该子树从全局视图消失
[PASS] 边界清晰: 无根挂载时，未挂载路径抛 KeyError
5/5 断言通过 —— 一棵树、多个后端、最长前缀说了算
```

observe 产出图（`output/viz_namespace.png`）：全局树到三个后端的虚线路由，
橙色线是挂载路由，绿色线是根挂载的兜底。

## 4. 核心概念

### 挂载表：命名空间的"地契"

`(前缀, 后端)` 二元组的列表。挂载 `/s3 -> bucket-a` 是宣布：**这个子树的
一切读写都由 bucket-a 承接**。语义与实验 01 的 VFS 挂载一脉相承——只是
"inode 引用替换"升级成了"路径前缀委托"。

### 最长前缀路由

匹配时按前缀长度降序尝试：`/s3/private` 比 `/s3` 长，先试前者。这保证
深挂载天然遮蔽浅挂载，且卸载深挂载后子树自动"露回"浅挂载——**遮盖与
恢复对称**，跟 mount/unmount 的语义完全一致。

验证方法：verify 第 2 条在 `/s3` 之下再挂 `/s3/private`，断言两边各自命中。

### 写路径同样路由

`put("/warehouse/user/new.out")` 经同一个路由函数落到 HDFS 后端——读和写
共用一张地契，命名空间才不会读写分裂。

易错点：前缀匹配必须按**路径段**对齐——`/s3data` 不能命中 `/s3` 的挂载。
实现里用 `path.startswith(prefix + "/")` 而非裸 startswith。

## 5. 关键代码

```python
def _route(self, path):
    for prefix, backend in self.mounts:          # 已按前缀长度降序
        if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
            rel = path[len(prefix):].lstrip("/")
            return backend, rel                  # 后端 + 相对路径
    raise KeyError(f"path not under any mount: {path}")

def mount(self, prefix, backend):
    if any(p == prefix for p, _ in self.mounts):
        raise ValueError(f"mount conflict at {prefix}")
    self.mounts.append((prefix, backend))
    self.mounts.sort(key=lambda m: -len(m[0]))   # 长前缀优先
```

坑清单：

- 根挂载 `/` 兜住一切——"未挂载路径"只有在**没有根挂载**的命名空间里才
  存在（verify 第 5 条为此专门建了一个无根命名空间）；
- `ls` 的目录/文件区分要靠后缀 `/` 约定——真实系统里后端会提供目录标记，
  S3 的"目录"只是约定俗成的前缀；
- 挂载冲突的检测只对比了精确前缀；生产系统还要拒绝"祖先已挂载"的嵌套
  冲突（挂 `/a` 再挂 `/a/b` 是合法的遮蔽，挂两个一模一样的前缀才是冲突）。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                              # 本文档
├── global_namespace.sh                    # 主演示脚本：apply/observe/verify/clean
├── global_namespace.py                    # 核心：挂载表 + 最长前缀路由
├── viz.py                                 # 独立可视化：全局树到后端的路由
├── images/
│   ├── unified_ns.architecture.json       # 图源（Typed JSON IR）
│   ├── unified_ns.html                    # 交互版架构图
│   └── unified_ns.svg                     # 双主题矢量版（README 内嵌）
└── output/
    └── viz_namespace.png                  # observe：路由示意图
```

## 7. 深入要点

**Q：挂载表谁来管？单点怎么办？**
它是一份小而关键的元数据——恰好是实验 16（元数据 HA）的用武之地。
Alluxio 把挂载表放 Master 的 Raft 日志里，所有节点看到同一个挂载视图。

**Q：跨后端改名（mv /s3/a /warehouse/b）怎么办？**
没有原子方案——两个后端没有共同事务。工程做法是"拷贝 + 删源"的最终一致，
或约定"rename 只在同挂载子树内合法"。Alluxio 的跨 UFS rename 也有同样限制。

**Q：为什么 HDFS 联邦不用最长前缀，而是块池？**
联邦把命名空间**横向切片**（每个 NameNode 管 `/share` 或 `/user` 的一块），
路由在客户端配置里静态完成——换来的是无状态、无路由热点的简单，代价是
跨子树 rename 不可用。与最长前缀是"动态灵活 vs 静态简单"的取舍。

**Q：这和对象存储的"prefix 即目录"什么关系？**
S3 没有目录，`data/2026/09/x.parquet` 只是一个键名。统一命名空间把
"前缀约定"翻译回"目录树"，让 POSIX 生态能吃对象存储——转换过程中
原子 rename、目录 mtime 这些语义必然缩水。

## 8. 总结

本实验把"多个存储装进一棵树"变成了一张挂载表加一个路由函数。**最长前缀
路由**四字，是所有统一命名空间产品的共同心脏。

下一篇 [14_consistent_hash](../14_consistent_hash/README.md)：数据在多节点
间怎么分？一致性哈希与虚拟节点——节点增删只迁移 1/N 的艺术。
