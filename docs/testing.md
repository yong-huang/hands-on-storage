# 🧪 存储测试 29 小项目学习清单 · Todo List（带病靶子版）

> 通过 29 个小项目（每项目 200-300 行，Python 为主，少量 C / Shell / fio job 文件）在 MacBook 上建立存储测试的完整能力图谱：从断言与用例设计，到模型/属性/变异/模糊测试、崩溃与掉电、分布式故障注入，再到 fio 性能、SNIA 稳态、协议一致性，最后收口到执行器、CI 门禁与发布验收
> 被测对象就近取材：优先测本仓库已有的 block / filesystem / ssd / mini-store 实验，另配一个**带病靶子**（预埋缺陷的 monkeypatch 补丁包，不改原实验源码）——每个项目的验收统一为"预埋 N 个 bug 检出 ≥ N−1、原版 0 误报"
> 全部项目**沙箱内零风险**：只读写自己的镜像文件/内存结构，绝不触碰 /dev/disk* 真盘；fio / loop / dm-flakey 只在自建容器或 VM 内操作临时镜像，全程无宿主 root
> 每个项目都产出**结构化测试报告或可视化**（检出矩阵、崩溃点矩阵、时延热力图、兼容性矩阵……与 block/filesystem/ssd 系列同形态）
> 定位：知识体系型——阶段即能力等级；全部项目共用一个带病靶子注册表，检出矩阵随阶段累积，项目 29 终极串联；与已有六份清单互补开线（分工见文末关系表）
> 预计周期：10 周（每天有效学习 2-3 小时）

## 🤖 AI 辅助提示词速查

| 场景 | 提示词 |
|:---|:---|
| **开始一个新项目** | `我要开始存储测试项目「[名称]」，被测对象是 [仓库路径/模块与关键方法]。请给我完整 Python 代码约 [行数] 行：[要点清单]，带"预埋 N 个 bug 的补丁包 + 测试套件 + 检出矩阵报告"，在 macOS 沙箱内可运行（不碰真实磁盘、不改被测实验源码），附验收命令。只输出代码。` |
| **设计用例** | `请针对 [被测对象/规格条目] 用 [等价类/边界值/判定表/正交表] 设计用例，输出表驱动的 JSON 用例集，每条标注输入、预期结果与覆盖的规格条目编号。` |
| **写带病补丁** | `请为 [模块.类.方法] 写一个 monkeypatch 补丁，植入 [缺陷描述]；要求不修改原仓库代码，通过环境变量 ST_BUG=<编号> 开关加载，并附一句缺陷说明。` |
| **排障—漏检** | `我的测试套件对预埋 bug [描述] 没有检出。补丁、用例与断言如下：[粘贴]。请判断是 oracle 缺失、覆盖不到还是断言太弱，并给出加强后的最小改动。` |
| **排障—误报/不稳定** | `我的测试 [名称] 出现 [偶发失败/超时/并发下失败]，日志与种子：[粘贴]。请判断是产品缺陷、测试缺陷还是环境噪声，并给最小复现。` |
| **安全红线确认** | `请检查这段测试代码是否存在触碰真实磁盘的风险（/dev/disk* 读写、diskutil 写操作、宿主 root、操作非自建 VM 或镜像），给出审计结论。` |


## 📊 总进度

进度：░░░░░░░░░░░░░░░░░░░░ 0/29 (0%)

| 阶段 | 项目数 | 已完成 |
|:---|:---:|:---:|
| 第一阶段：测试地基 | 4 | 0 |
| 第二阶段：进阶测试技术 | 6 | 0 |
| 第三阶段：故障与可靠性 | 7 | 0 |
| 第四阶段：性能测试 | 5 | 0 |
| 第五阶段：一致性与兼容性 | 3 | 0 |
| 第六阶段：工程化与交付 | 4 | 0 |
| **合计** | **29** | **0** |


## 🗂️ 第一阶段：测试地基（项目 1-4）

> **目标**：从"跑通了"到"测得住"——手写存储专用断言与用例，造一个测试框架轮子搞懂 pytest，再造一块可编程的假盘给后面所有故障测试当地基

---

### [ ] 项目 1：存储 Oracle 断言库 + 带病靶子机制

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~220 行 |
| **核心知识点** | 存储专用断言（写后读逐字一致、块账本守恒、状态迁移合法、释放后无残留）、oracle 四分类（精确值/参考模型/不变量/元启发式）、带病靶子（monkeypatch 补丁 + ST_BUG 开关）、误报与漏报 |
| **技术栈** | Python 3.13 + pytest 8.4.2 ✅（本机已装）+ matplotlib 检出矩阵热力图 |
| **前置** | 无（入口项目）；被测对象 `block/01_block_device/block_device.py`（BlockDevice.read_block / write_block / mark_dirty / free_block） |
| **验收标准** | 预埋 4 个 bug（写入截断末字节、free 后数据残留、checksum 对未填充数据计算、最大 LBA off-by-one）→ 断言库检出 ≥ 3 并输出"bug × 断言"检出矩阵；不注入时全套用例全绿（0 误报）；每个检出的 bug 报告含首次失败的用例 ID |

**🤖 开始提示词**：
> `我要开始存储测试项目「存储 Oracle 断言库」。被测对象是仓库 block/01_block_device/block_device.py 的 BlockDevice（read_block/write_block/mark_dirty/free_block，块状态 FREE/WRITTEN/DIRTY，SHA-256 校验和记账）。请给我完整 Python 代码约 220 行：storacle.py 断言库（写后读逐字一致、未写块读回全零且不占存储、状态迁移合法、释放后账本与存储一致、块计数守恒）；bugs/ 带病补丁包——4 个 monkeypatch 补丁（写入截断末字节、free 后数据残留、checksum 对未填充数据计算、最大 LBA off-by-one），不改原仓库代码，用环境变量 ST_BUG=B01..B04 开关加载；一套 pytest 用例；一个 runner 逐个注入 bug 跑一遍并输出"bug × 断言"检出矩阵（matplotlib 热力图）。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 2：用例设计四件套——等价类、边界值、判定表、正交表

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | 等价类划分、边界值分析（上点/内点/离点）、判定表（条件桩与动作桩）、pairwise 正交表（IPOG 贪心生成）、表驱动用例（JSON → 参数化）、边界用例 vs 随机用例的检出率对照 |
| **技术栈** | 纯 Python + matplotlib 检出率对比图 |
| **前置** | 项目 1；被测对象 `block/03_block_mapping/block_mapping.py`（BlockMapping.map / get / unmap）与 `filesystem/04_permission/permission.py`（File.check_permission / chmod_octal） |
| **验收标准** | 4 个"只在边界触发"的预埋 bug（map 恰好等于上限时被拒、unmap 不存在的映射未报错、get 最后一个 LBA 返回错位、hole 边界状态判断错）→ 边界值用例检出 ≥ 3，而等量均匀随机用例在 20 次抽样中平均检出 ≤ 2（对照）；判定表覆盖全部 8 种"who × rwx"组合，对 3 个预埋权限 bug 检出 ≥ 2；pairwise 算子对 4 个参数（取值数 3/4/5/3）生成用例覆盖全部参数对 100%，用例数 ≤ 全组合的 25% |

**🤖 开始提示词**：
> `我要开始存储测试项目「用例设计四件套」。被测对象是仓库 block/03_block_mapping/block_mapping.py 的 BlockMapping（map/get/unmap）与 filesystem/04_permission/permission.py 的 File.check_permission。请给我完整 Python 代码约 240 行：对 BlockMapping 做等价类划分与边界值分析（上点/内点/离点，LBA 上限与 hole 边缘），用例写成 JSON 表驱动再转成 pytest 参数化；对 check_permission 列出完整判定表（who 三类 × rwx 三位，8 种组合全覆盖）；实现 IPOG 贪心 pairwise 生成器并对 4 参数（取值 3/4/5/3）断言参数对覆盖 100%、用例数 ≤ 全组合的 25%；预埋 4 个边界 bug 与 3 个权限 bug（monkeypatch，ST_BUG 开关），输出"边界用例 vs 等量随机用例"检出率对比图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 3：手写 mini-pytest——测试框架原理

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~280 行 |
| **核心知识点** | 用例收集（命名约定与目录遍历）、fixture 依赖注入与 teardown（LIFO）、参数化、断言重写（AST 改写保存中间值）、`-k` 过滤、结果统计与退出码、测试框架与被测对象的隔离 |
| **技术栈** | 纯 Python（ast / importlib / inspect） |
| **前置** | 项目 1、2；被测对象：用 mini-pytest 跑项目 1-2 的用例（被测对象仍是 block/01、block/03） |
| **验收标准** | mini-pytest 运行项目 1-2 全部用例，通过/失败集合与真 pytest 逐条一致（含注入 bug 的情况 ≥ 3 组）；fixture teardown 严格 LIFO 且失败用例也执行（断言执行顺序）；断言失败信息含文件:行号、表达式与左右值 |

**🤖 开始提示词**：
> `我要开始存储测试项目「手写 mini-pytest」。请给我完整 Python 代码约 280 行：实现一个迷你测试框架——按 test_*.py / test_* 约定收集用例；fixture 按参数名依赖注入、支持 yield 式 setup/teardown 且严格 LIFO（失败用例也要 teardown）；parametrize 参数化；用 ast 模块改写 assert 以在失败时打印表达式与左右值、文件和行号；-k 名称过滤；汇总通过/失败数并设置退出码。用它跑通项目 1、2 的用例集，并与真 pytest 的结果逐条比对（含 ≥ 3 组注入 bug 的情况）。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 4：测试替身与故障注入层——FaultDevice

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~260 行 |
| **核心知识点** | test double（fake / stub / spy）、可编程故障调度（丢写、乱序、撕裂写、延迟、错误注入、易失写缓存）、seed 确定性与重放、透明性验证（无故障时等价于裸设备）、崩溃（crash）语义 |
| **技术栈** | 纯 Python + matplotlib 故障事件时间线 |
| **前置** | 项目 1；被测对象：包装 `block/01` 的 BlockDevice（对外暴露同一接口），是后续所有故障类项目的地基 |
| **验收标准** | 无故障模式下 1 万次随机读写后逐字节等价于裸设备（透明性断言）；6 类故障各注入 100 次，实际触发的故障类型与位置 100% 等于调度表，且同 seed 两次运行事件序列逐条一致；写缓存模式下 crash 1000 次，"已 flush 的写 100% 保留、未 flush 的写不保证"无一违反 |

**🤖 开始提示词**：
> `我要开始存储测试项目「FaultDevice 故障注入层」。请给我完整 Python 代码约 260 行：实现一个包装 block/01_block_device BlockDevice 的 FaultDevice（对外接口与 BlockDevice 相同，通过 importlib 加载原模块、不改原代码）——支持 seed 驱动的故障调度：丢写、乱序（延迟到 flush 才落盘）、撕裂写（只写前半块）、延迟注入、按 LBA 注入 EIO、易失写缓存模式（写对读可见、flush 或 crash 决定是否持久）；crash() 丢弃未持久数据；事件日志可重放。断言：无故障模式 1 万次随机读写后与裸设备逐字节一致；6 类故障各 100 次的实际触发与调度表 100% 一致且同 seed 可重放；写缓存模式 crash 1000 次满足"已 flush 的写 100% 保留"。输出故障事件时间线图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

