# 05 · ⛓️ 集成点①——单机对象存储 v0：确认即持久

> 前四个实验攒齐了零件：01 量出了持久化的代价、02 造了崩溃一致性的地基、
> 03 加上了 O(1) 读写、04 学会了自清空间。本实验把它们装进一个 HTTP 进程——
> **mini-store 主干 v0 诞生**。从这一篇起，每个实验产出的模块都往这棵主干上接，
> 直到项目 30 长成完整分布式系统。集成点的验收只有一条铁律：**端到端打真枪**。

## 1. 为什么需要它

前四个实验的产出都是库（`internal/`），库的正确性靠单测背书，但单测的崩溃
模型是"精心构造的坏帧"，不是"压测打到一半 kill -9"。对象语义（PUT/GET/DELETE）
把 KV 引擎包成用户可见的产品后，必须回答最终问题：

> **写请求返回 200 的那一刻，数据真的持久了吗？**
> 进程随时会死——死了之后，已确认的对象必须全在（不丢），没确认的必须不会
> "回来半个"（不假）。

这不是一句话承诺，是可用脚本复现的验收：**压测中 kill -9，重启后对账**。

## 2. 总览：请求的旅程与崩溃时刻

![ministored 单机模式](images/ministored_single.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/05_single_store/images/ministored_single.html)
> （或本地打开 [`images/ministored_single.html`](images/ministored_single.html)）。

看图方法：PUT 的实线走"HTTP → bitcask → WAL 帧 fsync → 返回 200"，确认点
压在最底层；右侧的崩溃/重启路径展示 kill -9 之后靠重放恢复索引。绿色对号
标注的是验收不变量：已确认的必在、未确认的绝不残缺。

一句话心智模型：**200 的意思是 fsync 已返回；重启的意思是重放已完成。**

## 3. 快速开始

```bash
./single_store.sh              # 一条龙：apply(起服务+curl) -> observe -> destroy(压测中 kill -9) -> verify(对账) -> clean
PORT=19200 ./single_store.sh   # 换端口
```

apply——增查删走通：

```
=====> [apply] curl 走通 增 → 查 → 删
PUT hello.txt -> 200
GET hello.txt -> hello-mini-store
DELETE hello.txt -> 200
GET (已删) -> 404 （期望 404）
```

destroy + verify——压测第 150 个对象确认后放出 10 个在途请求，kill -9：

```
=====> [destroy] 连续 PUT 300 个对象（每个 1KB），中途 kill -9
--- 已确认 150 个，放出 10 个并发在途 PUT，kill -9 不等它们 ---
kill -9 已送达 (pid=81490)

========== RPO 对账报告 ==========
已确认（服务端回过 200）: 150  —— 完好: 150
未确认（kill 时在途）    : 10  —— 已落盘且完好: 10，不存在: 0
损坏/丢失/异常           : 0
>>> 断言通过：确认即持久（RPO=0），未确认的要么完整存在要么不存在（不假）
```

（在途的 10 个每次跑结果可能不同：已落盘/没落盘都合法——但**绝不允许出现半个**。）

## 4. 核心概念

### 对象语义压在 KV 之上

`/objects/{key}` 的三个动词直接映射 bitcask：PUT → `Put(key, body)`，GET →
`Get(key)`（404 = `ErrNotFound`），DELETE → `Delete(key)`。对象存储的"对象"
目前就是"一个 KV 条目"——大文件切分（实验 19）、元数据映射（实验 11）都会
在后面替换这个映射，但 HTTP 语义不变：**接口是主干，实现是零件**。

### 确认点压在哪：SyncEach

`bitcask.Open(dir, Options{SyncEach: true})`——每次 Put 内部 WAL 追加后立即
fsync（实验 01 的单价 × 每笔写）。这是最保守的确认语义，吞吐换 RPO=0。
生产系统会把 fsync 攒批（组提交），那是实验 29 的优化课题；主干 v0 先把
**正确性**立住，性能后面再赎。

### 不丢不假：两个失败半区

崩溃时刻把请求劈成两个半区：

