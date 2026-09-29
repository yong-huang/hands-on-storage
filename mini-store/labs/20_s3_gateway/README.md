# 20 · S3 兼容网关：让 aws cli 直接访问 mini-store

> 自研存储引擎有了对象存储的全部内核，但外界只认一种语言：S3 API（S3，
> Amazon 对象存储的 HTTP 接口标准）。本实验给 mini-store 加一层 S3 兼容
> 网关（把 S3 接口翻译到自有引擎上的 HTTP 中转服务）：实现 S3 核心子集
> 与 AWS Signature V4 验签（SigV4，AWS 的请求签名协议），让 aws cli
> （Amazon 官方命令行工具）的 `s3 cp/ls/rm` 直接操作 mini-store。读完你将
> 掌握 SigV4 验签链、S3 响应的字段纪律、Range 分段下载与 multipart
> 多段上传四块协议细节。

## Background

没有 S3 兼容层之前，自研存储要么自造 API，要么让用户写专用客户端。
自造 API 的成本由每个客户端承担：SDK（官方客户端库）不存在、现成工具
不支持、每个用户都要先学习一套私有接口。

痛点在生态：存储系统的价值一半在数据、一半在围绕它的工具链。一个对象
存储如果 aws cli、rclone（命令行同步工具）、boto3（AWS 官方 Python
SDK）都连不上，用户接入成本会劝退几乎所有尝试。

S3 API 是对象存储行业形成的通用语：MinIO（开源 S3 兼容存储）的爆发
正是"完整 S3 兼容 + 自托管"的胜利。而兼容的真正难点不在接口形状，在
两处协议细节：SigV4 签名验签，与响应字段的纪律。本实验实现 S3 核心
子集，让真实 aws cli 全链路跑通。

## What

**定义**：S3 兼容网关是一种把 S3 的 HTTP 接口翻译到自有存储引擎上的
中转服务——对外说 aws cli 认的"话"，对内调用本地键值引擎。

可以把网关想象成涉外办事窗口的翻译员：来访者的表格格式是全世界统一的
（S3 协议），翻译员先核对签名真伪（SigV4 验签），再把请求翻译成内部
存储操作，最后按对方要求的格式誊写回去（响应字段与 HTTP 头一个都不能
少）。

但和翻译员不同的是，这里一个头名的大小写、查询串的排序差一位，对方就
直接拒收——协议纪律比自然语言严格得多。

![S3 网关](images/s3_gateway.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/labs/20_s3_gateway/images/s3_gateway.html)
> （或本地打开 [`images/s3_gateway.html`](images/s3_gateway.html)）。

看图方法：沿一次请求的箭头走。请求先过验签门卫（SigV4：规范化请求
比对签名），再按路径 `/bucket/key`（path-style：用路径表达桶与对象）
分发到对象/桶/multipart 处理器；响应侧注意 XML 与 HTTP 头的格式约束。

一句话心智模型：**验签是门卫，规范请求是暗号，Range（HTTP 的"只取第
x~y 字节"请求头）是并行下载的钥匙。**

## When to Use

三个真实场景：

- **自托管存储接入现有工具链**：团队已有基于 aws cli/boto3 的脚本与
  流水线，兼容层让它们零改动切换后端
- **多云与迁移测试**：用 S3 兼容接口跑同一套应用代码，对比自建存储与
  云厂商的行为差异
- **给本地/边缘存储补生态**：NAS、边缘盒子上的存储引擎加一层网关，
  立刻获得全部 S3 客户端

何时不适用：调用方全部是自家服务、协议自己说了算时，直连内部接口省掉
一层翻译开销；需要文件语义（目录树、重命名）时对象接口本就不合适。

同类方案对比：

