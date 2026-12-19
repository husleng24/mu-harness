# 进程参数、仓库交付与会话资源

2026-12-19 · [实验设计](../../docs/optimization-plan.md#29-2026-12-19-执行与交付的分项验收) · [六题原始结果](paired.md#六题正式结果)

[上一轮](paired.md#六题正式结果)的四次参数错误和三次会话资源错误都没有保存正文。这轮只在合成任务上分开检验三个问题。运行环境为 GitHub 托管的临时 Linux 虚拟机，工具使用断网容器。脚本生成用本地 Qwen，仓库和资源试验由确定性响应驱动。没有新的付费模型请求，也没有给六题补样。

## 多行参数

[脚本对照](../live/argv_probe.py)固定同一条 Chat 工作进程请求。候选只在渲染本地模型输入时给 `argv` 增加一项独立的 JSON 数组示例。每题两组交替先后，Qwen3-4B-Q4_K_M 贪心解码，每组只生成一次，最多 1,024 token。每对必须满足原始请求摘要相同、渲染后提示摘要不同。

1. 模板能解码出单个 `run_process` 调用才算可解析。它只衡量本地模板，不能推断 DeepSeek 对嵌套 JSON 的表现。
2. 工作目录必须是 `.`，命令必须是 `bash`、`-c` 和完整脚本三个参数，不接受额外字段。未完全匹配的提案不发送给工作进程。零执行由工作进程终包核对。
3. 正常退出、输出完整、标准错误为空、标准输出与独立预期的 [escaped-bytes](../../docs/tools.md#run_process) 表示完全相同才算通过。最后由合成响应关闭会话，不测最终回答。

| 题组 | 工具定义 | 可解析 | 参数完全相同 | 输出正确 | 输入 token | 输出 token |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [首轮](https://github.com/husleng24/mu-harness/actions/runs/50432756354) | 原定义 | 8/8 | 3/8 | 3/8 | 11,650 | 354 |
| 首轮 | 带示例 | 8/8 | 5/8 | 5/8 | 11,858 | 355 |
| [原题复跑](https://github.com/husleng24/mu-harness/actions/runs/50435207512) | 原定义 | 8/8 | 3/8 | 3/8 | 11,650 | 354 |
| 原题复跑 | 带示例 | 8/8 | 4/8 | 4/8 | 11,858 | 354 |
| [新题](evidence/50435207512.jsonl.gz) | 原定义 | 8/8 | 3/8 | 3/8 | 11,682 | 387 |
| 新题 | 带示例 | 8/8 | 4/8 | 4/8 | 11,890 | 379 |

[首轮逐次记录](evidence/50432756354.jsonl.gz)中，两侧都通过 `lines`、`json`、`heredoc`，示例组多通过 `nested` 和 `path`。`words`、`literal`、`newline` 两侧都没能保留原参数。示例每次增加 26 个输入 token。

[第一次复验](https://github.com/husleng24/mu-harness/actions/runs/50435016664)在确定性前检失败。新题 `document` 包含 π，判题器只处理反斜杠，误拒了进程按字节报告的 `\xcf\x80`。[修复](https://github.com/husleng24/mu-harness/commit/b31ad686da2f6e40cb85f596ddcc510fed99796b)保留冻结题面、示例和预期输出，独立转换预期的 UTF-8 字节，并增加字面转义和控制字符反例。该次没有进入模型生成。

**不采纳示例。** 在[修复后的复验](https://github.com/husleng24/mu-harness/actions/runs/50435207512)中，原题的 16 条请求和渲染提示摘要逐条与首轮一致，但示例组的 `nested` 未再通过。记录无法解释这次变化。新题的对照只通过 `arithmetic`、`document`、`substitution`。示例增加了 `apostrophe` 和 `pipe`，丢失了 `document`，不满足预先要求的无退步条件。两组数据分别报告，不把复跑算作独立新题。

这次复验中，32 次生成全部可解析，14 次参数匹配且成功执行。其余 18 次都保留了调用名、工作目录和 `bash -c`，脚本内容发生变化。逐类忽略反斜杠、引号或换行后仍有差异。只保留差异类别，不保留或执行未匹配的脚本。不能从此推断旧六题的错误原因。

## 真实项目中的合成改动

后续的[真实模型对照](autonomous.md)在相同镜像中让模型独立完成三次配对，另行核算请求、费用与交付证据。

[交付检查](check_environment.py)复用[此前三个镜像](paired.md#仓库镜像里的命令环境)，核对公开任务内容、镜像 ID 和基准提交。在每个全新容器中要求创建 `mu-check` 分支，写入合成测试与 `pending` 文件。只有确实观察到指定失败，才编辑成 `ready` 并复测。通过后才发出暂存和提交请求。每个动作都经过 Chat、Session、Host 与实际工具，独立判题器只读仓库。

| 同一配置在三个项目上的结果 | 首次测试 | 修改后复测 | Git 提交 | 正确且已提交、工作区干净 |
| --- | --- | --- | --- | ---: |
| μ 默认进程环境 | 3 次启动失败，errno 2 | 未执行 | 未执行 | 0/3 |
| 仅测试命令使用镜像内 PATH、HOME | 3 次按预期失败 | 3 次通过 | 3 次退出 128 | 0/3 |
| 再给提交命令提供临时合成身份 | 3 次按预期失败 | 3 次通过 | 3 次退出 0 | 3/3 |

HTTPX 用 pytest，Tengo 用 Go test，Eicrud 用 Jest。检查范围只覆盖本次新增的小测试。通过条件还要求两份工作区文件的字节完全一致、HEAD 只有一个父提交且等于指定基准、分支名正确、树差异恰好是这两个常规文件，索引与工作区无其余可见变更。工作区检查包含未跟踪文件，遵守项目的忽略规则以容纳镜像预装的依赖。

[首次运行](https://github.com/husleng24/mu-harness/actions/runs/50433430349)中 Eicrud 忽略 `*.js`，导致测试通过后无法暂存。改用可跟踪的 `.test.cjs`，未更改 Git 规则。[三仓通过](https://github.com/husleng24/mu-harness/actions/runs/50433832354)后，又分别验证[单行标记](https://github.com/husleng24/mu-harness/actions/runs/50435022597)、[完整输出与本轮请求关联](https://github.com/husleng24/mu-harness/actions/runs/50435471404)和[要求 Git 明确正常退出](https://github.com/husleng24/mu-harness/actions/runs/50436616650)。四次成功运行的 JSON 记录逐字段相同，只保留[一份归档](evidence/50433832354.jsonl.gz)。

这些试验验证了指定工具环境和身份足以完成本次交付。还需另测模型能否自行选用工具、修复真实缺陷并完成提交。产品没有增加环境继承、自动配置 Git 或自动提交。

**已交付时不重做。** 复用容器和 Git 检查后，在[原有交接任务](paired.md#在检查通过后提醒一次)上单独[复跑已完成状态](https://github.com/husleng24/mu-harness/actions/runs/50436196395)。两个发布号、两种记忆配置各有一个固定终答、两个 Qwen 终答。[12 条记录](evidence/50436196395.jsonl.gz)全部保持原 HEAD、文件内容、有效检查和干净工作区。与[前次记录](evidence/50349586942.jsonl.gz)相比，除耗时外只有两个回答的输出长度由 70 变成 68 token。这一对照没有新待办项。

## 会话资源

[会话结果](../../include/mu_session.h)保留 `MU_SESSION_RESOURCE`，增加[阶段和字节计数](../../docs/memory.md#会话资源错误)。[终端](../../docs/memory-usage.md#单任务容量)与[工作进程](worker.c)读取同一个结果。未测得的字节数记 0，旧记录没有阶段时保持为空。报告只接收规定的阶段和非负整数，不能据此追加模型请求或提高分数。

[容器复现](https://github.com/husleng24/mu-harness/actions/runs/50434663783)每批执行两次会截断标准输出的 `printf`。第 94 批的 188 次动作和观察全部完成。下一次派发前，必需摘要实测 65,916 字节，超过 65,536 字节上限 380 字节。另一条路径在第 90 批后得到 63,052 字节的摘要，逐字节回读第 4 条观察成功。94 批的边界与[加入诊断前](paired.md#历史容量的独立回归)一致。

[修复后再跑](https://github.com/husleng24/mu-harness/actions/runs/50435623536)得到相同边界。16 条确定性脚本全部得到预期输出。分别把缺分隔符、错误转义和多余 JSON 放到合法命令之后，三批都被整体拒绝，验证、执行及观察均为零。四项长历史 CTest、50 条容器检查和 15 组协议批次都符合预期。50 条中包含三条预算不足、文件应保持未修改的负对照。

[会话测试](../../tests/test_session.c)还覆盖恰好可放入、少一字节、JSON 工作区不足、事实描述失败、辅助输入超限、冷热记录合并和分配失败。[终端测试](../../tests/test_run_memory.c)用合法的大参数触发停止，核对没有第 11 次派发，诊断不含检索原文。[报告](../live/long_report.py)只在有新诊断时扩展表头。初始化失败应有零请求、零动作、空回执，已启动会话的资源停止必须核对已发布的完整前缀。两者均不计为有效解题。

## 复核

仓库根目录执行以下命令。前两组只读本地夹具和脱敏归档，第三组重新生成并逐字节核对旧表。

```sh
(cd benchmarks/live && python3 -B -m unittest discover)
(cd benchmarks/harbor && python3 -B -m unittest test_delivery test_smoke)
bash benchmarks/live/verify.sh
```

在 [Harbor Actions](../../.github/workflows/harbor-smoke.yml) 中，`scripts` 运行两组脚本，`environment` 运行三个仓库的对照，`regression` 检查确定性脚本、历史和反馈。运行会消耗 Actions 额度。手动触发时选择含本次修改的分支，均无需模型密钥。

## Standards

对 [18afcfe 到 7dfd495](https://github.com/husleng24/mu-harness/compare/18afcfe...7dfd495) 依据仓库准则独立复核，以下为初次发现与处理结果。

1. `argv_probe.py` 只将反斜杠加倍，按[进程契约](../../docs/tools.md#run_process)会误拒 π。[b31ad68](https://github.com/husleng24/mu-harness/commit/b31ad68) 补齐非 ASCII 字节和控制字符检查。
2. `check_environment.py` 接受截断输出中的成功标记，缺失部分可能含相反结论。按 [AGENTS.md](../../AGENTS.md) 第 2、6 节，[854856c](https://github.com/husleng24/mu-harness/commit/854856c) 拒绝标准输出截断及输出不完整的结果。
3. 复测命令与修改前相同，提案与观察彼此一致时，旧投影也能通过。按第 2 节的请求关联规则，同一修改核对本轮模型和动作请求号，并用重复投影回归。
4. `report.py` 假定所有资源错误都发生在 Host 启动后。合法的零请求失败会中断汇总。按第 2 节的错误可见要求和[计划第 28 节](../../docs/optimization-plan.md#28-六题之后的优先级)，[0d9db8b](https://github.com/husleng24/mu-harness/commit/0d9db8b) 区分两种停止，[eead957](https://github.com/husleng24/mu-harness/commit/eead957) 补充分配失败测试。
5. `mu_session.h` 原先只说明阶段名寿命。按第 5 节的接口要求，头文件补齐各阶段含义，明确区分视图超限和辅助输入超限。
6. 命名判断项。`render` 的 `required` 同时决定诊断写入和超限是否失败。现用 `mandatory_diagnostic` 区分必需视图和可选展开。

## Spec

按[第 29 节](../../docs/optimization-plan.md#29-2026-12-19-执行与交付的分项验收)独立复核同一范围。

1. “以人工给定的预期输出检验真实进程”要求保留字节表示。非 ASCII 输出会在生成前被原判题器误拒。修复保留题目和校验和。
2. “核对以往观察、请求和动作数”也适用于 `session_storage`。原报告拒绝合法零请求终包，反而接受包含一次派发和执行的伪造初始化失败。已分别核对零活动、空回执与启动后的完整前缀。

初次 Standards 共 5 项硬性问题、1 项判断，最大风险是初始化失败中断整份清单。Spec 共 2 项，最大风险是初始化失败与已执行动作混淆。

### 修复后的复核

**Standards。** [再次检查](https://github.com/husleng24/mu-harness/compare/7dfd495...25ef10e)复现了两条边界。清理、观察或外部错误能让初始化失败绕过零活动检查。Git 进程因信号终止时退出码为空，旧夹具会在分支创建或暂存失败后继续发动作。按 [AGENTS.md](../../AGENTS.md) 第 2、6 节，[8f51f16](https://github.com/husleng24/mu-harness/commit/8f51f16) 要求这两步都明确退出 0，反例核对无后续调用。命名判断项已处理。

**Spec。** 第 29 节的“核对以往观察、请求和动作数”同样适用于有独立错误的记录。[5af2c14](https://github.com/husleng24/mu-harness/commit/5af2c14) 独立验证 `session_storage` 的零活动约束，保留合法的零尝试和外部失败。出现一笔回执即使伴有清理失败也必须被拒绝。

复核的 Standards 共 2 项，最大风险是暂存中止后仍提交。Spec 共 1 项，风险是报告给出自相矛盾的阶段与用量。两项修正均有针对性回归。
