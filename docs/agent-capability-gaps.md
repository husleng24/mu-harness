# μ 与主流编码 Agent 的核心差距

2026-12-17 · [mu-harness 主线 90031a2](https://github.com/husleng24/mu-harness/commit/90031a2f0041e6004fac3e79a81fc070cb6af102) · 从接手任务到审查交付

**下一轮优先让用户在任务中断后看清改了什么、哪些检查仍有效、该从哪里继续。** μ 已能在授权后搜索、编辑、执行和接收结果。遇到跨文件修复，开发者仍要汇总差异，判断旧测试是否失效，并为下一轮整理上下文。

以“修复一个跨两个目录的缺陷，启动服务验证，然后交给同事审查”为例。μ 可以定位和改文件，可以逐次授权运行 Git 与测试。如果运行到一半耗尽额度，开启会话保存后可以重新载入公开记录。接手者仍需查明已有改动归属、重新获取长日志、判断服务能否继续使用、确认最后一版是否复测。以下按这个过程比较。

## 1. 四个参照各自解决什么

| 产品与参考版本 | 值得对照的实际行为 | μ 最值得补的能力 |
| --- | --- | --- |
| [Pi 1.10.0](https://github.com/earendil-works/pi/releases/tag/v1.10.0) | [会话树、分叉与自动压缩](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/sessions.md)，[扩展与事件拦截](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/extensions.md)，[MCP](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/mcp.md) 和 [JSONL RPC](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/rpc.md) | Pi 和 μ 都以精简为目标。μ 可以补上会话分支，让用户无需修改 C 源码就能接入工具和客户端。 |
| [Codex CLI 0.178.0](https://github.com/openai/codex/releases/tag/rust-v0.178.0) 及 Codex 应用 | [CLI 的计划、压缩、分叉、后台终端、差异和审查](https://learn.chatgpt.com/docs/developer-commands?surface=cli)，[执行隔离](https://learn.chatgpt.com/docs/sandboxing)、[子 Agent](https://learn.chatgpt.com/docs/agent-configuration/subagents) 和[应用中的工作树](https://learn.chatgpt.com/docs/environments/git-worktrees) | 把一次改动从计划带到可检查的结果，允许在明确权限内持续执行，必要时隔离并行工作。 |
| [T3 Code 0.1.16](https://github.com/pingdotgg/t3code/releases/tag/v0.1.16) | [多项目、线程、工作树和 PR](https://t3.codes/docs)，[按回合、工作区或分支看差异并逐行反馈](https://t3.codes/docs/diffs)，[跨 Agent 委派](https://t3.codes/docs/subagents) | T3 管理已安装的 Agent。μ 可先实现 [ACP 接口](https://t3.codes/docs/providers-acp)，借用现有工作台验证需求。 |
| [Claude Code 2.1.351](https://github.com/anthropics/claude-code/releases/tag/v2.1.351) | [计划和权限模式](https://code.claude.com/docs/en/permission-modes)、[检查点](https://code.claude.com/docs/en/checkpointing)、[分目录规则与自动记忆](https://code.claude.com/docs/en/memory)、[Skills、Hooks、MCP 与代码智能](https://code.claude.com/docs/en/features-overview)、[子 Agent](https://code.claude.com/docs/en/sub-agents) | 让项目约定在合适的目录生效，让重复流程可复用，并提供有边界的撤销和委派。 |

版本取调研时官方发布页，功能按对应文档的产品入口核对。滚动文档中的选项可能受平台、配置、插件或账户限制。这里的 Claude 指 Claude Code。Pi 的[官方说明](https://pi.dev/)将计划模式与子 Agent 列为扩展能力，其 MCP 支持已内置。T3 的隔离和授权也取决于下层 Agent。μ 能直接接入 Codex 和 Anthropic 的模型服务，实际使用的工具、权限和会话由 [μ 自己的 Host 与适配器](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/providers.md#L7-L27)决定。

## 2. 当前主线在哪些环节需要人接手

| 开发者要做的事 | μ 已具备 | 仍要手工完成的部分 |
| --- | --- | --- |
| 理解仓库并制定计划 | [根目录 AGENTS.md](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/cli.md#L51-L59)、路径与文本搜索、分段读文件、[图片输入](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/workbench.md#L86-L92)。可以要求模型先讲方案，也能关掉写入和执行。 | 工作区内更深层的规则不会自动发现，工作台搜索默认关闭。缺少可审查、可更新、与执行权限联动的计划。查符号引用、诊断和网页资料要另接工具。可参考 [Codex 的规则发现](https://learn.chatgpt.com/docs/agent-configuration/agents-md)、[网页搜索](https://learn.chatgpt.com/docs/web-search) 与 [Claude 的可选语言服务](https://code.claude.com/docs/en/how-claude-code-works)。 |
| 跨文件改动与评审 | [创建、整文件写入、单处唯一精确替换](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/tools.md#L131-L167)，单次变更预览每侧最多 2,048 字节。[活动清单](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/cli.md#L45-L49)记录操作及部分结果。 | 需自己用 Git 等工具区分开工前的改动和本任务的改动，拼出多文件差异，核对未跟踪文件，做逐行审查和撤销。Claude 的[回退范围](https://code.claude.com/docs/en/checkpointing)也有限，仅由 Bash 改动的文件无法靠它恢复。 |
| 运行测试或服务并追查失败 | [受管进程](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/tools.md#L169-L196)具备超时、取消、进程组清理和截断标记。另有用户主动发起的 [Shell 命令](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/workbench.md#L98-L103)。 | 模型命令不接收交互输入，标准输出和错误各保留前 2,048 字节。大日志的失败尾部可能丢失。缺少后台任务句柄、按需取日志、等待就绪、跨回合交互和停止服务。对照 [Codex 后台终端](https://learn.chatgpt.com/docs/developer-commands?surface=cli) 与 [Claude 后台命令](https://code.claude.com/docs/en/tools-reference)。 |
| 在可控范围内连续执行 | [Host 逐次鉴权](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/include/mu_host.h#L81-L144)，写入与命令分别确认，非交互运行拒绝二者。 | 需要可审计的作用域授权，以及能约束文件与网络的执行环境。限定工作目录和过滤环境变量无法提供这种隔离。可参考 [Codex](https://learn.chatgpt.com/docs/sandboxing) 和 [Claude Bash 沙箱](https://code.claude.com/docs/en/sandboxing) 的适用边界。 |
| 多轮、长任务与失败恢复 | 单任务 [Decision 默认保留最近两组原文](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/memory-usage.md#L7-L23)并支持[证据回读](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/tools.md#L84-L87)。工作台有 [追问、补充指令、队列](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/workbench.md#L105-L136)和可选的 [SQLite 历史接续与未决操作核对](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/session-management.md#L39-L86)。 | 工作台默认整场 4 次请求、每 Run 8 步，均可调。追问共享额度。失败、取消、拒绝后原实例停止，接续要用公开历史开新实例。与 [Pi](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/settings.md) 对比，缺少会话分叉、自动压缩和针对短暂服务故障的可配置重试。 |
| 判断最后一版是否验证过 | [复测查询接口](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/include/mu_decision.h#L83-L131)能在宿主知道准确检查项、完整输入和变更时点时判断末次复测。[本地适配器](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/app/decision_local.c#L157-L198)记录进程退出、输出和写入事实。 | 一般命令没有完整的依赖声明。当前 CLI 无法仅凭一次退出 0，保证交付的代码、配置和依赖都经过了对应检查。缺少对用户可见的“通过、失败、未复测、无法确认”清单。 |
| 复用项目知识、接 IDE 与自动化 | 七种可选模型服务、[静态工具表](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/adapters/tools/local_tools.c#L10-L32)、[C 宿主分步推进](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/include/mu_host.h#L373-L431)、[显式复用一条笔记](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/memory-usage.md#L112-L128)。 | 缺少按需加载的技能、通用 MCP 客户端、可配置的事件钩子、可跨语言消费的实时事件与审批通道。对照 [Pi RPC](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/rpc.md)、[Codex App Server](https://developers.openai.com/codex/app-server) 和 [Claude Agent SDK](https://code.claude.com/docs/en/headless)。 |
| 分工与交付 | 同一工作台可以[排队最多 4 条追问](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/workbench.md#L121-L136)，可授权执行 Git 命令。用户可以另开工作区和进程。 | 队列串行消费。项目、工作树、独立上下文和预算、并行委派、取消传播、合并冲突、PR 检查和评审反馈都需要人来协调。可优先对接 [T3 的本地 ACP 命令](https://t3.codes/docs/providers-acp)。 |

## 3. 实测能说明多少

### 历史编码任务

[2026-12-15 独立复验](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/benchmarks/live/experiments.md#L518-L531)给每个客户端 10 道 Terminal-Bench 2.0 任务，每题三次。相同 DeepSeek Flash/max，每次上限 20 次请求。按[原始评分表](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/benchmarks/live/parity.csv)中的 `mu-read-control`、`pi`、`codex` 重算，保留失败和异常停止。“未正常终答”按 `stop != complete` 计数。两份实验提示词候选另计。

| 当时客户端 | 外部评分通过 | 三次全过的题 | 成功试次的请求中位数 | 通过但未正常终答 |
| --- | ---: | ---: | ---: | ---: |
| μ | 14/30 | 2/10 | 12 | 5/14 |
| Pi 1.10.0 | 16/30 | 5/10 | 7 | 3/16 |
| Codex CLI 0.177.4 | 11/30 | 3/10 | 10 | 2/11 |

- **稳定性差异集中在少数题。** COBOL 迁移、排版与压缩三题，μ 合计 4/9，Pi 9/9。解释器与 SQL 两题，μ 4/6，Pi 1/6。另有三题三者都未通过。下轮应对前一组复盘，同时保留后一组作回归，避免只调一题。
- **预算值得专门验证。** μ 的 14 次成功轨迹用了 5 至 20 次请求，均超过[当前工作台默认的 4 次](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/workbench.md#L62-L67)。请求次数包含终答，不能据此断言前四次请求一定没完成任务。工作台与评测客户端的提示、工具和上下文也不同。应测量遇到限额时能否接续、续跑增加多少费用，保留用户对额度的决定权。
- **停止状态和交付结果要分开记。** μ 有 4 次停在预算边界、1 次停因记为 `model`，但外部评分通过。16 次未通过中有 11 次停在预算边界。单看停因无法确定加额度能挽回几次。[之后的 COBOL 小样本](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/benchmarks/live/reminder.csv)中，余量提示组和对照组各通过 1/3。

这组 μ 早于本次合并。Codex CLI 当时为 0.177.4，走 Responses，μ 和 Pi 走 Chat。各组成功的题目不同，请求中位数不宜直接用来做效率排名。没有 Claude Code 或 T3 Code 的同批成绩，也没有测各厂商的原生旗舰模型组合。

### 当前主线的证据能力

[最近一轮受控实验](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/optimization-plan.md#L495-L553)提供了真实任务里很难自动获得的前提，宿主知道检查项、完整输入和变化时间。询问“最后一次修改之后有没有复测”时，复用相同版本旧结果的策略答对 51/72，产生 12 次错误通过。改为检查修改后的最后一次尝试，答对 72/72，错误通过为 0。[原始数据](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/assets/recheck-20261217.json)另列了会话外修改和依赖变化。这 72 题采用三分类判分，未复测与无法确认均归未知，另核对未复测标记。

这个结果衡量复测判断。要把它用于真实任务，先确定检查覆盖哪些文件、配置和依赖。只比较 Git 提交号会遗漏未提交变更。即便两次哈希相同，也无法排除期间改过又还原。无法证明覆盖时应保留“无法确认”，并展示可核对的命令、输出和时间。

## 4. 建议的实现顺序

**第一步只做一份可复核的任务报告。** 复用已有活动记录和会话日志，在应用层并排展示开工时已存在的改动、本轮观察到的写入、交付时的累计差异、最后一个检查结果及其适用范围。结束、取消、额度耗尽时都能查看。保留已有的授权和未决操作核对。第一版只读，不自动撤销、重试或追加额度。

| 优先级 | 随后的最小能力 | 验收条件 |
| --- | --- | --- |
| P0 | 选一个有明确输入清单的真实构建任务，接入复测判断。允许用户预览剩余工作、授权追加一段预算并继续。 | 修改后未测、复测失败、依赖变化、工作区外部改写都不能误报通过。用户已有未提交改动完整保留。续跑不重复已执行的写操作，不重放未决命令。 |
| P0 | 让长测试可观察。为输出保留有上限的尾部或可按段读取的日志。随后支持显式受管的后台任务。 | 失败原因在第 2,049 字节以后仍可按需查看。中断和限额到达后能查明进程状态、停止任务，并知道哪些输出已丢失。 |
| P1 | 建立受限制的执行环境和范围授权，再考虑无人值守的修改。把只读计划、确认执行和交付审查串起来。 | 计划阶段无写入。拒绝和撤权后没有新增操作。超范围的文件或网络访问受实际执行环境约束，隔离不可用时状态明确。 |
| P1 | 支持目录规则、按需技能、MCP 工具和外部客户端。若目标是进 T3，先实现最小可用的 ACP 接口。 | 客户端能发任务、收进度、答审批、取消和看到终态。使用现有 Host 授权与预算，工具结果和请求编号可追溯。 |
| P2 | 为需要并行的任务增加独立工作树、会话分支、只读子任务和结果汇总。 | 并行与串行使用相同总预算比较。子任务不扩大权限，取消能传递，冲突不会静默覆盖。只有实测收益足够才推广并行写入。 |

以主力编码工具为目标，先降低中断和交付时的人工核对成本。若目标是嵌入其他产品，优先提供外部客户端协议。**MCP 解决 μ 如何调用外部工具，ACP 解决客户端如何驱动 μ。** 两者都放在适配层。沿用[内核职责](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/design.md#L209-L229)和[扩展边界](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/docs/design.md#L419-L445)，Git、权限、进程和会话策略留在宿主侧。

## 5. 核验范围

- 以主线提交的独立源码快照做 Linux Release 构建，打开 TUI、Store 以及七种模型服务。执行 `ctest --test-dir build -j2 --no-tests=error --output-on-failure`，74/74 通过。在 `benchmarks/live` 执行 `python3 -B -m unittest discover`，83/83 通过。仓库根目录执行 `bash benchmarks/live/verify.sh`，历史表与中断清单复算一致。
- 在断网、无凭证、非演示模式的伪终端核对 `/status` 和 `/limits`。默认 4 次请求、每 Run 8 步，空会话可调为 20 次请求、64 步。`/plan`、`/diff`、`/review`、`/compact`、`/tree`、`/fork`、`/undo`、`/agents`、`/mcp`、`/skills`、`/sandbox` 均返回未知命令。再核对[命令分派](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/app/tui/tui.c#L690-L788)、[会话测试](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/tests/tui_session.py#L63-L144)、[队列测试](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/tests/tui_followup.py#L25-L73)和[工具实现](https://github.com/husleng24/mu-harness/blob/90031a2f0041e6004fac3e79a81fc070cb6af102/adapters/tools/local_tools.c#L10-L32)，区分内置工作流和可手工完成的动作。
- 外部能力取官方文档和发布页。没有新增付费请求、外部客户端实操排名或 macOS 实机测试。历史评测、受控判断和本次离线回归分别回答不同的问题。
