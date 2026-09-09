# 19 · 大文件与断点续传：4MB 分片，并发条带，秒传恢复

> 前面的实验都在传"小对象"。一个 100MB 的视频一个 PUT 塞进去：内存翻倍、
> 任何网络抖动全部重来。对象存储对大文件的标准答案是三件套：**切分**（定长
> 分片）、**并发**（条带上传，worker 池重叠传输）、**续传**（会话记录已传
> 分片，恢复时秒传跳过）。S3 的 multipart、GFS 的 chunk 流全是这套。

## 1. 为什么需要它

大文件直传的三个死穴：单请求超时（传 90 分钟断一次就全重头）、内存峰值
（整个文件读进内存才算哈希）、无法利用并行带宽。分片化一石三鸟：

> 4MB 一片 → 逐片算 SHA-256 → worker 池并发上传 → manifest 清单记录每个
> 分片的哈希与位置 → 中断后按清单续传，已传的秒传跳过。

> 验收：100MB 并发上传 < 串行 50%；中断后续传只补缺失；清单校验通过。

## 2. 总览：切分、并发与续传

![大文件上传](images/objstream_flow.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/19_objstream/images/objstream_flow.html)
> （或本地打开 [`images/objstream_flow.html`](images/objstream_flow.html)）。

一句话心智模型：**文件是分片的有序列表，上传是 worker 池消费任务队列，
manifest 是断点续传的存折。**

## 3. 快速开始

```bash
./objstream.sh            # 100MB 上传读回 → 并发对比 → 中断续传 → 防篡改
./objstream.sh observe    # 单独看并发加速比
```

真实输出（100MB / 25 分片 / 每分片注入 60ms 传输时延）：

```
=====> [observe] 并发 vs 串行（每分片注入 60ms 传输时延）
    串行(1 worker) 1.625s vs 并发(8 workers) 259ms —— 比例 16%

=====> [verify] 续传：已传分片秒传跳过，只补缺失；篡改分片被 SHA 拦下
    篡改被拦下: objstream: 分片 1 校验失败
```

## 4. 核心概念

### 4MB 定长分片

与 GFS chunk、S3 part 同量级。定长（末片除外）让分片边界可以纯计算得出，
续传时无需任何额外元数据就能定位"第 i 片是文件的哪些字节"。分片即校验
单元（每片一个 SHA-256）也是重传单元（坏一片只重传一片）。

### manifest：断点续传的存折

清单记录每个分片的序号、存储键、SHA-256、大小，外加文件级 ETag（所有分片
哈希的再哈希——与 S3 multipart ETag 同思路）。会话打开时若有 manifest 即
进入续传模式。秒传判定很严格：**分片存在且 SHA 一致**才跳过——半截写入
（掉电时写的部分分片）会被哈希拦下重新传。分片落盘用"临时名 + 原子
rename"，保证 manifest 里引用的分片要么完整要么不存在。

### 并发度：重叠传输

worker 池大小 = 并发度。串行（1 worker）与并发（8 workers）跑同一份 100MB：
实测比例 16%，远优于 50% 的验收线。并发度的上限是上游带宽与对端写入能力，
不是 worker 数——8 之后收益递减。

### 完整性链条

分片 SHA-256（逐片）→ 文件 ETag（分片哈希的再哈希）→ 读回时逐片验 SHA +
总长对账。三层校验让"哪个分片坏了"随时可答——这是断点续传与修复的前提。

## 5. 关键代码

```go
// worker 池消费分片任务：秒传判定 → 临时名写入 → 原子 rename
for j := range jobs {
    if s.chunkUploaded(j.idx, j.data, j.sha) {
        s.markChunk(j); continue               // 秒传：已存在且哈希一致
    }
    os.WriteFile(s.chunkPath(j.idx)+".tmp", j.data, 0o644)
    os.Rename(tmp, s.chunkPath(j.idx))         // 原子落盘
    s.markChunk(j)
}

// 读回：按清单逐片验 SHA + 总长对账
for _, c := range man.Chunks {
    if hex.EncodeToString(sha256sum(raw)) != c.SHA {
        return nil, fmt.Errorf("分片 %d 校验失败", c.Index)
    }
}
```

坑清单：

- 读入端顺序、上传端并发：读大文件要**顺序读**（磁盘友好），并发发生在
  上传 worker 池，别把读入端也做成随机的；
- 分片写入必须原子（tmp+rename）：半截分片如果被 manifest 引用，续传的
  秒传判定反而会跳过它——"存在但坏"比"不存在"更危险；
- 时延注入要建在**每 worker 的传输路径**上而不是共享读入端——共享端注入
  时延对并发毫无影响（真实踩坑：并发收益测出来是 0）。

## 6. 文件结构

```
labs/19_objstream/
├── README.md              # 本文档
├── objstream.sh           # 主演示脚本：apply/observe/destroy/verify
└── images/                # objstream_flow 三件套

mini-store/internal/objstream/objstream.go       # Session：切分/worker 池/续传/manifest
mini-store/internal/objstream/objstream_test.go  # 100MB 读回 / 并发对比 / 续传 / 防篡改
```

## 7. 深入要点

**Q：分片大小怎么选？**
太大：失败重传代价高、内存峰值高；太小：元数据与请求开销大。4~16MB 是
常见区间（S3 最小 5MB、GFS 64MB chunk 是另一种权衡）。分片大小同时是
校验粒度与重传粒度。

**Q：断点续传的"断点"记在哪？为什么？**
记在服务端/会话目录的 manifest 里（分片级存证），而不是客户端内存——
续传可能跨进程重启。秒传判定用哈希而不是"文件存在"，防半截写入。

**Q：为什么文件 ETag 用"分片哈希的再哈希"？**
与 S3 multipart ETag 兼容（md5-of-md5s 的思路）；逐片哈希已经算过，再哈希
几乎免费，且能独立验证"清单描述的对象"与"实际分片序列"一致。

**Q：并发上传会不会打爆服务端？**
会，所以并发度、限速都是客户端参数（本实验 worker 池），服务端还有准入
控制与配额（生产系统）。条带并发的前提是服务端能并行吸收——这又回到
放置策略与多副本的写入扇出。

## 8. 总结

大文件从"一个 PUT"变成"一组分片任务"：切分定边界、SHA 管完整、worker 池
管吞吐、manifest 管续传。数据面的最后一块拼图就位。下一篇
[20_s3_gateway](../20_s3_gateway/README.md)：⛓️ 集成点④——把这一切装进
S3 兼容网关，让 aws cli 直接访问 mini-store。
