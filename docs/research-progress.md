# μ 的代码与研究进度

2026-12-23 · [第 126 节冻结基线](https://github.com/husleng24/mu-harness/commit/9a3d5ee6dea465d6e7ce094bb6456daf0c8a95bc) · [第 128 节工具实现](https://github.com/husleng24/mu-harness/commit/5f1e9759f321c47b392af4b001701036290170eb)

**当前结论**　在 6 个合成工作区，保留五个工具、把批量读取和计算交给 Bash，固定决策器的请求从 140 次降到 30 次。再用脚本核对旧值并写入，降到 26 次。此时只声明 Bash，仍需 26 次请求，累计请求字节减少 23.0%。[第 129 节对照](../benchmarks/decision/evidence/129/README.md)支持在获准执行时优先提示就地计算。只读操作、修改冲突和历史回查仍有独立需求。第 132 节新增真实模型小样本，验证了这些任务能用精简声明完成，但没有证明普遍提高交付率。

**后续实现**　[第 130 节](implementation-plan.md#130-先让系统命令承担文本工作)把就地计算指引放入 Bash 声明，并让完整短文本直接返回 UTF-8。[第 131 节](implementation-plan.md#131-目录规则不再要求专门读取才能送达)让规则随前置检查的拒绝独立送达，不必再调用 `read_file` 解锁；同批隔离、审批和覆盖依据不变。Linux Release 与 ASan/UBSan 全量回归各 114/114。生产默认清单不变。[第 132 节 Flash / low 实测](../benchmarks/decision/evidence/132/README.md)原组与精简组均交付 4/4；请求 29 对 26，峰值价估算合计 ¥0.20109024，共 55 请求、无重试。精简组审批参数增加 86.3%，且一题请求从 5 增到 10，不能只引用合计降幅。

## 从哪里看当前实现

| 想核对的问题 | 入口 |
|---|---|
| 当前工具如何分工、何时需要审批 | [工具契约](tools.md) · [选择依据与成本](coding-tools.md) · [C 装配入口](../adapters/tools/local_tools.h) |
| 如何使用历史、哪些观察能作为依据 | [记忆与任务交接](memory-usage.md) · [记忆契约](memory.md) · [工具依据实验](tool-delivery-research.md) |
| 如何判定修改、复验、留审或提交 | [交付实验](../benchmarks/decision/delivery.md) · [依据验收](../benchmarks/decision/evidence.md) · [工作区判题](../benchmarks/decision/coding_trials.py) |
| 怎样复测和查找失败条件 | [构建与测试](build.md) · [离线复测](../benchmarks/decision/README.md#编码工具对照) · [冻结数据与重放](../benchmarks/decision/evidence/128/README.md) · [实施记录](implementation-plan.md) |
| 只用 Bash 能完成哪些工作，输出应该多长 | [操作需求](../benchmarks/decision/evidence/129/requirements.md) · [文字指引草案](../benchmarks/decision/evidence/129/guide.md) · [实验报告](../benchmarks/decision/evidence/129/README.md) · [六份数据与复现方法](../benchmarks/decision/evidence/129/reproduce.md) |

## 哪些判断有证据

各行采用不同的任务、决策器和验收条件，分母不能混用。除第 132 节外，以下模型实验的工具版本均早于第 128 节正式入口。

| 研究问题 | 条件和实测 | 对设计的影响 |
|---|---|---|
| 更换历史策略能否解决真实长任务 | [DeepSeek Flash / high](../benchmarks/harbor/deepseek-long.md) 在 HTTPX、Tengo 和 Eicrud 上，Decision 与 Checkpoint 各完成 0/3 | 保留容量、外部判题和首次中断位置的证据。没有据此判定某种记忆策略胜出。 |
| 明确声明输入版本能否改善交付 | [Flash / low](tool-delivery-research.md#flash-低思考档能做对什么) 的单步判断在开发和留出各为 18/18。工作区两组需改任务均改对 8/8，要求的提交从 4/4 降至 3/4 | 采用宿主复核覆盖对象。没有强制模型声明版本。 |
| 预先公开命令范围有何收益 | [同题 8 对](tool-delivery-research.md#提前看到命令许可会改变什么)中，拒绝从 16 次降至 0 次，严格通过从 2/8 升至 8/8，实际正确提交从 7/8 升至 8/8 | 命令说明是合成评测中的受控变量。实际权限和逐次批准仍由宿主决定。 |
| 分页和编辑粒度分别影响什么 | [第 128 节](coding-tools.md#2026-12-22-配对结果)固定编辑策略，放宽页长让请求从 216 降至 140。固定页长，一次提交两处修改让批准从 88 降至 48 | 正式入口采用按内容分页、同文件成组编辑及 Bash。旧版连续替换同样只需 48 次批准，差异另用中途修改验收。 |
| 正确文件能否代表任务完成 | [50 个本地长任务控制位置](../benchmarks/decision/evidence/128/long.jsonl)中，47 个文件相符，42 个经过复验，29 个在预算内完成 | 单独记录文件、检查和结束，保留 18 个文件已对但未完成的位置。这是压力测试，不能视作公开基准分数。 |
| 文本命中能否作为历史依据 | [合成历史导出](../benchmarks/decision/evidence/129/data/needs.jsonl)中，关键词命中 5 行，核对状态和原件后只有 2 条有效观察。可写副本被改动后 `cat` 依然成功 | 普通笔记可以复用文本工具。历史回查还需原始记录、执行状态和版本，检索命中只能用来定位。 |
| 精简声明能否自主完成新任务 | [第 132 节真实 Flash / low](../benchmarks/decision/evidence/132/README.md)，两个项目 × 两个事实版本 × 两臂，均为 4/4；原组请求 29，精简组 26，但单题有 5 对 10 的反例 | 支持继续验证，不据此删除受限权限实现或更改生产默认。精简组仍使用历史工具，不能称为单 Bash 验证。 |
| 统一加长 Bash 输出有何代价 | [容量对照](../benchmarks/decision/evidence/129/data/capacity.jsonl)中，9,018 字节普通文本从 5 次读完降到 1 次。每轮两条长日志时，固定 12 KiB 的累计请求从 257,088 增到 1,035,338 字节，固定 16 KiB 超限 | 优先验证完整短文本和可回查的长日志。12 KiB 是试验候选，当前默认仍为每路 2 KiB。 |

## 合并前复验

2026-12-22 在[归档提交 3353c8f](https://github.com/husleng24/mu-harness/commit/3353c8fa0aa1515b3a728b8d4264411456741f0f)上复验。重复执行只核对结果，不增加样本量。

- 从远端重新克隆后，按[重放说明](../benchmarks/decision/evidence/128/README.md)分别构建两个提交。48 条常规记录和 32 条中途变化记录均与归档逐字节相同。
- [Linux 六个配置](https://github.com/husleng24/mu-harness/actions/runs/51058952346)全部通过。GCC Debug、GCC Release、GCC ASan/UBSan、Clang Debug 各 112/112，关闭存储 84/84，关闭工作台 75/75。六份 CTest 报告均无跳过项。
- [库存记忆对照](https://github.com/husleng24/mu-harness/actions/runs/51058952346/job/157649958883)只有五道不同的问题。当前版与[重构前版本](https://github.com/husleng24/mu-harness/commit/6ba1253391d8e8aa59fd9284bef0bccd6e96647d)在内存和 SQLite 上得分相同。四道可答题中，`adaptive`、`keep`、`summary` 的答案和来源均为 4/4，`window` 为 1/4。所有策略都正确拒答了缺少依据的一题。
- [Harbor 与 Docker](https://github.com/husleng24/mu-harness/actions/runs/51058958983)的反馈检查符合预期，长任务 CTest 通过 4/4。断网容器中的 50 条结果与[本地记录](../benchmarks/decision/evidence/128/long.jsonl)逐字节相同，包括 21 个预算耗尽的位置。

此次复验未调用付费模型，也未覆盖 macOS。

## 下一步要回答的问题

在固定模型、权限和请求上限下，模型能否自主找出需要修改的文件，使用恰当范围的原文，在最后一次变更后复验并按要求交付？下一次实测优先按[已有准入条件](tool-delivery-research.md#第-126-节采用决定与下一次准入)看独立交付、整对通过、错误拒绝、超限和每次成功的成本。对失败位置，记录第一次偏离用户目标的决定。此前本地 4B 的 8 次试验都停在首次工具调用之前，不能据此选择工具策略。

针对[单 Bash 假设](coding-tools.md#只给模型一个-bash-够不够)，在独立工作区分开改变文字指引、工具清单和输出策略。除交付结果外，逐次核对是否保留用户改动、是否能找回原始证据，以及实际送审的参数量。第 129 节复用第 128 节的题目，放宽了获准脚本可以做的工作，两节成绩分开报告。第 132 节另用两套小型表格任务，固定其他变量仅精简声明；其相近任务机制、重复读取、日志正文缺口、固定编辑时点及 GNU 命令使用都限制外推。本批付费已结束，后续不能挪用剩余额度自动补样本。

## 早期调研

以下材料保留当时的版本和核验范围，便于追溯设计决定。现行行为以[设计文档](design.md)和[工具契约](tools.md)为准。

- [生产级记忆的初始假设](memory-research.md) · [记忆调研](agent-memory-survey.md) · [复核附录](agent-memory-evidence.md)
- [编码 Agent 的能力差距](agent-capability-gaps.md) · [工具设计调研](tool-design-research.md) · [历次模型与工具对照](../benchmarks/live/experiments.md)
