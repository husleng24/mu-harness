# 模型适配器与提供方扩展

当前支持 Fake，以及 Codex、Anthropic、Kimi、GLM、DeepSeek、豆包、Gemini 七个服务入口；真实协议实现为 Responses、Messages、Chat Completions 和 generateContent。它们直接实现 [`mu_model_adapter_t`](../include/mu_adapter.h)，共用 [`mu_host_run`](../include/mu_host.h) 和同一工具适配器；没有第二层 Provider 模型接口或厂商专用 Agent 循环。Codex 有第 12 节记录的真实只读证据；DeepSeek 在更新 key、通过独立认证诊断并另获任务授权后，已以 `deepseek-flash`＋`reasoning_effort:max` 完成一次真实只读闭环，计算结果与随机 seal 均经独立 oracle 核验（计划第 16.8 节）；前三次 401 和认证诊断仍作为分开的历史证据保留。2026-12-11 同一 DeepSeek 模式另以 6 次请求完成真实 C 修复并通过外部固定 oracle，另用 1 次请求通过 CLI 在途 HTTPS 取消（计划第 19 节）；Codex 不因此获得真实编码证据，Anthropic、Kimi、GLM、豆包和 Gemini 仍仅有离线协议与共同契约证据。

## 1. 扩展点与职责

统一的是决策和生命周期，不是所有厂商的 JSON、认证或模型参数：

