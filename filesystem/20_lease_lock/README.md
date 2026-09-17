# 20 · 分布式租约锁：锁会过期，令牌单调

> "加个分布式锁不就行了？"——这句话是无数数据事故的开场白。分布式锁的
> 三个真相：**锁会过期**（GC 停顿超 TTL，锁自动转手）、**令牌单调**（每次
> 授予 token+1）、**存储端是把门人**（旧令牌的迟到写被物理拒绝）。没有
> fencing token 的分布式锁，只是把竞态条件推迟到最倒霉的那天。

## 1. 为什么需要它

锁的本地直觉是"持有了就独占"。分布式里这个直觉会杀人：客户端 A 拿到锁 →
GC 停顿 20 秒 → 锁过期转给 B → A 醒来以为自己还持锁，继续写共享存储 →
B 的写入被 A 覆盖。**锁服务无法阻止 A 的进程继续运行**——它能做的只是
事后裁决，而裁决的依据就是 fencing token：每次授予单调递增，存储端拒绝
见过更大令牌的写。

Kubernetes 的 Lease API、HDFS NameNode 的 lease、Chubby 的 sequencer，
全是这套机制的不同化身。本实验用虚拟时钟把 GC 停顿变成可控的"时间快进"。

## 2. 总览：核心机制一图看懂

![租约锁状态](images/lock_states.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/filesystem/20_lease_lock/images/lock_states.html)
> （或本地打开 [`images/lock_states.html`](images/lock_states.html)）。

看图方法：锁只有两个状态，但每次"无主 → 持有"的授予都把 token 加一。
持有者靠 TTL 内续期保活；释放或过期都回到无主——而新授予的 token 永远
大于历史所有令牌，这就是存储端裁决迟到写的依据。

一句话心智模型：**锁是租的不是买的；令牌是票根，越新越有效。**

## 3. 快速开始

```bash
./lease_lock.sh              # 一条龙：apply(四幕剧) -> observe(出图) -> verify(断言) -> clean
./lease_lock.sh verify       # 只跑断言：互斥 / 过期转手 / 令牌校验 / fencing
```

apply 的真实输出（虚拟时钟，TTL=10）：

```
[1] A 获取锁: True (token=1)；B 再获取: False（互斥生效）
[2] A 续期(第6拍): True；token 仍为 1
[3] A 停顿 11 拍后: 过期转手 True，B 获得 token=2；A 的旧令牌续期 False
[4] 存储端内容: 'B-fresh-write'，拒绝旧令牌写 1 次——fencing 挡住脑裂
```

verify 步骤的真实输出：

```
[PASS] 互斥: A 持有期间 B 获取失败
[PASS] 过期转手: A 停顿超 TTL，B 获得 token=2（比 A 的 1 大，fencing 单调）
[PASS] 身份清零: 旧持有者的续期与释放全部失败
[PASS] 令牌校验: token 错配的续期被拒；正确 token 续期成功
[PASS] fencing: 旧令牌写被拒，数据不被迟到的旧持有者污染
5/5 断言通过 —— 锁会过期，令牌单调，存储端是把门人
```

observe 产出图（`output/viz_lock.png`）：上图是锁的持有时间线（A 因停顿
掉锁、B 接管），下图是存储端的四笔写——旧令牌的两笔被标红拒绝。

## 4. 核心概念

### 过期是特性不是缺陷

锁服务**无法区分**"持有者死了"和"持有者暂时卡住"。租约把这个问题变成
参数选择：TTL 短→切换快但误收多，TTL 长→稳但等待久。无论怎么选，过期
转手都会发生——设计必须假设它会发生。

### Fencing token：把裁决下放到存储端

锁服务说"B 现在持锁"，但 A 的进程还活着、还在写。唯一可靠的防线在
**存储端**：每次授予令牌 +1，存储端记录见过的最大令牌，小者拒绝。
A 的迟到写带着 token=1 撞上 max_seen=2——物理失败，无需任何人在线仲裁。

验证方法：verify 第 5 条让旧令牌的写撞上新令牌之后的存储，断言被拒且
数据未被污染。

### 续期与身份

续期必须"人票合一"：持有者名对、令牌也要对。令牌错配的续期失败——
这堵住了"旧持有者用旧身份续新锁"的漏洞。

## 5. 关键代码

```python
def acquire(self, client):
    self._expire_if_needed()          # 过期检查永远先行
    if self.holder is not None:
        return False, 0
    self.token += 1                   # fencing token 单调递增
    self.holder, self.expires_at = client, self.clock.now + self.ttl
    return True, self.token

class FencedStorage:
    def write(self, token, key, value):
        if token < self.max_token_seen:
            self.rejected += 1        # 迟到的旧持有者：物理拒绝
            return False
        self.max_token_seen = max(self.max_token_seen, token)
        self.data[key] = value
        return True
```

坑清单：

- 没接 fencing 的分布式锁（如裸 Redis SETNX）**只是竞态延迟器**——
  Martin Kleppmann 与 antirez 的那场著名争论，结论就是这句；
- 时钟必须用单调钟（对照实验 16 的坑清单）——墙钟回拨 = 租约凭空延长；
- 锁的 TTL 与业务的关键区时长无关——关键区超时只能靠 fencing 兜底，
  不能靠"我假设很快"。

## 6. 文件结构

```
labs-style 布局（本实验）
├── README.md                           # 本文档
├── lease_lock.sh                       # 主演示脚本：apply/observe/verify/clean
├── lease_lock.py                       # 核心：虚拟时钟 + LeaseLock + FencedStorage
├── viz.py                              # 独立可视化：时间线 + fencing 拒绝
├── images/
│   ├── lock_states.lifecycle.json      # 图源（Typed JSON IR）
│   ├── lock_states.html                # 交互版状态机
│   └── lock_states.svg                 # 双主题矢量版（README 内嵌）
└── output/
    └── viz_lock.png                    # observe：时间线与拒绝图
```

## 7. 深入要点

**Q：锁服务本身高可用后，还需要 fencing 吗？**
需要。锁服务高可用保证"授予记录不丢"，不保证持有者的行为——GC 停顿的
A 拿着有效租约照样写。fencing 防的是**持有者侧的时序错乱**，与锁服务的
可靠性正交。

**Q：为什么令牌能单调？谁保证？**
单点锁服务用一个整数自增即可；多副本锁服务用 Raft 日志决定授予顺序
（实验 18）——日志序就是令牌序。

**Q：读写锁、公平锁怎么扩展？**
租约模型天然兼容：读锁授予时 token 相同/递增 + 计数，写锁要求独占。
公平性用"申请队列 + 授予顺序 = 队列序"实现，token 依然单调。

**Q：Kubernetes Lease 是怎么用的？**
`coordination.k8s.io/Lease` 对象记录 holderIdentity + renewTime；控制器
选主就是"定期尝试更新 Lease，更新成功者为主"。KCM/Scheduler 的 HA 全靠
它——配上 16 实验的 fencing 思路就是完整方案。

**Q：不用锁行不行？**
很多场景行：幂等写 + 乐观并发（版本号 CAS）往往更简单。锁是"互斥语义
最直观"的表达，但每次用锁前值得先问：冲突真的存在吗？冲突的代价真的
大于协调的成本吗？

## 8. 总结

本实验把分布式锁从"一个 API"还原成"一套契约"：**租约定义了持有的时间
边界，fencing token 定义了迟到写的裁决规则**。两者缺一，锁就是装饰。

下一篇 [21_quorum](../21_quorum/README.md)：N=5 W=3 R=3 的读写仲裁——
为什么"读三份取最新"就能读到我写的？