| 方案 | 与 S3 兼容网关的差异 | 什么时候选它 |
|---|---|---|
| 自造 REST API（REST：用标准 HTTP 动词组织接口的风格） | 接口私有，客户端要专门开发 | 客户端全部可控、协议可简化 |
| S3 兼容网关（本实验） | 实现 S3 子集，复用全部生态 | 自研引擎要接现成工具链 |
| 原生 S3（托管） | 云厂商运维，数据在他处 | 不想自管硬件与容量 |
| Azure Blob（微软云对象存储）/ GCS（Google 云对象存储） | 另两家云的对象接口 | 生态锁定在对应云时 |

## Quick Start

前置：Go 1.21+（脚本会编译 ministored 服务）与 AWS CLI（`aws` 命令）。
在 `mini-store/labs/20_s3_gateway/` 目录运行：

```bash
./s3_gateway.sh           # 起服务 → aws cli 基础链路 → 20MB multipart → 篡改 403 → 清理
export AWS_ACCESS_KEY_ID=ministore AWS_SECRET_ACCESS_KEY=ministore-secret AWS_DEFAULT_REGION=us-east-1
aws --endpoint-url http://127.0.0.1:19700 s3 ls s3://photos/    # 服务运行时手动把玩
```

脚本起一个 single 模式的 ministored（mini-store 的服务进程，默认端口
19700），用真实 aws cli 跑建桶/上传/下载/列举/删除，再验收 20MB 大文件
multipart 与错误签名。真实输出（真机验收）：

```
=====> [destroy] 大文件：20MB 自动 multipart 上传 + 并行分段下载
>>> 断言通过：20MB multipart 逐字节一致

=====> [destroy] 篡改签名：非法 SK 的请求必须 403
>>> 断言通过：SignatureDoesNotMatch → 403
```

诚实预期：服务就绪需要几秒（脚本轮询 healthz——健康检查接口——直到
返回 200）；20MB 逐字节一致用的是 `cmp`（逐字节比较两个文件的命令）；
签名错误的响应码必须是 403（HTTP"禁止"状态码）而不是 400，这是协议对
"身份对了但签名不对"的约定。

核心接口速览（源码 `mini-store/internal/gateway/`）：

| 接口 | 作用 |
|---|---|
| `sigv4.Verify(r, payloadHash, sk)` | 服务端验签：复算规范化请求并比对签名 |
| `sigv4.SignRequest(...)` | 客户端侧签名（单测对表用） |
| `Gateway.Attach(mux)` | 把 `/{bucket}/{key}` 路由挂上 HTTP 服务 |
| `putObject/getObject/deleteObject/listObjects` | 对象读写删与列举（含分页） |
| `initiateMultipart/uploadPart/completeMultipart` | multipart 三段式 |
| `parseRange` + 206 响应 | Range 分段下载 |

## How It Works

一次 `aws s3 cp` 上传的旅程：

1. **客户端签名**：aws cli 用 SK（Secret Key，密钥对里保密的那半；另一半
   AK 是公开标识）对请求算 SigV4 签名；
2. **服务端复算**：网关把请求按同样规则整理成规范化请求（canonical
   request：方法 + 转义路径 + 排序后编码的查询串 + 排序头 + 请求体哈希）；
3. **密钥派生与比对**：签名经 scope（日期/区域/服务名串）做二次哈希，
   再经 HMAC（带密钥的哈希：只有持密钥者能算出同样结果）链派生密钥，
   比对一致才放行；
4. **翻译与誊写**：请求翻译成内部键值操作，响应按 XML/HTTP 头纪律写回。

三处最容易翻车的签名细节（全部真实踩过）：

- **查询串要"解码 → 按键排序 → RFC3986（URL 编码标准）重编码"**——
  服务端收到的参数顺序与客户端签名的顺序无关
- **空值参数也是参数**：`?uploads` 在规范查询串里必须写成 `uploads=`
- **HTTP 头名用规范形式**：Go 会把 `LastModified` 规范化成 `Lastmodified`
  （非法），要写标准头 `Last-Modified`