## 🗂️ 第二阶段：进阶测试技术（项目 5-10）

> **目标**：把测试强度变成可度量的数字——模型、属性、状态机让随机测试长出记忆，覆盖率与变异分回答"我的测试够不够强"，模糊测试专治"没想到的输入"

---

### [ ] 项目 5：参考模型测试——FTL 对打朴素模型

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~230 行 |
| **核心知识点** | reference model、seed 驱动的操作序列生成、逐操作比对与首次失败定位、模型 vs SUT 状态 diff、FTL 典型缺陷类型（映射未更新/旧页未失效/分配到已编程页）、最小反例 |
| **技术栈** | 纯 Python + matplotlib "操作序号 × 比对结果"图 |
| **前置** | 项目 1、4；被测对象 `ssd/05_ftl_v1/ftl_v1.py`（FtlV1.write / read / check_invariant / fill_to_capacity） |
| **⚠️ 风险** | ssd.md P5 是实现 FTL，本清单只负责"测它"；动手前先读 ssd/05 的 README 诚实边界（哪些数字来自模型） |
| **验收标准** | 预埋 5 个 FTL bug（写后映射未更新、旧页未置无效、分配到已编程页、read 越界 LBA 返回脏数据、覆盖写后读回旧页）→ 模型测试检出 ≥ 4，每个给出首次失败的操作序号与 ≤ 5 步的最小反例；原版 1 万次随机操作 0 误报；仓库自带 verify 断言的检出数一并列进矩阵作对照（不设阈值） |

**🤖 开始提示词**：
> `我要开始存储测试项目「参考模型测试」。被测对象是仓库 ssd/05_ftl_v1/ftl_v1.py 的 FtlV1（write/read/check_invariant，页级映射、out-of-place 写）。请给我完整 Python 代码约 230 行：写一个朴素参考模型（dict：LBA → 数据 + 无效页计数账本）；seed 驱动生成 write/read 混合操作序列，同步驱动 FtlV1 与模型并逐操作比对，失败时输出首次失败的操作序号与状态 diff；用 delta-debugging 把失败序列最小化到 ≤ 5 步；预埋 5 个 monkeypatch bug（映射未更新、旧页未失效、分配到已编程页、越界 LBA 返回脏数据、覆盖写读回旧页，ST_BUG 开关）；断言原版 1 万次操作 0 误报、5 个 bug 检出 ≥ 4，并把仓库自带 verify 断言的检出数列入同一张矩阵。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 6：属性测试——Hypothesis 与自动最小化

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~200 行 |
| **核心知识点** | property-based testing（@given、策略组合、不变量即属性）、shrink（自动最小化反例）、@example 回归固化、derandomize 的 CI 模式、Hypothesis example database |
| **技术栈** | hypothesis ✅（临时 venv 实测可装可导入）+ matplotlib 反例长度分布 |
| **前置** | 项目 1；被测对象 `block/16_cow_snapshot/cow_snapshot.py`（快照隔离）与 `block/21_thin_provision/thin_provision.py`（池耗尽语义） |
| **验收标准** | 3 条属性（快照隔离：建快照后对源写 N 次快照读回逐字节不变；写后读；ThinPool 超分配抛 PoolExhaustedError 且已写数据不损）各 1000 examples 在原版全过；预埋 3 个 bug（快照共享块被原地写、thin 写越界静默截断、rollback 后映射悬空）→ 全部检出，且自动最小化后的反例 ≤ 3 步操作；derandomize 模式两次运行结果一致 |

**🤖 开始提示词**：
> `我要开始存储测试项目「属性测试」。被测对象是仓库 block/16_cow_snapshot/cow_snapshot.py 的 CowVolume 与 block/21_thin_provision/thin_provision.py 的 ThinPool/ThinVolume。请给我完整 Python 代码约 200 行：用 Hypothesis 写 3 条属性——快照隔离（建快照后对源写任意数据，snapshot 读回逐字节不变）、写后读一致、ThinPool 超分配必须抛 PoolExhaustedError 且已写数据不损；用 @given 组合 LBA/数据/操作序列策略，max_examples=1000；预埋 3 个 monkeypatch bug（共享块被原地写、thin 写越界静默截断、rollback 后映射悬空）；断言 3 个 bug 全部检出且自动 shrink 后的反例 ≤ 3 步；加 @example 固化回归并在 derandomize 模式下跑两遍结果一致。输出反例长度分布图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 7：状态机测试——RuleBasedStateMachine 对打链接语义

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~220 行 |
| **核心知识点** | stateful testing（Rule / Bundle / initialize / invariant）、规则 = 操作、不变量 = nlink 守恒与无悬空 inode、规则前置条件（precondition）、带状态 shrink |
| **技术栈** | hypothesis（stateful）✅ |
| **前置** | 项目 6；被测对象 `filesystem/09_links/links.py`（FS.touch / mkdir / link / symlink / unlink / resolve） |
| **验收标准** | 预埋 4 个 bug（link 不加 nlink、unlink 后计数泄漏、仍有硬链接时释放 inode、重复 unlink 计数变负）→ 检出 ≥ 3，每个最小反例 ≤ 5 步；原版 500 条随机规则序列 0 误报；不变量在每一步后检查，违反时报告步号 |

**🤖 开始提示词**：
> `我要开始存储测试项目「状态机测试」。被测对象是仓库 filesystem/09_links/links.py 的 FS（touch/mkdir/link/symlink/unlink/resolve）。请给我完整 Python 代码约 220 行：用 Hypothesis 的 RuleBasedStateMachine 建状态机——Bundle 管理路径，规则 = touch/mkdir/link/symlink/unlink（带 precondition），@invariant 断言每个 inode 的 nlink 等于指向它的硬链接数、不存在 nlink 为负、无悬空硬链接；跑 500 条随机规则序列；预埋 4 个 monkeypatch bug（link 不加 nlink、unlink 后计数泄漏、仍有硬链接时释放 inode、重复 unlink 计数变负）；断言原版 0 误报、4 个 bug 检出 ≥ 3 且最小反例 ≤ 5 步，违反时报告步号。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 8：覆盖率的谎言——覆盖率 vs 变异测试

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~250 行 |
| **核心知识点** | 语句/分支覆盖、"覆盖了 ≠ 断言了"、变异算子（比较符翻转/边界 ±1/布尔替换/语句删除）、等价变异体、mutation score、mutmut 实战对照 |
| **技术栈** | coverage / pytest-cov ✅；自研 AST 变异器（纯 Python）；mutmut 3.9.0 ✅（CLI 实测可运行） |
| **前置** | 项目 1-3；被测对象 `block/13_dedup_write/dedup_write.py`（DedupWriter.write / read） |
| **⚠️ 风险** | mutmut 3.x 要在被测对象目录配置 `source_paths`（实测未配置会直接报错）；被测对象不在包内时以自研变异器为准 |
| **验收标准** | 用仓库自带 verify 断言同时测出行覆盖率与变异分两个数并解释差距（记录用，不设阈值）；接上项目 1 的 oracle 套件后变异分 ≥ 80%（剔除等价变异体）；100 个变异体 2 分钟内跑完（子进程隔离 + 超时）；mutmut 对同一被测对象的分数与自研变异器相差 ≤ 15 个百分点（方向一致） |

**🤖 开始提示词**：
> `我要开始存储测试项目「覆盖率的谎言」。被测对象是仓库 block/13_dedup_write/dedup_write.py 的 DedupWriter（write/read）。请给我完整 Python 代码约 250 行：用 coverage.py 测量"仓库自带 verify 断言"与"项目 1 的 oracle 套件"两种测试下的语句/分支覆盖；写一个 AST 变异器（比较符翻转、常量边界 ±1、and/or 替换、删语句、return True/False），对被测模块生成 100 个变异体，逐个在子进程里跑测试套件（带超时），算出 mutation score 并剔除等价变异体；对比两套测试的"覆盖率 vs 变异分"并画双柱图；再用 mutmut 跑同一被测对象做对照。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 9：结构感知模糊测试——镜像解析器与 fsck 的健壮性

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~260 行 |
| **核心知识点** | robustness oracle（不崩溃/不挂起/不越界）、结构感知变异（位翻转/字段级/块插入删除）、字段字典、crash 样本按异常签名去重、子进程隔离与超时、fsck 幂等 |
| **技术栈** | 纯 Python（struct / subprocess）+ matplotlib 覆盖-触发曲线 |
| **前置** | 项目 4；被测对象：自带靶子——给 `filesystem/06_minfs` 的内存结构补一个镜像序列化/解析层（~120 行），并接入 `filesystem/10_fsck` 的 fsck() |
| **⚠️ 风险** | MinFS 原实现是纯内存结构（实测无镜像格式），解析层是本项目新写的靶子，不是在修原实验；pjdfstest / xfstests 真栈对照为可选（⚠️ 需 Linux VM 与编译，见来源） |
| **验收标准** | 10 万次变异：原版解析器 0 崩溃 / 0 挂起（1 秒超时）/ 0 越界读；预埋 3 个解析器 bug（inode 索引缺上界检查、n_blocks=0 除零、块链表无步数上限）→ 各在 5000 次变异内触发，按异常签名去重后各保留 1 个最小样本；fsck 修复后的镜像再跑 fsck 报告 0 错误（幂等断言，抽样 1000 个） |

