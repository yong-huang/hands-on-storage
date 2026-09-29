# 05 · 单机对象存储 v0：确认即持久

> 一个进程、一条 HTTP 路由、一个只追加的 KV（key-value，按 key 存取 value）
> 引擎——本实验把存储引擎装配成单机对象存储服务，并回答产品级问题：**写请求
> 返回 200 的那一刻，数据真的持久了吗？** 读完你将看到一条可复现的验收链：
> 压测中 kill -9，重启后逐字节对账，已确认的对象一条不丢。

## Background

引擎最初是一个库：`internal/` 下的 Go 包，正确性靠单测背书。单测能覆盖引擎
语义，但它的崩溃模型是"精心构造的坏帧"，不是"压测打到一半 kill -9"。

库还不是产品。把 KV 引擎包成对象语义的服务后，必须回答：**写请求返回 200
（HTTP 状态码，表示成功）的那一刻，数据真的持久了吗？** 进程随时会死——死了
之后，已确认的对象必须全在（不丢），没确认的绝不能"回来半个"（不假）。

对象语义用的是 HTTP（浏览器与服务之间的请求/响应协议）的三个动词 PUT/GET/
DELETE，分别对应写入、读取、删除。

单测答不了这个问题。答案是一条可用脚本复现的验收链：真实 HTTP、真实并发、
压测中 kill -9（强制终止进程的信号，进程没有机会清理）、重启后对账（逐条
比对预期与实际数据）。

## What

**定义**：一个单机对象存储服务：HTTP 接口 `/objects/{key}` 的三个动词直接
映射 KV 引擎——PUT → `Put(key, body)`，GET → `Get(key)`（不存在返回 404，
即 HTTP 的"资源不存在"状态码），DELETE → `Delete(key)`。

确认点压在存储引擎的 fsync（强制把内核缓存的数据刷到磁盘的系统调用）之后：
200 返回即已落盘。

对象（object）是对象存储的基本存储单位：一个 key 加一段不透明字节体；本篇
里它暂时就是一个 KV 条目。

可以把服务想象成带签收制度的柜台：店员（HTTP 层）必须等仓库管理员（存储
引擎）把货真正上架（fsync 返回）才给你开收据（200）。但和普通柜台不同的是：
收据开出后哪怕店铺当晚失火（进程崩溃），收据上的货也不会丢——这正是本实验
要验收的不变量（无论怎么崩溃都必须成立的性质）。

![ministored 单机模式](images/ministored_single.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/05_single_store/images/ministored_single.html)
> （或本地打开 [`images/ministored_single.html`](images/ministored_single.html)）。

看图方法：PUT 的实线走"HTTP → bitcask → WAL 帧 fsync → 返回 200"，确认点压
在最底层。

bitcask 是内存放索引、磁盘只追加的 KV 引擎（见
[03_bitcask](../03_bitcask/README.md)）；WAL 帧是预写日志里带校验的一条记录
（见 [02_wal](../02_wal/README.md)）。

右侧是崩溃/重启路径：kill -9 之后靠重放恢复索引。绿色对号标注的是验收不变
量——已确认的必在，未确认的绝不残缺。

一句话心智模型：**200 的意思是 fsync 已返回；重启的意思是重放已完成。**

## When to Use

在做什么事的时候需要"集成点 + 端到端验收"：

- **给存储服务定义写确认语义时**：先决定 200 意味着什么（fsync 之后还是
  异步落盘），整个系统的可靠性上限由此决定。
- **验收存储进程的崩溃行为时**：把 kill -9 插进压测再对账——进程级故障只有
  进程级验收能抓。
- **以库为零件组装服务时**：集成层只做装配、不写存储逻辑，语义与库同源。

何时不用的更简替代：原型与学习阶段直接用库即可；数据可再生或允许丢失的服务
不需要最保守的确认语义（吞吐换持久是真实的成本）。

同类方案对比：

| 方案 | 差异 | 什么时候选它 |
|---|---|---|
| 单机单副本（本篇） | 最简持久语义；机器没了数据没了 | 学习、原型、可容忍重建 |
| 主备同步复制 | 节点故障数据仍在；写延迟增加 | 数据要活得比一台机器久 |
| 多副本 + 分片放置 | 容量与故障域同时扩展 | 数据超过单盘/单机规模 |
| 云托管对象存储 | 不运维、按量付费 | 不想自己扛可靠性的业务 |

## Quick Start

前置：装有 Go 工具链的机器；服务端口默认 19200（可用 PORT 环境变量更换）；
脚本在 `mini-store/labs/05_single_store/` 目录下执行。

```bash
./single_store.sh              # 一条龙：apply(起服务+curl) -> observe -> destroy(压测中 kill -9) -> verify(对账) -> clean
PORT=19200 ./single_store.sh   # 换端口
```

（curl 是命令行 HTTP 客户端，用来直接发请求。）

apply——增查删走通的输出：

```
=====> [apply] curl 走通 增 → 查 → 删
PUT hello.txt -> 200
GET hello.txt -> hello-mini-store
DELETE hello.txt -> 200
GET (已删) -> 404 （期望 404）
```

destroy + verify 的真实输出——压测第 150 个对象确认后放出 10 个在途请求
（已发出、还没等到响应的请求），kill -9 不等它们：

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

诚实预期：在途的 10 个每次跑结果可能不同——已落盘/没落盘都合法，但**绝不
允许出现半个**；已确认的 150 个必须 150 完好。RPO（Recovery Point
Objective，恢复点目标：崩溃最多允许丢多少已确认数据）=0 是本服务的硬承诺。

