# 24 · 零块检测与未映射优化：不给空气分配物理块

> 实验 23 的水位计回答了"池还剩多少、什么时候补"——但补池之前先问一句：
> 这些空间真的都被"用"了吗？VM 镜像、新建 LUN、数据库空闲页里，零块是
> 隐形的空间杀手：大量块从头到尾都是 b'\x00'，为空气分配物理块是浪费中的
> 浪费。零块检测在写入路径上加一道闸门：判为零的块记"未映射"，0 字节
> 物理占用，读时补零。120 块稀疏数据实测：56 块全零，物理占用 480KB →
> 256KB，省 46.7%。

## 1. 为什么需要它

文件系统与虚拟化层有个共同的脏秘密：**很多"数据"其实是零**。新建的
文件还没有内容、数据库删行后留下空闲页、虚拟磁盘出厂即全零——这些块
走完整的写入路径，全是在存"没有信息"的信息。零块检测是存储栈里性价比
最高的优化：每块一趟扫描（`any()` 短路平均远小于 4096 字节），换回每
零块整整 4KB。TRIM/UNMAP（实验 22）回收"曾用过"的空间，零块检测直接
拒绝为"从未有内容"的空间买单。

## 2. 总览：核心机制一图看懂

![零块检测流程](images/zero_detect.svg)