**🤖 开始提示词**：
> `我要开始存储测试项目「结构感知模糊测试」。被测对象是一个新写的 MinFS 镜像解析层。请给我完整 Python 代码约 260 行：先用 struct 给 filesystem/06_minfs 的内存结构补镜像序列化层（超级块 + inode 表 + 块位图 + 数据块，mkfs_image / mount_from_image），解析结果适配成 filesystem/10_fsck 的 FsState 并调用其 fsck()；写结构感知模糊器——以合法镜像为种子，做位翻转、字段级变异（魔数/n_blocks/inode 指针/位图，带字段字典）、块插入删除；每个样本在子进程里解析（1 秒超时），oracle = 不崩溃、不挂起、不越界读，crash 按异常签名去重并最小化；预埋 3 个解析器 bug（inode 索引缺上界、n_blocks=0 除零、块链表无步数上限）。断言原版 10 万次变异 0 问题、3 个 bug 各在 5000 次内触发、fsck 修复后幂等。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 10：覆盖引导模糊测试——从随机到看覆盖率下菜

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~250 行 |
| **核心知识点** | 覆盖引导原理（语料库 + 新边保留 + 变异）、`sys.monitoring` 采边、libFuzzer / ASan 实战（C 靶子）、crash 最小化、语料与字典、覆盖引导 vs 纯随机对照实验 |
| **技术栈** | Python `sys.monitoring` ✅（3.12+，实测可用）；libFuzzer 用 Homebrew LLVM clang ✅（实测编译并通过 ASan 报出预埋越界读）；Apple 自带 clang ❌（缺 libclang_rt.fuzzer_osx.a） |
| **前置** | 项目 9；被测对象：项目 9 的 Python 解析器 + 同格式 ~80 行 C 版解析器（新靶子） |
| **⚠️ 风险** | atheris ❌ 无 macOS 预编译 wheel（实测，仅 manylinux x86_64），不纳入；AFL++ 为可选延伸（brew 可装，macOS 支持有限，未实测） |
| **验收标准** | 同 60 秒预算下，覆盖引导的分支覆盖 ≥ 纯随机的 1.3 倍（3 个 seed 取中位数）；C 靶子用 `/opt/homebrew/opt/llvm/bin/clang -fsanitize=fuzzer,address` 编译，≤ 10 万次执行内 ASan 报出预埋的越界读并写出 crash 样本 |

**🤖 开始提示词**：
> `我要开始存储测试项目「覆盖引导模糊测试」。被测对象是项目 9 的 Python 镜像解析器，以及一个同格式的 C 版解析器。请给我完整 Python 代码约 250 行加一个约 80 行的 C 文件：用 sys.monitoring 采集解析器的分支覆盖当作"边"，维护语料库（带来新边的输入才入库），复用项目 9 的变异策略；做对照实验——同 60 秒预算下覆盖引导 vs 纯随机的分支覆盖（3 个 seed 取中位数）；C 版用 /opt/homebrew/opt/llvm/bin/clang -fsanitize=fuzzer,address 编译，预埋一个越界读，断言 10 万次执行内 ASan 报出并落盘 crash 样本。输出"时间 × 覆盖"对照曲线。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

## 🗂️ 第三阶段：故障与可靠性（项目 11-17）

> **目标**：主动把系统打坏——崩溃点穷举、持久化语义、掉电矩阵、长稳漂移、耐久试验设计、分布式 nemesis 与线性一致性检查，判据可分级、可重放

---

### [ ] 项目 11：崩溃点枚举测试——WAL / Journal 的崩溃一致性

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~260 行 |
| **核心知识点** | 崩溃一致性（crash consistency）、crash-at-point-N 注入、穷举 vs all-pairs 崩溃空间、已知答案 oracle（合法状态集合）、最短崩溃点、ALICE / Crash Monkey 思想 |
| **技术栈** | 纯 Python + matplotlib 崩溃点矩阵 |
| **前置** | 项目 4；被测对象 `filesystem/03_wal_journal/wal_journal.py`（Journal.begin / write / commit / rollback / recover） |
| **验收标准** | 对 1 个 20 事务工作负载的全部 W 个持久化事件逐一注入"持久化前 N 次写后掉电"：原版恢复后 100% 满足"事务要么全提交要么全不提交"；预埋 3 个 bug（数据先于日志落盘、提交记录未 flush、恢复时重放已回滚事务）→ 各在 ≤ W/2 个崩溃点内被检出，报告记录每个 bug 的最短崩溃点 |

**🤖 开始提示词**：
> `我要开始存储测试项目「崩溃点枚举测试」。被测对象是仓库 filesystem/03_wal_journal/wal_journal.py 的 Journal（begin/write/commit/rollback/recover）。请给我完整 Python 代码约 260 行：把 Journal 的落盘操作抽成"持久化事件流"并接到项目 4 的 FaultDevice；构造 1 个 20 事务的工作负载，对全部 W 个崩溃点逐一注入"持久化前 N 次写后掉电"，恢复后用已知答案 oracle 断言"每个事务要么全提交要么全不提交、块数据属于某个合法状态"；预埋 3 个 monkeypatch bug（数据先于日志落盘、提交记录未 flush、恢复重放已回滚事务）；断言原版 100% 通过、每个 bug 在 ≤ W/2 个崩溃点内被检出并记录最短崩溃点。输出崩溃点矩阵图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 12：持久化语义模型——写缓存、乱序、flush 与 FUA

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | 易失写缓存、持久化顺序、flush / FUA 语义、崩溃状态枚举（缓存子集 2^k）、持久化屏障的放置、"每次写都 flush"的代价 |
| **技术栈** | 纯 Python + matplotlib "崩溃状态 × 一致性"矩阵 |
| **前置** | 项目 4、9；被测对象：项目 9 的镜像写入路径（MinFS 状态 → 镜像块写入序列 → FaultDevice 写缓存模式） |
| **验收标准** | 无任何 flush 的策略下枚举全部缓存持久化子集，≥ 1 个崩溃状态违反一致性（检出"元数据先于数据持久化"类损坏）；在正确位置放置 flush / FUA 后，全部枚举状态 100% 一致；flush 次数 ≤ 写入次数的 50%（对比"每次写都 flush"） |

**🤖 开始提示词**：
> `我要开始存储测试项目「持久化语义模型」。被测对象是项目 9 的镜像写入路径。请给我完整 Python 代码约 240 行：让 MinFS 状态落盘时经过项目 4 FaultDevice 的写缓存模式（写对读可见、flush 才持久、crash 丢弃未 flush）；对一次文件写入的 k 次落盘写枚举全部 2^k 个"缓存持久化子集"作为崩溃状态，用一致性 oracle（元数据与数据相符、fsck 通过）逐个判定；先证明"无 flush 策略"下存在损坏状态，再在写入路径正确位置加 flush / FUA（可按块标记），断言全部枚举状态 100% 一致且 flush 次数比"每次写都 flush"少 ≥ 50%。输出崩溃状态矩阵图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 13：掉电测试工程化——数据模式、工况矩阵、判据分级

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~280 行 |
| **核心知识点** | 可独立校验的数据模式（LBA 签名 + 代号 + CRC64）、掉电时机分类（写入中 / GC 中 / Trim 中 / 空闲）、判据分级（critical / major / minor）、恢复时间计量、确定性事件日志重放、矩阵覆盖度 |
| **技术栈** | 纯 Python + matplotlib "时机 × 负载"矩阵 |
| **前置** | 项目 4、11、12；被测对象 `ssd/08_gc_v2/gc_v2.py`（FtlGC2）+ 自带 ~120 行"映射表日志 / 检查点"最小靶子 |
| **⚠️ 风险** | 与 ssd.md P21/P22 分工：那边讲映射表日志机制并做设备线自测（随机 kill + 数据面审计），本项目是测试工程视角（数据模式 / 工况矩阵 / 判据分级 / 重放）；真实断电器与继电器工装不在本机范围 |
| **验收标准** | 工况矩阵（4 时机 × 3 负载 × 4 掉电位置）每格 ≥ 10 次掉电全部满足判据（原版：已确认写 100% 可读、未确认写要么旧要么新无撕裂、设备可恢复上线）；预埋 4 个掉电类 bug（映射日志缺 commit 记录、恢复漏扫最后一页、Trim 与掉电竞态回收已确认数据、GC 搬迁后映射未持久）→ 检出 ≥ 3；每个失败都有确定性事件日志，重放 100% 复现；报告含每格恢复时间中位数 |