- **已确认半区**（服务端已回 200）：fsync 已返回，任何崩溃都不丢——RPO=0；
- **未确认半区**（在途请求）：可能已落盘（页缓存侥幸 + 单条 write 原子）、
  可能没落盘，两种都合法；**唯一不允许的是"半个对象"**——WAL 的帧原子性
  保证重放要么整条有效、要么整条截断。

验证方法就是脚本的对账报告：每个已确认 key 内容逐字节比对；未确认 key 要么
200 且完好、要么 404，其他任何响应都算失败。

### 从单测到端到端

单测（`go test -race`）覆盖引擎语义，集成脚本覆盖**进程级**验收：真实 HTTP、
真实并发、真实 kill -9、真实重启对账。chain 是：WAL 帧原子性（02）→ 引擎索引
恢复（03）→ HTTP 语义（本篇），断任何一环，对账报告立刻红。

## 5. 关键代码

```go
// PUT 的全部承诺，浓缩在这四行：
body := http.MaxBytesReader(w, r.Body, 64<<20)
if err := s.db.Put(key, mustRead(body)); err != nil {   // 内部：追加 + fsync
    http.Error(w, "写入失败", http.StatusInternalServerError)
    return
}
w.WriteHeader(http.StatusOK)   // 走到这里 = 已 fsync，"确认即持久"的兑现点
```

坑清单：

- **确认点必须在 fsync 之后**：把 `WriteHeader(200)` 提到 Put 前面（或异步写）
  就是在卖没付款的货；
- key 必须校验（`^[a-zA-Z0-9._-]{1,256}$`）：HTTP 路径是走廊，不设防的 key 能把
  文件名/元数据语义搅碎；
- 没有幂等性的 DELETE 反复调用要返回同样的结果——墓碑设计（03）天然满足，
  重启后依然满足。

## 6. 文件结构

```
labs/05_single_store/
├── README.md              # 本文档
├── single_store.sh        # 主演示脚本：apply/observe/destroy/verify/clean
└── images/                # ministored_single 三件套

mini-store/cmd/ministored/
└── main.go                # 主干进程 v0：-mode=single，HTTP 路由 + /healthz + /stats
```

（引擎、WAL、merge 全部复用 `internal/` 包——集成点不写存储逻辑，只做装配。）

## 7. 深入要点

**Q：什么是"确认即持久"？实现上靠什么兑现？**
写请求返回成功时，数据必须经受住任意后续崩溃。兑现点：bitcask SyncEach →
WAL 追加 + fsync → HTTP 200。三层任何一层"先返回后落盘"，语义即破产。

**Q：压测中 kill -9，为什么已确认数据一条不丢？**
每条已确认写入都经历了完整的 write + fsync（实验 01/02）；kill -9 最多丢
页缓存里未确认的部分，而已确认部分已强制落盘。重启后重放恢复索引，对账
RPO=0。

**Q：未确认的请求重启后为什么不会出现"半个对象"？**
单条记录 = 单个 write 系统调用写出的完整帧（len+payload+CRC）。重放时 CRC
不过的帧整条截断。所以未确认对象的状态空间只有 {完整存在, 不存在} 两个点。

**Q：这个单机版本的 RPO/RTO 是多少？瓶颈在哪？**
RPO=0（已确认部分），RTO = 进程重启 + 索引恢复（10 万 key 约 10ms，实验 03）。
瓶颈：单进程单盘——盘坏数据全没、进程所在机器挂服务全停、吞吐受单盘顺序
fsync 限制。这三个问题的答案分别是多副本（08）、元数据高可用（12）、组提交
（29）——都是后面实验。

## 8. 总结

主干 v0 诞生：一个进程、一条 HTTP 路由、一个引擎，把前四个实验的成果装进
"确认即持久"的对象服务，并用 kill -9 压测证明了它。第一阶段（项目 1-5）完成——
数据已经可以可靠地写到磁盘上。

但单机的一切在"这台机器没了"面前都不堪一击。第二阶段起（项目 6-10）：校验和
 Scrub、一致性哈希放置、多副本、纠删码——数据开始学会**活得比一台机器久**。
下一篇 [06_checksum_scrub](../06_checksum_scrub/README.md)：磁盘会撒谎，CRC
要查岗。
