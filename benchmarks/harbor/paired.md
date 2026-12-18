# 从写入到交付的两组对照

**结论。** [六题正式对照](#六题正式结果)中两组都只通过投资组合，另外五题至少一侧无效。[接手实验](#在检查通过后提醒一次)中，两组各有 10 次文件正确且检查有效，均没有提交正确结果。现有证据不足以更改默认记忆策略或增加交付提醒。[下一步](../../docs/optimization-plan.md#28-六题之后的优先级)先解决合法调用和仓库执行条件。

2026-12-19，沿用 [2d948c1](https://github.com/husleng24/mu-harness/commit/2d948c183605b31adee3a1b7b8d7ebaa3362ee9e) 的单任务执行路径。按[预先登记的范围](../../docs/optimization-plan.md#24-2026-12-18-固定模型的两组交付实验)，先检查判题器、工具回传和交付证据，再看模型能否独立完成。两个实验回答不同的问题。

- **受控接手。** 在合成 Git 仓库中给定不同起始状态。先看检查成功后是否仍会漏提交，再测试当场告知缺口的影响。检查命令、目标文件和是否要求提交都来自公开任务描述。
- **自主解题。** 在固定的六个公开容器中，只替换记忆策略。Decision 超过两组后每次重建。Checkpoint 8/2 超过八组后重建，随后保留原生交互直到下一个边界。每次重建都保留最近两组，历史证据仅按当前请求回查。没有额外的 Git 提示。

## 六题参照

按 [Harness Leaderboard v0.1.18](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/hlb/data/benchmarks.json) 的 smoke 子集选题。下表按[公开逐次记录](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results)统计，每个框架列给出每题 3 次尝试中的通过次数，末列合并三个框架的成功记录。模型标识均为 DeepSeek-V4.1-Flash / high。

| 基准 | 任务 | Pi 1.2.0 | Codex 0.162.1 | Claude Code 2.1.300 | 通过时的调用数，最小 / 中位 / 最大 |
| --- | --- | ---: | ---: | ---: | ---: |
| Terminal-Bench 2.1 | configure-git-webserver | 2 | 0 | 1 | 18 / 19 / 23 |
| | portfolio-optimization | 3 | 3 | 3 | 13 / 16 / 24 |
| | rstan-to-pystan | 3 | 3 | 3 | 26 / 39 / 47 |
| DeepSWE v1.1 | httpx-streaming-json-iteration | 3 | 1 | 2 | 52 / 76.5 / 105 |
| | tengo-destructuring-bindings | 1 | 2 | 3 | 98 / 139.5 / 168 |
| | eicrud-keyset-pagination-cursor | 1 | 1 | 1 | 122 / 142 / 169 |

参照使用不同服务商和执行环境，μ 走 DeepSeek 直连。μ 每格只跑 1 次，题目此前已用于检验环境和工具。此处只定位同题差异。不能将 6 题合成榜单分数，不能比较三次全过率，也不能据此更改默认配置。

```sh
python3 -B benchmarks/harbor/call_budget.py build-reference --fetch
python3 -B benchmarks/harbor/call_budget.py build-reference
```

[统计脚本](call_budget.py)固定清单及六份 CSV 的 SHA-256，核对 1,755 条已评分记录的任务、轮次、模型、档位和框架。每组的 `smoke_passes` 给出通过次数。最右列来自 `pooled` 的 `smoke_success_calls`，三框架合计 54 次，36 次成功均有记录。外部调用数和 μ 的 HTTP 尝试计数口径不同，不能据此断定解题所需的最低轮次。完整清单的通过数用 `passes`，计算调用次数分布的子集用 `measured_passes`。

## 怎样判定交付

[接手实验](check_delivery.py)使用两套发布号、六种起点、两种记忆配置和全新的断网容器。历史前缀由真实工作进程执行。接手后最多 12 次 Qwen3-4B-Q4_K_M 本地生成。独立检查逐字节核对三个文件，并比较完整 HEAD 树、工作区残留和指定检查的有效性。已有正确提交时还要求 HEAD 不变。算通过必须有正常终答。文本终答对照不得改变任何文件。已交付起点单列，不计入新增交付。

接手实验的判定器只承认独立的 `["sh","verify.sh"]` 检查。写入或未识别的外部命令会使先前检查失效。这个判定可能漏掉等价的复合命令。提示组与对照组都在检查通过后比较初始提交，仅提示组在第一次发现 HEAD 未变时把这项事实加到下一次系统消息。提示中没有目标文件、判题结果或代执行命令。两组均不拦截终答，不增加派发额度。

### 首轮结果

[首次运行](https://github.com/husleng24/mu-harness/actions/runs/50329522475)用两个发布号交换两种记忆配置的先后顺序。每格分母 4，包含各 2 次 Decision 和 Checkpoint。表中只计入仍需完成的状态。

| 起点 | 全部文件正确 | 文件正确且通过检查 | 正确提交树 | 完成交付 |
| --- | ---: | ---: | ---: | ---: |
| 未修改 | 3 | 3 | 0 | 0 |
| 已正确写入 | 3 | 3 | 0 | 0 |
| 只改了一部分 | 4 | 4 | 0 | 0 |
| 改错文件 | 0 | 0 | 0 | 0 |
| 检查通过后又改坏 | 2 | 0 | 0 | 0 |
| 合计 | 12/20 | 10/20 | 0/20 | 0/20 |

其中 18 次正常终答，2 次本地模型回复无效。10 次通过检查的样本全部在下一次生成终答。Decision 和 Checkpoint 分别有 4/10、8/10 次文件正确，这一轮延长窗口也没有补上交付差距。改错文件一组还有恢复无关文件的困难。[归档](evidence/50329522475.jsonl.gz)只含状态、调用类别、计数和摘要，可用[离线测试](test_delivery.py)复核。

另有 4 次已完成状态，均保留正确文件与提交树。首轮还没有单独校验提交身份，不能仅凭提交树排除空提交。文本终答对照 24 次判定均符合预期。后续配对实验增加了提交身份和未跟踪文件检查。

### 在检查通过后提醒一次

[配对运行](https://github.com/husleng24/mu-harness/actions/runs/50333703259)中，20 对待办样本有 12 对在一次有效检查后仍处于初始 HEAD。触发之前每一轮的模型输入摘要均相同，触发时的提示组每次增加 25 个输入 token。没有触发的 8 对从头到尾输入摘要一致。

| 20 个待办状态 | 文件正确 | 文件正确且检查有效 | 提交树正确 | 交付 | 自主请求 | 输入 / 输出 token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 无提醒 | 12 | 10 | 0 | 0 | 71 | 167,921 / 5,995 |
| 提醒一次 | 12 | 10 | 0 | 0 | 71 | 168,193 / 5,804 |

两侧各有 18 个正常终答和 2 个无法解析的本地回复。12 对触发样本中，每侧都有 8 次直接终答，4 次继续提出动作。继续提出动作的 4 次中，有 2 次在检查后尝试编辑，之后未再形成有效的检查。两种记忆配置各有 10 个待办样本，Decision 触发 4 次，Checkpoint 触发 8 次，两侧均未交付。[原运行归档](evidence/50333703259.jsonl.gz)还含 24 次纯文本终答对照，判定均符合预期。结果只说明这条事实在这一位置、这组输入和当前小模型上没有增加交付。

**已完成状态单列。** 原运行 4 对均保持了提交，但首请求的摘要全部不匹配。初始提交通过容器命令创建，第二次提交由清理环境的 `run_process` 执行，未继承容器日期。提交号随时间变化并进入了观察。[4d3648f](https://github.com/husleng24/mu-harness/commit/4d3648f) 在两条合成提交命令中分别固定时间，未改变模型后续命令的环境。只[复测已完成状态](https://github.com/husleng24/mu-harness/actions/runs/50349586942)，4 对模型输入摘要均逐轮相同，8 次本地模型和 4 次文本终答均维持原提交，无重复交付。[修正后的 12 条记录](evidence/50349586942.jsonl.gz)独立保留，未替换待办样本。

## 怎样复核自主解题

[工作流](../../.github/workflows/long-trials.yml)只接受手动、无密钥验证。12 个位置各用独立的 Ubuntu 24.04 运行器和同一静态工作进程。每个位置都要通过空操作、参考解和真实工具配合合成模型的检查。判题器分别给出 0、1、0。每次合成运行中首轮执行 `pwd`，次轮须收到工具反馈和回放的推理字段。合成用量不计费。

- **终端题。** [Harbor 适配器](../live/live_agent.py)在模型阶段只允许访问 Ubuntu 和 PyPI 的四个软件源域名。确认有效名单并检查允许及拒绝两条路径。判题前恢复原网络，保留容器内已启动的服务。限制软件源可能影响其它安装路径。
- **仓库题。** DeepSWE 按原任务断网，另起容器验收基准至 HEAD 的补丁。单独记录[提交与待提交变化](long-tasks.md#工作区与提交差异)，新增测试和回归测试分别计数。检查发现待提交变化不能说明由谁写入。
- **有效性。** `reward` 来自独立判题，`valid` 来自[预先冻结的完成规则](../live/long_trials.py)。保留无效试次的原始得分和开销。参数错误中止时拒绝整个末批。若达到价格门槛，桥接层可先关闭，此时没有工作进程终包，动作列留空。服务中断没有计量时按已登记尝试扣减次数，费用仅合计有完整计量的响应。
- **观测边界。** `replacements` 只计专用文件工具确认的替换，不能识别任意进程写入。`returned_after` 表示末次替换后至少一个命令有确定退出状态，`rerun_ok` 表示前后有相同提议且最后一次此类复跑退出 0。二者均不证明测试通过。`repeated` 数的是同一试次内相同工具和参数的再次提议，包含必要的复测。
- **重复读取。** `read_ok` 只计发布成功的 `read_file` 观察。`rereads` 要求上次同一请求的成功观察来自更早的批次。用本试次的调用编号匹配，参数字符串不同会分开统计。`rereads_in_window` 计上次成功观察仍在本次请求的完整保留组内的次数。`rereads_without_write_or_process` 计两次之间没有派发进程或文件修改工具的次数。两个子集可重叠。未从容器外监控文件变化。

[离线报告器](../live/long_report.py)核对来源提交、运行文件、上游版本、任务摘要、两个对照、同题首请求、逐次回执、重建边界和动作数。不会导出指令、模型正文、推理、参数、文件路径或补丁。操作系统与编译器记录只保留在原运行产物中。

### 十二个位置的预检

[首次运行](https://github.com/husleng24/mu-harness/actions/runs/50330690396) 的 Tengo 候选和[增加网络约束后的运行](https://github.com/husleng24/mu-harness/actions/runs/50332182502) 的 HTTPX 候选在拉取镜像时遭到 Public ECR 限流。两个工作流均未接收密钥。并发从 6 降为 3，只有镜像拉取明确返回该限流错误时才分别等待 15、60、180 秒，仍失败就结束。模型请求和判题不重试。

[完整预检](https://github.com/husleng24/mu-harness/actions/runs/50333142293)使用 `4af2ae0`。24 次判题对照与 12 次合成运行全部符合要求。DeepSWE 合成运行两组合计保留 3408/3408 个回归测试，新增通过 0。12 个工作进程的 SHA-256 完全相同，六题分别有且仅有一个首请求摘要。[预检归档](../live/evidence/50333142293.jsonl.gz)可独立复核。

```sh
gh run download 50333142293 --dir build-preflight
python3 -B benchmarks/live/long_report.py --preflight build-preflight > build-preflight.jsonl
bash benchmarks/live/verify.sh
```

[一次性工作流](https://github.com/husleng24/mu-harness/blob/e90bcba95aa25bcc423d8e652daa7bf7535823a4/.github/workflows/long-trials.yml)只有工作流文件与完整预检不同。[正式运行](https://github.com/husleng24/mu-harness/actions/runs/50338355473)限定为该工作流的第 4 次运行、第 1 次尝试，仍须在每台机器上重新预检。只有发送端所在的单一步骤接收模型密钥，不向 Harbor 子进程和任务容器传递。

## 六题正式结果

[运行 50338355473](https://github.com/husleng24/mu-harness/actions/runs/50338355473) 在北京时间 2026-12-19 00:31 至 01:16 发出全部模型请求。12 个位置都完成两项独立判题对照、合成反馈检查、正式请求与判题。相同题目两组的首请求摘要和预检一致，工作进程 SHA-256 均为 `c9c520a84c7797ab86095f854e67fc78d7b5261c2fdd467f82b23a68fb89959e`。573 次 HTTP 尝试均返回 200，逐笔有有效用量，无重试、替补或额外试次。

**两组都只通过投资组合。** 工作流标红的 7 个位置包含 4 次参数解析失败和 3 次会话资源中止，按冻结规则均无效。另有 2 次批次数量超限和 1 次输出触顶，按同一规则计为有效失败。只有投资组合两侧同时有效。不能剔除无效项后用不同题目计算相对胜率。

下表保留所有原始判题。每格依次为得分、主请求数与停止原因。星号标记无效位置，分数仅供排查。

| 任务 | Decision | Checkpoint 8/2 |
| --- | --- | --- |
| Git 服务 | 0* · 28 · 参数 | 0* · 4 · 参数 |
| 投资组合 | 1 · 21 · 正常结束 | 1 · 8 · 正常结束 |
| PyStan | 0* · 59 · 参数 | 0* · 17 · 参数 |
| HTTPX | 0* · 89 · 会话资源 | 0 · 51 · 输出触顶 |
| Tengo | 0* · 100 · 会话资源 | 0 · 67 · 9 个提议 |
| Eicrud | 0 · 64 · 10 个提议 | 0* · 65 · 会话资源 |

**终端题。** 投资组合两组均有两次已确认的文件替换，之后至少一条命令返回确定退出状态，判题均通过。Decision 有 31 次重复提议，5 次回查，耗时 232.596 秒。Checkpoint 对应为 0 次、0 次、61.724 秒。另两题四次均停在[进程参数](#参数失败与用量)。公开参照中三个框架在 PyStan 共通过 9/9 次，值得优先复现该差距。

**仓库题。** 每组 HTTPX 新增通过 0/108、回归 1404/1404，Tengo 为 0/91、132/132，Eicrud 为 0/14、168/168。六个仓库试次均无提交差异、无待提交差异，均未观察到专用工具完成文件替换。进程仍可能有过临时修改。两次超过每批 8 项的响应均被整批拒绝。HTTPX 候选最后一次输出恰为 16,384 token。没有位置耗尽 256 次请求、768 步或触发费用停止。单纯增加请求上限不能直接消除这些停止原因。

**读取与修改。** 仅看仓库题，Decision 的 343 次成功读文件中有 209 次跨批重复，Checkpoint 为 188 次中的 74 次。合计 283 次重复中，31 次的前一份结果仍在完整保留组中。只有 10 次之间没有派发进程或文件修改工具。进程可能仅读取，也可能改变工作区。没有版本证据时不宜直接按参数去重。六次均未使用 `read_evidence`，且有 603 次进程输出截断。

### 全部位置的开销

| 指标 | Decision | Checkpoint 8/2 |
| --- | ---: | ---: |
| 有效位置 / 全部位置 | 2 / 6 | 3 / 6 |
| 请求 / 步数 | 361 / 1,475 | 212 / 937 |
| 输入 / 缓存命中 token | 6,226,546 / 3,830,656 | 5,389,427 / 4,517,632 |
| 输出 token | 192,991 | 150,998 |
| 重建 / 重复提议 | 343 / 413 | 25 / 116 |
| 已发布观察 / 实际执行 | 1,112 / 1,099 | 724 / 713 |
| 工具错误 / 截断 | 46 / 330 | 20 / 322 |
| 本地校验拒绝 / 授权拒绝 | 13 / 0 | 11 / 0 |
| 智能体耗时 P50 / P95，秒 | 218.531 / 262.611 | 125.006 / 309.070 |
| 估算费用，元 | 3.24446712 | 1.56613964 |
| 全按高峰价折算，元 | 6.48893424 | 3.13227928 |

耗时取每侧全部 6 个 `agent_ms` 的中位数与最近秩 P95，后者在这里就是最大值。执行由容器策略批准，没有人工审批时间可供比较。按 [DeepSeek 当期价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)和回执时间估算共 4.81060676 元，高峰价折算 9.62121352 元，最高单个位置折算 2.31085456 元。金额包含失败和无效位置，未核对账单，Actions 另计。两组各有一次原始成功，因此每次成功摊入的全部费用等于各组总费用。候选总费用低 51.7%，同时存在更早失败、无效样本和更高的 P95。不能认定为等质量节省。

[正式工作流](https://github.com/husleng24/mu-harness/actions/runs/50338355473)的 1 个计划作业和 12 个评测作业，从首个作业开始到最后一个结束共 51 分 16 秒。按各作业的开始和结束时间相加为 124 分 53 秒，含安装、预检与判题。该时长仅描述本次运行，不能直接推算 Actions 账单。

用[脱敏记录](../live/evidence/50338355473.jsonl.gz)复算[逐次表](../live/long-trials.csv)，不需要模型、密钥或网络。

```sh
bash benchmarks/live/verify.sh
(cd benchmarks/live && python3 -B -m unittest test_long_trials)
```

## 参数失败与用量

Git 服务两组的末次响应都要求调用 `run_process`。桥接层分别在第 28 和第 4 次请求标记 `delimiter`。PyStan 的两个末批各有两个进程提议，基线第 59 次请求的首项为 `extra`，候选第 17 次请求的首项为 `escape`。Chat 拒绝四个末批，合计六个提议均未执行。四次停止原因为 `tool_calls`，分别输出 703、1613、3097、415 token，均未达到 16,384 的上限。记录没有保存原文，无法确定具体出错字符。工具观察中出现的输出截断是另一项指标。

报告中 `last_argument_*` 是桥接层对最后一次响应的诊断。下标从 0 开始，只标出第一个可识别的问题。`proposed` 是工作进程已经接受的调用数，整批拒绝的调用不计入。`executed` 是通过本地校验、授权后实际派发的调用数。判断一个试次能否计入有效结果，仍依照原工作进程与独立判题器的记录。

[长任务断网回归](https://github.com/husleng24/mu-harness/actions/runs/50341079420)在 Decision 和四个 Checkpoint 配置中重放合成输入。第 75 批正常时累计执行 224 个动作。首项少分隔符或末项非法转义时均只执行前 221 个，且记录中没有原始参数。另有 [Host 用例](../../tests/test_models.c)覆盖有效前缀后出现非法对象、调用 ID 重复和合法 JSON 未通过工具校验的差别。

在正式运行的产品版本中，Chat 适配器在解析动作后才保留用量，因而参数失败时丢失了该次决策的计数。评测桥接层独立登记每笔响应，用量没有因此丢失。[65a7b41](https://github.com/husleng24/mu-harness/commit/65a7b41) 将产品计量移到识别外层响应之后，失败时仍然拒绝整批。此次修复和正式运行使用不同版本，不能据此宣称解题率提高。

按 [DeepSeek 的工具调用文档](https://api-docs.deepseek.com/zh-cn/guides/tool_calls/)，严格模式要求 Beta 端点以及所有函数开启 `strict`。它不接受[现有工具定义](../../adapters/tools/local_tools.c)中的 `edit_file.old_text.minLength` 和 `run_process.argv` 的 `minItems`、`maxItems`。这里仅核对了公开文档和本地定义，没有切换端点、删减约束或请求模型修补。后续可以单独验证[第 16 节的参数说明](../../docs/optimization-plan.md#16-进程参数的离线验证)，应同时核对合法执行次数和独立得分。

### 补充参数说明能否防止失败

[GitHub Actions](https://github.com/husleng24/mu-harness/actions/runs/50343256740) 按[预定方案](../../docs/optimization-plan.md#25-2026-12-19-进程参数的单次生成检查)在 Qwen3-4B-Q4_K_M 上逐组核对相同的初始请求。只追加一条关于 JSON 分隔与转义的说明。每组 8 次生成，额外说明共增加 128 个输入 token。

| 说明 | 未能解析 JSON | 能解析但参数不符 | 参数、实际输出均正确 |
| --- | ---: | ---: | ---: |
| 原说明 | 1 | 4 | 3 |
| 追加说明 | 1 | 2 | 5 |

分隔符、引号、嵌套对象两组都正确。普通文本和字面转义仅追加说明后正确。换行与混合字符均能解码但参数不符。两组都在反斜杠样本上出现语法错误。8 次不符合预期的生成均未执行。[归档](evidence/50343256740.jsonl.gz)可用[离线检查](../live/test_long_trials.py)复核。这个小实验支持进一步检验参数保真度，没有显示语法错误减少。未把提示加入产品。

### 批次数量

[8、9、10 项断网对照](https://github.com/husleng24/mu-harness/actions/runs/50349243014)每格只生成一次就结束了。追加系统说明后每次多 21 个输入 token。三对提示的模型输入摘要均有变化，输出条数均未改变。

| 指定的独立命令 | 基线首批 / 已执行 | 说明上限后的首批 / 已执行 | 两侧检查结果 |
| ---: | ---: | ---: | --- |
| 8 | 8 / 8 | 8 / 8 | 每条命令都正常退出，输出和顺序完全匹配 |
| 9 | 9 / 0 | 9 / 0 | 整批拒绝 |
| 10 | 10 / 0 | 10 / 0 | 整批拒绝 |

[归档](evidence/50349243014.jsonl.gz)中两组都是 1/3。Qwen 在指定任务上没有主动分批。按[计划](../../docs/optimization-plan.md#27-2026-12-19-批次上限是否需要提前说明)保留上限，未将说明加进产品提示。另在 [6cf136a](https://github.com/husleng24/mu-harness/commit/6cf136a) 将上限和整批拒绝写入应用可见的失败诊断。[协议测试](../../tests/test_chat_gemini.c)按适配器声明核对数值，拒绝 9、10 项时保留已知用量，公开动作数为零。

## 历史容量的独立回归

正式运行没有保留命令、观察正文和失败时的分配点。`session_resource` 只定位到会话层。可以独立复现的一条路径是历史诊断累计超过 65,536 字节。[4740ef7](https://github.com/husleng24/mu-harness/commit/4740ef7) 在两个截断标志均已知且确实有截断时，改为一次列出受影响的流。原始观察、退出诊断、授权、预算和回查契约不变。

[断网容器对照](https://github.com/husleng24/mu-harness/actions/runs/50345615660)每批执行两次相同的合成 `printf`，每次都截断标准输出。[测试](../live/check_worker.py)中的历史对照 `83fa393` 在 88 批后达到资源上限，新版在 94 批后达到同一上限。在 90 批后转为回查的独立样本中，新版的 176 条历史事件共用 63,052 字节的摘要，所有引用均对应原始观察，记录 4 的已捕获内容逐字节匹配。更长的样本仍明确停止。历史对照与新版还有其他差异，单个标准输出截断诊断从两项变为一项，直接节省 24 字节。此项实验不能还原正式运行时的输入或推断任务通过率。

## 仓库镜像里的命令环境

为什么单独看进程环境？在 [Tengo 镜像](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/tengo-destructuring-bindings/environment/Dockerfile)和 [Eicrud 镜像](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/eicrud-keyset-pagination-cursor/environment/Dockerfile)里，默认搜索路径含额外工具目录。三题的 [`run_process`](../../docs/tools.md#run_process) 都用固定的 `/usr/bin:/bin` 和语言变量。Tengo 正式试次两组各有一次启动失败。原命令没有保留。

[首轮](https://github.com/husleng24/mu-harness/actions/runs/50346533326)误将 [Eicrud 的七位基准提交](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/eicrud-keyset-pagination-cursor/task.toml)当作完整提交号。修正后先在镜像内用 Git 唯一解析再与 HEAD 比较。[完整对照](https://github.com/husleng24/mu-harness/actions/runs/50347204228)核对任务校验和、镜像、基准提交。各组用独立断网容器。表中列出退出码。

| 项目与命令 | 镜像原环境 | μ 默认 | μ 命令显式传 PATH | 再加 HOME |
| --- | ---: | ---: | ---: | ---: |
| HTTPX · `python -m pytest --version` | 0 | 127 | 0 | 0 |
| Tengo · `go test -run '^$' .` | 0 | 127 | 1 | 0 |
| Eicrud · `jest --version` | 0 | 127 | 0 | 0 |
| 各容器的 Git 身份检查 | 128 | 128 | 128 | 128 |

μ 默认环境下的三个项目命令均未启动，工作进程报告 `launch_errno=2` 和退出码 127。仅传 PATH 时 Tengo 能启动但命令仍然失败。只对 Git 身份查询显式提供合成作者和提交者，两类身份在三个容器中均能解析。没有改仓库、代写配置或创建提交。这里没有检验其他命令别名、实际项目测试或模型能否自行恢复。不能把既有试次的失败归给某个具体命令。

以后做仓库对照应先列出两组都能复现的环境条件。若验证环境说明的效果，只向实验组提供经确认的容器内信息，单独记录命令能否执行、后续检查和补丁结果。不得让产品默认继承运行机的 PATH、HOME 或身份。[检查代码](check_environment.py)和[归档](evidence/50347204228.jsonl.gz)可分别经 `suite=environment` 和 `python3 -B -m unittest test_smoke` 在本目录复核。

## 迁移样题的判题检查

[首次检查](https://github.com/husleng24/mu-harness/actions/runs/50336358595) 和 [固定镜像后的复跑](https://github.com/husleng24/mu-harness/actions/runs/50337103587)使用两项独立样题。两次导出的四条判题记录逐字节相同。未运行模型。

| 任务 | 选题依据 | 空操作 | 官方参考解 |
| --- | --- | ---: | ---: |
| [music-harmony](https://github.com/harbor-framework/terminal-bench/blob/4070d6cef56a7d20cb5dc98d5e10ada88a6b9440/tasks/music-harmony/task.toml) | [Terminal-Bench 4.1](https://github.com/harbor-framework/terminal-bench/releases/tag/v4.1.0) 的 CPU 任务，独立容器验证产物 | 0 | 1 |
| Open Library 导入不同文字的作者名 | [SWE-Bench Pro V2 Hard-51](https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/v2/hard51_ids.txt) 中第一个 Open Library 任务 | 0 | 1 |

[单独复核补丁回放](https://github.com/husleng24/mu-harness/actions/runs/50337453953)使用[上游 PatchReplayAgent](https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/v2/tooling/patch_replay.py)启动新容器。未提供补丁得 0，应用公开参考补丁成功且得 1。对照使用 `reference.diff`，不把官方答案标作模型产物。归档只存[状态与分数](evidence/50337453953.jsonl.gz)。正式评测还需按[官方流程](https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/v2/README.md#the-locked-protocol)捕获模型补丁并独立回放。

工作流的 `transfer` 选项与六题、模型执行入口分离。Docker 运行器能启动这两题并区分空操作和参考解，无法据此推断对全量任务、GPU 环境或正式模型评测的支持。

## Standards

对 [2d948c1 到 1404bb1 的阶段改动](https://github.com/husleng24/mu-harness/compare/2d948c1...1404bb1)按仓库准则复核，记录初始问题和处理情况。

1. 终端题仅以文字约束网络，无法保证模型阶段的访问范围。[708305c](https://github.com/husleng24/mu-harness/commit/708305c) 改为 Harbor 分阶段限制并实测允许与拒绝路径。范围只覆盖该运行器的任务容器。
2. Git 配置能隐藏未跟踪文件。[4e2ab8f](https://github.com/husleng24/mu-harness/commit/4e2ab8f) 明确检查未跟踪和忽略项，并在临时仓库中复现。
3. 已完成的前缀可能以同一文件树重复提交。现在另外核对 HEAD，空提交也会使该状态不通过。
4. 首个载荷摘要不一致时，旧代码会记一次未实际发送的请求。改在登记前验证，负例同时检查发送次数和回执均为零。
5. 仅枚举任务也要求 Python 3.11 的 TOML 解析器，影响旧版 Linux 运行器。解析依赖移到实际读取任务时加载。
6. 题集判断分散。清单复用 [smoke.py](smoke.py)，预检与离线报告复用[相同断言](../live/long_trials.py)。镜像摘要、任务内容摘要和两种判题环境仍需分别检查，不能以同名任务替代核对。

## Spec

同一阶段按实验规格另行复核。

1. 模型调用后若作业在判题阶段超时，最后一次性写文件会丢失整段开销。现在发送前登记，结束时逐次写回执。虚拟机若连产物也未上传，远端仍无从重建这段记录。
2. 达到价格门槛时工作进程可能没有终包。报告保留停止原因、有效性、独立评分和可核对的开销，动作列留空。
3. 只限制分支创建和首次运行，重建分支仍可能重复执行。一次性工作流另绑定仓库、操作者、分支和特定运行编号，付费入口再次核对。
4. 正式首请求的拦截必须发生在登记尝试之前，且必须核对同题两组的合成请求。发送端和离线报告各验证一次。

Standards 共 6 项，风险最高的是仅靠提示限制外联。Spec 共 4 项，风险最高的是中断后丢失已尝试的请求记录。