**🤖 开始提示词**：
> `我要开始存储测试项目「掉电测试工程化」。被测对象是仓库 ssd/08_gc_v2/gc_v2.py 的 FtlGC2，外加一个约 120 行的映射表日志/检查点最小靶子。请给我完整 Python 代码约 280 行：实现可独立校验的数据模式（每个 LBA 的数据由 LBA + 写入代号种子生成并带 CRC64，任意 LBA 可单独校验，不需要全盘金样本）；掉电时机分 4 类（写入中/GC 中/Trim 中/空闲）× 3 种负载（顺序/4K 随机/混合）× 4 个掉电位置组成矩阵，每格 ≥ 10 次掉电；判据分三级（critical：已确认写丢或错；major：未确认写撕裂；minor：恢复后性能下降）；记录确定性事件日志并支持重放；计量恢复时间；预埋 4 个掉电类 bug（映射日志缺 commit、恢复漏扫最后一页、Trim 与掉电竞态回收已确认数据、GC 搬迁后映射未持久）。断言原版全格通过、bug 检出 ≥ 3、重放 100% 复现。输出矩阵图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 14：长稳与老化——漂移、泄漏与趋势判定

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | soak / burn-in、模拟时钟长跑、资源泄漏检测（tracemalloc / fd / 消息队列长度）、线性趋势检验（斜率显著性、Mann-Kendall）、变点检测、误报率控制 |
| **技术栈** | 纯 Python（tracemalloc / statistics）+ matplotlib 资源曲线与 p 值曲线 |
| **前置** | 项目 5；被测对象 `ssd/08_gc_v2/gc_v2.py`（长跑）与 `block/26_sync_replication/sync_replication.py`（消息队列） |
| **验收标准** | 原版 10 万次循环：内存相对增长 ≤ 5%、p99 无显著趋势，20 次重复报警 0 次（显著性水平 1%）；预埋 2 个 bug（每次 GC 泄漏一个 victim 列表项、每 1000 次操作写放大阶梯式上升）→ 各在 ≤ 5000 循环内被趋势检验报警 |

**🤖 开始提示词**：
> `我要开始存储测试项目「长稳与老化」。被测对象是仓库 ssd/08_gc_v2/gc_v2.py 的 FtlGC2 与 block/26_sync_replication/sync_replication.py 的 ReplicaGroup。请给我完整 Python 代码约 240 行：用模拟时钟对两个被测对象各跑 10 万次循环，按固定间隔采样 tracemalloc 内存、消息队列长度、单次操作时延、WAF；实现线性回归斜率显著性检验与 Mann-Kendall 趋势检验（显著性水平 1%）和滑动窗口变点检测；预埋 2 个 monkeypatch bug（每次 GC 泄漏一个 victim 列表项、每 1000 次操作写放大阶梯式上升）。断言原版内存相对增长 ≤ 5% 且 20 次重复 0 误报、2 个 bug 在 ≤ 5000 循环内报警。输出资源曲线与 p 值曲线图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 15：耐久与保持——加速试验设计

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | TBW / P/E 与保持力的关系、Arrhenius 加速模型（AF = exp[Ea/k · (1/T_use − 1/T_stress)]）、零失效样本量 n = ln(1−C) / ln(1−p)、蒙特卡洛验证试验计划、JESD218 / JESD219 思想 |
| **技术栈** | 纯 Python（numpy 蒙特卡洛）+ matplotlib 捕获率曲线 |
| **前置** | 无硬前置（建议排在项目 5 之后）；被测对象 `ssd/02_pe_cycles/pe_cycles.py`（WornNand.remaining_life / ledger / torture_block） |
| **验收标准** | 解析 vs 蒙特卡洛：C=90%、p=1% 时零失效样本量 = 230，模拟 1000 个批次（含 1% 弱块）的捕获率落在 90% ± 3%；AF 计算：Ea=0.7 eV、25°C→85°C 得 ≈ 96 倍（容差 ±1）；把"保持时间未按 AF 换算"的错误计划喂给判定器 → 判"置信度不足"（捕获率 < 80%） |

**🤖 开始提示词**：
> `我要开始存储测试项目「耐久与保持加速试验设计」。被测对象是仓库 ssd/02_pe_cycles/pe_cycles.py 的 WornNand（remaining_life/ledger/torture_block）。请给我完整 Python 代码约 240 行：实现 Arrhenius 加速因子（AF = exp[Ea/k · (1/T_use − 1/T_stress)]）与零失效样本量公式 n = ln(1−C)/ln(1−p)；用 numpy 做 1000 个批次的蒙特卡洛（每批含 1% 弱块，弱块寿命取真实 P/E 上限的 10%），验证 C=90%、p=1% 时 n=230 的捕获率落在 90% ± 3%；在 WornNand 上按加速后的循环数跑 torture_block，统计坏块出现分布；构造一个"保持时间未按 AF 换算"的错误计划并断言判定器给出"置信度不足"。输出捕获率与 AF 曲线图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 16：分布式故障注入——Nemesis 框架

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~280 行 |
| **核心知识点** | nemesis 分类（节点宕机 / 网络分区 / 进程暂停 / 慢盘 / 时钟偏移）、故障计划生成、契约断言（已确认写不丢、恢复后一致）、最小故障计划、Jepsen 与混沌工程思想 |
| **技术栈** | 纯 Python + matplotlib 故障事件时间线 |
| **前置** | 项目 5、7；被测对象 `filesystem/18_raft/raft.py`（RaftCluster.send / deliver、Node.client_append）与 `block/26_sync_replication/sync_replication.py`（ReplicaGroup._send / write / read / resync / consistent） |
| **⚠️ 风险** | mini-store labs/28_chaos 已有 TCP 代理混沌框架，本项目不重造代理，用进程内消息层注入；把 nemesis 矩阵套到 mini-store 真集群为可选进阶（`make local`，⚠️ 开工探活） |
| **验收标准** | 5 类 nemesis × 1000 个随机故障计划：原版 0 次契约违反（Raft：已被集群确认的条目在后续追加后不丢；副本组：resync 后 consistent() 为真）；预埋 3 个 bug（ACK 先于落盘、切主时新主缺最新日志、分区期间双主接受写）→ 检出 ≥ 2，每个给出 ≤ 3 个故障事件的最小故障计划；同 seed 重放逐事件一致 |

**🤖 开始提示词**：
> `我要开始存储测试项目「Nemesis 框架」。被测对象是仓库 filesystem/18_raft/raft.py 的 RaftCluster（send/deliver、client_append）与 block/26_sync_replication/sync_replication.py 的 ReplicaGroup（_send/write/read/resync/consistent）。请给我完整 Python 代码约 280 行：在消息层（send/deliver、_send/_drain_until）做拦截，实现 5 类 nemesis——节点宕机（丢弃该节点全部消息）、网络分区（按集合丢包）、进程暂停（延迟 T 毫秒投递）、慢盘（写路径加延迟）、时钟偏移；seed 驱动生成故障计划并并发注入客户端操作；契约断言：Raft 已确认条目不丢、副本组 resync 后 consistent() 为真；预埋 3 个 monkeypatch bug（ACK 先于落盘、切主时新主缺最新日志、分区期间双主接受写）。断言原版 1000 个计划 0 违反、bug 检出 ≥ 2 并给出 ≤ 3 个故障事件的最小计划、同 seed 重放一致。输出故障事件时间线图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 17：线性一致性检查器——Jepsen / Porcupine 风格

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~280 行 |
| **核心知识点** | 历史记录（操作的 invoke / return 区间）、线性一致性 vs 顺序一致性、Wing–Gong 写图法（寄存器模型）、穷举回退与记忆化、最小反例（delta debugging）、并发客户端采集 |
| **技术栈** | 纯 Python（threading / socket）+ matplotlib "操作 × 时间"区间图 |
| **前置** | 项目 16；被测对象 `filesystem/23_dist_kv/dist_kv.py`（KVStore.handle、Client.call，标准库 socket 行协议）+ 带病 KV 靶子（monkeypatch） |
| **验收标准** | 正确历史的 200 组并发采集（每组 ≥ 200 ops）0 误报；预埋 3 个 bug（本地缓存返回过期值、写返回后才生效、重启后旧值复活）→ 历史判违规 100%，并给出 ≤ 5 个操作的最小反例；2000 ops 历史判定耗时 ≤ 5 秒 |

**🤖 开始提示词**：
> `我要开始存储测试项目「线性一致性检查器」。被测对象是仓库 filesystem/23_dist_kv/dist_kv.py 的 KVStore/Client（socket 行协议）。请给我完整 Python 代码约 280 行：写并发客户端对 dist_kv 打流，记录每个操作的 invoke / return 时间戳与返回值，形成 JSONL 历史；实现寄存器模型的线性一致性检查器（Wing–Gong 写图法为主，小历史用带记忆化的穷举回退），违规时用 delta-debugging 缩到 ≤ 5 个操作的最小反例；预埋 3 个 monkeypatch bug（本地缓存返回过期值、写返回后才生效、重启后旧值复活）。断言原版 200 组历史 0 误报、3 个 bug 100% 判违规、2000 ops 历史判定 ≤ 5 秒。输出操作区间图并高亮反例。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

## 🗂️ 第四阶段：性能测试（项目 18-22）

> **目标**：做一次经得起质疑的性能测试——fio 真跑、负载模型自证、SNIA 稳态判定、HDR 直方图与协调遗漏、缓存噪声与统计检验

---

### [ ] 项目 18：fio 实战——job file、ioengine 与结果解析

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~200 行（Python 编排 + fio job 文件） |
| **核心知识点** | fio job 语法（rw / bs / iodepth / numjobs / size / runtime）、ioengine（psync / libaio / io_uring）、`--output-format=json`、报告一致性断言、fio 自带 verify（crc32c）、bs × QD 矩阵 |
| **技术栈** | fio ✅（Docker/OrbStack 内 `alpine + apk add fio`，实测 fio-3.41）；Lima VM 内 ⚠️ 未装（`sudo apt install fio`）；jq ✅；matplotlib |
| **前置** | 无硬前置（可随时插入）；被测对象：容器 / VM 内的 1GB 临时镜像文件（不是宿主真盘） |
| **⚠️ 风险** | macOS 无 fio（未装）；已有的 Lima 实例 cka-vm 是 K8s 学习用机，压测请另建专用实例或走 Docker；io_uring 引擎取决于 fio 编译选项，开工探活，fallback 用 libaio / psync |
| **验收标准** | 5 种 job（顺序读 / 写、4K 随机读 / 写、混合读写）的 JSON 全部通过一致性断言：io_bytes = 配置值、iops × bs ≈ bw（±2%）、p50 ≤ p99 ≤ p99.9 ≤ max、runtime 偏差 ≤ 5%；`verify=crc32c do_verify=1` 写读校验 1GB 数据 0 错误；bs × QD 8 格矩阵产出热力图 |

**🤖 开始提示词**：
> `我要开始存储测试项目「fio 实战」。被测对象是 Docker 容器内一块 1GB 临时镜像文件。请给我完整 Python 代码约 200 行加 fio job 文件：编排脚本用 docker 跑 alpine 并 `apk add fio`，把工作目录挂进去；生成 5 种 job（顺序读、顺序写、4K 随机读、4K 随机写、混合读写，iodepth 1/32 两档）并以 --output-format=json 输出；解析 JSON 做一致性断言（io_bytes 等于配置、iops × bs ≈ bw ±2%、p50 ≤ p99 ≤ p99.9 ≤ max、runtime 偏差 ≤ 5%）；再跑一组 verify=crc32c do_verify=1 的写读校验，断言 1GB 数据 0 错误；生成 bs × QD 8 格矩阵热力图。只操作容器内临时文件。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 19：负载模型与实验设计——生成器必须先自证

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | 访问模式（顺序 / 均匀随机 / Zipf / 热点 80-20 / 步进）、闭合环 vs 开环、突发（ON/OFF）、分布拟合检验（KS 检验）、Zipf θ 估计、全因子 vs pairwise 矩阵 |
| **技术栈** | 纯 Python + matplotlib 分布对照图 |
| **前置** | 项目 2（复用 pairwise 算子）；被测对象：自带"负载模拟盘"（可配置时延的假设备） |
| **⚠️ 风险** | 与 distributed.md P30、mini-store labs/29_bench 分工：那些是造压测工具 / 出成绩单，本项目是"负载模型自身对不对"的方法论；k6 2.2.0 已装，可作 HTTP 负载的可选对照 |
| **验收标准** | 5 种分布各 10 万次采样，20 个 seed 中 ≥ 19 个通过 KS 检验（p ≥ 0.01）；Zipf θ=0.5 与 1.0 的估计误差 ≤ 0.05；开环 1000 req/s + 1 秒停顿的模拟中到达率偏差 ≤ 5%；pairwise 矩阵覆盖全部参数对 100%，用例数 ≤ 全因子的 25% |