- `open` 建立任务实例，不发送模型请求；`prepare` 接收已提交的上下文、工具描述、请求 ID 和取消查询，返回完整 ACTIONS／COMPLETE／REFUSE／FAILURE。
- 输出上界由 descriptor 声明，Host 在外部工作前预留；输出借用持续到 commit/discard。回调不能保留调用级输入借用。
- `commit` 在内核接受后发布预先准备好的私有状态，不做新分配或 I/O；`discard` 不发布状态；`close` 释放实例。完整契约以头文件为准。
- 有界 Host 会话在正常完成后保留同一模型实例，后续 `prepare` 接收累积公共历史及一条新 USER。`run_id` 与请求／动作共同关联观察；没有待完成工具调用时才接受更大 Run 序号的 USER。四种协议延续全部原生投影、私有 reasoning／签名，不从公开回答重建。会话请求限额在 provider owner 内累计，追问不重置。取消／失败不隐式恢复，详见[设计第 9.5 节](design.md#95-有界会话与单-run-的分离)。
- 启用[会话补充指令](design.md)时，整批关联的工具观察后可跟一条同 Run 的 `MU_RECORD_STEERING`，绑定当前模型请求。Host 每回合至多采纳一条。共用投影先核对回合、模型请求、完整批次、调用号和输入跨度。Codex 和 Chat 在全部结果之后附独立 user 消息。Anthropic 和 Gemini 在同一条 user 消息的全部工具结果块之后附文本块。不会改写工具结果、系统策略或已提交的前缀。没有指令的消息格式保持原样。
- `prepare` 借用 `mu_model_input_t`。工作台跨 Run 只追加记录；单任务 Memory 才可显式换代，按原 USER、派生证据与同一 Run 的完整组重建，不沿用旧私有签名或伪造历史调用。换代仅在成功提交后生效。两种路径都不将 token 计数作为历史文本回传。
- Host 保存执行事实；模型实现保存协议必需的内容块、原生调用 ID、签名或 encrypted reasoning。不允许私有历史独立改写任务或执行事实。
- 工具 schema 描述参数值。适配器转换外壳，不把 Codex strict 强加给其他协议、不静默删除约束；工具本地校验和 Host 授权仍是执行前提。

服务、协议和模型是不同维度。服务配置绑定端点与身份；协议规定消息、工具回传和完成语义；具体模型／模式决定可用参数与限制。“OpenAI compatible”不是已验证的兼容性结论。新增服务只覆盖下表的具体端点和模式；不等同于其全部产品、区域、订阅或历史／未来型号均兼容。

## 2. 当前装配

[`app/provider.c`](../app/provider.c) 是 CLI 和 TUI 共用的配置与凭证所有者，不是新的模型函数表。它仅在任务开始前选择已编译的实现并返回现有 descriptor；[`app/run.c`](../app/run.c) 继续调用通用 Host。应用的 8 动作／64 KiB 内核执行预算与适配器的输出预留上界分别配置。

- `--provider codex`：使用 mu 的独立 Codex 凭证缓存；过期要求显式刷新。
- `--provider anthropic`：只复制 `MU_ANTHROPIC_API_KEY` 和可选 `MU_ANTHROPIC_WORKSPACE_ID`；不读取 Codex、Pi、Claude 或其他客户端缓存，不实现 Anthropic OAuth。
- 省略 provider 保持已有 Codex 命令的含义。未编译的提供方明确失败，即使另一个已启用也不自动替换。
- `--reasoning-effort LEVEL` 和工作台 `/thinking` 使用同一个[本地目录](../app/catalog.c)校验提供方、型号和档位。未设置覆盖时不发送该字段；`/thinking default` 清除覆盖，不表示禁止思考。无效组合在加载凭证前明确失败，不忽略、不做别名转换。
- `mu run` 的 `--model` 始终显式；`--max-tokens` 默认 4096，CLI 范围 1..65536。Anthropic 和四家 Chat 服务映射为 `max_tokens`，Gemini 映射为 `generationConfig.maxOutputTokens`；Codex 明确拒绝。这不是统一令牌计量或计费硬上限：例如豆包部分模型的 `max_tokens` 不包含思考，其他模型可能合并计数；模型是否接受该值也由服务决定。

| 新增入口 | 固定端点 | 唯一凭证环境变量 | 构建选项 |
| --- | --- | --- | --- |
| `kimi` | `https://api.moonshot.cn/v1/chat/completions` | `MU_KIMI_API_KEY` | `MU_BUILD_KIMI` |
| `glm` | `https://open.bigmodel.cn/api/paas/v4/chat/completions` | `MU_GLM_API_KEY` | `MU_BUILD_GLM` |
| `deepseek` | `https://api.deepseek.com/chat/completions` | `MU_DEEPSEEK_API_KEY` | `MU_BUILD_DEEPSEEK` |
| `doubao` | `https://ark.cn-beijing.volces.com/api/v3/chat/completions` | `MU_DOUBAO_API_KEY` | `MU_BUILD_DOUBAO` |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` | `MU_GEMINI_API_KEY` | `MU_BUILD_GEMINI` |

前四家使用各自 API key 的 Bearer 头；Gemini 使用 `x-goog-api-key`，不把 key 放在 URL。所有选项默认 OFF，可单独开启，均不要求 Codex 认证。Kimi 是中国站，GLM 是通用开放平台而非 Coding Plan／Z.ai，豆包是火山方舟北京区而非 BytePlus／AK-SK 签名，Gemini 是 Developer API 而非 Vertex AI。缺少所选凭证时失败，不借用 `OPENAI_API_KEY`、其他服务 key 或网页订阅缓存。

工作台 `/model` 只列出本次构建的提供方。型号建议来自下面各节所列的协议文档和 [Codex rust-v0.177.3 模型目录](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/models-manager/models.json)；说明文字用于选型，不是实测性能或兼容性承诺。菜单不读取账号、联网发现或自动选择模型，列表不是型号白名单，仍可输入自定义 ID。

| 服务 | 显式档位 | 原生请求字段 |
| --- | --- | --- |
| Codex 本地候选 | `low`、`medium`、`high`、`xhigh`，除 `gpt-5.5` 外还有 `max` | `reasoning.effort` |
| DeepSeek | `none`、`low`、`high`、`max` | `reasoning_effort` |
| 其他服务、目录外 Codex ID | 只用服务默认值 | 不发送 |

Codex 的 `ultra` 和 `persistent` 涉及客户端策略，不作为普通请求档位提供，参见 [Codex 的 effort 解析](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/protocol/src/openai_models/reasoning_effort.rs)。`mu_codex_config_t` 追加可选 `reasoning_effort`，直接构造的调用方须重编译并初始化；NULL 省略，否则借用至 close，由调用方检查模型支持。适配器只检查有界小写单词并写入嵌套 JSON。合成传输能验证编码，不能证明账号有权访问型号或档位。

**用量口径。** Codex 取完整响应 `usage.input_tokens`／`output_tokens`，Chat Completions 取 `usage.prompt_tokens`／`completion_tokens`，不重复加缓存或推理明细。Anthropic 的 `input_tokens` 另加 `cache_creation_input_tokens` 和 `cache_read_input_tokens`，输出为 `output_tokens`。Gemini 的 `usageMetadata` 输入为 `promptTokenCount`（已含缓存）加 `toolUsePromptTokenCount`，输出为 `candidatesTokenCount` 加 `thoughtsTokenCount`。两项主计数必须齐全；可选总数若存在，必须与合计相符。缺失、重复计数字段、矛盾或溢出时用量未知，不改变已解析的决策。

Chat Completions 在确认响应标识、唯一选择、助手角色和受支持的停止原因后读取用量。即使因输出达到上限、调用 ID 重复或参数 JSON 错误而拒绝决策，已提交的失败记录也保留通过核对的用量。整批调用均不执行，不重试。响应外层无法确认时，用量未知。计量不参与授权或完成判定。

工作台只按提供方和精确型号查本地参考窗口。Codex 用上述目录的 `context_window`，不用可选的 `max_context_window`；Anthropic、Kimi 中国站、DeepSeek、Gemini 参考本机 `@earendil-works/pi-ai` 1.10.0 对应提供方目录的 `contextWindow`。未核实的 GLM、豆包和目录外型号不估算剩余量。窗口只用于显示，不限制发送，也不承诺实际服务、账号或部署可用的容量。

豆包接受调用者拥有权限的模型或推理接入点 ID；Gemini 必须是裸 ID，不含 `models/`、斜杠、查询、片段或 URL。目录、服务名和模型名不能互相替代。

库调用方可跳过 CLI 装配模块，各自持有不同类型的配置。以下为装配片段，调用者须先初始化传输、工具、预算、存储和授权，保持配置至所有实例成功 close：

```c
#include "mu_host.h"
#include "models/anthropic/anthropic.h"
#include "models/anthropic/anthropic_http.h"

mu_anthropic_config_t configuration = {
    model_id, instructions, 4096, &transport, mu_anthropic_post
};
mu_model_adapter_t model = mu_anthropic_model(&configuration);
mu_result_t rc = mu_host_run(&host_config, &model, &tools, &storage, task, &result);
```

替换为 `mu_codex_model(&codex_configuration)` 后，Host 的调用方式不变。完整离线调用示例见 [`examples/minimal.c`](../examples/minimal.c)；具体配置与借用契约分别见 [`anthropic.h`](../adapters/models/anthropic/anthropic.h)、[`codex.h`](../adapters/models/codex/codex.h)。

## 3. 原生协议与支持范围

### 会话图片输入

仅工作台的手动任务支持[附加 PNG](workbench.md#给问题附一张-png)。[本地目录](../app/catalog.c)按服务和准确型号检查，未列出的组合拒绝附图，文本不受此检查影响。目录不探测账号或端点。服务拒绝时不自动去图重试，不切换模型。

| 协议 | 启用的目录项与参考 | 同一条 USER 内的原生图像块 |
| --- | --- | --- |
| Responses | 当前列出的 12 个 Codex 型号，依据[上游目录的 input_modalities](https://github.com/openai/codex/blob/58a34cdec07973026e933ce8ee6d436df11d22b9/codex-rs/models-manager/models.json) | `input_text` 后接 `input_image`，`image_url` 是 PNG Data URL 字符串 |
| Messages | 本地列出的 [Claude Sonnet、Opus、Haiku](https://platform.claude.com/docs/en/build-with-claude/vision) | `text` 后接 `image`，`source` 携带 `image/png` 和裸 Base64 |
| Chat Completions | [DeepSeek 的 deepseek-flash](https://api-docs.deepseek.com/zh-cn/guides/vision/) 和 [Kimi 的 kimi-k3.1-pro](https://platform.kimi.com/docs/api/chat) | `text` 后接 `image_url`，`image_url.url` 是 PNG Data URL |
| generateContent | 本地列出的两个 [Gemini 型号](https://ai.google.dev/gemini-api/docs/image-understanding) | `parts` 数组内依次为 `text` 和 `inlineData`，后者携带 `mimeType` 与裸 Base64 |

四协议均已离线检查请求，尚未对真实端点做图片验收。Codex 使用 ChatGPT 后端，公开 API 的示例不能证明当前账号可用。GLM、豆包、`deepseek-v4-pro` 和 `kimi-k2.7-code` 当前不启用图片。滚动别名的能力可能变化。

下文的请求上限仍约束所有非图片数据和图片的 JSON 包装。设各图片重新编码后为 n 字节，E 为所有图片的 `4 × ceil(n / 3)` 之和。请求上限为 `262144 + E` 字节，文本历史上限仍为 262144 字节。写入池为 `8 MiB + 4 × E`，给序列化缓冲的几何增长留空间。E 最大 11184816 字节。达到会话图片上限后仍可继续文字追问，其他容量和请求次数仍单独生效。图片不改变响应或工具预算。

**Codex 公开文本预览。** `mu_codex_config_t` 末尾增加可选 `stream`，直接构造者需重编译并完整初始化。原 `post` 和 `stream` 二选一。后者接受同步传输和接收公开文本的函数，借用到关闭。共享 HTTP 层只对 200 响应报告增长的字节前缀。直接调用内部传输函数 `mu_http_post` 时新增最后一个可空的接收器参数。其他协议传 NULL。两条 Codex 路径共用 SSE 解析器、终态校验和原生历史提交点。

只有已关联响应、助手消息、输出项与公开内容索引的 `response.output_text.delta` 可以预览。不发布原始 SSE、私有推理、加密字段、参数、HTTP 错误正文。传输回调未返回前请求正文保持不变，流式路径另用 256 KiB 事件空间与最多 64 KiB 的消息／内容索引及长度记录。预览累计最多 65536 字节，不截断字符。传输结束后不补播。只通知了部分文本、错配、超限、与最终文本不符或已预览后中断时报告预览不完整。没有增量的完整响应仍可按原规则提交。预览内容不作为历史、授权或工具输入，最终决策仅取自完整合法的终态响应。

### 3.1 Anthropic Messages

核对的官方文档：

- [Messages API](https://platform.claude.com/docs/en/api/messages/create)
- [API 概览与认证头](https://platform.claude.com/docs/en/api/overview)
- [API 版本](https://platform.claude.com/docs/en/api/versioning)

本实现固定 `POST https://api.anthropic.com/v1/messages`、`anthropic-version: 2026-10-21`，采用 Developer API key 的 Bearer 头；组织级 key 如需指定工作区，由操作者提供 workspace ID。不能把 Codex access token 或其他云平台凭证填进这个配置。文档核对不等于真实兼容性验证。

选择非流式 `stream:false`：本阶段没有增量展示需求，完整 JSON 足够验证第二个原生协议；不先建跨厂商 SSE 事件框架。请求含独立 `system`、`messages`、`max_tokens` 和客户端工具 `input_schema`；有工具时使用 auto choice 并请求关闭并行调用，收到的有界多调用仍由 Host 串行处理。

| 完整响应 | 处理 |
| --- | --- |
| `end_turn`，无工具调用且有非空、非纯 ASCII 空白／控制字符的文本 | COMPLETE |
| `tool_use`，有合法关联和对象 input 的客户端调用 | ACTIONS；同批全部校验后交付 |
| `refusal` | REFUSE；即使同时包含调用也不执行 |
| `max_tokens`、上下文耗尽、`pause_turn`、自定义 stop、未知原因 | FAILURE；不执行部分调用，不自动续跑 |
| 非法 JSON、重复控制字段／调用 ID、缺失关联、未知内容块或容量超限 | FAILURE；不截断或伪装完成 |

识别文本、`tool_use`、带 signature 的 thinking 和 redacted-thinking 块；后两者只在私有历史中按原顺序保留完整块和值，不显示为答案或工具输入。首版不配置 thinking 模式、媒体输出、服务端工具或 beta 扩展。未知内容块明确失败，不因其不在公共文本中而忽略。

后续请求将全部观察作为紧随 assistant 的一个 user 消息发送；每个 `tool_result` 关联原生 `tool_use_id`。content 中保留规范化 `status` 和 `output`，失败／拒绝同时设置 `is_error`，不把权限拒绝当成功。匹配模型请求 ID、动作 ID，并拒绝遗漏、重复、错配观察。

本地上限：完整响应 1 MiB；请求和私有历史各 256 KiB；每次 prepare 的写入池 8 MiB；单决策 8 动作，文本／名称／参数合计 64 KiB；原生 ID 与调用名最多 127 字节。解析池由有界输入长度计算，不代表整个 TLS 进程的内存上限。超限失败，不自动裁剪历史。文件工具与 Host 的其他预算见[请求与工具预算](cli.md#请求与工具预算)。

### 3.2 Kimi／GLM／DeepSeek／豆包：Chat Completions

四家官方文档中的文本、函数定义、字符串 arguments、调用 ID、tool 结果及 stop/tool_calls 主线一致，因此共用 [`protocols/chat_completions/chat.h`](../adapters/models/protocols/chat_completions/chat.h)，而不是复制四个会话状态机。端点和身份绑定仍分别位于 `models/kimi/`、`models/glm/`、`models/deepseek/`、`models/doubao/`；没有新增 Provider 接口层或通用端点配置。

- 请求采用 `stream:false`、system/user messages、`max_tokens`、客户端 `tools` 与 auto choice。schema 原样放入 `function.parameters`，不附加 strict，也不削弱约束。不设置温度、独立 thinking 或 parallel 开关。仅显式配置时发送原生 `reasoning_effort`；默认继续省略并保留所选服务／型号的模式，不假设所有新型号都支持关闭思考。
- 响应必须只有一个 index=0 的完整 choice。`stop` 仅在无调用且有非空可见文本时完成，`tool_calls` 必须携带合法完整调用。`content_filter`／GLM 的 `sensitive`／显式 refusal 为拒绝；合法拒绝与调用混合时不执行。`length`、`network_error`、未知原因、非法 JSON／arguments、重复 ID、未知 message 内容均失败，无自动续写。
- 所有待执行参数必须是合法对象 JSON，递归拒绝重复键、字符串 NUL 与超过 64 层的结构；对象最多 64 个键。该边界也用于新协议的 schema，不改已有 Codex／Anthropic 的 schema 规则。未知工具／语义非法参数仍由 Host／工具拒绝并反馈。
- 单个 Chat 响应最多包含 8 项工具调用。解析达到第 9 项时，`action_limit` 诊断说明上限和整批拒绝的结果。该响应的前 8 项也没有交给 Host 执行。先遇到的参数或协议错误仍按原类别报告。以前批次已产生的效果不受影响。
- 完整 assistant message 中的 `reasoning_content` 和豆包 `encrypted_content` 原值保留在私有历史，随后连同工具结果回传；不写入公共回答、工具输入或日志。识别可选调用 `index`，但不将其或原生 ID 当成内核请求 ID。
- `mu_chat_failure_code` 只把已提交的 Chat 失败诊断归为固定类别。传输、HTTP、生成长度、响应结构、未知消息字段、重复 ID、批量、参数、输出字节和历史序列化分开记录。扣除会话 PNG 的 Base64 数据后，编码请求超过 256 KiB 时返回 `request_capacity`，恰好等于上限可以发送。其余请求构造错误仍记为 `request`。这两类都已调度，均未调用传输。旧记录中的 `request`、输入投影失败以及历史序列化失败只能定位到阶段，无法反推具体的分配或超限原因。未识别的文本返回 `unknown`。诊断不参与授权或恢复，决策失败时不发布任何部分动作。
- 工具结果使用 role=tool、匹配的 `tool_call_id` 和编码的 `{status, output}`。必须取得全部匹配观察后才请求下一轮；无私有执行日志或动作重放。

来源：[Kimi Chat API](https://platform.moonshot.cn/docs/api/chat)、[GLM 对话补全](https://docs.bigmodel.cn/api-reference/模型-api/对话补全)、[DeepSeek Chat API](https://api-docs.deepseek.com/api/create-chat-completion)／[thinking 工具回传](https://api-docs.deepseek.com/guides/thinking_mode)、[火山方舟 Chat API](https://www.volcengine.com/docs/82379/1494384)／[工具调用](https://www.volcengine.com/docs/82379/1262342)。这些资料加上合成 fixture 支持本轮实现范围，但不是实测兼容性保证。

DeepSeek 专项：核对 [模型说明](https://api-docs.deepseek.com/quick_start/pricing) 和上述 Chat API 后，V4.1 Flash 当前使用 ID `deepseek-flash`，文档映射至 `DeepSeek-V4.1-Flash-1017`，不是 mu 内置默认值或永久版本锁定。`reasoning_effort` 的 `none` 关闭思考，`low`／`high`／`max` 启用并选择强度；因此无需另加可能冲突的 `thinking` 字段。DeepSeek 装配只接受这四个原生值；其他 Chat Completions 服务不因此获得参数支持。

`mu_chat_config_t.reasoning_effort` 是可选的有界原生字符串，借用至 close；协议层负责编码和长度／ASCII 检查，具体值是否适用于服务由装配负责。省略字段用 NULL；直接构造配置的调用者须按更新后的头文件重编译。已有内核、Host 和 `mu_model_adapter_t` 不变。

### 3.3 Gemini：原生 generateContent

[`gemini.h`](../adapters/models/gemini/gemini.h) 独立实现 `systemInstruction`、`contents/parts`、`functionDeclarations`、`functionCall/functionResponse` 和候选终止语义，不把 Gemini 塞进 Chat Completions。模型名位于固定端点路径，由 [`gemini_http.h`](../adapters/models/gemini/gemini_http.h) 校验 1..127 字节的安全裸 ID，拒绝路径／查询注入；不任意指定主机。

- 使用完整非流式 JSON，`candidateCount:1`；schema 放入原生 `parametersJsonSchema`，不静默裁剪成另一种 schema 方言。工具模式与 thinking 不额外覆盖，未启用媒体输出、搜索、代码执行等服务端工具。
- 只有一个完整候选且 `finishReason:STOP` 才交付动作或非空最终文本。`MAX_TOKENS`、`CONTINUATION`、非法函数调用、未知原因失败；不自动用 continuation token 再发请求。明确的 SAFETY／BLOCKLIST／PROHIBITED_CONTENT／SPII／RECITATION 为拒绝，不公开被阻止的正文，也不执行其中调用。
- text 和 functionCall parts 按原顺序整体保留，包括 `thought:true` 的私有文本和附着于文本／调用的 `thoughtSignature`。私有 thought 不进入公开答案，签名不伪造或跳过；未识别的内容块明确失败。
- functionCall 的原生 ID 若存在，必须非空、任务内唯一，并在 functionResponse 原样回传；没有 ID 时按本次调用的位置和 name 关联，不发明远端 ID，也不按工具名去重。结果按原调用顺序组成下一条 user 消息，保留状态／输出，错误或拒绝另有 error 字段。
- 无参数函数允许省略 args，规范化为 `{}`；函数参数、schema 的递归界限与 Chat 相同。

来源：[generateContent 参考](https://ai.google.dev/api/generate-content)、[生成方法](https://aistudio.google.com/api-reference/generate-content/generate-content)、[thinking 兼容说明](https://ai.google.dev/gemini-api/docs/thinking)。当前官方部分任务指南已转向 Interactions API；本实现明确使用仍有独立参考的 `v1beta generateContent`，不声称实现 Interactions 的服务端会话功能。

新增两种协议的本地限额均为：响应 1 MiB、请求／私有历史各 256 KiB、writer 8 MiB、单决策 8 动作及 64 KiB 公开数据。超限显式失败，不截断／压缩；较大的思考或签名也可能耗尽私有历史预算。服务默认思考模式及 `--max-tokens` 的计量差异不改变这些字节上限。

## 4. 只共享有证据的机制

[`adapters/shared/http.c`](../adapters/shared/http.c) 承担所有推理传输共同的证书校验、HTTP/1.1、无重定向／重试、超时、取消、响应容量和尝试计数。各服务的固定端点、认证头和协议解析仍在各自实现内；低层 HTTPS 函数接受可信装配给出的 URL，不是任意 URL 的凭证授权策略。

为消除实际重复，适配层传输结果统一为 `mu_http_result_t`／`MU_HTTP_*`，回调统一为 `mu_http_post_fn`。原 Codex 传输实例的计数移至 `http.calls`／`http.status` 等字段；旧调用方须按头文件重编译，不保留重复兼容宏。`include/` 的模型、工具、Host、内核公共契约未改变。

CLI 和认证共享 `posix_output` 的单调时钟及有期限非阻塞输出，避免仅使用 Anthropic 也必须链接 Codex 认证。认证自身的 OAuth 状态机、存储和 token HTTP 语义不泛化为模型传输。JSON helper、`read_file` 与 Host 均可随 Anthropic 单独构建，不需要 Codex 模块。

新增服务实际复用 `mu_http_key_post` 的有界 API-key 头构造／清理；该 helper 不选择服务、发现凭证或刷新账号。新协议共用 `mu_json_tree` 校验有界嵌套参数／schema；既有 JSON helper 行为不变。

目录按 `adapters/models/<接入实现>/`、`adapters/tools/` 和 `adapters/shared/` 组织，完整归属规则见 [设计文档第 11 节](design.md#11-目录结构与扩展归属)。配置头文件与实现相邻，跨模块引用从 `adapters/` 搜索根使用限定路径；不再使用旧平铺头文件路径，也不保留转发头。模型目标名与启用选项不变；认证、模型和工具不会仅因同目录或共享父目录而互相强制链接。后续本地工具新增独立 `MU_BUILD_TOOLS`／`mu_tools`，保留 `mu_read_file` 链接别名，见 [tools.md](tools.md)。

## 5. 验收与尚未实现

[`tests/test_models.c`](../tests/test_models.c) 对已编译的每个模型实现执行同一组契约检查：真实临时文件反馈、授权拒绝、关联、取消、预留不足、传输失败、独立实例、commit/discard 和借用生命周期；保留 Anthropic 专项，Chat／Gemini 也复用同一组文件反馈与生命周期检查。另由 [`tests/test_chat_gemini.c`](../tests/test_chat_gemini.c) 检查原生停止原因、未知执行内容、重复／缺失字段、递归参数、可选 ID、多调用观察顺序、签名和精确容量边界。测试通过假传输调用真实协议实现和同一个 Host，不实现另一套 Agent 循环。四工具扩展后另核对各原生协议完整保留四份名称／schema，并经同一 Host 运行文件反馈；完整的真实文件／进程修复闭环现由 Fake 与 Codex＋假传输分别驱动同一 Host、四工具和外部固定 oracle，并覆盖拒绝／取消／容量不足；这些仍是离线证据，不是实际服务上的模型编码验收。会话扩展另验证第二回合引用第一回合实际工具反馈、原生请求前缀逐项相等（包含私有状态）、不重放工具、跨 Run 观察错配和待处理动作期间插入 USER 的拒绝；第二回合回答随首回合事实生成，不预设成功。正式 Codex 修复→连续追问的独立验收见计划第 25 节。实际 DeepSeek 参考任务的独立证据见计划第 19 节：四工具经同一 Host 执行，测试先失败后通过，源文件差异和外部 oracle 独立核对；没有修改协议实现来制造成功。

[`tests/test_http.c`](../tests/test_http.c) 在 libcurl 边界拦截调用，检查生产传输的固定服务头、TLS 配置、计数、取消、超时、精确容量、溢出和错误状态；新增五家还覆盖从 `mu_provider_open` 到真实 adapter.prepare／服务传输的装配路径，检查选定 key 的复制生命周期、模型／令牌参数及端点绑定。全部在 libcurl 边界截断，绝不访问外网。[`tests/cli.cmake`](../tests/cli.cmake) 使用合成凭证、缺失工作区与隔离的不存在缓存，仅验证无网络 CLI 路径。

尚未承诺运行中切换提供方、跨提供方迁移原生历史、自动故障转移、动态插件、其他媒体输入或输出、服务端工具、其他区域／产品认证或尚未接入的厂商。运行时根 `AGENTS.md` 由应用上下文策略加载，规则与任务统一封装为初始 USER 输入；四种原生协议都核对其完整内容与角色，以及独立应用策略未被替换。缺失规则为显式 null，JSON 任务仍作为字符串值保留；双输入上限的最坏转义与后续反馈也已测试。规则不能扩大工具权限，不由内核、通用 Host 或厂商适配器自行发现文件；来源、容量和错误规则见[设计第 9.3 节](design.md#93-根工作区规则与初始上下文)。

## 6. Linux 支持矩阵

下表中编译、安装和假传输是本轮离线证据。七个服务分别单独编译并安装到临时目录，移动安装前缀后用 `--help` 核对注册表，另测七服务组合。假传输覆盖真实 C 适配器与共用 Host，使用合成响应。真实四列来自[历史实施记录](implementation-plan.md)，不沿用模型配额，也不代表本次改动已在真实服务回归。未验指没有相应真实验收证据。

| 服务 | 编译与安装 | 假传输 | 真实只读 | 真实修复 | 在途取消 | 真实认证 |
| --- | --- | --- | --- | --- | --- | --- |
| Codex | 通过 | Responses 通过 | CLI §12、TUI §22 | TUI §23、§28 | TUI §22 | CLI device §11，browser、刷新未验 |
| DeepSeek | 通过 | Chat 通过 | CLI §16.8 | CLI §19.3 | CLI §19.4 | API key §16.7 |
| Anthropic | 通过 | Messages 通过 | 未验 | 未验 | 未验 | 未验 |
| Kimi | 通过 | Chat 通过 | 未验 | 未验 | 未验 | 未验 |
| GLM | 通过 | Chat 通过 | 未验 | 未验 | 未验 | 未验 |
| 豆包 | 通过 | Chat 通过 | 未验 | 未验 | 未验 | 未验 |
| Gemini | 通过 | generateContent 通过 | 未验 | 未验 | 未验 | 未验 |

安装核对环境为 Debian 12 arm64、glibc 2.36、GCC 12.2、CMake 3.25.1、libcurl 7.88.1、OpenSSL 3.0.22、SQLite 3.40.1。认证、存储和离线工作台可分别安装，无需编入模型服务。没有依赖开发目录启动的要求。运行库、终端、设置、模型账号与可用额度各自独立。非 Linux 完整应用、其他 libc 和手工终端体验未据此验收。tmux 3.2a 和 3.3a 的回收问题见[工作台证据](workbench.md#终端验证与已知限制)。

构建及诊断见[安装后核对](workbench.md#安装后核对与故障定位)。回退时重新选择原构建前缀，不覆盖凭证或设置，不重放动作。应用内适配器和 C 调用方使用同一版本的头文件与库，避免跨版本混用结构体。
