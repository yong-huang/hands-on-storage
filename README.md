# hands-on-storage

存储领域动手学习系列：每个子目录是一个独立的主题项目，包含可真实跑通的
代码、递进实验、架构图与验收套件。

## 主题项目

| 目录 | 主题 | 状态 |
|------|------|------|
| [`block/`](block/) | 块存储（10 个实验：块设备 → I/O 调度 → FTL 映射 → 基准 → 零拷贝 → 压缩全链路） | ✅ v1.0（前两阶段） |
| [`filesystem/`](filesystem/) | 文件系统（31 个实验：VFS → 块管理 → WAL → MinFS 整机 → 分布式 → Raft/Paxos → 终极串联） | ✅ v1.0 |
| [`mini-store/`](mini-store/) | 分布式对象存储（30 个实验，S3 兼容，Raft 元数据，副本/EC，自愈） | ✅ v1.0 |

三个系列同构：每实验一个目录，`README.md`（教程）+ `xxx.sh`
（apply → observe → verify → clean 一条龙）+ `images/` 交互架构图三件套
（JSON 图源 + 交互 HTML + 双主题 SVG）。建议顺序 block → filesystem →
mini-store：块设备是一切存储的地基。

## 结构约定

每个主题目录自包含一个完整的学习项目：

```
<主题>/
├── README.md             # 系列总目录（实验表格 + 学习路线 + 环境要求）
├── docs 侧清单            # docs/<主题>.md：项目规划与进度清单
├── NN_xxx/               # 递进实验（编号即建议顺序）
│   ├── README.md         # 教程：原理 + 实操 + 真实输出 + 架构图
│   ├── xxx.sh            # 主演示脚本：apply -> observe -> verify -> clean
│   ├── images/           # 架构图三件套（JSON 图源 + 交互 HTML + SVG）
│   └── output/           # 运行产物（README 直接引用）
└── scripts/load_resources.sh  # 公共脚本：环境检查 + 依赖安装
```