**🤖 开始提示词**：
> `我要开始存储测试项目「负载模型与实验设计」。被测对象是一个自带的可配置时延"负载模拟盘"。请给我完整 Python 代码约 240 行：实现负载生成器——顺序、均匀随机、Zipf（θ 可调）、热点 80-20、步进五种访问模式；闭合环（固定 QD）与开环（固定到达率）两种驱动，支持 ON/OFF 突发；自证部分：每种分布采样 10 万次做 KS 检验（20 个 seed 中 ≥ 19 个 p ≥ 0.01）、用极大似然估计 Zipf θ 并断言误差 ≤ 0.05、开环 1000 req/s 注入 1 秒停顿时到达率偏差 ≤ 5%；用项目 2 的 pairwise 算子生成"模式 × 块大小 × QD × 读写比"矩阵并断言参数对覆盖 100%、用例数 ≤ 全因子 25%。输出五种分布的"理论 vs 实测"对照图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 20：稳态与预处理——SNIA PTS 判定算法

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | Purge、Workload Independent Preconditioning、测量窗口、稳态判定（连续 5 个窗口：最佳线性拟合斜率 ≤ 10%、极差 ≤ 拟合均值的 20%）、出厂态 vs 稳态、报告口径 |
| **技术栈** | 纯 Python + matplotlib 窗口曲线 |
| **前置** | 项目 5；被测对象 `ssd/08_gc_v2/gc_v2.py`（FtlGC2 长跑出现 GC 诱发的性能跌落） |
| **⚠️ 风险** | ssd.md P18 是"越用越慢"的成因复现并带一个简化判定；本项目实现 PTS 规范版判定与预处理流程，阈值参数以规范原文为准（见来源） |
| **验收标准** | 判定器对 3 组构造序列判断全对（收敛序列判稳、单调下降序列判不稳、高抖动序列判不稳）；在 FtlGC2 上记录"出厂态直测 vs 稳态后测"的带宽比，稳态窗口曲线与判定参数成图；预处理未完成（只写半容量）时判定器拒绝进入测量阶段（守门断言） |

**🤖 开始提示词**：
> `我要开始存储测试项目「稳态与预处理」。被测对象是仓库 ssd/08_gc_v2/gc_v2.py 的 FtlGC2。请给我完整 Python 代码约 240 行：实现 SNIA PTS 风格的流程——Purge（回到出厂态）、Workload Independent Preconditioning（写满用户容量两遍）、按测量窗口采样吞吐、稳态判定器（连续 5 个窗口：最佳线性拟合斜率 ≤ 10%、极差 ≤ 拟合均值的 20%，参数可调并注明出处）；用 3 组构造序列（收敛、单调下降、高抖动）断言判定全对；在 FtlGC2 上跑"出厂态直测"与"预处理到稳态后再测"两组并记录带宽比；断言预处理只写了半容量时判定器拒绝进入测量阶段。输出窗口曲线与判定标注图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 21：时延统计——HDR 直方图与协调遗漏

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~240 行 |
| **核心知识点** | 百分位 vs 平均、HDR 直方图（对数桶、可合并、相对误差界）、协调遗漏（coordinated omission）、开环负载下的时延修正、时延热力图 |
| **技术栈** | 纯 Python + matplotlib；对照 `hdrhistogram` PyPI 包 ✅（实测可装可导入） |
| **前置** | 项目 19；被测对象：自带"可注入停顿的模拟服务"（确定性） |
| **验收标准** | 自研 HDR 与精确百分位相比，10 万样本的 p50 / p90 / p99 / p99.9 相对误差 ≤ 1%；分 10 片记录后合并的百分位与整体记录一致（误差 ≤ 1%）；开环 100 req/s 负载注入 1 秒停顿：修正后 p99 ≥ 朴素测量的 3 倍，且停顿期间"应到未到"的 100 个请求被计入 |

**🤖 开始提示词**：
> `我要开始存储测试项目「时延统计」。被测对象是一个自带的可注入停顿的模拟服务。请给我完整 Python 代码约 240 行：实现 HDR 直方图（对数桶，每倍程 128 子桶，支持 record / getValueAtPercentile / merge），与精确排序百分位对比断言 10 万样本的 p50/p90/p99/p99.9 相对误差 ≤ 1%，分 10 片记录后合并结果一致；实现协调遗漏演示——开环 100 req/s 固定到达率，服务注入 1 秒停顿，分别用"朴素测量"（只记已发出请求的时延）和"修正测量"（把停顿期间应到未到的请求按应有到达时间计入）统计 p99，断言修正后 ≥ 朴素值的 3 倍且补入 100 个请求；用 hdrhistogram 包做对照；输出时延热力图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 22：基准可信度——缓存、噪声与统计检验

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~260 行 |
| **核心知识点** | 页缓存欺骗、macOS `fsync` 与 `F_FULLFSYNC` 的语义差异、`F_NOCACHE`、首次运行效应、重复实验与 bootstrap 置信区间、显著性判断、报告口径 |
| **技术栈** | 纯 Python（fcntl / os / statistics）+ matplotlib 置信区间图；自建 APFS 镜像（hdiutil ✅ 实测可建可挂） |
| **前置** | 项目 19；被测对象：macOS 本机自建镜像上的临时文件（真实 I/O）+ FaultDevice 缓存模式（确定性对照） |
| **验收标准** | 模拟实验：名义 5% 显著性下 1000 次同分布对比的误判率 ≤ 6%，均值差 10% 的检出率 ≥ 80%；真实测量：4K 随机读 vs 1M 顺序读（F_NOCACHE）的 95% CI 分离，相同配置两次运行的 CI 重叠（10 次配对中 ≥ 8 次）；在自建 APFS 镜像上测得 fsync 与 F_FULLFSYNC 的中位时延并写入报告（本机实测约 46 倍，README 标注数字随机器浮动） |

**🤖 开始提示词**：
> `我要开始存储测试项目「基准可信度」。被测对象是 macOS 上一块自建 APFS 镜像里的临时文件，以及项目 4 FaultDevice 的缓存模式。请给我完整 Python 代码约 260 行：用 hdiutil 建 1GB APFS 镜像挂到 /tmp 下（-nobrowse，结束时先 umount 再按设备 detach）；实现 bootstrap 置信区间与两样本显著性判断，模拟实验断言名义 5% 下 1000 次同分布对比误判率 ≤ 6%、均值差 10% 的检出率 ≥ 80%；真实测量——用 fcntl 的 F_NOCACHE 分别跑 4K 随机读与 1M 顺序读各 10 次，断言两者 95% CI 分离、同配置两次运行 CI 重叠（10 次配对中 ≥ 8 次）；在同一镜像上测 fsync 与 F_FULLFSYNC 的中位时延并写入报告；用 FaultDevice 缓存模式做确定性对照。只操作自建镜像。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

## 🗂️ 第五阶段：一致性与兼容性（项目 23-25）

> **目标**：从规范与契约出发写一致性套件——NVMe 协议、POSIX 文件系统语义、S3 对象语义，产出"条目 ↔ 用例 ↔ 结果"的矩阵

---

### [ ] 项目 23：协议一致性套件——mini-NVMe 设备端

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~300 行 |
| **核心知识点** | 一致性测试（规范条目 → 用例 → 断言）、Admin / IO 命令矩阵、非法输入与状态码（SCT / SC，如 00h/01h Invalid Command Opcode、80h/00h LBA Out of Range）、队列生命周期、Identify / Features 往返、条目追踪矩阵 |
| **技术栈** | 纯 Python + matplotlib 一致性通过率图 |
| **前置** | 项目 2；被测对象：自带 ~200 行 mini-NVMe 设备端靶子（队列对 / 门铃简化为函数调用），预埋 8 个协议 bug |
| **⚠️ 风险** | ssd.md P23（NVMe 队列对模拟）/ P25（综合验收）是设备实现与设备线自测，本项目是独立的一致性套件；QEMU nvme 设备 + nvme-cli 的真栈对照为可选（⚠️ 需 Linux VM，无 /dev/kvm 时较慢）；状态码以规范为准 |
| **验收标准** | ≥ 30 条用例，追踪矩阵 100% 对应规范条目；预埋 8 个协议 bug（非法 opcode 返回成功、LBA 越界用了 `>` 而非 `>=`、nlb=0 当成 1 块、删除在用队列成功、Flush 未等数据落盘、Identify 的 SQES/CQES 上限报错、不存在的 NSID 未报错、门铃回绕处理错误）→ 检出 ≥ 7；原版全过并输出"一致性通过率"报告 |