接口速览：

| 接口 | 作用 |
|---|---|
| `PUT /objects/{key}` | 写对象；返回 200 即已 fsync 落盘 |
| `GET /objects/{key}` | 读对象；不存在返回 404 |
| `DELETE /objects/{key}` | 删除对象；幂等（重复调用结果一致） |
| `GET /healthz`、`GET /stats` | 探活与运行统计 |
| `bitcask.Open(SyncEach: true)` | 每笔写内部追加 + fsync 的打开选项 |

## How It Works

### PUT 的四跳：确认点压在哪

```go
// PUT 的全部承诺，浓缩在这四行：
body := http.MaxBytesReader(w, r.Body, 64<<20)
if err := s.db.Put(key, mustRead(body)); err != nil {   // 内部：追加 + fsync
    http.Error(w, "写入失败", http.StatusInternalServerError)
    return
}
w.WriteHeader(http.StatusOK)   // 走到这里 = 已 fsync，"确认即持久"的兑现点
```

为什么这样写：确认点必须在 fsync 之后。把 `WriteHeader(200)` 提到 Put 前面
（或改成异步写），就是在卖没付款的货——200 的承诺瞬间破产。

`MaxBytesReader` 限制请求体最大 64MB，防止单个请求撑爆服务内存。

### SyncEach：最保守的确认语义

服务用 `bitcask.Open(dir, Options{SyncEach: true})` 打开引擎：每次 Put 内部
WAL 追加后立即 fsync——写确认的单价（见
[01_io_bench](../01_io_bench/README.md)）按每笔写支付。

这是吞吐换 RPO=0 的取舍。生产系统会把 fsync 攒批（组提交），见
[29_bench](../29_bench/README.md)；主干 v0 先把正确性立住，性能后面再赎。

### 不丢不假：两个失败半区

崩溃时刻把请求劈成两个半区：

- **已确认半区**（服务端已回 200）：fsync 已返回，任何崩溃都不丢——RPO=0；
- **未确认半区**（在途请求）：可能已落盘（页缓存侥幸——页缓存是内核的文件
  内容内存副本——加上单条 write 的原子性），可能没落盘，两种都合法。

唯一不允许的是"半个对象"：WAL 的帧原子性保证重放时要么整条有效、要么整条
截断。所以未确认对象的状态空间只有 {完整存在, 不存在} 两个点。

### 从单测到端到端

单测（`go test -race`；-race 是 Go 的数据竞争检测器）覆盖引擎语义；集成
脚本覆盖进程级验收：真实 HTTP、真实并发、真实 kill -9、真实重启对账。

验收链是：WAL 帧原子性（见 [02_wal](../02_wal/README.md)）→ 引擎索引恢复
（见 [03_bitcask](../03_bitcask/README.md)）→ HTTP 语义（本篇）。断任何
一环，对账报告立刻变红。

### 对象语义压在 KV 之上

`/objects/{key}` 的三个动词直接映射 bitcask：PUT → `Put(key, body)`，GET →
`Get(key)`（404 = `ErrNotFound`），DELETE → `Delete(key)`。

"对象"目前就是"一个 KV 条目"。大文件切分（见
[19_objstream](../19_objstream/README.md)）与元数据映射（见
[11_meta_model](../11_meta_model/README.md)）会替换这个映射，但 HTTP 语义
不变：**接口是主干，实现是零件**。

## Pitfalls & Q&A

踩坑清单：

- **确认点不在 fsync 之后**：现象是对账发现"回过 200 的对象没了"；原因是
  200 发在落盘之前（或异步写）；解法是 200 只在 `Put` 返回之后发。
- **key 不设防**：现象是奇怪的 key 搅碎文件名/元数据语义；解法是入口校验
  正则 `^[a-zA-Z0-9._-]{1,256}$`（只允许字母、数字、点、横线、下划线，
  长度 1~256）——HTTP 路径是走廊，必须设防。
- **DELETE 不幂等**：反复删除必须返回同样结果；墓碑设计（见
  [03_bitcask](../03_bitcask/README.md)）天然满足，重启后依然满足。

深入问答：

**Q：压测中 kill -9，为什么已确认数据一条不丢？**

每条已确认写入都完整经历了 write + fsync；kill -9 最多丢掉页缓存里未确认的
部分，已确认部分已强制落盘。重启后重放恢复索引，对账 RPO=0。

**Q：未确认的请求重启后为什么不会出现"半个对象"？**

单条记录是单个 write 系统调用写出的完整帧（len + payload + CRC），重放时
CRC 不过的帧整条截断。所以未确认对象只有"完整存在"与"不存在"两个状态。

**Q：这个单机版本的 RPO/RTO 是多少？瓶颈在哪？**

RPO=0（已确认部分）；RTO（Recovery Time Objective，恢复耗时目标：从崩溃到
重新可用要多久）= 进程重启 + 索引恢复。

10 万 key 的索引恢复约 10ms，走的是引擎的 hint 快路径（hint：加速索引恢复的
位置清单），见 [03_bitcask](../03_bitcask/README.md)。

瓶颈是"单进程单盘"：盘坏数据全没、机器挂服务全停、吞吐受单盘顺序 fsync
限制。

三个答案分别是多副本（见 [08_replica](../08_replica/README.md)）、元数据
高可用（见 [12_raft_cluster](../12_raft_cluster/README.md)）、组提交（见
[29_bench](../29_bench/README.md)）。
