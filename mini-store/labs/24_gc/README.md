# 24 · 删除与空间回收：墓碑、宽限期与孤儿清扫

> "删除"是存储系统里最被低估的操作。用户手滑删错了怎么办？删到一半
> 崩溃了算删了还是没删？数据面删失败谁来重试？答案是一套**三段式删除**
> 协议：墓碑（可反悔）→ 宽限期（倒计时）→ 物理回收（与数据面对账）。
> S3 的删除标记、Ceph 的快照隔离、所有云厂商的"回收站"，同源。

## 1. 为什么需要它

直接删除有三个坑：

1. **不可逆**：手滑删除是最高频的真实事故，需要反悔窗口；
2. **删一半**：元数据删了、数据面的分片没删干净（崩溃/磁盘忙）——
   残留数据变成孤儿，占着空间却永远没人引用；
3. **对账缺失**：数据面有、元数据没有的分片，谁来发现？

> 验收：删除对象后宽限期内可恢复（反悔窗口）、到期物理回收；停机注入
> 产生孤儿 chunk 被 GC 对账清出。

## 2. 总览：三段式删除的时间线

![三段式删除](images/gc_timeline.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/24_gc/images/gc_timeline.html)
> （或本地打开 [`images/gc_timeline.html`](images/gc_timeline.html)）。

一句话心智模型：**删除先立墓碑，宽限期内可反悔，到期先删数据再清
元数据，孤儿靠对账揪出。**

## 3. 快速开始

```bash
./gc.sh                   # 三段式主线 / 宽限期边界 / 失败重试 / 孤儿对账
./gc.sh verify            # 单独重玩对账清扫
```

真实输出（主线验收）：

```
=====> [apply] 三段式主线：删除（墓碑）→ 宽限期内反悔 → 到期物理回收 → 孤儿清扫
--- PASS: TestThreePhaseDelete
```

测试内部的三幕：删除 a.jpg → Sweep 报告"宽限中 1 个"（未回收）→
Undelete 恢复（对象可见、版本继续单调）→ 再删并推进时钟超期 → Sweep
回收（数据删除 + 元数据移除）→ 分片转孤儿 → 下轮 Sweep 清扫孤儿。

## 4. 核心概念

### 墓碑：删除是一个必须持久化的事件

delete_object 只写墓碑（Deleted + DeletedAt），**分片保持 COMMITTED
不动**——反悔时对象直接复活，零成本。墓碑本身占元数据条目并推进版本，
这与实验 03（bitcask 墓碑）、08（复制墓碑）一脉相承：删除是状态变更，
不是"抹掉"。

### 宽限期：把不可逆变成可逆

DeletedAt 起算 Grace 时间内的删除可 Undelete 恢复。宽限期的选择是
RPO 的人为扩展：太短救不了手滑，太长元数据膨胀。S3 的删除标记 +
生命周期、各云的"回收站"都是这个模式的产品化。

### 物理回收的顺序铁律：先数据后元数据

Sweep 到期回收时：**先删数据面的分片，成功后才 Purge 元数据条目**。
顺序反了（先清元数据）会导致数据删除失败后无人认领——永久孤儿。
删除失败（磁盘忙/节点不可达）时墓碑保留，下一轮 Sweep 重试：
**GC 是幂等的、可重入的**。

### 孤儿对账：元数据为权威

孤儿 = 数据面存着、元数据不认领的分片。两类来源：purge 后数据删除
失败的残留；停机注入/上传中断的从未注册分片。判定靠**对账**：数据面
ListChunks 的结果减去元数据 KnownChunks——多出来的就是孤儿。实测注入
2 个孤儿分片，Sweep 清出 2 个，数据与元数据记录同时消失。

## 5. 关键代码

```go
// Sweep 主循环（节选）
for _, t := range meta.Tombstones() {
    age := now - t.DeletedAt
    if age < grace { recoverable++; continue }     // ① 宽限期内：不动
    if err := data.DeleteObjectData(...); err != nil {
        errors = append(...); continue             // 数据删失败：下轮重试
    }
    meta.Purge(...)                                 // ② 数据成功才清元数据
    purged++
}
// ③ 对账：数据有、元数据无 → 孤儿
known := set(meta.KnownChunks())
for _, id := range data.ListChunks() {
    if !known[id] { data.DeleteOrphan(id); orphansCleaned++ }
}
```

坑清单：

- 元数据的 delete_object **不能立即孤儿化分片**——反悔恢复时这些分片
  必须还是 COMMITTED（踩坑后修正：孤儿化移到 purge_object）；
- Store.Purge 返回单值（无 Result），别按 PutObject 的三返回值惯性写；
- 对账的权威在元数据："元数据有、数据面无"是事故（走补齐），"数据面有、
  元数据无"才是 GC 的猎物。

## 6. 文件结构

```
labs/24_gc/
├── README.md              # 本文档
├── gc.sh                  # 主演示脚本：apply/verify/destroy/verify
└── images/                # gc_timeline 三件套

mini-store/internal/meta/model.go   # delete_object/undelete/purge_object/purge_chunk
mini-store/internal/meta/store.go   # Tombstones/Undelete/Purge/PurgeChunk/KnownChunks
mini-store/internal/gc/gc.go        # Sweeper：宽限期 + 对账 + 幂等重试
```

## 7. 深入要点

**Q：为什么删除要三段式，一步删完不行吗？**
一步删完无法反悔，且"元数据删除"与"数据删除"是两个不同系统的操作，
不可能原子。三段式把不变量拆开：墓碑阶段只动元数据（可逆），回收阶段
按"先数据后元数据"联动（失败可重试，幂等）。

**Q：宽限期内 Undelete 了，但分片数据已经坏了怎么办？**
宽限期保护的是"误删除"，不保护"数据损坏"。损坏在墓碑阶段就该被 Scrub
（实验 06）发现——所以宽限期读仍走正常读路径（CRC 校验）。坏了的反悔
等于恢复了坏数据，这是"反悔窗口"与"数据健康"的正交问题。

**Q：孤儿分片怎么判定？会不会误删？**
对账：数据面全部 chunk - 元数据 KnownChunks = 孤儿。元数据是权威，
所以判定零误删的前提是元数据可靠（Raft 复制）。边界情况：正在上传的
分片（WRITING 态）在元数据里有记录，不会被判孤儿；对账瞬间恰好写入的
分片由重试兜底（GC 幂等，下一轮再确认）。

**Q：GC 扫描期间新的删除怎么办？**
无冲突：新删除写新墓碑（下一轮处理），本轮只看快照时点的墓碑清单。
GC 的幂等性让"扫描期间世界在变"变成非问题——漏掉的下一轮总会扫到。

## 8. 总结

三段式删除把"删数据"从业力变成协议：墓碑可反悔、宽限期可控、物理回收
幂等可重试、孤儿对账零遗漏。配合实验 26 的快照引用计数，空间生命周期
完整了：写入 → 快照引用 → 覆盖产生死 chunk → GC 清算。

下一篇 [25_drill](../25_drill/README.md)：⛓️ 集成点④——自愈演练日，
把 21-24 的全部能力放在真机上轰 45 分钟，用指标说话。