**🤖 开始提示词**：
> `我要开始存储测试项目「协议一致性套件」。被测对象是一个新写的约 200 行 mini-NVMe 设备端（Admin/IO 队列对与门铃简化为函数调用，支持 Create/Delete IO SQ/CQ、Identify、Get/Set Features、Read、Write、Flush）。请给我完整 Python 代码约 300 行：先写设备端靶子；再写一致性套件——每条用例标注对应的规范条目，覆盖非法 opcode、无效字段、LBA 越界、队列生命周期（删除在用队列、未建 IO SQ 即发 IO 命令）、Identify 字段往返、Features get/set 往返、Flush 语义；按状态码（SCT/SC）逐字段断言；预埋 8 个协议 bug（非法 opcode 返回成功、LBA 越界用 > 而非 >=、nlb=0 当成 1 块、删除在用队列成功、Flush 未等数据落盘、Identify 的 SQES/CQES 上限报错、不存在的 NSID 未报错、门铃回绕处理错误）。断言 ≥ 30 条用例、追踪矩阵 100% 覆盖、bug 检出 ≥ 7、原版全过。输出一致性通过率图。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 24：文件系统语义探针——真实文件系统兼容性矩阵

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~280 行 |
| **核心知识点** | POSIX 语义探针（rename 原子性、硬链接 / 符号链接、大小写敏感性、稀疏文件、O_EXCL / O_APPEND、时间戳精度、文件名规范化、满盘行为）、hdiutil 免 root 镜像、兼容性矩阵、差异归类（bug / 限制） |
| **技术栈** | hdiutil ✅ 实测：APFS、Case-sensitive APFS、Journaled HFS+、Case-sensitive Journaled HFS+ 均可免 root 创建挂载；MS-DOS（FAT 族）✅ 用 `diskutil image create blank --fs MS-DOS`；ExFAT ⚠️ 沙箱内两种语法均被拒，需普通终端探活 |
| **前置** | 项目 1；被测对象：5 种真实文件系统镜像 + `filesystem/06_minfs`（经 POSIX 适配器） |
| **⚠️ 风险** | 只挂载自己创建的镜像文件（挂载点放 /tmp、`-nobrowse`）；卸载顺序必须先 `umount` 再按设备 `hdiutil detach`（实测：按挂载点 detach 在 /tmp 下失败）；exFAT 不可用时 fallback 为上述 5 种 |
| **验收标准** | ≥ 25 个探针 × 5 种文件系统产出矩阵，无未分类结果；预期表中 ≥ 3 项已知差异（大小写敏感、时间戳精度、文件名规范化）的实测与文档一致，其余"未解释差异"= 0；MinFS 适配后 ≥ 15 个探针可执行，差异清单 ≥ 3 项且逐项归类；结束时 `hdiutil info` 与挂载点均无残留（清理断言） |

**🤖 开始提示词**：
> `我要开始存储测试项目「文件系统语义探针」。被测对象是 5 种真实文件系统镜像（APFS、Case-sensitive APFS、Journaled HFS+、Case-sensitive Journaled HFS+ 用 hdiutil create；MS-DOS 用 diskutil image create blank --fs MS-DOS）和仓库 filesystem/06_minfs 的 MinFS。请给我完整 Python 代码约 280 行：≥ 25 个 POSIX 语义探针——rename 覆盖已存在文件的原子性、硬链接计数、符号链接与悬空、大小写敏感性、稀疏文件（st_blocks）、O_EXCL 独占创建、O_APPEND 并发追加不撕裂、时间戳精度、Unicode 文件名规范化、写满后的 ENOSPC 行为；逐文件系统挂到 /tmp（-nobrowse）跑探针并生成兼容性矩阵；写一个把 MinFS 的内存 API 适配成 POSIX 调用的适配器，产出与 APFS 的差异清单并逐项归类；先 umount 再按设备 detach，结束时断言无残留镜像。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 25：S3 语义兼容性套件——mini-store

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~300 行 |
| **核心知识点** | S3 语义契约（List-ObjectsV2 分页 / 前缀 / 分隔符、ETag、Range GET、条件请求、Multipart、错误码）、参考行为表、boto3 客户端、带病网关、N/A 与 fail 的区分 |
| **技术栈** | boto3 ✅（实测可装可导入）；aws cli 2.34.11 ✅（对照）；mini-store 网关（`make local` 或 `make up`，⚠️ 开工探活） |
| **前置** | 项目 2、7；被测对象：mini-store S3 网关（labs/20_s3_gateway） |
| **⚠️ 风险** | mini-store labs/20 与 30 的验收是 awscli 冒烟与六项端到端检查，本项目是独立的语义套件；网关未实现的语义标 N/A 而不是 fail |
| **验收标准** | ≥ 40 条用例逐条映射到参考行为表；预埋 5 个语义 bug（忽略 max-keys、分页边界漏最后一项、Range 越界返回 200、If-None-Match 命中返回 200 而非 304、DELETE 不存在对象返回 404 而非 204）→ 检出 ≥ 4；原版套件 0 失败（N/A 项单列） |

**🤖 开始提示词**：
> `我要开始存储测试项目「S3 语义兼容性套件」。被测对象是 mini-store 的 S3 网关（labs/20_s3_gateway）。请给我完整 Python 代码约 300 行：写一份 S3 参考行为表（对象 CRUD、List-ObjectsV2 的 max-keys / continuation-token / prefix / delimiter、单段 ETag、Range GET 与越界、If-Match / If-None-Match、Multipart 上传合并、NoSuchBucket / NoSuchKey 等错误码、键名边界：Unicode / 空格 / 斜杠 / 长度 1 与 1024）；用 boto3 以自定义 endpoint 逐条执行并断言；网关未实现的语义标 N/A；预埋 5 个语义 bug（忽略 max-keys、分页边界漏最后一项、Range 越界返回 200、If-None-Match 命中返回 200、DELETE 不存在返回 404）。断言 ≥ 40 条用例映射到行为表、原版 0 失败、bug 检出 ≥ 4。输出"行为表条目 × 结果"矩阵。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

## 🗂️ 第六阶段：工程化与交付（项目 26-29）

> **目标**：把散落的测试变成可交付的工程——并发执行与 flaky 治理、CI 质量门禁、测试报告与缺陷度量，最后一场带 go/no-go 的发布验收演习

---

### [ ] 项目 26：执行器与 flaky 治理

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~280 行 |
| **核心知识点** | 用例分级与标记（smoke / full / nightly、P0-P3）、并发执行与隔离（xdist）、超时与残留进程清理、flaky 分类（必过 / 必败 / 偶发，Wilson 区间）、quarantine、现场与日志收集、环境指纹 |
| **技术栈** | pytest-xdist / pytest-timeout ✅（实测可装） |
| **前置** | 项目 1-25 的用例陆续纳入；被测对象：汇总套件 + 预埋的 flaky / 挂死用例 |
| **验收标准** | 同一套 ≥ 200 条用例串行 vs 并发结果逐条一致，并发耗时 ≤ 串行的 60%；预埋 2 个 flaky（10% / 50% 随机失败）+ 2 个必败 + 200 个稳定用例在 ≤ 30 次重跑内分类全对；挂死用例在 5 秒超时被杀并标 TIMEOUT，残留进程数 = 0 |

**🤖 开始提示词**：
> `我要开始存储测试项目「执行器与 flaky 治理」。被测对象是前面各项目汇总的测试套件（≥ 200 条）。请给我完整 Python 代码约 280 行：用 pytest 标记实现 smoke / full / nightly 三档与 P0-P3 分级选择；用 pytest-xdist 并发执行，每个 worker 独立临时镜像目录；用 pytest-timeout 加进程组清理（setsid + killpg）保证挂死用例 5 秒被杀且无残留进程；实现 flaky 分类——重跑 ≤ 30 次，用 Wilson 置信区间把用例分成必过 / 必败 / 偶发三类并给出 quarantine 名单；每次运行采集日志、现场与环境指纹（被测 commit、Python 版本、seed）。预埋 2 个 flaky（10%/50% 随机失败）与 2 个必败用例，断言分类全对、串行与并发结果逐条一致且并发耗时 ≤ 串行的 60%。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 27：CI 与质量门禁——GitHub Actions + act

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~220 行（workflow YAML + 门禁脚本） |
| **核心知识点** | 测试矩阵、质量门禁策略（P0 全过、覆盖率阈值、变异分预算、性能回归容差）、artifact 上传、act 本地跑 workflow、actionlint 静态校验 |
| **技术栈** | GitHub Actions（gh 已登录 ✅）；act 0.2.89 ✅ 已装（runner 镜像未拉取 ⚠️）；actionlint 1.7.12 ✅ |
| **前置** | 项目 8、22、26；被测对象：项目 26 的执行器 + 性能基线 JSON |
| **⚠️ 风险** | 仓库目前没有 .github/workflows（实测），真 CI 需 push 才能触发；act 首次运行需拉 runner 镜像（国内网络探活），fallback：actionlint 静态校验 + 门禁脚本本地单测 |
| **验收标准** | `actionlint` 0 错误；门禁脚本对 3 个模拟 PR（全绿 / 含 P0 失败 / 性能回退 15%）判定 3/3 正确；`act` 本地跑通 workflow（或记录 fallback 原因）；push 后 GitHub 上工作流运行成功，链接记入踩坑记录 |

**🤖 开始提示词**：
> `我要开始存储测试项目「CI 与质量门禁」。被测对象是项目 26 的执行器与性能基线 JSON。请给我 workflow YAML 与门禁脚本共约 220 行：GitHub Actions 上跑测试矩阵（Python 3.12 / 3.13），步骤含测试、覆盖率、artifact 上传（junit XML 与 HTML 报告）；门禁策略——P0 全过、覆盖率 ≥ 阈值、夜间跑变异分且不低于预算、性能相对基线回退 ≤ 10%；门禁脚本独立可单测；用 actionlint 校验 YAML；用 act 在本地跑通 workflow。断言门禁脚本对 3 个模拟 PR（全绿、含 P0 失败、性能回退 15%）判定 3/3 正确。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 项目 28：测试报告与缺陷度量

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~260 行 |
| **核心知识点** | 自包含 HTML 报告（纯 Python 模板 + 内嵌图）、失败聚类（错误签名）、趋势图、Allure 实战对照、缺陷度量（密度、阶段逃逸率、DRE、重开率、MTTR）、可靠性增长模型（Goel-Okumoto）拟合、需求追踪矩阵 |
| **技术栈** | matplotlib；allure 2.46.1 ✅ 实测可生成报告（走 brew openjdk 27，系统 `java` 桩不可用）；allure-pytest 适配器 ⚠️ 需安装未实测 |
| **前置** | 项目 26；被测对象：项目 26 的 junit XML + 模拟缺陷库（JSON） |
| **验收标准** | 单文件 HTML 报告离线可开、含 ≥ 4 张图；30 个失败（来自 5 个根因）聚类成 5 簇且纯度 100%；Goel-Okumoto 拟合：模拟数据（真实总数 100、已发现 80）预测总缺陷数误差 ≤ 15%；追踪矩阵：需求 100% 有用例，孤儿用例 = 0 |

**🤖 开始提示词**：
> `我要开始存储测试项目「测试报告与缺陷度量」。被测对象是项目 26 产出的 junit XML 与一个模拟缺陷库（JSON：id、严重级、发现阶段、引入阶段、开关日期）。请给我完整 Python 代码约 260 行：把 junit XML 渲染成单文件 HTML 报告（纯字符串模板、图片以 base64 内嵌，含通过率、耗时分布、失败 Top、历史趋势 ≥ 4 张图）；失败按错误签名（文件 + 异常类型 + 断言类型）聚类；缺陷度量——缺陷密度、阶段逃逸率、DRE、重开率、MTTR；用极大似然拟合 Goel-Okumoto 可靠性增长模型并预测剩余缺陷数；需求追踪矩阵校验（需求 100% 有用例、孤儿用例 = 0）；用 allure 对同一份结果生成报告作对照。断言 30 个失败聚成 5 簇纯度 100%、GO 拟合误差 ≤ 15%。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

