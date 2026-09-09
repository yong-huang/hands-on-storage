# 20 · ⛓️ 集成点④——S3 兼容网关：让 aws cli 说 mini-store

> 第四阶段收官集成点。mini-store 有了对象存储的一切内核——KV 引擎、副本、
> EC、元数据、大文件条带——但外界只认一种语言：**S3 API**。本实验实现 S3
> 核心子集（path-style + AWS Signature V4），让 `aws s3 cp/ls/rm` 直接操作
> mini-store。S3 兼容是对象存储的事实标准门槛：过了这关，整个生态（s3cmd、
> boto3、rclone、Spark）都是你的客户端。

## 1. 为什么需要它

自造 API 的成本由每个客户端承担：SDK 不存在、工具不支持、用户要学习。
S3 API 是对象存储的 lingua franca——实现它，mini-store 立刻接入全部生态。
而 S3 真正的难点恰恰不在 API 形状，而在两处协议细节：

1. **SigV4 签名**：aws cli 发来的每个请求都带 AWS Signature V4——验签不过
   一切免谈；
2. **响应的字段纪律**：ListObjectsV2 的 XML、HEAD 的 Last-Modified 头、
   Range 请求的 206——少一个字段客户端直接崩。

> 验收：`aws s3 cp/ls/rm` 全部可用；20MB 大文件自动 multipart 逐字节一致；
> 错误签名 403。

## 2. 总览：一次签名的旅程

![S3 网关](images/s3_gateway.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/20_s3_gateway/images/s3_gateway.html)
> （或本地打开 [`images/s3_gateway.html`](images/s3_gateway.html)）。

一句话心智模型：**验签是门卫，规范请求是暗号，Range 是并行下载的钥匙。**

## 3. 快速开始

```bash
./s3_gateway.sh           # 起服务 → aws cli 基础链路 → 20MB multipart → 篡改 403 → 清理
export AWS_ACCESS_KEY_ID=ministore AWS_SECRET_ACCESS_KEY=ministore-secret AWS_DEFAULT_REGION=us-east-1
aws --endpoint-url http://127.0.0.1:$PORT s3 ls s3://photos/    # 服务运行时手动把玩
```

真实输出（真机验收）：

```
=====> [destroy] 大文件：20MB 自动 multipart 上传 + 并行分段下载
>>> 断言通过：20MB multipart 逐字节一致

=====> [destroy] 篡改签名：非法 SK 的请求必须 403
>>> 断言通过：SignatureDoesNotMatch → 403
```

## 4. 核心概念

### SigV4：每个字节都有规矩

签名链：规范化请求（方法 + 转义路径 + **排序后编码的查询串** + 排序头 +
payload 哈希）→ 拼上 scope 做二次哈希 → HMAC 链派生密钥 → 比对签名。
三处最容易翻车的细节（全部真实踩过）：

- **查询串要"解码 → 按键排序 → RFC3986 重编码"**——服务端收到的顺序与
  客户端签名的顺序无关；
- **空值参数也是参数**：`?uploads` 在规范查询串里必须写成 `uploads=`；
- **HTTP 头名用规范形式**：Go 会把 `LastModified` 规范化成 `Lastmodified`
  （非法），要写标准头 `Last-Modified`。

实现的正确性不由自己背书：单测里用 **AWS 官方文档的测试向量**（固定请求 +
期望签名 `f0e8bdb8...`）对表——不是"自己签自己验"的循环论证。

### path-style 与 XML 纪律

`/{bucket}/{key}` 的 path-style 对自托管最友好（不用通配符域名）。客户端
对响应字段的纪律严苛：ListObjectsV2 要求 XML 的 Key 按序、前缀过滤准确、
continuation token 可续；HEAD 响应的 ETag/Last-Modified/Content-Length
缺一不可（aws cli 的 s3 cp 下载前先 HeadObject）。

### Range：并行分段下载的钥匙

aws cli v2 下载大文件时发**并行分段 GET**（`Range: bytes=0-8388607` +
`If-Match` ETag）。网关必须正确响应 206 + Content-Range + 精确切片——
本实验没有 Range 支持时，每次分段请求都收到全量 20MB，aws 重试追加后
得到 36MB 的"缝合怪"。这是本实验最有教学价值的一个 bug（真实踩坑）。

