# μ 的代码与研究进度

2027-01-02 · [从看见证据到交付可核验的修改](acceptance/fusion/README.md)

**主线选择**　普通单任务保留 Decision 默认值，Capacity 保留固定后缀，Flash 可显式启用 [Native](native-chat.md)。操作失败的回执、恢复时的文件版本和[独立副本验收](isolated.md)各自回答不同问题。两条研究线的历史结果和本次离线复验分开记录。

## 日常任务对照

2026-12-31 · [日常任务同题对照](acceptance/daily/report.md) · [独立验收与评审](acceptance/daily/README.md)

**当前判断**　首轮默认 μ 和复验候选各 0/3 交付，均未留下补丁。六个真实仓库问题中，按独立验收通过且客户端正常退出统计，Pi 为 6/6，mini-SWE-agent 为 4/6。使用者直接接受和 Mac 日常委托尚未验证。

**[重读诊断](acceptance/daily/diagnosis.md)**　两条真实轨迹上，重建前、当轮和后一轮同时看到两处目标代码的次数分别为 15/16、2/16、15/16。推迟重建的条件下，B3 有一次正常交付，A1 在第 12 次发送前超容量。单独增加公开进度或匹配行也未解决 A1。诊断使用已测题，不回填正式成绩。

**[按容量选择重建时机](memory-usage.md#按请求容量重建)**　单任务 Chat 已支持显式 `--memory capacity`，默认仍为 Decision。六道冻结题的离线探针均在第四次请求中保留了目标行和第一轮公开说明。12 种长历史输入全部找回目标证据，累计请求字节数为默认模式的 2.44 倍。[边界和复现](acceptance/daily/diagnosis.md#容量策略的离线复核)只验证了机制，真实模型交付率尚待复验。

## R77 及后续修复

2026-12-30 · [R77 工作区连续性与编辑冲突](acceptance/r77/report.md)

**当前进度**　普通单任务使用 Store 时，若原生编辑在替换前因匹配冲突失败，且适配器能确认清理完成，模型可以看到原错误并重新申请修改。8 种离线冲突场景均能继续，两种权限错误仍会阻断后续写入。受信检查执行方还可选择为只读副本建立 Git 视图，分别展示用户原有改动和任务期间的改动。

**真实交付仍待验证**　纯文件基线收到相关源码后过了 6 轮才首次申请编辑。该编辑未应用，下一次写入缺少已提交的执行回执，按停止条件结束。隔离 Git 组未启动，冲突修正也在实测结束后才完成。后续已[修复 R68 对已结清编辑冲突的采集与回放](r68-trace.md)。离线可识别成功修正，尚无真实模型自行修正并交付的证据。

## 第 129 节的历史结论

2026-12-22 · [第 126 节冻结基线](https://github.com/husleng24/mu-harness/commit/9a3d5ee6dea465d6e7ce094bb6456daf0c8a95bc) · [第 128 节工具实现](https://github.com/husleng24/mu-harness/commit/5f1e9759f321c47b392af4b001701036290170eb)

在 6 个合成工作区，保留五个工具、把批量读取和计算交给 Bash，固定决策器的请求从 140 次降到 30 次。再用脚本核对旧值并写入，降到 26 次。此时只声明 Bash，仍需 26 次请求，累计请求字节减少 23.0%。[第 129 节对照](../benchmarks/decision/evidence/129/README.md)支持在获准执行时优先提示就地计算。只读操作、修改冲突和历史回查仍有独立需求。真实模型能否自主选对命令并提高交付率，尚待验证。

## 从哪里看当前实现

| 想核对的问题 | 入口 |
|---|---|
| 当前工具如何分工、何时需要审批 | [工具契约](tools.md) · [选择依据与成本](coding-tools.md) · [C 装配入口](../adapters/actions/local_tools.h) |
| 如何使用历史、哪些观察能作为依据 | [记忆与任务交接](memory-usage.md) · [记忆契约](memory.md) · [工具依据实验](tool-delivery-research.md) |
| 如何判定修改、复验、留审或提交 | [交付实验](../benchmarks/decision/delivery.md) · [依据验收](../benchmarks/decision/evidence.md) · [工作区判题](../benchmarks/decision/coding_trials.py) |
| 怎样复测和查找失败条件 | [构建与测试](build.md) · [离线复测](../benchmarks/decision/README.md#编码工具对照) · [冻结数据与重放](../benchmarks/decision/evidence/128/README.md) · [实施记录](implementation-plan.md) |
| 只用 Bash 能完成哪些工作，输出应该多长 | [操作需求](../benchmarks/decision/evidence/129/requirements.md) · [文字指引草案](../benchmarks/decision/evidence/129/guide.md) · [实验报告](../benchmarks/decision/evidence/129/README.md) · [六份数据与复现方法](../benchmarks/decision/evidence/129/reproduce.md) |

## 哪些判断有证据

各行采用不同的任务、决策器和验收条件，分母不能混用。模型实验的工具版本均早于第 128 节正式入口。

| 研究问题 | 条件和实测 | 对设计的影响 |
|---|---|---|
| 更换历史策略能否解决真实长任务 | [DeepSeek Flash / high](../benchmarks/harbor/deepseek-long.md) 在 HTTPX、Tengo 和 Eicrud 上，Decision 与 Checkpoint 各完成 0/3 | 保留容量、外部判题和首次中断位置的证据。没有据此判定某种记忆策略胜出。 |
| 明确声明输入版本能否改善交付 | [Flash / low](tool-delivery-research.md#flash-低思考档能做对什么) 的单步判断在开发和留出各为 18/18。工作区两组需改任务均改对 8/8，要求的提交从 4/4 降至 3/4 | 采用宿主复核覆盖对象。没有强制模型声明版本。 |
| 预先公开命令范围有何收益 | [同题 8 对](tool-delivery-research.md#提前看到命令许可会改变什么)中，拒绝从 16 次降至 0 次，严格通过从 2/8 升至 8/8，实际正确提交从 7/8 升至 8/8 | 命令说明是合成评测中的受控变量。实际权限和逐次批准仍由宿主决定。 |
| 分页和编辑粒度分别影响什么 | [第 128 节](coding-tools.md#2026-12-22-配对结果)固定编辑策略，放宽页长让请求从 216 降至 140。固定页长，一次提交两处修改让批准从 88 降至 48 | 正式入口采用按内容分页、同文件成组编辑及 Bash。旧版连续替换同样只需 48 次批准，差异另用中途修改验收。 |
| 正确文件能否代表任务完成 | [50 个本地长任务控制位置](../benchmarks/decision/evidence/128/long.jsonl)中，47 个文件相符，42 个经过复验，29 个在预算内完成 | 单独记录文件、检查和结束，保留 18 个文件已对但未完成的位置。这是压力测试，不能视作公开基准分数。 |
| 文本命中能否作为历史依据 | [合成历史导出](../benchmarks/decision/evidence/129/data/needs.jsonl)中，关键词命中 5 行，核对状态和原件后只有 2 条有效观察。可写副本被改动后 `cat` 依然成功 | 普通笔记可以复用文本工具。历史回查还需原始记录、执行状态和版本，检索命中只能用来定位。 |
| 统一加长 Bash 输出有何代价 | [容量对照](../benchmarks/decision/evidence/129/data/capacity.jsonl)中，9,018 字节普通文本从 5 次读完降到 1 次。每轮两条长日志时，固定 12 KiB 的累计请求从 257,088 增到 1,035,338 字节，固定 16 KiB 超限 | 优先验证完整短文本和可回查的长日志。12 KiB 是试验候选，当前默认仍为每路 2 KiB。 |

## 合并前复验

2026-12-22 在[归档提交 3353c8f](https://github.com/husleng24/mu-harness/commit/3353c8fa0aa1515b3a728b8d4264411456741f0f)上复验。重复执行只核对结果，不增加样本量。

- 从远端重新克隆后，按[重放说明](../benchmarks/decision/evidence/128/README.md)分别构建两个提交。48 条常规记录和 32 条中途变化记录均与归档逐字节相同。
- [Linux 六个配置](https://github.com/husleng24/mu-harness/actions/runs/51058952346)全部通过。GCC Debug、GCC Release、GCC ASan/UBSan、Clang Debug 各 112/112，关闭存储 84/84，关闭工作台 75/75。六份 CTest 报告均无跳过项。
- [库存记忆对照](https://github.com/husleng24/mu-harness/actions/runs/51058952346/job/157649958883)只有五道不同的问题。当前版与[重构前版本](https://github.com/husleng24/mu-harness/commit/6ba1253391d8e8aa59fd9284bef0bccd6e96647d)在内存和 SQLite 上得分相同。四道可答题中，`adaptive`、`keep`、`summary` 的答案和来源均为 4/4，`window` 为 1/4。所有策略都正确拒答了缺少依据的一题。
- [Harbor 与 Docker](https://github.com/husleng24/mu-harness/actions/runs/51058958983)的反馈检查符合预期，长任务 CTest 通过 4/4。断网容器中的 50 条结果与[本地记录](../benchmarks/decision/evidence/128/long.jsonl)逐字节相同，包括 21 个预算耗尽的位置。

此次复验未调用付费模型，也未覆盖 macOS。

## 第 129 节后提出的问题

在固定模型、权限和请求上限下，模型能否自主找出需要修改的文件，使用恰当范围的原文，在最后一次变更后复验并按要求交付？下一次实测优先按[已有准入条件](tool-delivery-research.md#第-126-节采用决定与下一次准入)看独立交付、整对通过、错误拒绝、超限和每次成功的成本。对失败位置，记录第一次偏离用户目标的决定。此前本地 4B 的 8 次试验都停在首次工具调用之前，不能据此选择工具策略。

针对[单 Bash 假设](coding-tools.md#只给模型一个-bash-够不够)，在独立工作区分开改变文字指引、工具清单和输出策略。除交付结果外，逐次核对是否保留用户改动、是否能找回原始证据，以及实际送审的参数量。第 129 节复用第 128 节的题目，放宽了获准脚本可以做的工作，两节成绩分开报告。

## 早期调研

以下材料保留当时的版本和核验范围，便于追溯设计决定。现行行为以[设计文档](design.md)和[工具契约](tools.md)为准。

- [生产级记忆的初始假设](memory-research.md) · [记忆调研](agent-memory-survey.md) · [复核附录](agent-memory-evidence.md)
- [编码 Agent 的能力差距](agent-capability-gaps.md) · [工具设计调研](tool-design-research.md) · [历次模型与工具对照](../benchmarks/live/experiments.md)