### [ ] 🏁 项目 29：发布验收演习——全要素串联

| 项目信息 | 详情 |
|:---|:---|
| **行数** | ~300 行（测试计划 + 编排 + 决策书生成） |
| **核心知识点** | 测试计划（范围 / 准入准出 / 风险 / 进度）、测试级别贯通（功能 → 一致性 → 可靠性 → 性能 → 兼容）、门禁判定、缺陷分级（severity / priority）、go / no-go 决策、遗留风险评估 |
| **技术栈** | 纯 Python 编排（复用项目 1-28 的工具）+ 报告 |
| **前置** | 项目 1-28；被测对象：三个"发布候选"——mini-SSD 模拟（ssd/08 + 项目 13 靶子）、MinFS（项目 9 / 11 / 12）、mini-store 网关（项目 25） |
| **验收标准** | 一条命令 ≤ 10 分钟跑完；预埋 10 个 bug（功能 2 / 崩溃 2 / 一致性 2 / 性能 2 / 兼容 2，其中 2 个 critical）→ 检出 ≥ 8，且 critical 至少 1 个被检出并使门禁判 no-go；每个检出含复现步骤 + 分级 + 追踪矩阵映射；产出 HTML 报告与 go / no-go 决策书 |

**🤖 开始提示词**：
> `我要开始存储测试项目「发布验收演习」。被测对象是三个发布候选：mini-SSD 模拟（ssd/08 + 项目 13 的映射日志靶子）、MinFS（项目 9/11/12 的镜像层）、mini-store 网关（项目 25）。请给我完整 Python 代码约 300 行：先产出测试计划（范围、准入准出、风险、进度、人力）；一条命令编排项目 1-28 的工具，按功能 → 一致性 → 可靠性（崩溃点枚举、掉电矩阵）→ 性能（项目 20/21 的指标）→ 兼容（项目 24/25）的级别顺序执行，接项目 27 的门禁；缺陷按 severity / priority 分级并映射到追踪矩阵；预埋 10 个 bug（功能 2、崩溃 2、一致性 2、性能 2、兼容 2，其中 2 个 critical）。断言 ≤ 10 分钟跑完、检出 ≥ 8、critical 至少 1 个被检出且门禁判 no-go，产出 HTML 报告与决策书。附验收命令。只输出代码。`

**完成日期**：________
**踩坑记录**：________

---

## 📅 周计划

| 周次 | 内容 | 项目数 |
|:---|:---|:---:|
| **第 1 周** | 项目 1-3（Oracle 断言库、用例设计、mini-pytest） | 3 |
| **第 2 周** | 项目 4-6（FaultDevice、参考模型、属性测试） | 3 |
| **第 3 周** | 项目 7-9（状态机、覆盖率 vs 变异、结构感知 fuzz） | 3 |
| **第 4 周** | 项目 10-12（覆盖引导 fuzz、崩溃点枚举、持久化语义） | 3 |
| **第 5 周** | 项目 13-15（掉电工程化、长稳、耐久试验设计） | 3 |
| **第 6 周** | 项目 16-18（Nemesis、线性一致性、fio 实战） | 3 |
| **第 7 周** | 项目 19-21（负载模型、SNIA 稳态、HDR 与协调遗漏） | 3 |
| **第 8 周** | 项目 22-24（基准可信度、NVMe 一致性、文件系统探针） | 3 |
| **第 9 周** | 项目 25-27（S3 套件、执行器、CI 门禁） | 3 |
| **第 10 周** | 项目 28-29（报告与度量、🏁 发布验收演习） | 2 |

## 🏆 里程碑

- [ ] **完成项目 1-4** → 能给任何存储模块写出可信的断言与用例，并拥有一块可编程的假盘
- [ ] **完成项目 5-10** → 掌握模型 / 属性 / 状态机 / 变异 / 模糊五类进阶技术，能定量回答"我的测试够不够强"
- [ ] **完成项目 11-17** → 能设计并自动执行崩溃 / 掉电 / 长稳 / 耐久 / 分布式故障测试，判据可分级、可重放
- [ ] **完成项目 18-22** → 能独立完成一次可信的性能测试，说清稳态、尾时延与统计口径
- [ ] **完成项目 23-25** → 能从规范与契约出发写一致性套件，产出兼容性矩阵
- [ ] **完成项目 26-29** → 具备发布验收能力：执行器、门禁、报告、缺陷度量与 go / no-go 决策

## 📝 每日日志

| 日期 | 项目 | 耗时 | 收获 | 踩坑 |
|:---|:---|:---:|:---|:---|
| | | | | |

## 🔧 环境配置

```bash
# 0. 已就绪（2026-11-30 实测）
#    python3 3.13.9（anaconda）+ pytest 8.4.2 + matplotlib 3.11.2 / numpy 2.5.3 ✅
#    uv 0.13.0 ✅（~/.local/bin/uv）
#    Docker = OrbStack ✅（server 29.8.2 arm64，18 CPU / 16.8GB）；容器内 `apk add fio` → fio-3.41 ✅
#    Lima 2.2.1 ✅；已有实例 cka-vm（Ubuntu 24.04.5 / 内核 6.8 / aarch64 / 免密 sudo）：
#      mkfs.ext4/xfs、xfs_io、losetup ✅，dm-flakey / dm-log-writes 模块 ✅，无 /dev/kvm，fio 未装
#    Homebrew LLVM 22.1.8 ✅ /opt/homebrew/opt/llvm/bin/clang（libFuzzer + ASan 实测可跑）
#    z3 4.13.0 ✅ / jq ✅ / aws-cli 2.34.11 ✅ / k6 2.2.0 ✅ / gh ✅（已登录）
#    act 0.2.89 ✅ 已装（runner 镜像未拉取）/ actionlint 1.7.12 ✅ / shellcheck 0.11.0 ✅
#    allure 2.46.1 ✅ 实测可生成报告（走 brew openjdk 27；系统 `java` 桩不可用）
#    hdiutil ✅：APFS / Case-sensitive APFS / Journaled HFS+ / Case-sensitive Journaled HFS+ 可免 root 创建挂载
#
#    实验落位：新系列目录 testing/（与 block / ssd 同级，每个项目一个 NN_<topic>/ 子目录）
#    被测的 block / filesystem / ssd / mini-store 源码一行不改（git status 应保持干净）

# 1. 需安装（在 testing/ 下用 uv 管理；以下包均已在临时 venv 实测可装可导入，首装实测 > 4 分钟，
#    慢网可设 UV_INDEX_URL 走国内镜像）
uv init --python 3.12 && uv add pytest hypothesis pytest-cov pytest-xdist pytest-timeout \
  pyfakefs boto3 hdrhistogram mutmut matplotlib numpy
#    ⚠️ atheris 不装：无 macOS 预编译 wheel（实测，仅 manylinux x86_64）
#    ⚠️ allure-pytest 适配器（项目 28）未实测，用到再装

# 2. 按阶段用到再装（均可选 / 有 fallback）
docker run --rm -v "$PWD/data:/data" alpine sh -c 'apk add --no-cache fio && fio --version'   # 项目 18
limactl start --name=st-vm template://ubuntu   # 项目 18/23 可选真栈；模板名以 limactl start --list-templates 为准
#    VM 内：sudo apt install fio nvme-cli；建议专用实例，不要在 cka-vm 里压测

# 3. ⛔ 安全红线（每个项目通用，写进所有实验代码）
#    - 被测对象只读写自己目录下的镜像文件与内存数据结构；不打开 /dev/disk*
#    - hdiutil 只挂载自己创建的镜像文件（挂载点放 /tmp、-nobrowse）；结束先 umount 再按设备 detach
#    - fio / loop / dm-flakey 只在自建容器或 VM 内操作临时镜像，不碰宿主磁盘；全程无宿主 root
#    - 带病补丁只以 monkeypatch 方式在测试进程内注入，不修改已有实验的源码

# 4. 每项目开工前统一检查
python3 -c "import pytest, matplotlib, numpy" && python3 -c "import hypothesis, coverage"
docker run --rm alpine sh -c 'apk add --no-cache fio >/dev/null && fio --version'   # 项目 18 起
ls /opt/homebrew/opt/llvm/lib/clang/*/lib/darwin/ | grep fuzzer_osx                   # 项目 10
git status --short block filesystem ssd mini-store    # 应为空：被测系列源码未被改动
hdiutil info | grep -c testing                        # 应为 0：没有残留的探针镜像
```

## ⚠️ 与已有清单的关系

本清单为**互补开线**：已有六条线分别实现块层、文件系统、存储引擎、备份、SSD 主控、eMMC 的机制；本清单不新造存储机制，而是**测它们**——把已有实验当被测对象，补上"测试工程"这一层的能力图谱。逐条分工：