> 🌐 **交互版**：[在线打开（GitHub Pages）](https://yong-huang.github.io/hands-on-storage/block/24_zero_block/images/zero_detect.html)
> （或本地打开 [`images/zero_detect.html`](images/zero_detect.html)）。

看图方法：写入请求先过零块检测（any() 单趟短路，或与全零 SHA-256 常量
指纹比对），**非零**才正常分配落盘；**全零**走旁路记为未映射，0 字节
物理占用——读路径对未映射块补全零返回，上层语义毫无差别。

一句话心智模型：**零块不需要存储，只需要一笔"这里是零"的记账。**

## 3. 快速开始

```bash
./zero_block.sh              # 一条龙：apply(场景演示) -> observe(出图) -> verify(断言) -> clean
./zero_block.sh verify       # 只跑断言：判定正确 / 零误判 / 不占盘 / 读全零 / 节省口径
./zero_block.sh observe      # 只出图：零块分布网格 + 节省对比
```

apply 构造稀疏场景（新建文件区掺零 60%、数据库空闲页 50%、热数据区 30%）
并跑两种写入策略，节选（种子固定，每次一致）：

```
--- [2] 零块路径写入（零块 -> 未映射，0 字节物理占用）---
  写入 120 块 -> 零块 56 个未映射, 物理块 64 个
  物理占用 256KB, 节省 224KB (46.7%)
```

verify 步骤的真实输出：

```
[PASS] 判定正确: 空/1B/2KB/4KB 全零块均判零，any() 与指纹口径一致
[PASS] 零误判: 4 类非零块全判非零；120 块数据集与 ground truth 完全一致
[PASS] 零块不落盘: 物理占用 0 字节；覆盖写零释放旧物理块
[PASS] 读零返回全零: 未映射路径补全零，上层感知不到缺块
[PASS] 节省口径: saved_bytes = 56 x 4096 = 229376 B（224KB），不多报一字节
[PASS] 策略对比: 不检测 480KB vs 检测 256KB，节省 46.7%
6/6 断言通过 —— 零块不配拥有物理块：判得准才省得下
```

observe 产出 `output/zero_map.png`（零块分布网格：每区域一行，浅灰=全零、
蓝=非零）与 `output/saving.png`（占用对比 + 各区域节省贡献）。

## 4. 核心概念

### 两种判定口径的取舍

`any()` 碰到第一个非零字节立即短路——本场景非零块平均只扫几个字节，
零块必须扫满 4096；指纹口径任何输入都固定扫满 + 一次 SHA-256，只在
写路径本来就算校验和时占优。实测本场景 `any()` 平均扫描 1912 字节/块：
掺零越高零块越多，any() 的平均扫描越接近指纹口径，此时才值得换指纹。
易错点：指纹面向**整块**——写路径先 pad 再判定，拿空串直接比指纹必然
误判（verify 第 1 条双口径交叉验证）。

### 未映射（unmapped）与覆盖写零

零块只留一条元数据："逻辑块 i 是零"。物理字典里没有它，读路径
`get(i, ZERO_BLOCK)` 补全零返回——与 qcow2/VMDK 稀疏存储（实验 01）
同源：稀疏格式对"没写过"免存储，零块检测对"写了零"也免存储。反过来，
非零块被覆盖写零时旧物理块必须释放、计数必须回退（verify 第 3 条）。

## 5. 关键代码

```python
def write_block(self, index: int, data: bytes) -> bool:
    block = bytes(data[:self.block_size]).ljust(self.block_size, b'\x00')
    self.stats.total_blocks += 1
    if self.detector.is_zero(block):       # 判零：记账，不落盘
        if index in self._physical:        # 覆盖写零：旧物理块一并释放
            self.stats.physical_blocks -= 1
        self._physical.pop(index, None)
        self._unmapped.add(index)
        self.stats.saved_bytes += self.block_size
        return False                       # False = 未分配物理空间
    self._physical[index] = block          # 非零：正常分配落盘
    return True
```

坑清单（改写自踩坑记录）：

- **覆盖写零漏减计数**：第一版只 `pop` 物理块不回退 `physical_blocks`，
  统计口径当场失真——被自己的 verify 第 3 条当场抓获。计数器与集合
  必须同进同退；
- **f-string 里手滑写 `b'\\x00'`**：双重转义让"全零判定"变成四字节
  字面量比对，读路径检查永远输出"异常"。改用模块常量 `ZERO_BLOCK`；
- **非零真值要主动保证**：`randbytes` 理论上可能生成全零块，生成后
  必须 `while not any(data)` 兜底，否则 ground truth 本身就脏了；
- 节省口径只有一条等式：`saved_bytes == 零块数 × 块大小`，多报一个
  字节都是谎言。

## 6. 文件结构

```
24_zero_block/
├── README.md                       # 本文档
├── zero_block.sh                   # 主演示脚本：apply/observe/verify/clean
├── zero_block.py                   # 核心：ZeroBlockDetector/ZeroAwareStore + 场景构造
├── viz.py                          # 独立可视化：零块分布网格 + 节省对比
├── images/
│   ├── zero_detect.workflow.json   # 图源（Typed JSON IR，schema v2）
│   ├── zero_detect.html            # 交互版工作流
│   └── zero_detect.svg             # 双主题矢量版（README 内嵌）
└── output/                         # 运行产物（./zero_block.sh 生成）
    ├── zero_map.png                # 数据集零块分布网格（按区域分行）
    └── saving.png                  # 检测 vs 不检测占用对比 + 区域贡献
```

## 7. 深入要点

**Q：零块检测和 TRIM/UNMAP（实验 22）什么关系？**
方向相反：UNMAP 是事后回收（"这块不要了"）；零块检测是事前拒绝
（"这块是零，不收"）。生产阵列两者都要：上层发 discard，存储内部
对零写入免分配。

**Q：为什么不全用指纹口径？**
指纹 = 固定扫满 4096 字节 + 一次 SHA-256；any() 在非零块上几个字节就
短路。零块率低时 any() 完胜；扫描量打平时，指纹附带校验和才值得换。

**Q：写一半零一半数据怎么办？按块粒度判定。**
4KB 里只要有 1 个非零字节就是非零块，整块落盘。想省"半零块"得上更细
粒度的 RLE 或压缩（实验 06）；而 46.7% 的节省由负载零块率决定——
VM 镜像刚建完能到 80%+，跑满的数据库热表可能不到 5%，宣传数字必须
带负载口径。

**Q：真实存储栈里这一步在哪？**
Linux `dm-thin` 对 WRITE SAME 零段免映射、qcow2 的
`QCOW2_CLUSTER_ZERO` 标志、NVMe Write Zeroes 带 Deallocate 位——
全是本实验这 20 行代码的工业版。

## 8. 总结

本实验把"为空气买单"的漏洞堵上了：**判得准（双口径零误判）、不占盘
（零块 0 字节物理占用）、读得回（未映射补全零）、账对得上（节省 =
零块数 × 块大小）**。120 块稀疏数据省下 46.7%——最便宜的收益，
只需写入路径上一趟扫描。

下一篇 [25_preallocate](../25_preallocate/README.md)：零块检测让写入
更省，预分配则反过来——创建时就占满：两种空间策略的性能与利用率对赌。