### Multipart 三段式

Initiate（发 uploadId）→ UploadPart（按 partNumber 存）→ Complete（按序
拼接 + 清理会话）。aws cli 对 >8MB 的文件自动走 multipart，20MB 文件 =
3 个 8MB part 并发上传。拼接内容与原文件逐字节一致（cmp 验证）。

## 5. 关键代码

```go
// Range 请求：206 + Content-Range + 精确切片（aws cli 并行下载的前提）
if rng := r.Header.Get("Range"); rng != "" {
    start, end, ok := parseRange(rng, int64(len(v)))
    w.Header().Set("Content-Range",
        fmt.Sprintf("bytes %d-%d/%d", start, end, len(v)))
    w.WriteHeader(http.StatusPartialContent)
    w.Write(v[start : end+1])
    return
}

// 验签：body 哈希先对账（防篡改），再验签名（防伪造）
if declared := r.Header.Get("X-Amz-Content-Sha256"); declared != payloadHash {
    s3Error(w, "XAmzContentSHA256Mismatch", "请求体与 content-sha256 不符", 400)
}
if err := Verify(r, payloadHash, sk); err != nil {
    s3Error(w, "SignatureDoesNotMatch", err.Error(), 403)
}
```

坑清单：

- 桶名规则是 S3 协议的一部分：`v7`（2 字符）必须拒绝——而"拒绝"会以
  400 的形式在 create-bucket 时出现，若你 `>/dev/null 2>&1` 吞掉它，
  后续所有"数据损坏"都是假象（真实踩坑：假 corrupted 数据追了一小时）；
- 调试分布式协议问题前先确认"连的是哪个进程"：残留的旧实例占着端口，
  新代码根本没在跑；
- 无值查询参数（`?uploads`）用 `q.Get()` 拿到空串，必须用存在性判断。

## 6. 文件结构

```
labs/20_s3_gateway/
├── README.md              # 本文档
├── s3_gateway.sh          # 主演示脚本：apply/observe/destroy/verify/clean
└── images/                # s3_gateway 三件套

mini-store/internal/gateway/sigv4.go      # SigV4：Verify（服务端）/ SignRequest（客户端）
mini-store/internal/gateway/gateway.go    # S3 子集：对象/桶/列表分页/multipart + Range
mini-store/internal/gateway/gateway_test.go  # AWS 官方向量 + 生命周期 + multipart
cmd/ministored/main.go                    # single 模式挂载网关（同一端口）
```

## 7. 深入要点

**Q：SigV4 防的是什么攻击？**
防篡改（任何头/body 字节被改，签名即不匹配）与防重放（x-amz-date 参与
签名，服务端可拒绝过期请求）。它不加密——传输保密靠 TLS。验签的
规范化（canonicalization）是正确性的全部：一字节偏差就是 403。

**Q：为什么 S3 兼容是对象存储的生死线？**
生态位：S3 API 是对象存储的事实标准，兼容 = 复用全部已有客户端与工具链。
MinIO 的爆发正是"完整 S3 兼容 + 自托管"的胜利。自造 API 等于把获客成本
转嫁给每个用户。

**Q：Range 请求为什么重要？**
并行分段下载（cli/SDK 的默认行为）与断点续传都靠它；不支持 Range 的服务端
对每个分段请求返回全量，客户端拼接出的是"缝合怪"。206 + Content-Range
的语义必须精确。

**Q：multipart 与实验 19 的 objstream 有何关系？**
同一思想的两种接口：S3 multipart 是协议（Initiate/Part/Complete 三段式），
objstream 是客户端实现（切分/并发/续传）。网关的 multipart 端点天然可以
用 objstream 做后端——实验 20 之后它们就是一体的。

## 8. 总结

aws cli 全链路跑通：mb/cp/ls/rm、20MB 自动 multipart 逐字节一致、错误签名
403。mini-store 从此站在 S3 生态之上，第四阶段（项目 16-20）完成——工业级
读写路径与 S3 兼容全部就位。

下一篇进入第五阶段 [21_heartbeat_state](../21_heartbeat_state/README.md)：
故障检测的精细状态机（Up/Suspect/Down/Draining）——在"活着"与"死了"之间
加一个"存疑"，让误判有缓冲。