实现的正确性不由自己背书：单测用 AWS 官方文档的测试向量（官方给出的
"固定请求 + 期望签名"对表用例，如签名 `f0e8bdb8...`）对表——不是
"自己签自己验"的循环论证。

**Range：并行分段下载的钥匙。** aws cli v2 下载大文件时发并行分段 GET
（`Range: bytes=0-8388607` + `If-Match` 条件头——资源指纹不符即拒绝；
ETag 是对象内容的指纹标识）。

网关必须回 206（HTTP"部分内容"状态码）+ `Content-Range`（本段位置）+
精确切片。

本实验最初没有 Range 支持时，每个分段请求都收到全量 20MB，aws 重试
追加后得到 36MB 的"缝合怪"（真实踩坑）。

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

为什么这样写：先对账请求体哈希再验签——两步错误码不同（400 对 403），
客户端能区分"内容坏了"和"身份不对"；Range 分支提前 `return`，保证分段
请求绝不会被当成全量 GET 处理。你在 Quick Start 看到的两条断言（20MB
逐字节一致、错误签名 403）分别对应这两段代码。

**Multipart 三段式**：Initiate（发 uploadId，上传会话号）→ UploadPart
（按 partNumber 段号存）→ Complete（按序拼接 + 清理会话）。

aws cli 对超过 8MB 的文件自动走 multipart，20MB 文件被拆成 3 个分段
并发上传，拼接内容与原文件逐字节一致（`cmp` 验证）。

**响应字段纪律**：ListObjectsV2（S3 列举对象的接口）要求 XML（可扩展
标记语言，S3 用它组织列表响应）的 Key 按序、前缀过滤准确、continuation
token（分页续找的令牌）可续。

HEAD（只取响应头不取内容的 HTTP 方法）响应的 ETag/Last-Modified（最后
修改时间）/Content-Length（内容长度）缺一不可——aws cli 的 s3 cp 下载前
先 HeadObject。

## Pitfalls & Q&A

踩坑清单（现象 + 原因 + 解法）：

- **追了一小时"数据损坏"假象**：`v7` 这种 2 字符桶名按 S3 规则必须拒绝，
  拒绝以 create-bucket 返回 400 出现；用 `>/dev/null 2>&1` 吞掉它，后面
  全是假象。解法：不要吞错误输出，先看 create-bucket 的响应
- **调试协议半天没有效果**：残留的旧实例占着端口，新代码根本没在跑。
  解法：动手前先确认"连的是哪个进程"
- **`?uploads` 拿到空串**：无值查询参数用 `q.Get()` 只会得到空串，无法
  区分"没有"与"空值"。解法：用存在性判断

深入问答：

**Q：SigV4 防的是什么攻击？**

防篡改（任何头/请求体字节被改，签名即不匹配）与防重放（x-amz-date——
请求时间戳头——参与签名，服务端可拒绝过期请求）。它不加密——传输保密
靠 TLS（传输层加密协议）。

验签的规范化是正确性的全部：一字节偏差就是 403。

**Q：为什么说 S3 兼容是对象存储的生死线？**

生态位：S3 API 是行业通用语，兼容 = 复用全部已有客户端与工具链；自造
API 等于把接入成本转嫁给每个用户。MinIO 的爆发正是"完整 S3 兼容 +
自托管"的胜利。

**Q：Range 请求为什么重要？**

并行分段下载（cli/SDK 的默认行为）与断点续传都靠它；不支持 Range 的
服务端对每个分段请求返回全量，客户端拼接出的是"缝合怪"。206 +
Content-Range 的语义必须精确。

**Q：网关的 multipart 与 objstream 是什么关系？**

同一思想的两种接口：S3 multipart 是协议（Initiate/Part/Complete 三段
式），objstream 是客户端实现（切分/并发/续传，见
[19_objstream](../19_objstream/README.md)）。

网关的 multipart 端点天然可以用 objstream 做后端——两者本来就是一体。
