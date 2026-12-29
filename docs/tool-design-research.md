# mu-harness 工具设计调研

2026-12-22 补记　本文保留调研时的接口与判断。当前设计见[编码工具分工与实测](coding-tools.md)，调用方以[本地工具契约](tools.md)为准。

文中的命令输出对照 19/90 是首批结束时的进度。[补样后的汇总](../benchmarks/live/experiments.md#合并结果)覆盖 90 个有效位置。旧版 `run_process` 每路 2、16、64 KiB 分别通过 20/30、18/30、20/30。另见[第 129 节 Bash 对照](../benchmarks/decision/evidence/129/README.md)，其中短文本、长日志和历史回查由固定决策器分别测试，未新增付费试次。

2026-12-21 补记　[从一次交付反推工具设计](tool-delivery-research.md)记录后续的实测、未通过的假设和采用决定。下文保留原调研时点和建议。

2026-12-13，mu 基线 `1514051`。本文是调研和建议，现行契约见[设计第 9 节](design.md#92-本地工具集合)和[本地工具说明](tools.md)。下文区分上游默认配置、特定版本示例和仓库评测实际启用的配置。

**建议保留四工具编码基线，补齐没有执行权限时的仓库检索，优先测试命令反馈。** 工具粒度取决于一次操作前要批准什么、操作后需要什么证据，以及中途是否需要模型重新判断。工具总数由这些问题推导。

## 从一次任务推导边界

以“定位失败测试，修复后复测”为例。模型先查找相关路径和代码，再根据失败信息决定编辑位置，修改后根据实际结果决定能否复测。验收看独立检查能否通过。约束是操作获得授权、资源有界、取消有效、副作用可核对。在这些条件内，先看成功率，再比较每成功一次消耗的总费用、时间和人工确认次数，失败尝试也计入。

- **需要不同权限时拆开。** 查找某个函数可以仅允许读取工作区。执行测试会运行项目代码，即使工具名叫 `run_tests` 也要按实际行为授权。若查找只能通过任意命令完成，拒绝执行权限的用户就失去了检索能力。
- **需要不同保证时拆开。** 精确编辑要求旧文本唯一匹配，失败后要知道文件有没有改变。把检查、提交和结果核对封装在同一个操作内，调用者无需用多次命令自行协调。[mu 的修改结果](tools.md#文件提交及失败)能表达已替换但持久化未确认，模型据此可以避免重复应用。
- **中间需要判断时保留决策点。** 搜索可一次给出路径、位置和短片段，因为它们共同回答“接下来读哪里”。搜索命中多处时还需要判断改哪一处，不宜自动串成搜索并替换。工具内部可以做多步确定性工作。
- **只有程序名不同就复用执行器。** 若编译、测试和 Git 查询都只是运行指定程序并返回退出状态和输出，逐一包装会增加相似选项和维护成本。若宿主能提供受限的只读差异或独立可信的测试判定，再单独评估这样的入口。

单个通用 Shell 仍要求模型选择程序、组织参数、处理引用和解释文本。反过来，重叠的专用工具也会增加上下文与选择负担。[Anthropic 的工具设计实践](https://www.anthropic.com/research/writing-tools-for-agents)建议围绕实际任务评测、合并常用步骤、减少职责重叠。对 mu 的判断仍须由自身对照实验验证。

## Pi coding agent

[上游 CLI](https://docs.pi.dev/latest/cli) 默认启用 `read`、`bash`、`edit`、`write`，另有 `grep`、`find`、`ls` 可选。[v1.10.0 的工具构造器](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/core/tools/index.ts)还提供只读组合 `read,grep,find,ls`。只比较这两组内置工具，后者允许模型在没有通用命令执行权的情况下查找路径和内容。两组同为四个入口，能力相差很大。

Pi 针对不同任务保留不同的证据。[v1.10.0 的 read](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/core/tools/read.ts) 按行定位，文本超限时保留请求范围的开头，普通分段可按提示续读。[bash](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/core/tools/bash.ts) 保留输出末尾，超限时尝试将完整输出写入临时文件并报告路径或保存失败。[默认上限](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/core/tools/truncate.ts)为 2,000 行或 50 KiB，先达到者生效。

## Codex CLI

以 `rust-v0.177.3` 为例。[GPT-5.2-Codex 的提示词](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/gpt-5.2-codex_prompt.md)建议用 `rg` 和 `rg --files` 搜索，单文件编辑优先尝试 [`apply_patch`](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/handlers/apply_patch.rs)，生成文件或跨仓库批量替换可用程序完成。这是一种模型配置，不能外推到所有版本和模型。

[统一终端模式](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/handlers/shell_spec.rs)用 `exec_command` 启动进程，未结束时可用 `write_stdin` 按会话 ID 输入或轮询。两者分开对应新建进程和继续已有进程，重复启动可能重做先前的工作。[工具装配代码](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/spec_plan.rs)还区分直接声明与延迟发现。统计源码中所有工具名会高估模型当轮要选的工具数量。

## Claude Code

[官方工具参考](https://code.claude.com/docs/en/tools-reference#glob-tool-behavior)列有 `Read`、`Edit`、`Write`、`Bash` 以及委派、联网等能力。macOS、Linux、WSL 上默认通过 Bash 中的 `find` 和 `grep` 搜索，独立 `Glob`、`Grep` 默认省略。Windows 默认提供这两个工具。移除 Bash 或显式指定搜索工具等配置可让独立搜索入口出现。通过 Bash 搜索时，权限规则和钩子看到的是 Bash 调用。这里比较的是 Claude Code 产品的工具配置。

## OpenCode

[官方工具文档](https://opencode.ai/docs/tools/#patch)中，`read` 兼顾文件读取和非递归目录列表，`glob` 按路径匹配，`grep` 返回路径、行号和片段。支持补丁的 GPT 模型获得 `patch`，其他模型获得 `edit`、`write`。补丁涉及的每个路径都要检查编辑权限。这说明模型偏好的表达形式可以变化，宿主仍能按实际影响范围审查。

## mini-SWE-agent

[v2 默认使用原生工具调用](https://mini-swe-agent.com/latest/advanced/v2_migration/)，[模型接口](https://github.com/SWE-agent/mini-swe-agent/blob/main/src/minisweagent/models/utils/actions_toolcall.py)只暴露 `bash(command)`。[本地环境](https://github.com/SWE-agent/mini-swe-agent/blob/main/src/minisweagent/environments/local.py)每次启动新进程，跨调用不能依赖上一次的 `cd`。模型可组合系统程序完成读取、编辑和验证，也需要自行组织命令并判断结果。

[默认反馈模板](https://github.com/SWE-agent/mini-swe-agent/blob/main/src/minisweagent/config/default.yaml)回传退出状态，长输出保留首尾各 5,000 个字符，并提示缩小查询范围或重定向到文件。即使模型只有一个工具，宿主仍需设计有界且可继续调查的反馈。

## mu 的现有证据

[本地四工具](https://github.com/husleng24/mu-harness/blob/2d948c183605b31adee3a1b7b8d7ebaa3362ee9e/adapters/tools/local_tools.c#L25-L37)用 `read_file`、`write_file`、`edit_file`、`run_process` 表达范围读取、显式覆盖、唯一匹配替换和进程执行。后者可显式调用 Bash。[命令结果](https://github.com/husleng24/mu-harness/blob/2d948c183605b31adee3a1b7b8d7ebaa3362ee9e/docs/tools.md#run_process)分别保留标准输出和标准错误的前 2,048 字节，[测试](../tests/test_process.c#L181-L186)检查双流截断和捕获上限。若测试失败摘要位于长日志末尾，当前观察可能只含开头，截断标记无法补回摘要。

| 已做的比较 | 结果与判断边界 |
| --- | --- |
| [同模型横向评测](../benchmarks/README.md#4-真实同模型实验) | 10 题各 3 次，`deepseek-flash`，每次最多 20 个模型请求。Pi 1.10.0 通过 26/30，[显式指定四工具并禁用扩展和技能](../benchmarks/live/client.mjs#L112-L114)。[仓库自写的 Bash 循环](../benchmarks/live/client.mjs#L25-L60)通过 22/30，mu 通过 18/30。该循环与 mini-SWE-agent 是独立实现。三端的提示、工具反馈和历史构造也有差异，无法单独归因于工具数量。 |
| [mu 内部命令接口对照](../benchmarks/live/experiments.md#1-命令输入形式) | 保持四个入口，`run_process(argv,cwd)` 通过 21/30，`bash(command)` 通过 20/30。每次成功估算费用分别为 0.1308 元和 0.1348 元。这轮没有支持替换的证据。 |
| [mu 命令输出保留量对照](../benchmarks/live/experiments.md#2-命令输出保留量) | 上轮 `run_process` 组的 646 条工具观察中有 50 次截断。后续每流 2、16、64 KiB 对照只完整结束 19/90 次，10 次因服务中断，61 次未启动。无法据此选择容量，也未比较保留开头、末尾或首尾。 |

按客户端汇总[横向逐次数据](../benchmarks/live/trials.csv)的 `process_calls / calls`，Pi 为 348/383（90.9%），mu 为 507/589（86.1%），仓库最小循环为 412/412。这里统计[模型提出的调用](../benchmarks/live/runner.py#L119-L125)，[命令列](../benchmarks/live/report.py#L38-L44)合计 Bash 和 run_process。没有记录命令正文，不能从这些比例推算检索、编辑或测试各占多少，也不能推算实际批准次数。

[评测专用策略](../benchmarks/harbor/worker.c#L31-L41)在容器内自动允许列出的工具，[交互入口](tools.md#cli-权限)逐次确认写入和执行。即使新增只读搜索对这批题的通过率没有帮助，它仍可能减少交互审阅时的授权负担。这个收益需要单独测量。

## mu 建议与验证顺序

### 1. 让模型看到本次可申请的能力

[任务装配](../app/coding/task.c#L189-L190)当前在写入或执行任一开关打开时声明整套四工具，两者都关闭时只声明 `read_file`。例如只开启写入时模型仍可提出 `run_process`，随后被[文本 CLI](../app/cli/approval.c#L40-L47)或 [TUI](../app/tui/worker.c#L99-L101)拒绝。这符合现行契约。建议以后在任务装配时筛掉配置明确禁用的类型，保留需要询问的类型。[Host](../host/host.c#L454-L476)继续逐次校验和授权。即使隐藏了文件修改工具，获准的进程仍可能写文件，不能对外承诺只读。

沿用[现有静态工具集合](design.md#92-本地工具集合)，无需为这几种组合修改 `mukernel` 或引入动态注册。离线检查四种写入／执行开关组合的首轮声明，再模拟模型主动请求未声明操作、拒绝、取消和批准，核对实际执行次数。

### 2. 将只读审阅与完整编码分开验证

| 场景 | 建议暴露的入口 | 验收依据 |
| --- | --- | --- |
| 已给具体文件的只读任务 | 现有 `read_file` | 按范围读到指定证据，不扩大访问范围 |
| 未给路径的只读仓库审阅 | `read_file`，先加 `find_paths`，再评估 `search_text` | 不申请通用命令执行权，能定位定义及引用并给出可核对位置 |
| 可申请写入和执行的编码任务 | 保留现有四工具作对照，分别测试加检索的收益 | 独立验收结果、每成功费用、重复查询和实际人工确认次数 |

`find_paths` 按相对目录和模式返回有界路径列表，单层匹配覆盖列目录。`search_text` 按内容命中，返回路径、行号、短片段和可直接用于 [`read_file`](https://github.com/husleng24/mu-harness/blob/2d948c183605b31adee3a1b7b8d7ebaa3362ee9e/adapters/tools/read_file.h#L11-L29) 的 UTF-8 有效字节范围。必须区分零命中、部分扫描、结果截断和读取失败。明确扫描预算与取消行为，沿用工作区和链接限制，不能简单把模型生成的命令标成只读。路径未知的测试要包含重名文件、非 ASCII 内容、不可读文件和超出扫描预算的目录。

这些是新能力提案。现行设计将搜索交给已有程序。实施前要明确允许枚举和发送哪些路径及内容，保持原只读构造器的契约。除两处入口的授权策略外，[CLI 日志装配](../app/cli/run.c#L129-L136)和[存储接口](../include/mu_store.h#L27-L40)当前只信任一个只读名称。若直接注册新工具，[SQLite](../adapters/store/sqlite.c#L229-L236)会按可能产生副作用的动作处理，遇到未决副作用时也会阻止检索。应由可信装配提供一致的只读分类，验证未决状态下检索仍可用且修改仍被阻止。

### 3. 单独验证命令反馈和编辑形式

**命令反馈优先。** [命令对照逐次数据](../benchmarks/live/command.csv)中，`run_process` 组有 18/30 次任务出现过截断，其中 11 次仍通过。截断值得调查，不能据此认定它造成了失败。先固定每流 2,048 字节，对比只留开头与保留首尾，明确标记省略位置，保持退出状态、取消和超时可见。用错误分别出现在开头、中间和末尾的长日志检查证据是否保留，再固定模型、题目和预算比较独立通过率、重跑次数和每成功费用。不要同时增大输出、换 Shell、增加工具。

**编辑形式按模型验证。** 若有反复精确匹配失败或多处编辑消耗过多请求的证据，再为特定模型将 `apply_patch` 与 `edit_file + write_file` 做替换对照。先对齐允许的操作范围，逐路径授权，报告每个文件的实际提交结果。移动、删除、跨文件部分成功都需要独立定义，不能因为换了参数格式就默认获得新权限。暂不为每个 Git 子命令、编译器或测试框架增加同义入口。