| 已有清单 / 系列 | 关系与分工 |
|:---|:---|
| **block.md**（P4 FIO 风格基准、P28 故障检测与恢复、P30 端到端） | 其 P4 是 Python 模拟的基准工具（造工具），本清单 P18 是真 fio 实战、P19-22 是负载模型 / 稳态 / 统计 / 可信度方法论；其 P28 是故障检测机制本身，本清单 P16 是"往机制里注入故障并断言契约"；block/01、03、13、16、21、26 在本清单里被当作被测对象，源码不改 |
| **filesystem.md**（P3 WAL、P10 fsck、P29 I/O 追踪、P30 性能分析） | 其 P3 / P10 是 journal 与 fsck 的实现，本清单 P11 / P12 / P9 测它们（崩溃点枚举、持久化语义、镜像解析 fuzz）；其 P30 是测本机磁盘的 Python 工具，本清单 P22 讲统计可信度与 macOS fsync 语义；filesystem/09、18、23 是状态机 / nemesis / 线性一致性检查的被测对象 |
| **distributed.md**（P11 LSM Benchmark、P16 B+ vs LSM、P30 压测工具） | 那些是引擎级基准与压测工具的实现；本清单 P19 不造压测工具，讲"负载模型自证 + 实验设计"，P21 讲 HDR 直方图与协调遗漏（超出 P50/P95/P99 的口径） |
| **backup.md**（P10 scrub、P14 恢复演练、P24 RPO/RTO） | 那些是备份域内的注入与演练；本清单 P11-P17 给出跨层的通用故障 / 崩溃 / 掉电测试方法，可反过来用于测 backup 线 |
| **ssd.md**（P18 出厂态 vs 稳态、P21 元数据掉电一致性、P22 掉电矩阵、P23 NVMe 队列对、P25 综合验收） | ssd.md 是设备线：P18 讲成因并带简化判定，本清单 P20 实现 PTS 规范版判定与预处理；P21 / P22 讲映射表日志机制并做设备线自测，本清单 P13 是测试工程视角（数据模式 / 工况矩阵 / 判据分级 / 重放）；P23 / P25 是设备实现与自测，本清单 P23 是独立的一致性套件 + 带病协议靶子；ssd/02、05、08 是 P5 / P13 / P14 / P15 / P20 的被测对象 |
| **emmc.md**（P12 QEMU 真栈实测、P15 全栈综合验收） | eMMC 线的真栈对照与验收是设备协议面的自测；本清单 P23 的"规范条目 → 用例"方法同样适用于 eMMC 命令集，做完可回头给 emmc.md 补一致性套件 |
| **mini-store 系列**（labs/01 io_bench、20 s3_gateway、28_chaos、29_bench、30 终极交付） | labs/28 已有 TCP 代理混沌框架与种子复现，本清单 P16 不重造代理、聚焦 nemesis 分类与故障计划（mini-store 作可选实战对象）；labs/29 是矩阵基准成绩单、labs/01 讲页缓存的欺骗，本清单 P18-22 是方法论；labs/20 / 30 是网关实现 + awscli 冒烟与六项验收，本清单 P25 是独立的 S3 语义套件；本清单 P29 是跨被测对象的测试工程验收演习，不替代 labs/30 |

## 📋 实测覆盖速查表

| 能力 / 工具 | 用在 | 实测结论（2026-11-30，本机） |
|:---|:---|:---|
| Python 3.13.9 + pytest 8.4.2 | 全线 | ✅ 实测就绪（anaconda base） |
| hypothesis / coverage / pytest-xdist / pytest-timeout / pyfakefs / boto3 / hdrhistogram / mutmut 3.9.0 | 项目 6、8、17、21、25、26 | ✅ 临时 venv 实测可装可导入（首装 > 4 分钟） |
| 被测模块可直接 import | 项目 1-17 | ✅ 17 个候选被测模块均有 `__main__` 守卫、无导入副作用，第三方依赖仅 matplotlib / numpy |
| atheris | 未纳入 | ❌ 无 macOS 预编译 wheel（仅 manylinux x86_64）；覆盖引导 fuzz 用 sys.monitoring 自研 + libFuzzer |
| Homebrew LLVM clang 22.1.8（libFuzzer + ASan） | 项目 10 | ✅ 实测：编译通过，≤ 10 万次执行内 ASan 报出预埋越界读并落盘 crash 样本 |
| Apple clang 21（Command Line Tools） | 未采用 | ❌ 缺 libclang_rt.fuzzer_osx.a，`-fsanitize=fuzzer` 链接失败 |
| `sys.monitoring` | 项目 10 | ✅ Python 3.13 可用 |
| Docker（OrbStack）+ alpine `apk add fio` | 项目 18 | ✅ 实测 fio-3.41 可运行 |
| 宿主 macOS fio | 未采用 | ❌ 未安装（`brew install fio` 可选，未实测） |
| Lima VM | 项目 18 / 23 可选 | ✅ limactl 2.2.1，实例 cka-vm 可用（Ubuntu 24.04.5 / 内核 6.8）；fio ❌ 未装（apt 可装）；dm-flakey ✅；/dev/kvm ❌ |
| hdiutil 镜像（APFS / APFS-CS / HFS+ / HFS+CS） | 项目 22、24 | ✅ 实测免 root 创建 + 挂载 + 读写 + 链接 + 卸载；卸载需先 umount 再按设备 detach |
| `diskutil image create blank --fs MS-DOS` | 项目 24 | ✅ 实测可创建并挂载（FAT 卷名会被转成大写） |
| ExFAT 镜像 | 项目 24 | ⚠️ 沙箱内 `hdiutil create -fs ExFAT` 与 `diskutil image create blank --fs ExFAT` 均失败；普通终端探活，fallback 仅用上述 5 种文件系统 |
| F_FULLFSYNC vs fsync（自建 APFS 镜像） | 项目 22 | ✅ 实测中位 7.03 ms vs 0.15 ms（≈ 46 倍，数字随机器浮动） |
| allure 2.46.1 | 项目 28 | ✅ 实测生成报告（brew openjdk 27；系统 `java` 桩不可用） |
| allure-pytest 适配器 | 项目 28 | ⚠️ 未实测，用到再装 |
| act 0.2.89 | 项目 27 | ⚠️ 已装，runner 镜像未拉取（首次运行需联网探活）；fallback：actionlint + 门禁脚本本地单测 |
| GitHub Actions | 项目 27 | ⚠️ 仓库暂无 .github/workflows；gh 已登录，需 push 触发 |
| aws-cli 2.34.11 / boto3 | 项目 25 | ✅ 已装 / 临时 venv 可装；mini-store 本地起网关 ⚠️ 开工探活（`make local` 或 `make up`） |
| z3 4.13.0 / k6 2.2.0 | 可选 | ✅ 已装（本清单默认不依赖，留作选做延伸） |

## 📚 来源

测试框架与进阶技术
- [pytest 文档](https://docs.pytest.org/en/stable/)
- [Hypothesis 文档](https://hypothesis.readthedocs.io/en/latest/) 与 [Stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html)
- [coverage.py 文档](https://coverage.readthedocs.io/en/latest/)
- [mutmut 文档](https://mutmut.readthedocs.io/en/latest/)
- [pytest-xdist 文档](https://pytest-xdist.readthedocs.io/en/latest/)
- [LibFuzzer 文档](https://www.llvm.org/docs/LibFuzzer.html)

崩溃一致性与文件系统测试
- [ALICE: Testing Crash Consistency of Applications（OSDI '14）](https://www.usenix.org/conference/osdi14/technical-sessions/presentation/pillai)
- [Crash Monkey](https://github.com/utsaslab/crashmonkey)
- [dm-flakey 内核文档](https://docs.kernel.org/admin-guide/device-mapper/dm-flakey.html)
- [xfstests](https://git.kernel.org/pub/scm/fs/xfs/xfstests-dev.git)
- [blktests](https://github.com/osandov/blktests)
- [pjdfstest](https://github.com/pjd/pjdfstest)

分布式一致性测试
- [Jepsen](https://jepsen.io/) 与 [Jepsen Analyses](https://jepsen.io/analyses)
- [Porcupine](https://github.com/anishathalye/porcupine)
- [A Faster Linearizability Checker（Wing–Gong 算法讲解）](https://www.anishathalye.com/2017/06/04/testing-distributed-systems-for-linearizability/)
- [Toxiproxy](https://github.com/Shopify/toxiproxy)

性能测试
- [fio](https://github.com/axboe/fio) 与 [fio 文档](https://fio.readthedocs.io/en/latest/fio_doc.html)
- [SNIA SSS PTS 标准页](https://www.snia.org/tech_activities/standards/curr_standards/pts)（脚本探测被反爬拦截，浏览器可开）
- [SNIA PTS 白话解读（TheSSDGuy）](https://thessdguy.com/whats-the-snia-ssd-performance-test-specification-pts)
- [SNIA PTS 稳态判定实操（Allion）](https://www.allion.com/tech_serv_series_02_ssd_sniapts)
- [HdrHistogram](https://github.com/HdrHistogram/HdrHistogram)
- [How NOT to Measure Latency（Gil Tene，InfoQ）](https://www.infoq.com/presentations/latency-response-time)（脚本探测被拦截，浏览器可开）

可靠性与一致性规范
- [JESD218B.01 SSD Requirements and Endurance Test Method](https://www.jedec.org/standards-documents/docs/jesd218b01)
- [JESD219A SSD Endurance Workloads](https://www.jedec.org/standards-documents/docs/jesd219a)
- [NIST/SEMATECH e-Handbook of Statistical Methods](https://www.itl.nist.gov/div898/handbook/)
- [NVMe 规范页](https://nvmexpress.org/developers/nvme-specification/) 与 [NVMe Compliance](https://nvmexpress.org/developers/nvme-compliance/)
- [Amazon S3 API Reference](https://docs.aws.amazon.com/AmazonS3/latest/API/Welcome.html)
- [boto3 文档](https://boto3.amazonaws.com/v1/documentation/api/latest/index.html)
- [Ceph s3-tests](https://github.com/ceph/s3-tests)

工程化
- [act](https://github.com/nektos/act) / [actionlint](https://github.com/rhysd/actionlint)
- [Allure Report](https://allurereport.org/)
- [ISTQB 术语表](https://glossary.istqb.org/)
