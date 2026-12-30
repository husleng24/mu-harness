# mu-harness 实现计划：mukernel + adapters + host

[第 127 节](#127-让一次交付决定-bash-和原生工具的分工)至[第 128 节](#128-用单一工具契约替换双入口)完成编码工具替换。[当前分工与配对结果](coding-tools.md)区分工具能力、故障前提和真实模型采用。

[第 105 节](#105-先判断能否行动再验证真实修改)起分别验收原文、依据时效、提案、审批和真实效果。[复现入口](../benchmarks/decision/evidence.md)区分确定性回归、本地模型和两批 Flash 低思考档研究。最近一次模型对照见[第 125 节验收](#第-125-节验收)，长任务传输见[第 126 节](#126-把短任务的许可信息带过真实的历史重建)。

[优化计划](optimization-plan.md)涵盖工具反馈、只读审阅、工作台可靠性和任务验收。[第 39 节](#39-harness-优化实施与回顾)记录初次交付。[第 62 节](#62-2026-12-16-进程证据与会话存储)记录进程证据和工作台接续验收。早期阶段保留当时的结果和限制。

从[第 77 节](#77-从工具证据到陌生仓库的自主交付)起，工具、历史和从空白会话自主交付的验收分开。可先看[采用决定与仍未达到的目标](tool-delivery-research.md#第-126-节采用决定与下一次准入)。

- 状态：M0 离线所需契约已落实到公共头文件；M1 离线运行测试通过，公共契约注释经本轮修复与独立复核补齐。两类证据分别记录于第 10 节。
- 当前进展：M1／M2 已通过既有验收；七服务共用 Host，Codex 与 DeepSeek 有真实只读证据，其他五家仍仅离线验证。M3 四工具、逐次授权、根规则和离线修复已完成（第 17、18 节）；DeepSeek 指定模式已通过真实编码与 CLI 在途取消验收，M3／M4 当前 Linux 范围完成（第 19 节）。browser 登录／refresh、其他服务真实编码及其他平台仍未验证。此前首页滞后于第 18、19 节，本次仅同步当前状态，历史记录不回写。
- 后续工作：用户已批准在独立 `feat/memory` worktree 分阶段实现 Memory；蓝图、验收及 MEM-0 起的阶段见 [Memory 实现计划](memory-plan.md)。这不是 M1–M4 的未完成欠账。任务内切片的离线证据、首次 DeepSeek 摘要失败、续接说明调整及两组 Release 真实只读验收分别见该计划第 6–8 节。MEM-4 可选文本账本、热历史回收、工件与显式交接的离线证据见该计划第 9 节。MEM-5 显式文本知识的修订、作用域、召回和撤销见该计划第 10 节。第 11 节记录另获授权的 DeepSeek 真实只读验证：持久化、交接、无记忆对照、召回与更新均通过。MEM-6 编码／非编码集成与离线资源基线见第 12 节。第 13 节记录真实 DeepSeek 同任务策略对照：完整历史和摘要各完成两组，窗口两次重复读取至调度额度耗尽。第 14 节记录后续显式 Adaptive 策略的离线验收：优先保留完整公开证据，超过候选容量才使用辅助摘要。第 15 节记录单独授权的 DeepSeek 真实验证：Adaptive 四组均完成，原始版无辅助调用，加长版各一次。
- 历史验证记录曾记载 C99 + ASan/UBSan 的 `memcpy` 探针通过，但当前仓库未附探针源码、命令与工具链记录，本轮未复核；它不作为内核实现、API 或阶段验收证据。
- 依据：[框架与 mukernel 设计](design.md)、[OpenAI 首版参考应用](openai-agent.md)、[实施规则](../AGENTS.md)。
- 当前入口见[构建与测试](build.md)、[命令行](cli.md)及[终端工作台](workbench.md)；M1、认证、M2 闭环与多提供方扩展证据分别见第 10、11、12、13 节。第 10–13 节保留实施当时的文件路径；模块归属见[架构设计](design.md#41-module-layout)，迁移对应关系与回归见第 14 节；五家服务扩展见第 15 节，DeepSeek 参数／真实只读实验见第 16 节，本地工具离线实现见第 17 节，根规则与 M4 离线验收见第 18 节，DeepSeek 真实编码／CLI 取消及当前验收结论见第 19 节。

[第 56 节](#56-2026-12-15-cli-升级)记录 Linux 和 macOS CLI 升级实现与发布前验收进度。

[第 68 节](#68-自主交付与回归验收)记录本轮目标、实施次序和验收标准。

[第 69 节](#69-自主决策与任务交付)检验项目事实改变后，模型的下一步行动和最终交付是否随之正确改变。

[第 70 节](#70-deepseek-长程仓库交付)检验同一个模型在真实仓库中能否把多轮工作交成通过独立测试的提交。

## 1. 交付目标与顺序

交付 **`mukernel + adapters + host` 的通用 Agent 框架**。`mukernel` 是微内核模块名，由 mu（μ，微）与 kernel（内核）组成，具体定义见设计文档。

首版以 OpenAI 作为真实模型适配器，以命令名为 `mu` 的 Linux 编码 CLI 作为参考应用，验证读取工作区、修改文件、执行命令、反馈决策和完成任务的闭环。OpenAI 是实现与验收主线，不是架构中心；编码场景不限定框架用途。

不以“能请求模型”替代 Agent 验收，也不以“具备很多框架接口”替代主线验收。可替换性从 Fake 与 OpenAI 共用同一契约和宿主流程开始验证，不等待第二个真实提供方出现。

```text
M0 明确 mukernel 与最小适配契约
 → M1 mukernel + Fake adapters + 共用 Host 离线闭环
 → M2 接入 OpenAI adapter，复用同一 Host 与工具契约
 → M3 补齐本地工具，完成编码 CLI 参考应用
 → M4 验收可替换性、独立构建与真实任务，交付框架
```

M0 交付可评审的契约、调用草案与预期结果；M1 起用实现和可执行测试验证行为。基础的内存安全、取消、请求匹配和资源限制随相关实现一起完成，不推迟到最后的“加固阶段”。后续阶段不得通过删除既有有效测试来推进，也不把 M0 当作禁止根据实现证据修订的接口冻结点。

## 2. M0：明确 mukernel 与最小适配契约

### 工作项

- [x] 将设计文档中的 mukernel C API 草案补全为足够实现的契约，但不预先承诺稳定 ABI。
- [x] 分离 API 调用成功/被拒绝与 Agent 当前运行状态，避免同一个错误码表达不同语义。
- [x] 将初始化、活动任务、终止通知待领取／已领取的调用规则落实到接口契约，定义错误返回与状态不变的预期。
- [x] 明确正常完成、拒绝、取消、预算耗尽与内核失败的结束原因，以及独立的宿主运行结果；不以宿主失败伪造 `FINISH`。
- [x] 明确 byte-arena 的选择依据、所需大小、固定头部与总容量的分阶段检查、对象访问规则和借用期；列出 M1 要验证的边界与预期结果，真实内核测试不作为 M0 的通过前提。
- [x] 明确一次模型结果包含多个动作时的控制数据保存方式与串行执行顺序。
- [x] 定义最小模型与工具适配契约：初始化/销毁、输入输出、请求与动作关联、所有权、错误及取消；OpenAI 在 M2 实现同一契约，可替换性尚待真实适配器验证。
- [x] 区分公共上下文与提供方私有状态：Host 管规范化任务与观察，模型 adapter 管原生协议、私有会话与调用标识映射。
- [x] 按[提交协议](design.md#62-commit-protocol)落实预留、暂存、接受和提交的公开操作及所有权，私有内存和协议步骤留在各模块内部，不引入通用事务框架。
- [x] 推演记录预留失败、正常结果事件遭拒、动作已执行但结果错配及清理失败，定义宿主失败结果、无新请求和诊断有效期；错误报告不能依赖已耗尽的上下文空间。
- [x] 基于设计第 5.3 节，用具体 C 类型与函数编写最小 Host 调用草案或测试草案，检查调用者负担；已由 M1 的示例和测试进一步落实。
- [x] 区分装配入口与通用 Host：只有装配和适配器内部了解具体提供方；mukernel 不依赖或调用适配器。
- [x] 确认 OpenAI 参考接入改用独立 Codex browser／device OAuth，按 Linux 首发实施；不共享 Pi／Codex 的凭证文件。
- [x] 在真实推理前确认账号／工作区、具体模型、调用预算和数据发送范围：使用 mu 独立登录，模型 `gpt-6-astra`，最多 4 次请求，只发送新建临时测试数据，不发送仓库内容；认证成功不等于模型验证通过。

### 产出

在 `docs/design.md` 维护共同契约及文档级调用样例；OpenAI 细节留在 `docs/openai-agent.md`，不进入共同接口。样例和测试草案须明确标为未实现、未执行，不能用推演替代运行证据。普通 C 函数和必要的小函数表足够，不建立通用插件管理系统。

用状态转换表和最小调用草案推演以下场景，给出预期返回、状态、请求关联及所有权，随后由 M1 实现验证：

1. 用户输入 → 模型直接完成；在领取 `FINISH` 前取消被拒绝，Host 仍返回原内核结束结果，不误判为宿主失败。
2. 按设计第 5.3 节取值并计算，替换 Fake 工具 fixture 时最终回答随观察改变。
3. 初始化后取消被拒绝；活动阶段取消被接受；通知待领取和已领取时，重复取消及迟到结果都不改变终止结果。
4. 模型响应完整验证后暂存；正常结果事件遭拒时丢弃暂存状态，返回宿主失败，不进入下一轮决策。
5. 动作执行前记录空间不足时不执行、不伪造动作结果；执行后结果错配时交还副作用诊断，宿主失败且不重放动作。
6. 已领取 `FINISH` 后外部清理失败，宿主返回失败并保留内核结束事实，不改写内核原因。
7. 存储长度短于固定头部、头部足够但总容量不足、完整容量三类后续调用，以及初始化容量不足和尺寸溢出。

### 通过条件

公开类型和操作足以表达上述调用草案，各步的输入输出、提交边界、资源归属及失败出口没有待猜测之处。调用者无需读取 arena 布局、解释提供方字段、重复计算内核状态，或逐步操纵适配器私有暂存结构；Fake 与 OpenAI 只在装配和适配器内部不同。

M0 的通过只表示契约可供实现，不表示安全性或闭环已通过运行验证。M1 必须把这些预期转成实际测试；若实现揭示契约缺陷，更新契约、样例和测试后再继续，不以维持草案为由叠加包装或放宽断言。

## 3. M1：mukernel + Fake adapters + 共用 Host 离线闭环

### 工作项

- [x] 创建 `include/mu.h` 与 `mukernel/mu.c`，实现微内核。
- [x] 实现调用者提供内存的初始化、输入事件、取出请求与状态查询/错误表达。
- [x] 创建最小适配契约 `include/mu_adapter.h`；该契约供 Host 与适配器使用，mukernel 不依赖它。
- [x] 实现 `app/host.c` 的共用执行流程、内核结束／宿主失败结果，以及遵守相同契约的 Fake 模型/工具适配器和离线示例；不增加宿主专用内核终止事件。
- [x] 先跑通“Host → Fake 决策 → Fake 动作 → 结果反馈 → 再次决策 → 完成”，而不只是在测试中直接向 mukernel 喂事件。
- [x] 在同一实现中落实请求 ID 匹配、终止状态、步数预算和控制数据容量检查。
- [x] 增加直接完成与多个串行动作，不增加并发调度。
- [x] 建立最小 CMake 构建与 C 测试入口；mukernel 和离线 Host 测试不依赖 OpenAI/libcurl，mukernel 本身零第三方依赖且可直接用兼容 C 编译器构建。
- [x] 同步创建最小 README，记录此时实际可用的构建、离线示例、测试和 sanitizer 命令；后续阶段随入口扩充，不等到 M4 才提供使用说明。

### 必须验证

- 将 M0 调用草案落实为真实 Host 测试，包括设计第 5.3 节中改变工具 fixture 后答案相应变化的序列，不预设最终成功。
- 同一请求只被取出一次，重复／错配结果不改变有效状态。
- 初始阶段取消被拒绝；外部请求待领取和等待结果阶段取消被接受；终止通知待领取时重复取消、迟到结果不覆盖原原因，`FINISH` 只领取一次。Host 不把预期的取消拒绝误判为宿主失败。
- 初始化容量不足返回 `MU_STORAGE_TOO_SMALL` 且不写入部分实例；后续调用覆盖短于固定头部、头部足够但短于总容量及完整容量，拒绝时无越界或状态改变；尺寸溢出明确失败。
- 动作批次超限或步数预算耗尽时不发出部分／超预算请求，确定相应 `FINISH`；核对领取通知前后的状态及原因映射。
- 工具失败能反馈给下一次决策，模型请求失败按契约结束。
- 两个实例交错推进不会相互影响。
- 输入缓冲区释放/修改后不会出现悬空借用，输出借用期符合契约；以 `unsigned char` 大数组的偏移子区域作为 arena 也能正确工作，证明实现不依赖额外对齐。
- 记录容量无法预留时工具副作用未发生，且仍能返回最小宿主失败结果；预期应被接受的模型结果事件遭拒时，暂存的适配器状态与公共记录均不提交。
- 动作已发生而结果错配或出现可检测的提交违约时，保留副作用证据、返回宿主失败，不重放动作、不再调用 `mu_feed`／`mu_next`，不伪造 `CANCEL` 或 `FINISH`。
- 已领取内核 `FINISH` 后的清理失败仍可对外报告宿主失败，原内核原因保持不变，未释放资源的所有权明确且不提前释放借用存储；取消后的迟到结果由 Host 停止投递并保留必要诊断。
- 除 mukernel 状态机单测外，还验证实际 Host 通过适配契约驱动 Fake 模型与工具；测试没有另写一套 Agent 循环。
- 评审首个闭环的注释：公共头文件契约使用英文 Doxygen，核心实现注释解释非显然的顺序/不变量，相关不变量有测试，简单代码没有逐行冗余注释。分别记录解析／绑定、必要语义及与实现一致性的证据；生成文档可选，但注释验收不可用编译／运行测试替代。
- Host 可创建/销毁不透明模型状态，适配器私有数据不泄漏到公共接口。

### 通过条件

mukernel 单测与 Fake 驱动的 Host 端到端测试通过，编译器警告得到处理，可用的内存／未定义行为检查没有发现问题。M0 的生命周期、分阶段存储检查与提交预期都有对应运行证据，而不是只依赖 `memcpy` 探针或文字推演。mukernel 链接不引入网络、文件、进程或隐式堆分配依赖；离线 Host 不要求 OpenAI/libcurl。

公共注释还须完成独立的逐操作契约复核：以头文件中的输入输出、错误不变性、所有权／有效期、串行化和副作用说明判断调用者能否正确使用，再对照实现与相关测试。Doxygen 零警告只能作为解析／绑定证据，不能单独决定阶段通过。

此时只宣称“mukernel 与适配契约的离线主线已通过”，不宣称已经接入 OpenAI。

## 4. M2：接入 OpenAI adapter，复用同一 Host

这是第一次真实模型接入，不先完成所有工具再验证协议，也不新建 OpenAI 专用宿主循环。

### 工作项

- [x] 选择 yyjson 0.12.0（MIT），记录来源／哈希、严格解析和内存池边界，仅用于可选适配组件。
- [x] 建立独立 browser／device 登录、凭证缓存、显式刷新、本地状态／退出命令；覆盖状态校验、取消、超时、轮询、存储权限和并发刷新保护。真实授权另行验证。
- [x] 让 Codex 模型 adapter 实现 M1 已验证的模型契约，完成请求编码及 SSE 完整结果解析，与具体 HTTP 实现分开测试；不做流式动作执行。
- [x] 建立推理所需的可替换 libcurl HTTPS／SSE 传输：证书校验、超时、有界响应、可取消，不自动重试或降级；真实验证与离线 stub 证据分开记录。
- [x] 只在 OpenAI adapter 内维护 reasoning、加密内容、phase、原生历史及 ID 映射；Host 仍只管理规范化记录和不透明适配器句柄。
- [x] 按工具适配契约实现 `read_file` 的参数描述、路径处理、范围读取与容量约束，不绑定 OpenAI schema 外层结构。
- [x] 实现 `mu run` CLI 装配入口：任务、工作区、模型与认证配置、输出及 Ctrl-C，复用 `app/host.c`；凭证过期时要求显式刷新，不自动重放推理。
- [x] 只读阶段采用显式 `--allow-read` 授权所选工作区；缺少授权拒绝运行，工具层拒绝路径越界、符号链接及硬链接。写入／进程逐次授权仍属于 M3。
- [x] 增加合成协议 fixture，并用 OpenAI adapter + 假传输运行同一 Host，覆盖直接回答、函数调用、混合输出、多调用、失败、拒绝及非法响应。
- [x] 在用户完成账号授权并确认模型／预算／数据范围后，经同一 Host 完成两轮真实模型实验并记录结果（第 12 节）；不继续消耗本轮已用完的请求额度。

### 主线实验

1. 在临时工作区创建一个模型事先不知道内容的文本文件。
2. 让模型通过 `read_file` 读取并回答一个需要该内容才能回答的问题。
3. 记录模型工具调用、宿主真实读取结果、回传请求及最终回答之间的关联。
4. 用不同文件内容再次验证，排除固定回答或假工具结果。

### 必须验证

- 正确生成 strict schema，正确处理 UTF-8、转义、长度、JSON 尾随垃圾与资源限制。
- 不将 `response.id`、输出项 `id`、`call_id` 与内核请求 ID 混用。
- 工具调用和结果之外的必要协议项没有在第二次请求中丢失，且仅由 OpenAI adapter 解释和回传。
- 从 Fake 切换到 OpenAI adapter 只改变装配、配置与适配器内部；mukernel、通用 Host 与工具实现没有提供方分支。
- 非最终 commentary、空结果和截断响应不会被当作成功完成；不完整响应不执行动作，非法参数不执行对应工具。
- 401/403、429、5xx、超时、响应超限和取消在离线 transport stub 中可复现。
- 没有密钥时，默认构建与测试仍然可运行；真实模型实验不会被默认测试入口隐式触发。

### 通过条件

适配契约、协议及共用 Host 的确定性测试通过；至少一次真实“OpenAI adapter → 文件读取 → 模型回答”闭环通过，并保存模型 ID、请求模式、命令和脱敏结果。审查公共接口与 `app/host.c`，确认不暴露原生协议字段或分支。

若缺少凭证或模型权限，明确标记“离线适配测试通过，真实接入未验证”，不将 M2 标为完整完成。

## 5. M3：补齐工具适配器，完成编码 CLI 参考应用

### 工作项

- [x] 在 `adapters/tools/` 按工具契约实现 `write_file` 和 `edit_file`，编辑只允许唯一精确匹配；不在 CLI 中内嵌工具业务。
- [x] 在同一工具边界实现 `run_process` 的 argv/cwd、输出捕获、退出状态、超时及取消。
- [x] 完成写入与进程执行的逐次人工授权；非交互缺少授权时拒绝执行。
- [x] 防止密钥默认继承到子进程初始环境，关闭其他继承描述符；明确这不阻止同 UID 程序主动读取秘密，也不是进程沙箱。
- [x] 载入根 `AGENTS.md`，提供简短任务指令，不提前实现嵌套规则发现系统；来源、容量、错误及 user 级投影见第 18 节。
- [x] 将工具失败、权限拒绝和测试失败如实反馈给模型，允许它调整下一步，而不是由宿主假设如何恢复。
- [x] 验证动作执行后的结果保存与终止路径，不因失败而重复执行有副作用的命令。

上述实现的离线证据见第 17、18 节；第 19 节另记录 DeepSeek 指定模式在独立临时项目中的真实修复与 CLI 取消验收。M3 参考 CLI 通过条件已满足，不将其泛化为 Codex 或其他服务的真实编码能力。

### 主线实验

在临时小型 C 工作区放置一个已知缺陷与能暴露该缺陷的测试，让 Agent：

```text
查看代码和测试
→ 运行测试观察失败
→ 修改相关代码
→ 再次运行测试
→ 汇总文件变更与实际验证结果
```

真实调用不能保证每次选择完全相同的工具顺序，因此使用工件与验证结果判定成功，不把模型文本逐字匹配作为验收标准。验收方持有工作区之外的固定回归 oracle；Agent 停止后，由可信的验收 runner 对收集到的最终代码运行。Agent 可按授权修改工作区测试，但不能通过删除/放宽测试或改变测试入口来替代该独立验证。测试文件变更需单独审查。该 oracle 用于验收，不表示同进程/同用户的任意命令已被安全隔离。

### 必须验证

- 编辑零匹配、多匹配、目标变化或容量不足时，不部分修改文件。
- `..`、符号链接、路径边界及文件替换行为符合文件工具契约。
- 拒绝写入/执行后没有副作用，也没有隐式提权或替代执行通道。
- 非零退出码与 stderr 如实反馈；stdout/stderr 同时大量输出不会死锁。
- 输出截断有标志，超时和 Ctrl-C 能处理受管理的在途进程并回收资源。
- 取消与超时至少管理直接子进程及为该命令建立的专属进程组，回收输出管道并等待直接子进程结束；不承诺控制主动脱离该组的任意守护进程。
- 增加子进程后代持有输出管道时的超时/取消测试，验证 Host 不会无限等待管道 EOF；对超出管理边界的句柄由有界清理关闭并标记输出不完整。
- 传输或结果处理失败不导致同一个副作用动作自动重试。
- 环境变量、默认日志和测试 fixture 不泄露凭证。

### 通过条件

四个工具的确定性测试通过，并可由 Fake 与 OpenAI 通过相同 Host 调度；参考 CLI 在临时工作区完成真实修复与验证。保留原始测试结果、文件差异、后续测试结果和结束原因；最终回答不得声称运行了不存在的验证。

## 6. M4：可替换性验收与框架交付

这一阶段整合已有验证，不是第一次补安全和错误处理。

### 工作项

- [x] 完善共用 Host 的离线端到端测试，以 Fake 模型和 OpenAI adapter + 假传输分别装配，覆盖相同的授权、反馈、取消和终止契约。
- [x] 验证替换模型只调整适配器与装配，不修改 mukernel、通用 Host 或工具；不要求实现第二个真实提供方或迁移进行中的会话。
- [x] 整理独立小型验收工作区，不以修改 mu-harness 仓库本身作为唯一成功证据。DeepSeek 真实临时 C 项目、逐次动作确认及工作区外固定 oracle 已通过，见第 19 节。
- [x] 验证 mukernel、无 OpenAI 的离线 Host 测试和启用 OpenAI 的 CLI 可按需构建；已使用 GCC 与 Clang 检查当前 Linux 平台。
- [x] 使用可用的 sanitizer 与编译警告验证实现；不支持检查器的平台按 README 运行普通测试，不称为 sanitizer 验证。
- [x] 汇总完善各阶段同步维护的 README：依赖、构建、模型选择、认证、授权、实际测试命令、数据发送边界和已知限制。
- [x] 核对实现与设计一致；本轮合并重复应用策略，移除缺失规则时的歧义透传分支，不增加占位配置或兼容层。
- [x] 记录首版支持的平台、实际模型与参数，不泛化为“任何环境与任意 Codex 型号均已通过”。

以上工作项结合第 18 节离线矩阵与第 19 节真实参考任务，完成当前 Linux 环境的 M4 验收；不是发布／提交授权，也不代表任何服务、模型、libc 或平台均通过。真实编码和在途 HTTPS Ctrl-C 的服务范围仅为本轮授权的 DeepSeek；Codex 仍只有历史真实只读及离线编码证据。

### 最终验收矩阵

| 场景 | 核心证据 |
| --- | --- |
| 无工具直接回答 | 正常终止，不执行工具 |
| 读取文件后回答 | 工具结果影响后续回答，调用关联正确 |
| 创建/修改文件并运行测试 | 实际文件差异、真实进程输出和退出状态 |
| 工具失败后继续 | 错误反馈到模型，不伪造成功 |
| 权限拒绝 | 无未授权副作用，拒绝结果可见 |
| 取消与迟到结果 | 终止决定不可改写，通知只领取一次，外部资源按宿主契约处理 |
| 宿主不可继续失败 | 无新请求或伪造终止，失败出口不依赖已满的上下文，副作用证据可交还 |
| 预算/容量耗尽 | 内核结束与宿主失败区分明确，分阶段检查无越界和静默数据损坏 |
| API 或协议失败 | 原因可诊断，不部分执行动作、不隐式换模型 |
| 模型适配器替换 | Fake / OpenAI 共用 Host 与工具契约，只改装配和适配器实现 |
| 独立构建 | mukernel 与离线 Host 不要求编译或链接 OpenAI/libcurl |
| 协议状态隔离 | 原生历史、phase 与 call_id 映射只在 OpenAI adapter 中解释 |

首版交付必须区分三种结论：确定性测试通过、真实模型实验通过、未覆盖环境。真实模型表现不稳定时报告实测情况，不靠无限重试挑选成功记录。

## 7. 目标目录与构建边界

适配器已按模型接入、工具和共享机制归类，当前模块布局与扩展规则见[架构设计](design.md#41-module-layout)。以下列出主要入口；待后续阶段使用的 fixture 目录不提前创建：

```text
include/mu.h                 # Public mukernel API with the mu_ prefix
include/mu_adapter.h         # Minimal host/model/tool adapter contracts
include/mu_host.h            # Caller storage, authorization and host outcomes
mukernel/mu.c                # Microkernel state machine
app/host.c                   # Provider-independent execution flow
app/cli.c                    # Command routing, authentication and signal policy
app/run.c                    # Task assembly using the common Host
app/approval.c               # Per-action foreground terminal confirmation
app/context.c                # Root-rule snapshot and initial USER envelope
adapters/models/codex/       # Codex projection, endpoint binding and independent authentication
adapters/models/anthropic/   # Anthropic Messages projection and endpoint binding
adapters/models/protocols/chat_completions/ # Shared native Chat projection
adapters/models/kimi/        # Moonshot China endpoint and identity
adapters/models/glm/         # BigModel general API endpoint and identity
adapters/models/deepseek/    # Official DeepSeek endpoint and identity
adapters/models/doubao/      # Volcengine Ark Beijing endpoint and identity
adapters/models/gemini/      # Native generateContent projection and fixed endpoint
adapters/tools/local_tools.c # Static descriptions and routing; preserves read-only construction
adapters/tools/file_ops.c    # Shared workspace reads, writes and exact edits
adapters/tools/process.c     # Foreground process lifecycle and bounded observations
adapters/shared/             # Actual shared HTTP, JSON and POSIX output mechanisms
examples/minimal.c           # Minimal offline driver
tests/test_mukernel.c        # Microkernel state machine unit tests
tests/fake_adapters.c        # Fake models and tools using the same contracts
tests/test_host.c            # Offline end-to-end tests of the shared host
tests/test_codex.c           # Synthetic protocol fixtures through the same Host
tests/test_read_file.c       # Real temporary filesystem boundary tests
tests/test_mutations.c       # Mutations, races and injected filesystem failures
tests/test_process.c         # Real child processes, cancellation and cleanup
tests/test_approval.c        # Noninteractive denial and fresh terminal approval
tests/test_context.c         # Whole root-file reads, framing, limits and injected failures
tests/test_run.c             # Real CLI assembly with a credential-free Fake provider
tests/test_tool_loop.c       # Fake/Codex-stub C repair and an independent external oracle
tests/fixtures/              # Sanitized responses and small task artifacts
CMakeLists.txt               # mukernel, optional adapters and CLI targets
README.md                    # Usage and verification entry points
```

相关私有头文件按需要增加，不为每一个概念创建子库。

M1 已建立下面的验证入口；完整的优化构建、sanitizer 和直接编译命令见[验证入口](build.md#验证入口)：

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug
cmake --build build
ctest --test-dir build --output-on-failure

cmake -S . -B build-kernel -DMU_BUILD_HOST=OFF
cmake --build build-kernel
ctest --test-dir build-kernel --output-on-failure
```

第一组包含 Fake 驱动的 Host 测试，并不只测 mukernel；第二组只构建内核和内核测试。M2 的 `MU_BUILD_AUTH` 仅启用 Linux 认证；`MU_BUILD_CODEX` 包含认证、Codex 模型、文件工具和 `mu run`，要求共用 Host 开启。后续 `MU_BUILD_ANTHROPIC` 可独立启用 Messages 与同一 Host／工具，不要求 Codex 认证。后续五家也有独立的 `MU_BUILD_KIMI/GLM/DEEPSEEK/DOUBAO/GEMINI` 选项，均要求 Host，不要求 Codex 认证。独立 `MU_BUILD_TOOLS` 构建 Linux 四工具与离线测试，不需要模型、Host、libcurl 或 OpenSSL；开启 Host 才包含完整修复闭环测试。上述认证／服务／独立工具选项默认关闭，目前不存在 `MU_BUILD_OPENAI`／`MU_BUILD_CLI` 占位选项。

默认测试全部离线；真实模型测试必须另行显式运行。不要在配置或测试时自动下载依赖、发送源码或消耗模型额度。

## 8. 暂不排入主线的工作

TUI 已获后续开发授权，按 [TUI 专题设计](tui.md) 的 T0–T5 推进，实施记录见第 20 节；不改变 M0–M4 的历史验收范围。完整交互、多轮、流式展示和持久化各自分阶段验收，不把终端外壳当作全部完成。

流式展示、自动重试、原任务跨进程精确恢复、嵌套 AGENTS 规则及更多平台，仍按实测需求单独提出。Memory／上下文压缩及可追溯跨任务交接已获准作为后续独立主线，按 [Memory 计划](memory-plan.md) 分阶段实施；不扩大 v0.1 历史结论。提供方扩展的历史证据见第 13、15 节。Codex 传输使用 SSE，但首版不做增量展示／执行，必须完整验证后再向 Host 提交。

推迟的是额外实现，不是适配边界：最小契约、Fake 实现和可替换性验收从第一版起就必须存在。不设置“先完成庞大通用框架，再开始第一个可用 Agent”的阶段。

## 9. 实施记录格式

每个阶段用简短记录维护：

- 本次解决的问题与涉及文件。
- 对应契约或缺陷复现。
- 实际执行的构建/测试命令及结果。
- 真实模型实验使用的模型、参数、输入工件和脱敏结果。
- 未验证内容、阻塞项与下一项最小工作。

M2 已依次完成独立订阅授权、同一 Host 的 Codex 协议适配与假传输测试、有明确预算的真实模型实验。本轮模型和数据范围的确认不授权无限续跑；后续实验须另行约定预算。

## 10. M1 实施记录

### 10.1 首轮运行证据与结论更正

首次实现后，下列运行验证已通过，但当时未完成独立注释验收。此前将两者一起写成“M1 已实现并验证”的结论过宽；保留有效运行证据，不把它追溯当作注释合格的证明。

- 产出：三个公共头文件、`mukernel/mu.c`、`app/host.c`、Fake、离线示例、两组 C 测试、CMake 和 README；未引入第三方依赖。
- 调用契约：应用只装配函数表与调用者存储，调用 `mu_host_run`。Host 不解释提供方协议；内核没有适配器依赖或外部执行回调。规范化动作以模型请求 ID 与批内动作 ID 的组合关联。
- 主线证据：示例在工具值为 7／9 时分别回答 8／10；Host 测试核对请求序列、观察记录、后续模型输入和实际执行次数。
- 边界证据：内核测试覆盖状态、错配／重复／迟到、取消、预算／批次容量、所有短存储长度、偏移 arena、输入释放／修改、多批次和交错实例。Host 测试覆盖授权、参数拒绝、预留失败无副作用、错配不提交、提交违约停止、取消后观察仅作诊断，以及清理失败的句柄归属。
- 本轮验证环境：Linux，GCC 11.4.0，CMake 3.22.1。按 README 执行 Debug、Release、ASan/UBSan 和独立内核构建／测试，以及直接 `cc -std=c99` 编译测试。Debug／Release／sanitizer 均为 2/2 CTest 目标通过；内核独立构建为 1/1 通过。严格编译警告作为错误处理，sanitizer 检查包括泄漏检测。
- 依赖检查：`nm -u build-kernel/libmukernel.a` 仅见标准内存函数及该工具链注入的栈保护检查符号，没有堆分配、网络、文件或进程调用。
- 未验证：OpenAI／HTTP／JSON、文件与进程工具、真实取消中止、第二个编译器和其他目标平台。`MU_RUNTIME_ERROR` 为保留原因，没有凭空增加可触发它的恢复路径或伪造测试覆盖。
- 当时的准确结论应为“离线运行测试通过，公共契约注释尚未完成完整验收”；本轮补齐证据如下，真实提供方可替换性与真实任务仍由 M2–M4 验收。

### 10.2 公共契约注释修复与复核

- 范围：三个公共头文件、内核／Host 的关键局部原因注释、Host 契约回归测试，以及可选的 `docs/Doxyfile` 检查入口。没有新增公共接口或运行机制；修复前后头文件与两个生产源文件的预处理 C token 序列相同。
- 已修复：`mu_host.h` 的 `@file` 错误绑定；公共类型／成员与回调说明缺口；`open` 成功必须交付非 NULL 句柄的遗漏；“每个回调最多一次”与取消查询可重复的矛盾；`mu_record_t` 被误称为仅含已提交历史。参数、返回值、借用边界、失败不变性和清理所有权分别绑定到对应对象，而非只留在结构体总述。
- 解析证据：Doxygen 1.9.1，运行 README 中的独立检查入口。修复前因错误的 `@file` 参数返回失败，修复后零警告；XML 核对确认 3 个文件、6 个导出函数、11 个回调、17 个结构体及其公开成员具有绑定说明，函数／回调的参数文档与签名对应。警告数不当作语义缺陷数。
- 语义复核：先只读头文件回答下表的调用问题，再对照实现与测试；表格指向证据，不另维护契约副本。

| 公共操作／数据 | 复核问题 | 实现与运行证据 |
| --- | --- | --- |
| `mu_storage_size`、`mu_init` | 容量单位、零值、溢出、对齐、失败输出不变与重新初始化的前提是否可知？ | `mukernel/mu.c`；`test_storage_and_arguments`、`test_offsets_and_instances` |
| `mu_feed` | 可接受的阶段、请求 ID、联合体选择、输入复制、批次完整检查、预算与终止是否明确？ | `test_direct_and_errors`、`test_invalid_decisions`、`test_budgets_and_capacity`、`test_cancellation` |
| `mu_next`、`mu_get_status` | 一次领取、粗粒度状态、FINISH 决定／交付、输出借用和错误不变性是否分开？ | `test_direct_and_errors`、`test_serial_and_borrows`、`test_storage_and_arguments` |
| 模型 `open/prepare/commit/discard/close` | 成功句柄、预留上界、暂存／提交边界、失败后的丢弃与未释放句柄归属是否可知？ | `app/host.c`、Fake 的缓冲区覆写；`test_open_requires_nonnull_state`、`test_mismatches_and_commit_failures`、`test_cleanup_ownership` |
| 工具 `open/validate/execute/close` | 校验是否无动作副作用，执行是否须授权，普通工具失败与无合法观察是否区分，失败是否重放？ | `test_authorization_and_validation`、`test_reservation_failures`、`test_adapter_and_initialization_failures`、`test_open_requires_nonnull_state`、`test_cleanup_ownership` |
| 取消查询、授权回调 | 可空性、重复查询、取消保持、非抢占边界，以及授权后仍可取消是否明确？ | `test_cancellation`、`test_authorization_and_validation`、`test_repeated_queries_without_reexecution` |
| `mu_host_run`、存储／结果／记录视图 | API 返回与运行结果、未提交诊断、字段有效条件、调用者存储和清理失败所有权是否可区分？ | `test_observation_changes_answer`、`test_invalid_top_level_arguments`、`test_cancellation`、`test_cleanup_ownership` |

- 新增测试记录既有行为，而非修复运行缺陷：模型和工具的 `open` 返回零但句柄为 NULL 均拒绝；适配器在同一模型请求内查询两次取消，仍经同一个 Host 完成，模型请求 ID 为 1／3、工具请求 ID 为 2，工具执行一次。
- 本轮运行回归：按 README 重新执行 Debug、Release、ASan/UBSan（含泄漏检测），各 2/2 CTest 目标通过；独立内核 1/1、直接 C99 编译测试和三个公共头文件独立 C99 编译通过。普通及 sanitizer 示例仍输出 8／10；内核未引入新链接依赖。
- 验收判断：本轮已分别取得运行回归、注释解析／绑定及人工契约一致性复核证据，已确认的注释问题关闭。复核不是形式化证明，真实提供方、真实 I/O 取消及未覆盖平台仍未验证；不据此推进或宣称完成 M2–M4。

## 11. M2 认证实施记录（2026-12-09）

本轮根据用户确认调整真实接入路线：使用 mu 独立的 Codex browser／device 登录，不委托 Pi／Codex Agent，也不共享其缓存。认证与推理的服务端点、协议、权限不同于原公共 API Key 方案，因此同步修订接入文档；不把换认证头视为已实现模型适配。

### 11.1 范围与契约复核

- 新增 `adapters/auth.{h,c}`、`auth_posix.{h,c}`、`app/auth_store.{h,c}`、`app/cli.c`，以及两个认证测试目标。`MU_BUILD_AUTH` 默认关闭，默认构建仍不依赖第三方库或网络。
- 引入固定版本 yyjson 0.12.0（MIT），保留上游源文件和许可证，记录来源、哈希与解析限制；libcurl 和 OpenSSL Crypto 使用系统库。没有自建 JSON／密码算法或通用多提供方认证框架。
- 认证协议通过同步 I/O 回调测试，Linux 后端执行同一协议函数；没有为测试另写登录状态机。内核、共用 Host、三个公共头文件、Fake、原有测试、`AGENTS.md` 和 `.pi/settings.json` 与实施前快照逐字节一致。

| 模块／契约 | 核对及证据 |
| --- | --- |
| browser | 随机 PKCE/state、完整回调关联、重复／缺失／错配 state、错误 origin、裸 code、NUL／无效转义均有测试；失败不换取 token，不改输出 |
| device | pending、slow_down、拒绝、总期限、取消和 5xx 停止有测试；body 使用 JSON 编码，不拼接未转义标识；不切换登录方式 |
| refresh／缓存 | 单次刷新、允许前后凭证原位替换、失败输出不变；严格 JSON／UTF-8、重复关键字段、过大输入、短输出和整数溢出测试 |
| Linux I/O | 校验证书，不重定向、不重试；回环请求、手动输入、伪终端关闭／恢复回显、取消、满输出管道、超时和恢复失败测试；端点限定在认证域名 |
| 私有存储 | 目录／文件权限、符号链接、硬链接、FIFO、超限文件、Git 工作区位置、独占锁、临时文件冲突及刷新替换测试 |
| 持久化失败 | 通过测试程序的链接器 `--wrap` 注入 fsync 失败：替换前旧凭证保留，替换后返回 DURABILITY 且新凭证已可读取；退出同步失败不假称文件未删除 |
| 隔离与权限 | `status` 不访问网络；`logout` 不撤销服务端 grant；认证 CLI 不运行 Host／工具、不发送推理请求；不读取其他应用凭证 |

认证模块的头文件也加入可选 Doxygen 检查。人工核对参数、所有权、错误不变性、输出有效期、alias 许可、取消与 cleanup；终端／输出标志恢复失败必须可见，不能把“取消了”当作成功恢复本地 I/O 状态。零警告仍不等于语义证明。

### 11.2 实际验证

环境：Linux、GCC 11.4.0、CMake 3.22.1、libcurl 7.81.0、OpenSSL 3.0.2、Doxygen 1.9.1。

- 按 README 配置 `build-auth`（Debug）、`build-auth-release`（Release）及 `build-auth-sanitize`（Debug + ASan/UBSan），均启用 `MU_BUILD_AUTH=ON`；构建、严格警告和 CTest **4/4** 通过。sanitizer 使用 `ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1`。
- 默认 Debug 构建／CTest **2/2**，独立内核 **1/1**；离线示例仍回答 8／10。`nm -u build-kernel/libmukernel.a` 仍仅见 `memcpy`、`memset`、`__stack_chk_fail`。
- 三个认证构建的 CLI 参数检查、无凭证状态、幂等退出及帮助命令通过；这些检查使用临时目录，不触发登录或网络。
- `doxygen docs/Doxyfile` 通过，认证新增头文件零警告；XML 审核确认当前 19 个函数与 19 个回调的说明已绑定、参数文档匹配签名。6 份 Markdown 的 43 个本地链接／锚点、`git diff --check`、新增代码注释语言／空白检查和既有文件保护核对通过。

上述是认证阶段当时取得的离线协议和本机 I/O 证据，不是服务端认证通过，更不是 GPT 闭环通过。当时真实授权、推理适配、模型权限、预算和任务数据范围仍是后续条件；SSE 和文件工具尚未实现。后续实际进展分别记录于第 11.4、12 节，不将后来的证据追溯为此前已完成。

### 11.3 真实授权交接

认证实现阶段未发起真实登录或模型请求。用户须通过 `mu auth login device` 或 `mu auth login browser` 完成授权。不得把凭证、完整回调 URL 或授权码贴进对话；模型实验在确认模型及预算后另行进行。

### 11.4 首次真实认证验证（2026-12-09）

- 用户要求开始真实验证后，执行 `./build-auth/mu auth status`：返回 1，报告 mu 尚无本地 Codex 凭证；未读取 Pi／Codex 缓存。
- 执行 `./build-auth/mu auth login device`，真实设备授权请求成功取得验证码及固定验证网址，程序进入有界等待。验证码只用于本次交互，不写入仓库记录。
- 15:00 UTC 检查时，登录进程仍在等待用户授权。当前证据仅覆盖真实 HTTPS 请求、设备授权响应解析和提示输出；尚未确认 token 交换、凭证保存或模型权限，未发送推理请求。
- 15:19 UTC 用户报告设备授权失败并怀疑过期。核对首次运行日志为 `authentication timed out`，退出码为 1，登录进程已结束；此前转告的验证码与程序输出一致。客户端超时已确认，但仅凭此不能断定网页报错的唯一原因。按用户要求重新发起一次 device 登录，不修改期限、协议或切换登录方式。
- 15:20:36 UTC 发起第二次 device 登录；用户随后确认已授权。15:21:35 UTC 检查：进程已结束，退出码为 0，日志报告凭证已保存且未发送模型请求；`./build-auth/mu auth status` 返回 0，显示本地凭证未过期，模型权限／配额未检查。
- 仅检查存储元数据：mu 凭证目录 0700、文件 0600，属主匹配当前用户，均不是符号链接；未输出凭证正文。由此确认真实 device 授权、token 交换及本地保存路径通过，但不推断 browser、刷新、模型权限或真实 Agent 闭环已通过。当时推理适配和任务 CLI 仍待实现，未发送推理请求。

## 12. M2 只读闭环实施与真实验收（2026-12-09）

### 12.1 范围与依据

用户确认使用 `gpt-6-astra`、最多 4 次模型请求、仅发送新建临时测试数据，不发送仓库内容。先用同一 Host 的离线响应 fixture 验证控制路径，再进行两轮独立只读任务；没有通过 Pi／Codex CLI 执行 Agent，也没有创建提供方专用循环。

- `adapters/codex.{h,c}`：`store:false`、developer/user 输入、strict 函数 schema、有界完整 SSE、原生历史投影及请求／调用 ID 映射。模型失败是规范化决策，不伪造工具成功或内核完成。
- `adapters/codex_http.{h,c}`：固定 HTTPS 端点、认证头、证书校验、响应容量、协作取消、总超时和请求次数预算；无重试／端点或模型降级。
- `adapters/read_file.{h,c}`：JSON 参数校验与 Linux 描述符逐组件遍历，拒绝越界、符号链接／多硬链接／非普通文件。最终实现通过 O_PATH 检查类型，再由 `/proc/self/fd` 重开同一普通文件，避免仅为拒绝 FIFO 而激活读端；范围输出报告长度和 more。不是进程沙箱或文件系统快照。
- `adapters/json.{h,c}`：协议和工具实际共用的严格、有界 JSON helper；认证既有实现不因形似而重构。yyjson 上游源码／许可证不变，无新依赖。
- `app/run.{h,c}`：只装配现有 `mu_host_run`，明确模型／工作区／读取授权和预算；CLI 统一安装信号处理器。没有自动读取仓库规则／源码，也不自动刷新或重试推理。
- 正常公开内核／Host 契约未改变；新增适配器通过相同函数表调用。M1 源码、公共头文件及原测试保持原样。

### 12.2 契约与离线证据

| 边界 | 复核与测试证据 |
| --- | --- |
| 完整决策 | SSE BOM、LF／CRLF、多 data 行、注释、terminal／DONE；不完整帧、尾随垃圾、失败／incomplete、重复 terminal、错配 response ID 均失败，无工具执行 |
| 输出分类 | 直接完成、refusal、reasoning／commentary 与调用混排；只有非最终或空白文本不算完成；未知执行项使整批失败 |
| 关联／提交 | `call_id` 与 output item ID／kernel request ID 分离；私有历史只在 commit 切换，保留 encrypted_content 和 phase；重复原生调用 ID 不重新执行 |
| 真实反馈 | 同一 Host + Codex adapter + 假传输 + 真实 read_file；文件值 7／9 时，第二轮 mock 决策从实际观察得出 8／10；多调用分别关联观察 |
| 授权与错误 | 未知工具、非法参数不调用 execute，错误反馈给后续决策；拒绝授权生成 denied；取消后不提交待处理模型输出 |
| 容量 | 64 KiB 输出恰好通过、超一字节失败；超过 8 个调用不提交部分批次；超大传输长度和容量错误不产生动作；不隐式截断 |
| 传输失败 | 401/403、429、5xx、超时、取消、容量和预算通过 stub 复现；原生传输预算／取消／头注入防护在网络前拒绝 |
| 文件 | 范围／EOF／more、零与超大长度、整数边界、路径穿越、重复键、符号链接／硬链接／FIFO、NUL、UTF-8 切断、转义最坏情况与取消 |
| 生命周期 | open 部分初始化可释放，prepare 输出由适配器持有至 commit/discard，Host 在释放前复制；commit 无 I/O／新分配，close 明确归还资源 |

按 README 入口构建 `build-codex`、`build-codex-release`、`build-codex-sanitize`，均启用 `MU_BUILD_CODEX=ON`。GCC 11.4.0 严格警告及 Debug／Release／ASan+UBSan 各 **6/6** CTest 通过，sanitizer 含泄漏检测。Doxygen 覆盖新增模块契约，零警告；XML 确认 27 个函数、20 个回调的说明及参数绑定，5 个新增头文件独立 C99 编译通过。解析／绑定之外仍按上表人工对照实现与调用流程。默认 Debug **2/2**、仅认证 Debug **4/4**、独立内核 **1/1** 回归通过，示例仍回答 8／10；内核未新增外部符号。相对 `/tmp/mu-model-before.DUOVIO`，M1／认证源码、既有测试、`AGENTS.md` 与 `.pi/settings.json` 逐字节未变。6 份 Markdown 的 44 个本地链接／锚点、围栏、英文代码注释、空白与依赖原文件 SHA-256 检查通过。三个 Codex 构建及仅认证 Debug 的 CLI 帮助、隔离空缓存 status／logout、授权缺失／无效预算／无凭证失败路径通过；全部不发送模型请求。`MU_BUILD_CODEX=ON` 与 `MU_BUILD_HOST=OFF` 的组合按契约在 CMake 配置时拒绝。

### 12.3 两轮真实实验

请求模型 ID：`gpt-6-astra`。没有持久化服务端返回的版本别名，故不据此断言后台具体 checkpoint。模式：Codex `/backend-api/codex/responses`、`store:false`、`stream:true`、`parallel_tool_calls:false`、请求 encrypted reasoning、无 temperature／reasoning effort／max_output_tokens 覆盖。额度：每轮 `--requests 2 --steps 3`，两轮后停止。

每轮通过同一个命令入口运行，工作区为仓库外新建目录：

```sh
./build-codex/mu run --model gpt-6-astra --workspace "$TEST_WORKSPACE" \
  --allow-read --requests 2 --steps 3 -- \
  'Use read_file to read sample.txt with offset 0 and length 4096. Add 1 to its number and copy its seal exactly. Reply with only VALUE=<result>;SEAL=<seal>. Do not guess file contents.'
```

Python 仅用于生成两个临时文件、调用可执行程序以及比较独立 oracle，不参与模型协议、工具结果生成或 Agent 调度，也不是 mu 的运行依赖。oracle 放在工具工作区外；任务未提供数字和 seal，只有路径与所需计算。

| 实验 | UTC 时间 | 文件中的 number | 合成 seal（无认证用途） | 模型最终回答 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | 15:50:09–15:50:16 | 801420 | `b10ceda78a3bfccf7398096e` | `VALUE=801421;SEAL=b10ceda78a3bfccf7398096e` | 独立 oracle 完全匹配，CLI 退出 0 |
| 2 | 15:52:30–15:52:36 | 948400 | `1dfe1664c5315baab12a9035` | `VALUE=948401;SEAL=1dfe1664c5315baab12a9035` | 独立 oracle 完全匹配，CLI 退出 0 |

两轮各自记录相同的控制链，数据不同：

```text
model_http_attempts=2 last_http_status=200 host_api=0
decision request=1 kind=0 bytes=0
proposed model_request=1 action=1
observation request=2 model_request=1 action=1 status=0 bytes=115
decision request=3 kind=1 bytes=42
host_kind=0 host_error=0 stage=4 has_finish=1 finish=0
```

此处 kind=0／1 分别对应 ACTIONS／COMPLETE，observation status=0 对应工具 OK，finish=0 对应 COMPLETED。stage=4 为正常清理位置，不是失败；必须联合 host_kind／host_error 判断。

- 临时证据目录：`/tmp/mu-real-codex-d39jipmr/`，包含命令、stdout、脱敏元数据 trace、退出码、两个工作区及工作区外的 oracle；不包含 token 或原始 SSE／推理内容。
- 两个输入文件 SHA-256 分别为 `fa6e1430980c4b3a065b112cff5bdfbba62d4ba73a5c1b22e0eddcdaa44f4060` 和 `1547dc5d14d98768e8edcee32f0da3c35855c6322cab4a46266030ffa6c4e52f`。
- 合计记录 **4 次应用层 HTTP 尝试**。第一轮使用 libcurl 默认版本协商，随后显式固定 HTTP/1.1，避免 HTTP/2 REFUSED_STREAM／GOAWAY 内部重发绕过计数；回归后第二轮验证该模式。未抓取第一轮底层流重发证据，不能将应用计数称为物理网络请求总数证明；没有发现额外重发的证据。
- 两轮之后补充传输错误／零长度访问边界、reasoning 已知元数据校验及文件类型检查修复，仅做离线回归，不再消耗模型额度；最终加固版本未重跑真实模型。没有改模型、重试失败推理、读取项目文件或推进写入／进程任务。

### 12.4 实测后文件边界复核

旧实现在返回非普通文件错误前，曾短暂以 `O_RDONLY` 打开 FIFO；这会产生 `IN_OPEN`，也可能唤醒另一个进程的写端，不能用“最终未读取数据”证明无影响。先新增确定性 inotify 回归用例，`./build-codex/test_read_file` 在原实现的“应无 IN_OPEN”断言失败，随后才修复。

仅增加 `fstatat` 预检查仍有路径类型替换竞态；因此最终分量以 Linux O_PATH 取得引用，fstat 确认普通单链接文件后，通过 `/proc/self/fd/<fd>` 打开同一 inode，而不重查用户路径。新增平台前置条件随头文件／README 同步，缺失时错误可见，无不安全降级。修复后原失败用例与同一 Host + 假传输 + 真实文件反馈均通过；未删除原断言。

### 12.5 验收边界

M2 最小只读闭环通过：真实模型决策 → 已授权真实读取 → 观察反馈 → 再次决策 → 与独立 oracle 一致的完成。成功是本次具体任务的证据，不是任意任务／平台／模型的保证。实际 browser 登录、刷新轮换、在途 HTTPS 取消／错误及超限传输、断电／跨文件系统持久性、其他编译器与平台仍未验证；相关离线 stub 不替代这些实测。M3 编码修改与进程工具、M4 整体验收尚未完成。

## 13. 多提供方统一接口实施记录

### 13.1 范围与依据

用户确认按统一抽象方案实施后，直接采用已有 `mu_model_adapter_t`，以第二个差异明显的原生协议检验边界，不新增模型基类、万能凭证或插件注册。范围为 CLI 服务选择、Anthropic Messages、有证据的推理 HTTPS／终端输出共性及离线验收；不扩展 M3 工具，不发送真实模型请求。

实施前快照为 `/tmp/mu-provider-before.HHFEhT`。官方 Messages、API 概览和版本文档下载到 `/tmp/mu-anthropic-research.F6iYEx/`；实现固定版本 `2026-10-21`，支持模式与官方链接维护于 [providers.md](providers.md)。文档研究不作为真实接入证据。

### 13.2 实现与契约变化

- `adapters/anthropic.{h,c}`：直接实现已有生命周期，非流式完整 JSON，文本、客户端调用／观察、原生 ID、thinking／signature／redacted-thinking 投影；完整校验后才交付决策，commit 无新分配或 I/O。
- `app/provider.{h,c}`：CLI 私有的配置／凭证所有者，返回原有模型 descriptor。`app/run.c` 不再加载 Codex 凭证或使用 `MU_CODEX_*` 作为内核预算；仍只调用同一个 `mu_host_run`。
- `--provider` 显式选择服务，省略保持原 Codex 含义；不可用时失败，无隐式切换。Anthropic 从 mu 专属环境变量复制 Developer API key／可选 workspace ID，不读取任何客户端缓存。`--max-tokens` 仅该提供方支持，其余明确拒绝。
- `adapters/http.{h,c}`：提取两个推理传输实际共同的 TLS、HTTP/1.1、时间、容量、取消和计数规则。各自的端点、认证头和响应协议仍独立。适配层 `mu_codex_io_result_t`／`MU_CODEX_IO_*` 改为 `mu_http_result_t`／`MU_HTTP_*`，post 使用公共传输 typedef；Codex 传输预算位于 `http` 字段。未承诺旧适配层 ABI，不增加兼容宏。
- `adapters/posix_output.{h,c}`：提取 CLI 与认证已共用的一秒输出机制及单调时钟，避免 Anthropic 单独构建也依赖 Codex 认证；`auth_posix.c` 保留原认证返回类型并映射结果，不修改 OAuth／存储流程。
- 默认构建不变；`MU_BUILD_ANTHROPIC` 可独立启用，也可与 Codex／认证组合。工具与 JSON helper 不再由 Codex 开关独占。
- 本轮快照核对：`include/` 三个公共头文件、`mukernel/mu.c`、`app/host.c`、`auth.c`、文件工具、原内核／Host／认证／文件测试、`AGENTS.md` 和 Pi 设置未变；原 Codex 测试仅随传输类型和字段迁移，保留原断言。新增契约测试不替换既有测试。

### 13.3 确定性行为验证

- `tests/test_models.c`：对每个已编译模型运行共同契约。实际 `read_file` 的文件从 7 改为 9，下一轮输出从 8 改为 10；关联链为模型 1 → 动作 2 → 模型 3，断言规范化记录和真实观察内容。没有另建 Agent 循环。
- 同一套测试覆盖授权拒绝、取消前／后、预留失败（HTTP 次数为零）、内核动作预算、各传输失败类及 401/403/429/5xx、重复原生调用拒绝、独立实例、输入借用、commit 无传输、discard 不发布及缺失／错配／重复观察。
- Anthropic 专项覆盖多个调用、错误与未知工具反馈、拒绝混合调用、截断／pause／上下文耗尽、空白／thinking-only、未知内容块、非法 JSON／重复键／NUL、签名和内容块顺序、原样 schema 保留、64 KiB 输出边界、8／9 动作边界、私有历史容量耗尽。Codex strict 与 Anthropic 非 strict schema 的不同规则有明确断言。
- `tests/test_http.c`：使用 GNU 链接器 `--wrap` 拦截 libcurl setopt／perform／getinfo。生产预算、缓冲、进度函数及厂商头构造均执行；检查固定端点、凭证不串服务、版本／workspace 头、TLS 配置、超时、取消、精确容量／乘法溢出、setup／getinfo 错误及不重试。没有真实 DNS／TLS／HTTP；所有凭证为合成值。
- `tests/cli.cmake`：受控环境、缺失工作区和不存在的隔离缓存，检查帮助、服务不可用／无回退、授权缺失、数值／重复参数、无网络 Host 打开失败与不回显秘密；不是命令行真实推理实验。

### 13.4 实际验证入口与结果

按 README 的 CMake／CTest 命令执行：

| 配置 | 结果 |
| --- | --- |
| 双提供方 Debug：`build-providers` | 9/9 |
| 双提供方 Release：`build-providers-release` | 9/9 |
| 双提供方 ASan+UBSan：`build-providers-sanitize`，含泄漏检查 | 9/9 |
| Anthropic-only Debug：`build-anthropic` | 6/6；`nm` 未发现 `mu_auth_*`／`mu_codex_*` 符号 |
| Codex-only Debug：`build-codex` | 9/9 |
| Auth-only Debug：`build-auth` | 4/4 |
| 默认 Debug／独立内核 | 2/2、1/1；示例仍输出 8／10 |

`nm -u build-kernel/libmukernel.a` 仍只见 `memcpy`、`memset`、`__stack_chk_fail`。Anthropic 与 `MU_BUILD_HOST=OFF` 的组合在配置时明确拒绝。新增／调整的 8 个适配层与装配头文件独立严格 C99 编译通过；yyjson 三个上游文件哈希不变。

`doxygen docs/Doxyfile` 无警告，XML 说明绑定核对覆盖 36 个函数和 20 个回调；另从调用者角度复核配置与状态所有权、输出借用、错误发布、取消、无 I/O commit、服务凭证绑定及清理顺序。生成检查与行为测试分别取证。

### 13.5 验收边界

现有统一接口足以容纳两个原生协议，无须修改内核或 Host 公共契约。**Anthropic 仅通过离线验收**，未验证真实 API key、模型权限、版本兼容、thinking 模式或真实任务结果；libcurl 边界拦截不是实际网络取消／TLS 故障验证。

没有新增登录、刷新或模型请求；第 12 节的 4 次额度仍已用完。先前 Codex 实测不能追溯证明本轮共享传输与装配修改已通过真实服务。任何后续实验须重新确认模型、服务、数据范围及预算。Gemini／DeepSeek／Kimi／GLM、运行中切换、自动故障转移及 M3–M4 均未因此视为完成。

## 14. 适配器目录归类记录

用户确认按职责和具体接入实现组织目录后，迁移现有 20 个适配层源码／头文件，不增加厂商、工具、接口、构建目标或运行机制。迁移前快照为 `/tmp/mu-layout-before.qr6tludp/source/`，同一目录保留构建日志与预处理对比工件。

| 原平铺位置 | 当前目录；文件名不变 |
| --- | --- |
| `adapters/` 下的 `codex`、`codex_http`、`auth`、`auth_posix` 源码／头文件 | `adapters/models/codex/` |
| `adapters/` 下的 `anthropic`、`anthropic_http` 源码／头文件 | `adapters/models/anthropic/` |
| `adapters/` 下的 `read_file` 源码／头文件 | `adapters/tools/` |
| `adapters/` 下的 `http`、`json`、`posix_output` 源码／头文件 | `adapters/shared/` |

跨模块 include 改为相对 `adapters/` 搜索根的限定路径；同目录引用保持短名称。同步更新 CMake 源文件路径、Doxygen 输入、README 和当前架构／使用文档；不保留旧路径转发头，不扩大叶目录搜索路径。`app/provider.c`、`app/auth_store.c` 和测试位置不变；认证与推理仍由原有独立目标控制。第 10–13 节保留当时的文件名与验证结论，不追溯改写历史证据。

验证依据与结果：

- 迁移前后双提供方 Debug 均为 **9/9**；从实际 `compile_commands.json` 提取编译参数，使用编译器 `-E -P` 比较 **26 个第一方编译单元**，输出逐字节相同。
- 快照核对 **47 个 C 源码／头文件**（包含未改动的纳入仓库依赖）：除了 include 路径没有内容变化，测试断言、公共契约注释和运行逻辑未改。CMake 文件归一化源路径后与快照完全一致，目标、依赖、选项和测试命令未变。其余原文件仅修改批准范围内的构建／文档；`AGENTS.md`、Pi 设置、内核与通用 Host 保持原样。
- 按 README 的配置、`cmake --build ... -j2`、`ctest --test-dir ... --output-on-failure` 执行以下回归；sanitizer 使用 `ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1`。

| 配置 | 结果 |
| --- | --- |
| 双提供方 Debug／Release／ASan+UBSan | 各 9/9 |
| 全新目录 `build-layout-providers`，双提供方 Debug | 9/9，不依赖旧对象文件 |
| Codex-only／Anthropic-only Debug | 9/9、6/6 |
| Auth-only Debug | 4/4 |
| `build-layout-auth-nohost`：`MU_BUILD_AUTH=ON`、`MU_BUILD_HOST=OFF` | 3/3，认证不依赖模型或 Host |
| 默认 Debug／独立内核 | 2/2、1/1；示例仍为 8／10 |

Anthropic-only 可执行文件未发现 Codex／认证符号，Auth-only 可执行文件未发现 Host／模型入口符号；内核未定义符号仍只有 `memcpy`、`memset`、`__stack_chk_fail`。分别启用 Codex 或 Anthropic 并关闭 Host，均在 CMake 配置时按原契约拒绝。

`doxygen docs/Doxyfile` 无警告；XML 核对 16 个当前头文件路径、36 个函数及 20 个回调的说明／参数绑定。上述 16 个头文件逐个独立严格 C99 编译通过。迁移不新增契约语义，既有契约正文未改，不以路径检查替代此前的行为验收。

本轮只执行离线构建／测试，不发起真实登录、刷新或模型请求；Anthropic 真实服务、其他模型及 M3–M4 的未验证边界不变。

## 15. Kimi／GLM／DeepSeek／豆包／Gemini 扩展

### 15.1 范围与选择依据

用户要求继续接入五家厂商。实施前快照为 `/tmp/mu-five-providers-before.nq3lp9y6/source/`；官方 API 文档与火山方舟官方 SDK 参考资料在 `/tmp/mu-five-providers-research/`。先明确具体服务：Moonshot 中国站、智谱通用开放 API、DeepSeek 官方 API、火山方舟北京区、Google Gemini Developer API。未实现 Coding Plan、Z.ai、BytePlus、AK/SK、Vertex AI、网页订阅登录或任意 base URL。固定端点、认证变量和文档来源见 [providers.md](providers.md)，不将品牌名当成全部产品的兼容承诺。

四家 Chat 接口在文本／客户端函数调用主线上有实际共同结构，因此建立一份 `models/protocols/chat_completions/` 实现，服务目录仅绑定自己的固定端点与身份；Gemini 独立实现 generateContent。所有实现直接返回既有 `mu_model_adapter_t`；没有新的 Provider 函数表、Agent 循环、协议注册框架或自动降级。默认构建仍离线、零第三方依赖，新增服务可单独启用。

### 15.2 实现与契约复核

- 新增两种原生协议投影和五个固定服务传输；CLI 装配只复制选定的 `MU_<SERVICE>_API_KEY`，不读取其他客户端缓存或通用 fallback key。Gemini 校验裸模型 ID，密钥只放专属头，不放 URL。
- `max_tokens`／`maxOutputTokens` 按原生协议映射，CLI 默认 4096、可设 1..65536；Codex 仍拒绝该选项。不覆盖模型 thinking／sampling 默认值，不声称令牌计量或费用上限统一。
- Chat 完整校验后才交付动作，保留原生调用 ID、reasoning_content 和 encrypted_content；Gemini 保留 parts 顺序及 thought signatures，对可选 ID 分别采用 ID／调用位置关联，结果按原调用顺序回传。私有推理不进入公开答案、日志或工具参数。
- commit 只切换预建历史与映射，无新分配／I/O；discard 不发布。字段／停止原因不支持、截断、关联缺失、重复 ID、输出／历史容量耗尽均显式失败，不执行部分动作。
- 实际共享机制仅新增有界 API-key 头构造／清理及递归 JSON 值检查；后者用于新协议参数／schema，限制 64 层、每对象 64 个键，避免重复键歧义和无界 C 栈消耗。既有 HTTP／JSON 入口行为不变，不重写 OAuth、工具或 Host。
- 从头文件核对配置借用至 close、输出借用至 commit/discard、失败输出有效性、串行与取消前提，再对照生产实现和以下测试；文档解析与行为验证分别取证。

### 15.3 确定性测试与构建

- 扩充 `tests/test_models.c` 的同一契约入口；新协议也经同一个 Host 和真实 read_file，7／9 分别导致 8／10，记录模型 1→工具 2→模型 3。覆盖真实读取失败反馈、授权拒绝、取消前后、HTTP 失败、预留／容量、实例隔离、提交／丢弃、输入借用和错配／缺失／重复观察。既有 Codex／Anthropic 断言保留。
- 新增 `tests/test_chat_gemini.c`：直接完成与调用、各停止原因、合法拒绝混合调用、未知执行内容、多候选、无效 JSON／重复键／NUL／参数、可选调用 index、Gemini 无 ID 同名多调用及逆序观察、签名回传；64 KiB 输出、8／9 动作、私有历史、64 层和 64／65 键边界。
- 扩充 `tests/test_http.c`：通过 libcurl 拦截检查五家生产端点／头绑定、预算、取消、非法／精确容量 key、Gemini URL 注入拒绝；从真实 provider 装配到 adapter.prepare／生产 transport，核对模型、令牌值及复制 key 在环境值移除后的生命周期。模拟返回非法正文时明确失败、不执行动作；不调用真实 DNS／TLS／模型服务。
- CLI 测试为五家显式设置合成 key、缺失工作区和隔离缓存，验证已编译／未编译入口、无回退、数值范围、零 HTTP 和不回显秘密。
- 首次 Gemini-only 编译暴露旧 HTTP 测试在没有 Codex／Anthropic 时的未使用局部变量；只将这些声明归入对应编译条件。没有删除断言、关闭警告或跳过有效用例。

按 README 的 CMake、构建和 CTest 入口验证，仍为 GCC 11.4.0／Linux；sanitizer 使用 `ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1`：

| 配置 | 结果 |
| --- | --- |
| 七家全量 Debug／Release／ASan+UBSan | 各 10/10 |
| Kimi-only／GLM-only／DeepSeek-only／Doubao-only／Gemini-only Debug | 各 7/7 |
| 原 Codex＋Anthropic Debug／Codex-only | 各 9/9 |
| Anthropic-only／Auth-only | 6/6、4/4 |
| 默认／独立内核 | 2/2、1/1；示例仍为 8／10 |

五家单独构建的 CLI 均无 Codex／Anthropic／认证符号；分别关闭 Host 均在 CMake 配置时明确拒绝。内核未定义符号仍只有 `memcpy`、`memset`、`__stack_chk_fail`。构建日志保存于实施前快照的同级目录，默认测试没有真实网络依赖。

`doxygen docs/Doxyfile` 无警告；XML 核对 23 个契约头、46 个函数与 20 个回调的说明／参数绑定，23 个头逐个独立严格 C99 编译通过。7 份 Markdown 的 71 个本地链接／锚点、围栏、英文代码注释和空白检查通过。快照比对为 19 个预期原文件修改、15 个新增文件，其他原文件保留；yyjson 三个上游文件 SHA-256 不变。未验证其他编译器、平台或实际网络取消／TLS 故障。

### 15.4 验收边界

五家均仅有官方资料研究、合成协议、生产传输拦截及离线文件反馈证据；没有真实 key、模型权限、配额、网络行为或任务结果验证。较大的原生思考／签名可能耗尽本地历史上限，或因令牌限额产生截断；这些情况明确失败，不通过自动重试／裁剪掩盖。服务默认模式、具体型号和协议更新仍须分别验收。

没有发起登录、刷新或模型调用，没有复用历史四次额度，也没有提交／推送。内核、通用 Host、公共适配契约、文件工具、认证协议／存储、既有核心测试、`AGENTS.md` 和 Pi 设置保持不变；M3–M4 未因此完成。

## 16. DeepSeek V4.1 Flash／max 参数与首次实测

### 16.1 目标、参数依据与实施范围

用户指定 V4.1 Flash／max，已有适配器不发送 reasoning effort，不能用服务默认模式冒充 max。实施前快照为 `/tmp/mu-deepseek-max-before.4xsr050e/source/`。重新获取官方 Chat API、thinking 和模型说明，保存在 `/tmp/mu-deepseek-max-docs.kdrv61fb/`：当时 `deepseek-flash` 映射到 `DeepSeek-V4.1-Flash-1017`；`reasoning_effort:max` 本身启用思考，不需要再设置 `thinking`。这是官方别名说明，不是 mu 的默认模型或对后台 checkpoint 的独立测量。

最小修改为 CLI 的 `--reasoning-effort`、装配配置中的可选借用字符串，以及共享 Chat 请求中的同名原生字段。装配只允许 DeepSeek 的 `none|low|high|max`，其他服务、未知值和兼容别名在读取凭证前失败；未指定继续省略，不改变既有请求默认行为。协议配置检查有界非空 ASCII，具体服务支持的值由装配校验，不扩展内核、公共模型接口或通用 Host，不增加厂商循环、任意参数 JSON 或自动恢复机制。头文件同步借用期、默认行为、长度与错误契约。

### 16.2 离线证据

先增加缺失工作区＋合成 key 的 CLI 用例，旧二进制返回 usage 2，而非接受选项后以零 HTTP 尝试结束，红例保存在 `cli-before.log`。实现后原测试与新断言共同通过：

- `tests/test_http.c` 从真实装配到协议／生产传输，在 libcurl 边界检查默认省略及四个原生值、端点／模型／token 参数；验证非法值、其他服务、输出 descriptor 未改和零传输，不使用真实服务。
- `tests/test_models.c` 的同一个 Host＋真实文件闭环新增 max 配置；两轮请求均核对该字段，最终观察实际影响结果，私有 reasoning 不出现在答案中。
- `tests/test_chat_gemini.c` 覆盖新字符串的空值、空白、控制／非 ASCII、127／128 字节边界；`tests/cli.cmake` 覆盖四值、未编译服务、重复／缺参及跨服务拒绝。
- 使用现有 `cmake --build <目录> -j2` 与 `ctest --test-dir <目录> --output-on-failure`：五家单服务（含 DeepSeek-only）各 7/7；全量 Debug／Release／ASan+UBSan 各 10/10；原双提供方／Codex-only 各 9/9、Anthropic-only 6/6、Auth-only 4/4、默认 2/2、独立内核 1/1。sanitizer 启用泄漏检测及 UB 立即失败。
- `doxygen docs/Doxyfile` 无警告；两个变更头独立严格 C99 编译。手工复核新增字段的借用期、默认省略、失败前不加载身份和协议编码职责；生成文档不替代这些检查。XML 复核核对成员／头文件位置及 brief 或 detailed 中的实际说明，而非要求说明必须位于 brief 节点。

最终快照审计为 14 个预期文件修改、零新增／删除，其余文件保持原样；7 份 Markdown 的 72 个本地链接路径、围栏、英文代码注释、空白与 `git diff --check` 通过。日志与审计脚本位于快照同级目录；最终 DeepSeek CLI 的 SHA-256 与下述实测工件记录一致。

### 16.3 真实尝试：认证失败，未完成闭环

2026-12-10 08:03:42 UTC 发起一次 CLI 运行。只读取当前进程的 `MU_DEEPSEEK_API_KEY`，不显示值；不读取其他客户端缓存。授权范围为最多 2 次应用请求，仅仓库外新建测试数据，不自动重试。实际参数为 `--provider deepseek --model deepseek-flash --reasoning-effort max --requests 2 --steps 3 --max-tokens 4096`。输出限额与推理强度独立，不因 max 放宽为服务端默认的更大令牌预算。

临时工作区只含新生成的数字和随机 seal；独立 oracle 位于工具目录之外，目标为读文件、加一并原样复制 seal。工件目录 `/tmp/mu-real-deepseek-m3bz1gd0/` 保留命令、二进制 SHA-256、输入哈希／oracle、公开输出、关联元数据、退出码和核验结果；不保存 key、原始响应或私有推理。Python 仅生成输入、调用一次 CLI 并核验，不调度 Agent。

实际结果：

```text
model_http_attempts=1 last_http_status=401 host_api=0
decision request=1 kind=3 bytes=76
host_kind=0 host_error=0 stage=4 has_finish=1 finish=3
```

CLI 退出 1，公开诊断为 `Chat HTTP request rejected (body suppressed; no retry or model substitution)`。没有动作提议或工具观察，未读取／发送测试文件内容，更未发送仓库内容；独立 oracle 核验失败，输入文件保持原样。HTTP 401 只能证明这次认证被拒绝，不能据此断定密钥无效、被撤销或具体账号原因。未读取错误正文，也不把零 Host API 错误当作模型／任务成功。

只使用了 1/2 次应用尝试，未自动使用剩余额度；没有抓包，不将应用计数称为物理请求总数证明。DeepSeek 推理权限、max 模式的服务端行为和真实文件闭环仍未验收。修正凭证并继续实验需要用户再次明确授权；历史 Codex 四次额度不可复用。本轮没有登录、刷新、提交或推送，M3–M4 未实施。

### 16.4 用户重新配置 key 后授权复测：仍返回 401

用户报告重新申请并配置 API key，并明确要求再试。本轮另行限定最多 2 次请求，模型、max 强度、4096 token 上限和只发送新建临时数据的范围保持不变，不能自动沿用剩余额度继续探测。

执行前检查工作区与 key 存在性，不输出值；重跑 `cmake --build build-deepseek -j2` 和 `ctest --test-dir build-deepseek --output-on-failure`，7/7 通过。CLI 二进制 SHA-256 仍为 `7b67af0ae5873f0f0714ee2d8e751709ef7719d167a4c0f4eec10a15894c1f5b`，与首次实验一致；未修改实现或放宽断言。文档修改前快照及离线日志在 `/tmp/mu-deepseek-retest-before.sPEh9J/`。

2026-12-10 08:15:23 UTC 使用同一核验脚本调用一次 CLI，重新生成独立工作区与外部 oracle。工件在 `/tmp/mu-real-deepseek-s1e8mhzo/`，不保存 key、原始响应或私有推理。结果仍为 `model_http_attempts=1 last_http_status=401 host_api=0`，规范化失败决策，CLI 退出 1；没有动作／观察，文件保持原样，闭环核验未通过。未读取或发送测试文件／仓库内容。

本轮使用 1/2 次应用尝试；加上首次失败，DeepSeek 累计 2 次应用尝试。没有自动重试、服务／模型替换、认证刷新、提交或推送。仅检测变量非空不能证明当前助手进程已继承新 key，未保存或比较新旧凭证，不能描述为已确认更换成功；其他 shell 的 `export` 不会更新已运行进程。仍须核对本地凭证及启动环境，不把持续 401 直接归因为新 key 无效，也不宣称真实模型／任务验收通过。

### 16.5 再次明确授权复测：指纹未变，仍返回 401

后续排查中，用户报告 key 来自官方平台，并在其普通终端计算了与助手当前环境一致的截短 SHA-256 指纹。该核对支持当时两边值一致，不证明服务端有效，也不能追溯证明此前请求使用了重新申请的值。本地元数据检查没有发现空白、引号、遮罩标记、赋值／Bearer 前缀或非 ASCII 控制字节，也没有代理环境变量；当前值不以常见 `sk-` 开头仅作为待核对线索，不据此拒绝请求、补写前缀或判定密钥无效。代码复核仍按原样复制选定 key，仅构造一次 Bearer 头。

用户再次表示重新配置并明确要求试验。执行前说明本轮独立最多 2 次请求，其他参数及临时数据范围不变；只做指纹比较，不输出 key。当前指纹仍与先前比对值一致，已告知用户未确认配置值改变，但按这次明确授权验证当前实际配置，不假定已加载新 key。

重跑 `cmake --build build-deepseek -j2` 与 `ctest --test-dir build-deepseek --output-on-failure`，7/7 通过；CLI SHA-256 与前两次相同。文档快照／日志位于 `/tmp/mu-deepseek-third-before.qFQO9g/`。2026-12-10 08:51:13–08:51:14 UTC，使用同一核验脚本和新建独立工作区调用一次 CLI，工件在 `/tmp/mu-real-deepseek-_7clrjd_/`。结果仍为 `model_http_attempts=1 last_http_status=401 host_api=0`、失败决策、CLI 退出 1；没有动作／观察，文件保持原样，oracle 核验未通过。

本轮使用 1/2 次应用尝试，DeepSeek 累计 3 次；未执行工具或发送文件／仓库内容，没有自动重试、额外认证探针、端点替换、代码修改、提交或推送。服务端拒绝的具体原因仍未取得证据，下一步应先定位认证错误而非重复任务；任何额外网络诊断须另获授权。前三轮历史记录保留，DeepSeek 成功推理／闭环仍未验收。

### 16.6 单次认证诊断：独立 GET 也返回 authentication_error

用户明确允许一次官方 `GET /models` 认证诊断，并补充可能此前没有 export。执行前只检查存在性和截短指纹是否变化：当前进程仍有 key，指纹与先前比对值一致，没有代理环境变量；不能宣称新值已生效，也不能把此前失败直接归因为漏 export。

2026-12-10 08:58:30 UTC，仓库外 Python 标准库诊断脚本向 `https://api.deepseek.com/models` 发起一次 HTTPS GET。使用当前环境中的原值构造 Bearer 头，校验服务器证书／主机，不跟随重定向、不重试，30 秒总期限、64 KiB 响应上限；不发送模型参数、任务或文件。独占启动标记防止同一脚本意外重复消耗授权。只保留 HTTP 状态和白名单内的固定错误标签，不保存原始响应、模型列表、密钥或私有推理。

结果为 HTTP 401，`error.code` 与 `error.type` 均为 `authentication_error`，无传输错误。工件在 `/tmp/mu-deepseek-auth-diag.5REz4C/`，包含诊断脚本、secret-free 报告与修改前文档副本。此次只发生 1 次认证 GET、0 次推理请求；累计为先前三次任务 POST 尝试加一次认证 GET，共 4 次应用层 HTTP 尝试，不作为物理流量总数证明。

认证失败可在不经过 mu 模型／Host／工具的独立请求中复现；这不是 Agent 闭环验收，也没有证明具体账号原因或完整 key 是否正确复制。当前进程的值未变；普通 shell 中的 export 只影响其随后启动的子进程，不更新已运行助手。未再重试、调用模型、修改实现或提交／推送；本轮没有重跑编译／CTest，不把诊断脚本视作代码回归测试。

### 16.7 检测到 key 值更新，认证 GET 返回 200

用户再次要求测试，执行前明确只复测一次官方 `GET /models`，不调用模型、不发送文件、不自动重试。当前进程 key 的截短指纹已不同于此前比对值，确认读取到的值发生变化；不输出新指纹或密钥，不推断用户终端具体如何完成更新。

2026-12-10 09:06:30 UTC，复制上一节已检查的单次诊断脚本到新的独立目录后执行，保持同一 TLS 校验、期限、容量、固定错误标签及防重复启动约束。HTTP 返回 200，响应为 models list 结构，错误码／类型均为空，没有传输错误。工件与修改前文档副本位于 `/tmp/mu-deepseek-auth-retest.6PIg29/`；未显示或保存模型列表、原始响应、key 或私有推理。

本轮为 1 次认证 GET、0 次模型推理请求。累计为 3 次失败的任务 POST 加 2 次认证 GET，共 5 次应用层 HTTP 尝试；没有自动追加任务调用。证据仅表明更新后凭证在该认证诊断端点获接受，不能替代具体模型权限、配额、max 模式、mu 推理传输或真实文件闭环验收。继续 V4.1 Flash／max 任务须另行确认请求预算。

本轮只更新验收记录及 README／提供方文档的当前状态；实现、测试、内核／Host、工具与凭证存储不变。未重跑构建／CTest，不把独立 Python GET 当作 Agent 或代码回归测试；没有登录、刷新、提交或推送。

### 16.8 更新 key 后真实文件闭环通过

认证诊断成功后，用户明确授权继续 V4.1 Flash／max 文件任务。本轮仍限定最多 2 次模型请求，显式参数为 `--provider deepseek --model deepseek-flash --reasoning-effort max --requests 2 --steps 3 --max-tokens 4096`；只使用仓库外新建临时数据，不发送项目内容，不自动重试或复用历史 Codex 额度。

先重跑 `cmake --build build-deepseek -j2` 和 `ctest --test-dir build-deepseek --output-on-failure`，7/7 通过。二进制 SHA-256 仍为 `7b67af0ae5873f0f0714ee2d8e751709ef7719d167a4c0f4eec10a15894c1f5b`，与前三次失败任务一致；未为此次成功修改实现、放宽容量或删除断言。文档修改前快照与离线日志在 `/tmp/mu-deepseek-loop-before.TtyM3N/`。

2026-12-10 09:08:19–09:08:21 UTC，沿用同一核验脚本生成新的独立工作区，只调用一次生产 CLI，由既有 `mu_host_run`、Chat 协议、DeepSeek 传输和真实 read_file 完成循环。Python 只生成输入／外部 oracle、启动 CLI 并核验，不负责模型／动作调度。

输入 `number=530011`，seal 为 `91fecb7c2bdd169831f78654`；任务要求读取 `sample.txt`、数字加一并原样复制 seal，最初任务文本没有这些值。输入 SHA-256 为 `138812637b54683b7176c2cc83813543005bde69596d03d2d392bc8f9f0a2b30`。实际最终输出：

```text
VALUE=530012;SEAL=91fecb7c2bdd169831f78654
```

关联元数据：

```text
model_http_attempts=2 last_http_status=200 host_api=0
decision request=1 kind=0 bytes=0
proposed model_request=1 action=1
observation request=2 model_request=1 action=1 status=0 bytes=115
decision request=3 kind=1 bytes=42
host_kind=0 host_error=0 stage=4 has_finish=1 finish=0
```

CLI 退出 0；模型 1→工具 2→模型 3→完成，只有一次成功文件观察。答案与工作区之外预先生成的 oracle 完全一致（仅忽略终止 LF），输入文件保持原样，核验脚本全部检查为真。证据不只依赖 HTTP 200 或协议完成：读取事实与第二轮最终答案、数字计算及不可预猜的随机 seal 均已核对。

工件目录 `/tmp/mu-real-deepseek-6__50n3z/` 保存命令、时间、二进制哈希、输入／oracle、公开答案、关联 trace、退出码与核验结果，不保存 key、原始响应或私有推理。本轮使用 2/2 次模型请求；DeepSeek 累计为 3 次先前失败任务 POST、2 次认证 GET、本次 2 次成功任务 POST，共 7 次应用层 HTTP 尝试。没有抓包，不把该计数泛化为物理流量总数证明。

验收范围为这一次明确配置的只读任务；`max` 是发送的原生参数，未独立测量后台推理强度、checkpoint、token 用量或费用。不证明其他型号／模式、长期配额、任意编码任务或其他厂商可用。历史 401 与独立认证诊断记录不改写；此次只更新当前状态和实测证据，没有改动实现、提交／推送或推进 M3–M4，也未在预算耗尽后追加请求。

## 17. M3 四工具与离线 C 修复闭环

### 17.1 范围与实现依据

用户确认统一工具契约、轻量静态组合，以及“自行实现必要语义、复用 OS 与现成程序”的混合方案后，明确要求开始实现。本轮限定为四工具离线闭环：读取、写入、精确编辑、进程执行和逐次确认。根 `AGENTS.md` 自动加载、真实模型编码实验、提交与推送均不在本轮执行范围；不沿用已经耗尽的 Codex／DeepSeek 请求额度。

实施前快照为 `/tmp/mu-tools-before.vehv7usx/source/`，覆盖已跟踪与未跟踪源码。新增 `local_tools.{c,h}` 复用既有 `mu_tool_adapter_t`；一份具名索引的静态描述表绑定名称、schema 和路由，没有第二套工具接口、动态注册或 Agent 循环。原 `read_file.c` 迁为 `file_ops.c`，保留 `read_file.h`、`mu_read_file_tools` 和只读行为。进程独立在 `process.c`，CLI 确认策略在 `app/approval.{c,h}`，不把业务放入 Host 或模型协议。

集合只在 open 阶段建立一个文件上下文，进程资源在获得授权后创建；不把任意独立 adapter 嵌套打开，从而避免部分 open 失败后另一个 close 失败的所有权冲突。出现关闭失败仍保留实例；CLI 仅追加一次显式清理，不恢复或重放动作。

### 17.2 行为与边界

- `write_file` 使用完整内容，覆盖必须显式；`edit_file` 仅接受唯一精确匹配并计入重叠位置。路径、类型、UTF-8、权限、链接、容量和可观测目标变化在提交前校验。现有扩展属性／特殊模式与临时文件继承的默认 ACL 均拒绝，不默默丢失属性或扩大权限。
- 同目录临时文件先完整写入、同步，再替换；新建使用 `RENAME_NOREPLACE`，新文件显式 0600。现有文件保留普通权限／组，无变化不替换 inode。最终检查与 rename 不是原子 CAS，要求调用方协调其他写入者。
- 结果分别报告目标是否替换、持久性是否确认、原始错误、清理错误和有界候选内容预览。`applied:null` 表示 I/O／中断后的替换结果不确定，不伪装成未修改，不自动重试。替换后的取消／同步错误也保留已发生效果。
- `run_process` 使用 argv/cwd，不隐式 shell；环境只设 PATH／LANG／LC_ALL，Linux `close_range` 清理其他描述符。双流同时消费，超捕获限额继续排空并显式标记；任意字节以可逆形式编码。
- 超时／取消通过专属进程组 TERM→KILL 管理，使用未回收组长保护数字 PGID；直接子进程与管道清理有界。主动逃离进程组、提权或内核阻塞的进程不保证被终止，未回收所有权不能丢弃。cwd、精简环境和授权都不是沙箱，也不是对子进程树内存／CPU／网络的限制。
- `--allow-write`／`--allow-exec` 只是启用逐次确认，不自动授权。完整参数安全显示在同一前台 canonical TTY，清除旧输入后仅接受新输入的精确 `yes`；非交互拒绝。确认通道 I/O／恢复故障设置 sticky failure 并停止本轮。进程期限不由模型参数扩大。
- 新增默认关闭的 `MU_BUILD_TOOLS`，无需模型、认证、curl 或 OpenSSL，可在关闭 Host 时独立构建；`mu_tools` 保留 `mu_read_file` CMake 链接别名。模型 CLI 默认仍只有读取，启用额外确认选项后使用四工具。

参数、资源数值与平台限制集中在 [tools.md](tools.md)；C 所有权与回调契约在头文件。未增加后台任务、自动批准策略、复杂 diff 引擎或安全沙箱。

### 17.3 确定性测试与缺陷复现

- `test_mutations`：创建／覆盖／无变化、唯一／零／多／重叠匹配、路径／链接／特殊文件、UTF-8／容量／权限／xattr／继承 ACL；短写、文件与目录同步、替换前目标变化、创建竞争、替换后取消、清理失败及 close 消耗 fd 后不能误关复用号码。
- `test_process`：字面 argv、受控 cwd、仅三个初始环境项、无继承 fd、stdin EOF、非零／信号退出、二进制字节、大量双流输出／截断、在途超时、协作取消、真实 SIGINT 经信号标志触发取消、组内后代、逃离组后持管道、关闭标准 fd 的启动和 wait 失败后保留清理。
- `test_approval`：非交互拒绝且不显示正文；伪终端下安全转义显示、新鲜 yes、旧排队 yes 无效、拒绝／超时、前台状态查询与 fd 恢复失败。没有通过放开非交互权限使测试成功。
- `test_tool_loop`：Fake 通过同一个 `mu_host_run` 读取临时 C 文件，依读取值生成编译／检查动作；必须观察真实测试先失败，才编辑、写入说明并复测。两组输入 7／9 得到 8／10。停止后，可信 runner 用工作区外固定 oracle 重新编译／运行并核对 oracle 未改；没有靠模型自述或原测试被改绿判定成功。另验证拒绝不执行／无隐式替代通道、修改后取消保留已执行观察且不运行后续动作、容量不足不执行。
- `test_models` 核对各原生协议保留全部四工具名称／schema，经同一 Host 回归实际读取反馈；这不是四工具真实模型修复实测。CLI 参数测试仍使用合成凭证与缺失工作区，保证没有推理发送。

以下边界先用旧工具库复现失败，再修复实现：

1. 极端 umask 下新文件未必为 0600：新断言对旧库失败，随后在提交前显式 `fchmod`，不放宽预期权限。日志 `mutations-before-hardening.log`。
2. 替换已完成但注入 EIO 返回时，旧库错误报告 `applied:false`：新增断言失败，修复为不确定值，并正确处理临时名已消失的清理。日志 `mutations-before-uncertain.log`。不以观测到目标存在就擅自推断所有竞争／持久性结果。
3. 精确匹配扫描原来只在扫描前后检查取消，长串近似匹配会延迟响应：计数触发的确定性取消用例对旧库失败，随后在每个候选位置检查取消，且验证未创建临时文件、目标不变。日志 `mutations-before-scan-cancel.log`。未宣称此修改提升匹配性能。

Release 验证还暴露启动诊断 write 返回值未处理、测试参数复制的别名编译警告，以及测试辅助函数给 realpath 提供不足 PATH_MAX 的缓冲。分别处理返回值／EINTR、使用有界 memmove、使用 realpath 分配形式后检查工具路径长度；没有关闭警告、FORTIFY 或 sanitizer。realpath 回溯保存在 `process-release-backtrace.log`。后来加入的默认 ACL 用例确认已有临时属性检查发生在写入／扩大权限前，不需要新增恢复分支。

### 17.4 验证与未完成项

实际入口为 `cmake --build <目录> -j2` 与 `ctest --test-dir <目录> --output-on-failure`。完整配置命令见 README 与 tools.md，独立无 Host 配置使用 `-DMU_BUILD_TOOLS=ON -DMU_BUILD_HOST=OFF`。最终矩阵结果：

| 构建 | CTest |
| --- | --- |
| 全七服务 Debug／Release／ASan+UBSan | 各 14/14 |
| 独立工具 Debug／ASan+UBSan | 各 7/7 |
| 独立工具、Host 关闭 | 5/5 |
| Kimi／GLM／DeepSeek／豆包／Gemini 单服务 | 各 11/11 |
| Codex-only／原 Codex+Anthropic | 各 13/13 |
| Anthropic-only | 10/10 |
| Auth-only／默认／仅内核 | 4/4、2/2、1/1 |

ASan 开启泄漏检测，UBSan 首错停止；最终运行清空继承环境，仅提供 PATH、隔离 HOME、locale 与检查器选项，测试自行注入合成凭证，并关闭 core dump。日志、脚本与复现工件在快照同级 `final-build-*.log`、`final-test-*.log` 等。工具无 Host 构建未发现 curl／OpenSSL，进程测试动态链接只需要 libc；内核未定义外部符号仍仅 memcpy、memset、栈保护失败处理。

Doxygen、头文件独立 C99 编译、契约语义复核与源码快照审计单独执行，不把 CTest 数量当作契约证明。新公共说明覆盖授权与借用、部分清理、候选预览、未知替换结果、进程启动／退出区别及平台边界。Doxygen 无警告，核对 25 个头、48 个函数、20 个回调声明及新增字段绑定；25 个头分别以严格 C99 编译。8 个 Markdown 文件的 84 个本地链接／锚点、围栏、英文代码注释与空白检查通过。

相对实施前快照，12 个原文件修改、12 个文件新增、1 个旧路径删除（read_file.c 迁入 file_ops.c）；其余原文件逐字节不变，包括内核、通用 Host、公共适配接口、所有模型／认证实现、共享 HTTP／JSON、第三方源码、AGENTS.md 和 Pi 配置。计划第 10–16 节历史正文完整保留。审计脚本与摘要为快照同级 `audit.py`／`audit-final.log`。

仍未完成根 `AGENTS.md` 自动加载、真实模型写入／执行修复、CLI 真实模型在途 Ctrl-C、其他编译器／平台、断电持久性或任意不可信代码的资源／安全隔离。工作区外 oracle 不是同 UID 恶意进程隔离。本轮未发送真实模型请求、未刷新／登录、未提交或推送；历史只读实验不追溯为新工具的真实编码证据。M3 整体验收和 M4 仍未完成。

## 18. 根规则加载与 M4 离线验收

### 18.1 范围与实现依据

用户要求继续按建议完成后，本轮实施根规则加载，并推进不需要真实请求的 M4 验收。未发送模型、登录、刷新或认证探针请求，没有沿用历史额度，也没有提交／推送。实施前快照 `/tmp/mu-context-before.wsqdgxz5/source/` 包括已跟踪及未跟踪源码。

根规则是应用的初始上下文策略，而不是提供方功能。新增 `app/context.{c,h}`，通过 `adapters/tools/workspace.h` 的完整文本读取入口复用 `file_ops.c` 的目录和 inode 检查。原 `read_file` 是最多 4096 字节的范围观察，不能靠伪造工具请求、拼接可能切断 UTF-8 的范围或解析错误文案来实现 16 KiB 可选整文件读取；因此增加一个不分配堆、不保留句柄的一次性快照入口，没有第二套工具接口或循环。

仅读取选定工作区根 `AGENTS.md` 一次，`--allow-read` 明确包含读取与发送许可。缺失和空文件区分；只有文件缺失正常继续，路径／类型／权限／容量／文本／读取／关闭错误均在推理前失败。规则与任务各 16384 字节，固定 512 KiB 编码池，结果按最坏 JSON 转义有界；不扩大 Host 或协议历史容量。具体行为与非沙箱边界维护于设计第 9.3 节和头文件。

应用始终生成 `{task,workspace_rules}` USER 封套，缺失规则为 null，来源固定为 `workspace-root/AGENTS.md`；不把文件内容拼进 system/developer。应用策略合并为一份可信常量，工具是否可用及是否获准仍由描述表、Host 和逐次确认决定。日志仅记录存在性、来源、字节数；库嵌入方直接使用 Host／工具不会隐式加载规则。

### 18.2 新增证据与先红后绿修正

- `test_context`：仅根文件、父／嵌套文件不继承、缺失／空文件、短读／EINTR、完整 UTF-8、NUL／非法编码、正好容量及超一字节、最坏 JSON 转义、快照不重载；链接、多硬链接、目录、FIFO 与真实无读取权限均拒绝。inotify 核对 FIFO 没有 `IN_OPEN`；root 测试进程在子进程中降为非特权 UID 验证权限，其他 UID 直接验证。
- 文件读取、描述符准备、关闭和三个分配点故障注入均不发布部分上下文、不泄漏 fd；取消后清理失败返回错误而非伪装为取消。复核补充了描述符准备返回 ENOENT 的故障注入，dup 分支先复现被误判为缺失（`context-before-descriptor-error.log`），再限定只有路径 openat 的 ENOENT 可表示缺失，准备／清理失败一律保留为错误。fcntl 注入最初未命中；通过回溯和未定义符号检查定位到 `_FILE_OFFSET_BITS=64` 将生产调用映射为 glibc 的 fcntl64，修正测试拦截符号后核对注入次数归零，未放宽断言。预取消及分块读取期间取消也有确定性检查。
- 审查发现首个实现的“缺失规则时原样发送任务”可能把 JSON 形式的任务误认为应用封套。新增回归先链接该实现，确实在 `task` 字段断言失败，见 `context-before-framing.log`；随后统一封套，使原始 JSON 任务仍只是 task 字符串值，未放宽断言。
- `test_run` 编译实际 `app/run.c`，只替换提供方／凭证装配，仍使用生产 Host、上下文、四工具和确认策略，不链接 HTTP 库。验证成功加载、无规则、正文不进日志、坏文件在模型 open/prepare 前失败、取消返回 130，以及规则中的“预先批准”无法在非交互运行中放行写入或执行。
- `test_models` 在四种原生协议的初始与反馈请求上核对 USER 内容、来源和独立可信策略；同时验证任务／规则双上限的最坏转义在四工具 schema 下完整投影，没有提升角色或截断。
- `test_tool_loop` 以 Fake 和生产 Codex adapter＋假传输分别装配同一个 `mu_host_run`、四工具和外部固定 oracle。两者都先观察真实失败测试再修改并复测；无规则时 7／9→8／10，根规则增量为 2／3 时 7／9→9／12，证明文件观察和规则都参与后续决策。保留拒绝无副作用、修改后取消保留事实、容量不足不执行等断言。为比较相同终止契约，脚本决策器在收到 denied 后改为显式 REFUSE，两种装配都精确检查 MU_REFUSED；不把测试失败变成成功。

### 18.3 M4 矩阵对照

| 场景 | 当前确定性证据 |
| --- | --- |
| 直接回答／读取后回答 | `test_host`、`test_codex`、`test_models`；实际 CLI 装配另有 `test_run` |
| 创建、精确修改、失败测试后修复及复测 | `test_tool_loop` 的 Fake／Codex＋假传输共同场景，最终代码由工作区外固定 oracle 独立重编译验证 |
| 工具错误与拒绝 | 共同模型测试检查 error／denied 回传；共同修复测试核对未获准文件和命令无副作用，CLI 测试核对规则不授予权限 |
| 取消、迟到和终止不变性 | 内核／Host／协议测试；共同修复测试保留修改后事实；进程测试涵盖实际 SIGINT 与进程组清理，CLI Fake 取消不代替真实 HTTPS 在途 Ctrl-C |
| 宿主不可继续、预算与容量 | `test_host` 分阶段预留、提交、输出违约与清理所有权；共同修复测试预留不足不执行；原内核边界断言保留 |
| API／协议失败及私有状态隔离 | `test_codex`、`test_models`、`test_chat_gemini`、`test_http`；原生历史、调用 ID、推理／签名仍仅由适配器解释 |
| 模型可替换性 | 同一修复驱动仅更换 model descriptor／配置／假传输，内核、通用 Host 和工具无提供方分支 |
| 独立构建和第二编译器 | GCC／Clang 默认、内核、工具无 Host；全服务及每服务独立构建；模型＋禁 Host 的七个配置负例 |

四种协议投影、共同离线修复、历史真实只读成功是不同证据，不将其合称真实模型编码成功。

### 18.4 最终回归与审计

使用 README 的 CMake／CTest 入口，Linux x86_64、GCC 11.4.0 与 Clang 14.0.0；所有最终运行清空继承环境，只提供 PATH、隔离 HOME、locale 和检查器选项，关闭 core dump。认证和服务测试自行使用合成数据，不读取真实 key 或联网。脚本及日志位于快照同级 `verify.sh`、`final-build-*.log`、`final-test-*.log`。

| 配置 | CTest |
| --- | --- |
| GCC 全七服务 Debug／Release／ASan+UBSan | 各 16/16 |
| Clang 全七服务 Debug | 16/16 |
| GCC 工具含 Host Debug／ASan+UBSan | 各 9/9 |
| GCC／Clang 工具无 Host Debug | 各 6/6 |
| Codex-only／Codex＋Anthropic Debug | 各 15/15 |
| Anthropic-only Debug | 12/12 |
| Kimi／GLM／DeepSeek／豆包／Gemini 单服务 Debug | 各 13/13 |
| Auth-only | 4/4 |
| GCC／Clang 默认离线／独立内核 | 分别 2/2、1/1 |

ASan 开启泄漏检查，UBSan 首错停止；没有关闭编译警告或放宽测试期限。一次批量命令被外层 120 秒期限中断，Gemini 的链接产物留下零字节、不可执行的 `test_run`，随后 CTest 明确失败（`gemini-interrupted-link.log`）。检查文件元数据后仅删除该生成产物并重新链接；之后完整矩阵重跑通过，没有修改权限冒充可执行程序或跳过测试。

工具无 Host 及 Fake CLI 测试动态依赖仅 libc；GCC 内核外部符号为 memcpy、memset 和工具链栈保护，Clang 内核仅 memcpy、memset。未为模型替换修改内核、Host 或模型协议。Doxygen 零警告，解析到 27 个头文件、51 个函数和 20 个回调；27 个头分别通过 GCC／Clang 严格 C99 独立编译。8 份 Markdown 的 90 个本地链接／锚点、英文代码注释、空白及 `git diff --check` 通过。相对快照为 15 个原文件修改、5 个新增、无删除；其余原文件逐字节不变，包括内核、Host、公共适配接口、所有模型／认证／共享传输、第三方、AGENTS.md 与 Pi 配置。最终审计在所有验证命令完成后串行执行，避免读取未写完的日志；结果保存在 `audit-final.log`。

### 18.5 保留的真实验收边界

M3 功能实现已补齐，M4 离线项已推进；真实模型编码修复、CLI 真实模型在途 Ctrl-C 和最终交付仍未关闭。下一轮须重新确认服务、模型、数据范围及请求预算，使用仓库外新建小型 C 工作区、逐次动作批准和工作区外固定 oracle；失败不自动重试或换服务。历史 Codex 4 次、最近 DeepSeek 2/2 次预算不能复用。

本轮没有验证真实 browser／refresh、其他服务账号、其他体系结构／操作系统、断电持久性或任意不可信程序的完整资源隔离。Clang 与 GCC 都在同一 Linux／glibc 平台运行，不代表其他 libc 或完整跨平台 Host。未提交／推送现有实现；历史第 10–17 节原文保留。

## 19. DeepSeek 真实编码、CLI Ctrl-C 与当前验收结论

### 19.1 授权与固定边界

用户在明确方案后要求开始真实编码验收。本轮仅使用 `--provider deepseek --model deepseek-flash --reasoning-effort max --max-tokens 4096`：修复最多 6 次、另一次取消验收最多 1 次应用层 HTTP 尝试。只发送仓库外新建 C 项目、其根规则、任务和工具反馈；不读取其他客户端凭证，不发送本仓库内容。key 只从当前进程环境读取，不打印、写入命令参数或保存；无登录、刷新、认证探针、自动重试或服务／模型切换。

执行前快照为 `/tmp/mu-real-coding-before.669or6ar/source/`，涵盖已跟踪和未跟踪内容。实际运行 `cmake --build build-deepseek -j2` 和 `ctest --test-dir build-deepseek --output-on-failure`，**13/13 通过**；构建／测试使用清空继承环境后的隔离 HOME，未联网。生产 CLI SHA-256 固定为：

```text
09f852832bda24f67497cb9a313b297ebdefd5003f60609496b901a53ebfb016
```

修复命令的关键配置为 `--allow-read --allow-write --allow-exec --command-timeout-ms 10000 --requests 6 --steps 16`。16 步足够容纳六次决策与八个计划动作，并保留两个动作余量，不是追加模型预算。10 秒是这个小型编译／测试命令的本地等待上限；外部监督器总限 900 秒，不构成资源／安全沙箱。完整 argv（不含 key）保存在工件中，不是再次运行授权。

### 19.2 独立工作区、确认与失败基线

工件根目录为 `/tmp/mu-real-coding-pe1kgfjn/`，实际工具工作区为其 `workspace/`；只包含新生成的 `include/series.h`、`src/series.c`、`tests/test_series.c`、`Makefile`、`AGENTS.md` 及构建目录。函数契约是：`0 <= n <= 1000` 时返回 `1 + ... + n`，其他输入返回 -1。原实现循环边界漏加 n；已有测试原样编译后失败 **5/8**，独立 oracle 也能检出原缺陷，均在请求模型前记录。

工作区外的固定 `oracle.c` 使用独立公式，覆盖 -2..1002 及 INT_MIN／INT_MAX，共 1007 个输入；其内容不在模型任务或工具参数中提供。独立验证前后核对 oracle 哈希，不通过修改测试或预设模型答案制造成功。

Python 监督器只负责 CLI 进程、PTY、工件及人工确认输入，不生成模型决策或工具观察，不替代 `mu_host_run`。仅在每个完整提示出现后写出待审申请；助手逐次读取完整参数、核对目标与实际文件，再创建与该申请摘要绑定的 yes 决定。监督器之后才向生产确认入口输入新的 yes；没有自动批准列表、预排 yes、绕过非交互拒绝或新增授权 API。实际四次批准为：

1. `run_process`：`argv=["make","test"]`、`cwd="."`，执行已检查且未修改的构建脚本，取得失败测试。
2. `edit_file`：仅把 `src/series.c` 中 `i < n` 精确改为 `i <= n`。
3. 同一 `make test`：在核对实际源差异和受保护文件哈希后重新编译、复测。
4. `write_file`：创建当时不存在的 `REPORT.txt`；模型显式传入 `overwrite:true`，经检查该许可未覆盖任何原文件，报告内容与实际结果一致。

根规则快照 **865 字节**，要求报告包含 `CASE=606991b3fd85693a58609460`；标识未出现在用户任务字符串中，最终报告保留它。规则只作为 user 级上下文，四次动作仍逐一获准，不能把规则当授权。

### 19.3 真实修复结果

2026-12-11 **02:54:02–02:57:23 UTC**，CLI 正常退出 0，总耗时约 201 秒，包含人工审核等待，不作为模型性能测量。恰用 **6/6 次**应用请求、8 次工具观察，内核领取 14/16 步：

| 模型请求 ID | 结果／随后动作观察 |
| --- | --- |
| 1 | 四个读取动作，观察 ID 2、3、4、5 均 OK |
| 6 | 首次 `make test`，观察 ID 7 为 ERROR；make 退出 2，测试程序失败 5/8 |
| 8 | 唯一精确编辑，观察 ID 9 为 OK |
| 10 | 再次 `make test`，观察 ID 11 为 OK；make 退出 0、PASS 8 cases |
| 12 | 创建报告，观察 ID 13 为 OK |
| 14 | COMPLETE，正常清理及结束 |

```text
model_http_attempts=6 last_http_status=200 host_api=0
host_kind=0 host_error=0 stage=4 has_finish=1 finish=0
```

实际源文件差异只有：

```diff
-    for (i = 1; i < n; ++i) total += i;
+    for (i = 1; i <= n; ++i) total += i;
```

除源文件修复和新增报告外，头文件、测试、Makefile、根规则均与初始哈希相同。Makefile 在每次测试执行中保存唯一日志及真实退出状态；独立检查确认 Agent 的失败日志早于编辑批准，通过日志晚于编辑且早于报告批准，不只依据最终回答判断完成。

Agent 完全停止后，可信 runner 使用最终源文件和未改动的外部 oracle 分别以 GCC、Clang、GCC ASan+UBSan 编译执行，各得到 **ORACLE PASS 1007 cases**，均退出 0；启用严格 C99 警告，sanitizer 含泄漏检测／UB 首错停止。这些是独立验收器运行的证据，不是模型自己运行的额外测试，也没有额外模型请求。`verification.json` 中的关联、预算、文件集合、逐次确认、根规则标识、失败→通过与 oracle 检查全部为真。

### 19.4 真实 CLI 在途 HTTPS Ctrl-C

修复独立核验通过后才使用预留的 **1 次**尝试。取消验收使用全新的空工作区，不注册写入／执行许可；`--requests 1 --steps 1`，同一服务、模型、effort 和 4096 token 参数。任务仅为公开 C99 知识的长文本生成，明确不调用工具，不读取文件。

2026-12-11 **03:00:53–03:00:54 UTC**，监督器只读取进程 fd／TCP 元数据：观察到其 443 连接 ESTABLISHED 持续约 0.502 秒，且控制终端前台进程组正确，然后写入终端 VINTR（Ctrl-C），不是修改取消标志或替换传输。监督器约 **0.021 秒**后观察到 CLI 退出 **130**，未强杀，公开答案为空，未产生动作或观察，空工作区未变：

```text
model_http_attempts=1 last_http_status=200 host_api=0
host_kind=0 host_error=0 stage=4 has_finish=1 finish=2
```

finish=2 为 MU_CANCELLED。证据确认一次实际 HTTPS 尝试及 CLI 的取消终止，不证明服务端模型计算何时开始、已经停止或计费被撤销；这个单次响应时间也不是硬实时保证。未保存网络载荷或原始模型响应。

### 19.5 工件、范围和交付结论

`/tmp/mu-real-coding-pe1kgfjn/` 保存原始临时项目、基线测试、固定 oracle、完整无凭证命令、二进制哈希、四次申请／逐次审核决定、CLI 公开答案／终端元数据、实际测试日志、差异和独立核验 JSON；`cancellation/` 保存取消命令和只含元数据的核验结果。两个入口均防止重复执行；不要删除 guard 后复用本轮授权。没有保存 key、原始协议响应或私有推理。

本轮 **7/7 次预算全部用完**，未追加请求。DeepSeek 历史累计为 **12 次任务 POST 尝试＋2 次认证 GET＝14 次应用层 HTTP 尝试**；不是抓包得到的物理请求数，也不表示已测量费用或后台推理强度。Codex 历史四次预算未复用。

模型的公开总结真实报告了修复和已有测试，没有声称运行外部 oracle；但“no network access”“nothing outside the workspace was touched”表述过宽，不作为验收事实。实际存在模型通信，编译器使用系统程序、头文件、库及可能的临时文件；本实验不是任意代码的沙箱，也没有证明不存在所有外部访问。目标完成依靠受保护工件、实际命令、差异与独立 oracle，而不是这些概括或 CLI 0。

按第 5、6 节通过条件，M3 参考 CLI 真实任务及 M4 当前 Linux 验收已完成。服务范围明确为本轮 DeepSeek 指定配置；Codex 只读实测与其四工具假传输证据仍分别保留，不宣称真实 Codex 编码／在途取消通过。真实 browser／refresh、其他服务账号、其他 libc／体系结构／操作系统、断电持久性、真实网络故障及不可信代码的完整隔离仍未覆盖。

与实施前快照比较，仓库仅修改 6 份 Markdown；全部实现、测试、构建配置、依赖、AGENTS.md 和 Pi 配置逐字节未变，历史第 10–18 节完整保留。90 个本地链接／锚点、围栏、空白及 `git diff --check` 通过；工件中未发现实际 key 值，执行二进制哈希保持不变。审计与最终源码哈希位于 `/tmp/mu-real-coding-before.669or6ar/audit-final.log`、`final-source.sha256`，实验工件有独立 `artifacts.sha256`。没有提交或推送，后续真实请求和发布操作须另获授权。

## 20. TUI 开发：先文档，再实现

### 20.1 起点与范围

用户确认此前 TUI 方案，并要求基于最新代码创建 worktree，先落实方案、功能蓝图与验收标准，再开始实现。起点为干净的 `main`／`fa24dbc`；新增 worktree `/host/codespace/mu-tui`、分支 `feat/tui`，原工作区源码不修改。

先建立 [tui.md](tui.md)，定义应用／适配器边界、Session／Run／Request、线程与有界通信、权限、会话与私有状态、库选型关卡及 T0–T5 验收矩阵。沿用 `app/tui/` 应用前端约定；Notcurses-core 仍是优先候选，当前未安装，严格 C99 调用端与 PTY 恢复尚未验证，不自动安装或宣称已锁定选型。

首个代码增量限定为 **T1：Host 已提交记录观察**。这是进行中显示的必要边界，不复制 Host、不读取其未发布区域，也不先制造无法真正多轮的“聊天界面”。新增可选同步观察回调及独立失败类别；只在公共／私有提交之后发布一次新增记录，失败停止调度并保留已提交事实。完整结果和清理所有权仍由函数返回。不修改内核、模型／工具协议，不把该接口称为 token 流式输出。

本轮只做确定性离线验证，不调用真实模型、不登录／刷新、不沿用历史额度、不提交／推送。T2 的共享任务装配、UI／worker、授权关联，T3 多轮，以及后续 `!`／补全／流式仍分别待实现。

### 20.2 验证记录

设计先于实现建立，随后修改 `include/mu_host.h` 和 `app/host.c`：在既有三处发布边界统一交付新增记录；模型 commit 完成后才调用，回调非零返回独立观察失败，沿原清理路径返回。没有新增依赖、线程、隐式分配或内核事件。配置新增两个字段，原有枚举值保留；不保证旧二进制布局兼容，下游须重编译并初始化完整配置。示例及三个测试入口改为 C99 指定初始化，原 `app/run.c` 已整体零初始化，无须修改。

`test_host` 在回调期间复制借用载荷并与最终历史逐字段核对；通过 Fake 的 commit 计数和内核只读状态探针验证接受／提交先于观察。覆盖 7／9→8／10、完整多动作批次、空 USER／直接完成、无回调路径、工具错误／拒绝、模型失败、预算／容量结果、错配和提交失败、迟到工具诊断不通知、观察在四个提交位置失败或触发取消、commit 内取消仍发布、清理失败保留首错和句柄。观察到最终文本不能代替整体运行结果。

先加入接口及测试而未改 Host 时，`test_host` 因 `observer->count == history->count` 断言失败，退出 1（`observer-red-test.log`）；实现发布回调后通过，未删断言或放宽预算。`test_models` 另在 Codex、Anthropic、Chat Completions、Gemini 四种生产协议＋假传输中验证观察到 `reading` 与实际文件驱动的 8／10，不包含 fixture 的 private reasoning／签名；观察故障后只有一次模型请求、零授权和工具执行，已提交提议保留。

所有配置／测试使用清空继承环境后的 PATH、隔离 HOME、locale；sanitizer 另外设置 `ASAN_OPTIONS=detect_leaks=1`、`UBSAN_OPTIONS=halt_on_error=1`，关闭 core dump。运行的是实际 CMake／CTest 入口，日志与执行脚本在 `/tmp/mu-tui-verification/`。基本命令：

```sh
cmake -S . -B build-tui-all-debug -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON \
  -DMU_BUILD_GLM=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON
cmake --build build-tui-all-debug -j4
ctest --test-dir build-tui-all-debug --output-on-failure
```

其他矩阵使用相同全服务选项，分别指定 `Release`、`-DMU_ENABLE_SANITIZERS=ON` 或 `-DCMAKE_C_COMPILER=clang-14`。默认／内核／工具独立配置不启用任何服务，沿 README 命令，仅构建目录加 `build-tui-` 前缀。

| 验证 | 结果 |
| --- | --- |
| 修改前全七服务 Debug 基线 | 16/16 |
| 最终全七服务 GCC Debug／Release／ASan+UBSan | 各 16/16 |
| 最终全七服务 Clang 14 Debug | 16/16 |
| 默认 Host／仅内核／工具且无 Host | 分别 2/2、1/1、6/6 |
| 默认离线示例 | fixture=7 answer=8；fixture=9 answer=10 |
| `mu_host.h` 独立严格 C99 编译 | GCC／Clang 均通过 |
| `include/` Doxygen 解析 | 警告视为错误，零警告；不代替契约语义评审 |

契约复核确认：回调借用期、同步线程、取消边界、只交付新增公共记录、提议不等于执行、观察失败不回滚／重放、完整结果与清理所有权均在头文件说明，并与测试对应。内核未修改；Host 外部符号仍仅内核 API、memcmp／memcpy 和工具链栈保护，默认 `test_host` 动态依赖仅 libc，没有终端／线程／网络依赖。原工作区保持干净；适配器、第三方、构建配置、公共内核／适配协议及 AGENTS.md 未改。四份涉及文档的本地链接／锚点、围栏和 `git diff --check` 均通过。

T1 离线基础增量完成，但 **T0 的最终库选型／PTY 关卡和 T2 界面均未完成**。未验证真实终端、跨线程 UI 桥接、真实模型、多轮或其他平台；没有安装依赖、提交或推送。下一最小工作是终端库关卡及 T2 的共享装配／可取消工作线程与授权契约，不能把本轮观察接口称为已交付 TUI。

## 21. T2 单任务 TUI 与终端库关卡

### 21.1 范围与实现

用户要求继续实现。本轮保留 `feat/tui` 的全部 T1 改动，先在 `docs/tui.md` 补具体接口与所有权，再实现可运行的单任务原型。最终新增背压回归失败，T2 未通过，不能用于真实任务；见 21.5。原 `main` 的已跟踪文件未由本任务修改；不调用真实模型、登录／刷新，不提交或推送。

- 新增默认 OFF 的 `MU_BUILD_TUI`、`mu tui` 路由；Linux、ncursesw ≥ 6.5、POSIX threads、UTF-8 locale 和前台 TTY 为显式条件。可选测试增加 Python PTY 驱动；TUI-only 不链接 HTTP／认证，缺 Host／库版本不足在配置期失败，没有自动下载或 fallback。
- `app/task.{c,h}` 从原 `run.c` 提取共同参数、可信 instructions、根规则、工具与有界存储装配。CLI 输出和 canonical 授权留在原入口；TUI 不另写 Agent 循环。任务拥有所有 Host 存储，清理失败保留整个 owner，不能只保留配置却提前释放借用内存。
- Host 增加请求级 `authorize_request`，与 legacy `authorize` 互斥。允许／拒绝／故障明确区分，回调收到内核请求 ID、模型请求 ID 和动作 ID；故障产生 `MU_HOST_AUTHORIZATION`／授权阶段错误，无工具执行、无伪造 denial。取消仍沿原查询／内核路径，返回允许也须经过最后检查。
- `app/tui/worker.c` 在单工作线程调用共同 task／Host。128 records＋512 KiB 公共镜像一次性预分配，先复制到未使用区再发布，慢 UI 无须确认也不会卡住 producer。UI 只读不可变已发布前缀；pending 另标诊断。授权载荷在 snapshot 锁内完整复制，避免超时后新请求覆盖旧 UI 借用；只有授权等待使用有期限的 condition variable。
- UI 实现分型记录、滚动、标量编辑、多行中文、编辑草稿保留、原子 bracketed paste、slash 命令、取消与退出回收。没有持久输入历史、工具折叠、Markdown／Diff、补全、Shell 或多轮；不支持的 `!` 模式和未知 slash 命令明确拒绝发送。`/new` 要求前任务已停止，每个新任务有独立 Run ID，不承诺之前的上下文。
- 新鲜授权挑战为 `yes RUN:REQUEST NONCE`。先绘制完整参数，清除排队输入，再揭示 Linux `getrandom` 生成的 64-bit 随机后缀；随机数不是新的执行权限，而是防止清输入时丢掉粘贴起始标记后，剩余文本碰巧匹配可预测 ID。空输入拒绝，粘贴不能批准，worker 再核对 Run／request 和当前等待状态。
- `app/tui/terminal.c` 私有后端统一终端输入／绘制／恢复。主线程独占终端并把信号转成互斥量保护的取消；worker 不读取 `sig_atomic_t`。输出设非阻塞 fd 并检查返回值，但库内部重试仍可能阻挡取消，不能宣称已实现有界输出；正常、SIGTERM、故障出口都尝试 endwin、原 termios 与 fd flags 恢复。已核对现有进程工具 fork→exec 仅调用 async-signal-safe Linux 操作，不在 child 使用 UI／分配器。
- `--demo` 使用显式离线决策器，仍调用真实文件／进程工具与相同授权。最终文本来自已提交观察，不预设任务成功。生产服务由原 provider 装配提供；界面启动和可选 `-- DRAFT` 不自动提交模型请求。

### 21.2 ncurses 6.3 的失败证据与 6.5 选择

最初使用环境中的 ncursesw 6.3-2ubuntu0.1：Debug／Release／Clang 功能测试通过，但 ASan/LSan 的 PTY 正常退出失败，报告 **109 bytes in 2 allocations**。开启完整分配栈后定位到 `newterm → _nc_tiparm/_nc_tparm_analyze`。查阅官方 6.3 源码确认 `delscreen` 已调用 `del_curterm`，后者未释放终端对象的 `fmt_buff`／`out_buff`；不能再调用一次 del_curterm 或依赖 `_nc_*` 私有符号补救。

官方 6.5 的 `del_curterm` 已释放这两个字段及相关缓存。当前最低依赖定为实际验证的 **6.5**，并用完全相同的原 PTY／sanitizer 测试复测通过，原 109 字节泄漏未再出现；随后新增的背压回归仍失败，所以不等于库选型或 T2 整体通过。未跳过泄漏检查、修改退出断言或添加 suppression；不是把 6.3 的失败说成正常成功，也不对未经验证的中间版本作兼容承诺。

来源为 `https://invisible-mirror.net/archives/ncurses/ncurses-6.5.tar.gz`，SHA-256：

```text
136d91bc269a9a5785e5f9e980bc76ab57428f604ce3e5a5a90cebc767971cc6
```

仅为验证，在 `/tmp/mu-t2-verification/ncurses` 前缀构建／部署库和头文件，未替换系统 6.3，也未 vendor 或自动下载进项目。使用原有 GCC；wide/shared、关闭普通静态／debug／Ada／C++／测试／程序／manpages、启用 pkg-config，terminfo 复用系统路径。初次安装命令附带了不存在的 `install.pc` target，前两项已完成后退出 2；该库的 pkg-config 实际由 `install.libs` 安装。日志也显示上游安装规则运行了 `ldconfig` 刷新系统缓存；随后改用 `DESTDIR` staging 重跑有效 targets 并仅复制隔离前缀。系统 loader cache 仍指向 `/lib/.../libncursesw.so.6`，项目验证二进制的 `ldd` 指向 `/tmp` 的 6.5。库文件没有装入系统目录，仓库构建本身没有安装／下载步骤。

第三方库未以 sanitizer 重新插桩；mu 及其 CMake 内建模块启用了 ASan/UBSan，分配拦截同时检测到了旧库泄漏。源码、构建日志和旧库完整失败栈保存在 `/tmp/mu-t2-verification/`，不要把普通第三方构建称为其完整 sanitizer 审计。

### 21.3 确定性证据与测试修正

- `test_host` 增加完整请求关联、ALLOW／DENY／ERROR／非法枚举、批准时取消、双回调误用拒绝；保留全部 T1 与原 Host 断言。
- `test_run` 仍编译实际 CLI，仅替换 provider，证明提取 task 后根规则、无网络、逐次权限及错误出口不变。
- `test_tui` 经真实线程／task／Host／本地工具验证改变文件内容影响最终回答；批准、拒绝、跨 Run／错配／重复响应、授权等待取消、fault、退出唤醒、步数预算、禁用写入均覆盖。线程创建故障注入验证无残留线程及信号 mask 恢复；重复清理失败保留 owner，调用方解除测试故障后显式关闭，原 Host cleanup 失败仍可见。编辑器覆盖 UTF-8 字节上限、中文、非法输入及控制字符安全转义。
- 启用 Codex 时，`test_tui` 同时装配生产 Codex adapter＋假传输；worker 读取真实 7／9 文件，第二次原生请求的真实工具输出被解析并决定最终 8／10。不是只测 demo，也不是另写模型循环。
- `tui_pty.py` 使用生产 `mu tui --demo` 和真正前台 PTY，检查输入／输出 termios 与 fd flags 的前后相等。覆盖非 TTY、dumb／无效 TERM、两次独立读取、中文多行、超限粘贴整次拒绝、未知命令和未实现 Shell 不执行、旧 typeahead 不授权、粘贴正确挑战也不授权、实际批准写文件、resize／小窗口、真实 sleep child 启动后 Escape 取消并回收、授权等待期间 SIGTERM 退出 130。
- 单独测试可执行文件用链接期 `wrefresh` 故障注入，运行同一 UI／后端，验证绘制失败返回 1 且恢复终端；生产二进制没有注入开关。此证据仅涵盖库返回错误，不证明实际输出受阻时库一定返回。
- 复查补充真实 worker 镜像边界：42 次小输出推进至 127 条已提交记录、8 次 60000 字节输出逼近字节上限，均由 Host 在下一请求预留时显式报容量不足，镜像无故障、无截断、无 pending。逐条比较已发布长文本，未扩大容量制造成功。
- 授权的 timed wait 可在回应同时到达时返回 ETIMEDOUT；新增链接期注入用例先复现旧代码仍批准（`timeout-red-test.log`），修复为超时优先拒绝，保留关联接收不等于执行的区别。期限加法也检查 time_t 可表示范围。
- 空插入的 `memcpy(NULL,0)` 被新增 UBSan 回归实际捕获（`editor-null-red-test.log`），已在调用库函数前处理空输入；显示投影同样在零容量时先返回失败，补空 span／零容量测试。
- 窄窗口授权挑战完整放入可滚动正文，但只在清旧输入后揭示；`/clear` 同时隐藏已显示的 pending 诊断，不改历史。PTY 验证这两条路径。

最初两个 PTY 断言失败属于测试预期错误，未通过更改产品权限掩盖：旧排队 `yes` 被保留为普通草稿而非授权，测试却假设草稿会消失，现显式 Ctrl-U 再输入 `/new`；ncurses 从 CANCELLING 改成 CANCELLED 时只发 `ED` 差分，原始字节流不一定出现完整单词，现检查取消专属的最终状态说明、`cancelled:true` 诊断及真实子进程已回收。新增超限粘贴测试也触发了相同的差分断言问题：`Paste rejected` → `Pasted text only` 不会重发公共 `Paste` 前缀，现等待唯一的“press Enter separately to submit”说明。副作用不存在、批准关联、取消和终端恢复断言全部保留。安全展示复核还使 ASCII 控制字符统一用四列 `\\xHH`，从实现上满足显示预算的每字节四列上界，而不是增加预算掩盖六列转义。

### 21.4 构建矩阵与限制

使用仓库 CMake／CTest，清空继承环境，只提供 PATH、隔离 HOME、UTF-8 locale、所需的 pkg-config 前缀及检查器选项。日志和脚本为 `/tmp/mu-t2-verification/verify.sh`、`nc65-*-{config,build,test}.log` 等。主要命令形态：

```sh
PKG_CONFIG_PATH=/tmp/mu-t2-verification/ncurses/lib/pkgconfig \
  cmake -S . -B build-t2-nc65-all-debug -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_TUI=ON \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON \
  -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON
cmake --build build-t2-nc65-all-debug -j4
ctest --test-dir build-t2-nc65-all-debug --output-on-failure
```

| 配置 | CTest／结果 |
| --- | --- |
| ncursesw 6.5＋全七服务 GCC Debug／Release／ASan+UBSan | 各 **17/18**；新增 `tui_pty` 背压取消失败 |
| ncursesw 6.5＋全七服务 Clang 14 Debug | **17/18**；同一失败 |
| TUI-only ASan+UBSan | **10/11**；同一失败，无模型／网络依赖 |
| 全七服务、TUI 关闭 | 16/16 |
| 默认／仅内核／工具且无 Host／Auth-only | 2/2、1/1、6/6、4/4 |
| TUI-only、测试／示例关闭 | 构建及 `mu --help` 通过；动态依赖只有 ncursesw 和 libc |
| TUI＋Host 关闭；TUI＋旧系统 ncursesw 6.3 | 配置按契约拒绝，无降级 |

另有 10 个公共／模块头文件分别经 GCC／Clang 严格 C99 独立编译通过；`include/` 和新增模块头文件 Doxygen 警告视为错误，零警告。59 个本地文档链接／锚点、代码围栏、空白及修改范围检查通过。默认 `test_host` 动态依赖仍只有 libc，未引入终端、网络或线程调用；离线示例仍实际输出 7→8、9→10。

ASan 含泄漏检测，UBSan 首错停止。Clang 14 ThreadSanitizer 的 PIE 与 non-PIE 两种构建均能编译，但运行在测试入口前报 `unexpected memory mapping`，退出 66；**本环境未取得动态竞态检查通过的证据**。没有为让它变绿而跳过并发测试、关检测或改变系统 ASLR。并发证据来自互斥量／发布／join 所有权复核及确定性握手测试，不等同于 TSan 通过。

T0／T2 **尚未通过**。T1 和默认／原 CLI 主线保留通过证据；真实终端人工体验、其他 TERM／locale／平台、真实模型 TUI、多轮、Steering、持久化、Shell、完整字素编辑仍未验证或未实现。没有调用真实模型、登录／刷新、提交或推送。原工作区后来出现 `docs/memory-research.md`、`docs/memory-research-sources.json` 两个未跟踪文件，未读取或触碰它们；不能继续把原工作区描述为完全干净。

### 21.5 上一轮阻塞：ncurses 输出背压阻挡取消

在源码复核中发现 6.5 `ncurses/tinfo/lib_tputs.c` 的 `_nc_flush` 对 EAGAIN／EINTR 持续 `continue`，外部 `refresh` 返回值检查无法约束这段循环。非阻塞 fd 并不等于整个库调用可取消。

新增实际 PTY 回归 `output_backpressure`：READY 后对真实 slave 执行 `tcflow(TCOOFF)`，输入一个字符触发重绘，观察进程 CPU 推进，再发送 SIGTERM。在 2 秒观察窗内程序没有退出；解除 TCOOFF 后才处理退出。该用例最后恢复流控并回收进程，不留旋转进程或测试终端。四种全服务配置及 TUI-only sanitizer 均在同一断言失败：

```text
AssertionError: output backpressure blocked SIGTERM cancellation
```

这不是模型、Host、进程工具或步数预算故障，也不是只改测试字符串可消除的问题。原正常路径全 18/18 的结果只证明此前覆盖范围，**不能作为最终 T2 已通过的证据**。README、配置提示和界面均标明未验收；不删除／跳过失败回归，不把延长等待或忽略 SIGTERM 当修复，不推进 T3。

下一步应先补终端库关卡，寻找能显式约束输出写入并报告失败的后端；若引入输出线程／隔离或改用其他库，须先说明为何 ncurses 公共 API 无法满足该边界、对线程及资源契约的影响，再实现和复测。现有 task、worker、编辑器、Host 与授权关联不需要复制或绕过。当前不叠加私有 `_nc_*` 清理、异步跳出库栈或关闭检查器的恢复补丁。

## 22. 有界 VT 后端与真实 TUI 验收

### 22.1 范围与实现依据

用户要求按真实模型与 production-grade 标准继续。保留整个未提交 worktree，开始前快照保存于 `/tmp/mu-tui-production/before/`，先复现原 ncurses PTY 背压失败（`backpressure-before.log`），再在 TUI 设计第 8 节明确替换方案和真实额度。本轮不改内核、Host、模型／工具适配器、认证实现或 third_party，不复制 Agent 循环，不提交／推送，也不触碰原工作区两个 memory-research 文件。

ncurses 的公开屏幕接口无法控制内部 write/retry；仅设置 O_NONBLOCK 不够。私有释放／跳栈或隔离线程会引入额外生命周期而不能简化此边界。保留既有布局／编辑与 UI＋单 worker，私有后端改为明确范围的 VT 实现：

- `terminal.c` 只接受 xterm、screen、tmux 及其 `-256color` TERM；不声称通用终端库，不自动 fallback。移除 ncurses、pkg-config 依赖，不引入替代库或额外线程。本轮仅下载两份公开候选源码用于 API 复核，没有安装任何依赖。
- 复用既有 `mu_posix_notice()` 的非阻塞、poll、单调绝对截止时间与取消语义；帧写入 500 ms、模式恢复 250 ms。退出诊断合为一次既有 1000 ms 输出预算，避免两个诊断累加阻挡退出。这些是终端预算，不是模型／动作期限。
- 视口至多 256 行、512 列、32768 cells，先校验几何再布局。两份固定 cell 缓冲＋每 cell 至多四字节编码帧，当前 Linux backend owner 小于 512 KiB；这是假定资源上限，不是性能测量结论。逐行差异绘制，仅完整成功才发布前一帧。尺寸或容量超额明确失败。
- `input.c` 为固定 64 字节 VT／UTF-8 解码器；完整未知按键不成为命令，损坏／过长／超时部分序列失败关闭。ESC 独立 25 ms 超时后仍保留 CSI/SS3 尾部识别，避免慢粘贴起始标记的剩余字节变成 Enter 命令。此情况可能已经触发取消，不承诺撤销取消。
- TUI 入口将 SIGHUP／SIGTSTP 转为协作取消并退出，避免断连留下真实工具子进程；不实现挂起／恢复，不改变其他 CLI 路由的信号策略。终端模式写不出去仍尝试恢复 termios／fd flags；断连或持续背压不能保证屏幕模式恢复，不因此无限等待。

### 22.2 先红后绿与新增边界

原 `output_backpressure()` 保留实际 `tcflow(TCOOFF)`、SIGTERM 和两秒退出断言，未提高时间限额或改成模拟 refresh。现在通过，并额外检查 termios／fd flags。新增实际初始化／重绘无信号背压期限、运行 sleep 时背压／断连／job-stop 的退出和回收、几何拒绝及上限、短写／EAGAIN／EINTR、分片 Unicode／CSI／粘贴、非法标量、超长／截断输入；检查器继续启用泄漏与 UB 首错停止。

首版 VT 对无变化的画面也写光标，原超限粘贴 PTY 测试记录 45 秒超时（`debug-first-test.log`）；修正无变化光标重复输出后，同一测试通过。PTY 发送端也改为有期限、同时排空输出，避免测试自身在双向流控或被测进程退出后永久阻塞；所有原有容量、权限、副作用与恢复断言保留。

真实实验后又补到了一个错误分类边界：在 write 内到达 SIGTERM 时，旧 bool 绘制结果把协作取消报告成前端失败，退出 1 而非 130。`cancel-during-write-red.log` 先记录该失败，再将私有绘制结果区分为 OK／ERROR／CANCELLED，增加初始化中取消的相同回归。真正的 I/O／恢复失败仍返回 1，不通过检查信号就吞掉任意故障。此末尾修正仅做离线复验，没有增加真实调用；下节真实证据不能表述为最终二进制再次经过网络复测。

### 22.3 最终离线验证

入口仍为仓库 CMake／CTest。`/tmp/mu-tui-production/verify.sh` 在清空继承环境后执行配置、构建、CTest；日志为各配置的 `*-{config,build,test}.log`。示例：

```sh
cmake -S . -B build-vt-sanitize -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON \
  -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON -DMU_BUILD_DEEPSEEK=ON \
  -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON -DMU_ENABLE_SANITIZERS=ON
cmake --build build-vt-sanitize -j4
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-vt-sanitize --output-on-failure
```

| 配置／检查 | 结果 |
| --- | --- |
| 全七服务＋TUI，GCC Debug／Release／ASan+UBSan | 各 **19/19** |
| 全七服务＋TUI，Clang 14 Debug | **19/19** |
| TUI-only，GCC ASan+UBSan | **12/12** |
| 全七服务、TUI 关闭 | **16/16** |
| 默认／仅内核／工具且无 Host／Auth-only | **2/2、1/1、6/6、4/4** |
| TUI-only、关闭测试／示例 | 构建及 `mu --help` 通过；动态依赖仅 libc |
| TUI＋Host 关闭；非 Linux 目标 | 配置明确拒绝 |
| Clang TSan | 构建成功，运行入口前仍报 `unexpected memory mapping`；不是竞态检查通过 |
| 11 个公共／模块头独立严格 C99 编译 | GCC／Clang 均通过 |
| Doxygen（警告视为错误）；文档与范围审计 | 零警告；59 个本地链接／锚点、围栏、空白及受保护目录检查通过 |

默认 Host 动态依赖仍仅 libc，离线示例继续为 `fixture=7 answer=8`、`fixture=9 answer=10`。TERM 字符串矩阵只证明声明门控及 PTY 路径，不替代实际 tmux／screen／终端模拟器的人工使用验收。

### 22.4 真实 Codex：两项通过，完整修复未通过

2026-12-11 使用 mu 自有、当时本地未过期的 Codex 凭证；未登录／刷新或读取其他客户端凭证。明确选择 `gpt-6-astra`，本轮新额度为只读 2、修复 6、独立在途取消 1，共 9 次应用层传输尝试；不沿用历史额度，不换模型、不重试失败任务或提高预算。

全部经真实 `mu tui` → task → worker → `mu_host_run()` → 原生产 adapter／transport。PTY supervisor `/tmp/mu-tui-production/live.py` 只发送人工审核后的输入并保存公开屏幕，既不调用模型／工具，也不负责 Agent 调度；模型私有状态不进入记录。工作区均为新建的 `/tmp/mu-tui-production/fixtures/` 子目录，不发送本仓库文件。屏幕、原始终端输出、人工确认命令、退出／恢复结果和外部检查位于 `live/`；汇总 `live/verification.json` 明确保留 `repair_completed_by_agent: false`。

1. **只读，2 次，通过。** 实际 `read_file` 观察含随机标记 `VT_PROOF_d3faa1f26365dc9f` 和 `709266`，最终 assistant 返回相同标记和 `709267`；按最终 assistant 区段而非整个屏幕搜索比对独立 oracle。协议 COMPLETED，UI 退出 0，termios／fd flags 恢复和模式恢复序列核对通过。
2. **修复，6 次，不完整。** 新建 C 项目的规则要求先观察失败，再仅修改 `sum_even.c`，保持测试与 Makefile 不变，最后复测。模型串行读取 AGENTS.md、源码、测试、Makefile（模型请求 1／3／5／7），再提议 `run_process`（9）。人工审阅完整参数后批准动作请求 10：`{"argv":["make","check"],"cwd":"."}`；实际观察为 exit_code 2、四项失败。模型第六次调用（11）提议精确将 `n < hi` 改为 `n <= hi`，再次审阅并批准动作请求 12，观察确认应用及持久化成功。随后传输预算在发送前拒绝继续，公开显示 `Codex model-request budget exhausted`，最终为 **MODEL FAILURE**，不是内核 BUDGET EXHAUSTED 或协议 COMPLETED。未追加复测／总结／NOTES 请求；UI `/quit` 的 0 也不能算任务成功。
3. **独立在途取消，1 次，通过。** 使用事先单独分配的取消预算，未追加修复请求。观察到属于该 TUI 进程的已建立 TCP socket、界面仍 RUNNING 且没有公开决策，0.5 秒后发送 SIGINT；**0.803 秒**内退出 130，termios／fd flags 恢复和模式恢复序列核对通过，无提议动作。此证据不证明服务端未计费或撤销已接收请求，也不是物理 HTTP 抓包计数。

Agent 完全停止后，可信验收器核对受保护文件哈希和唯一的源码差异。原固定外部 oracle 在修复前 exit 1；修复后，外部执行的原 `make check` 通过，GCC、Clang、GCC ASan+UBSan 三个独立构建各输出 `ORACLE PASS 1007 cases`。输入契约是两端在 [-1000,1000] 的闭区间，逆序返回零；没有把这个有限契约冒充所有整数范围。外部 oracle 的成功证明补丁满足本次检查，**不补写模型未执行的复测／最终回答**，也不是模型任务已完整完成。

实际应用层传输额度为 **9/9**，预算拒绝没有调用新的 `curl_easy_perform()`；未抓包计量物理请求或费用。真实记录完成时间分别为 06:55:01、06:59:51、07:01:14 UTC，包含人工审阅等待，不作为模型／终端性能数据。没有遗留 TUI、supervisor 或受管理 sleep。

### 22.5 当前结论与下一步

T0 当前 Linux PTY 后端关卡及 T2 离线闭环通过，T1 保留；本轮真实只读与在途取消通过。**完整生产验收仍未完成**：真实修复没有在限额内形成完整“失败→修复→模型复测→完成”，真实终端人工体验未做，TSan 环境不可运行；T3–T5 尚未实施。这里不通过延长预算、把外部检查称为 Agent 完成或删除失败证据来打钩。

下一最小建议是用户重新授权一次独立修复实验，最多 10 次请求，覆盖已观察到的四次读取、初次测试、编辑、复测、可选说明与最终回答；不得自动消耗该建议额度，也不继承本轮已用完的 9 次。需要在可用环境补竞态检查及人工终端体验后，再评审跨 Run 会话契约，而不是直接推进多轮。

## 23. 重新授权的真实修复验收

用户确认继续第 22.5 节建议。本轮单独授权 mu 自有 Codex 凭证、`gpt-6-astra`、新建临时 C 工程，最多 **10 次新请求**；不复用上一轮修复后的工作区或已耗尽额度，不刷新、换模型或自动重试。实际修复仍由生产 `mu tui` 和既有 Host 运行，写入／执行逐次审阅批准。保持当前源码和预算契约不变，不为取得通过而增加恢复机制。

完成证据预先固定为：模型观察原测试失败 → 获准修改源码 → 模型自行运行未改动的测试并观察通过 → 最终回答准确说明结果且协议 COMPLETED → 正常退出与 PTY 状态恢复 → 独立 GCC／Clang／ASan+UBSan oracle 通过。保护根规则、测试、Makefile 和工作区外 oracle；实验前保存它们及实际二进制的哈希。失败和不足均如实保留，不由外部 runner 代替缺失的模型步骤。人工真实终端体验、TSan 环境和 T3–T5 不在本次修复实验中冒充已验收。

### 23.1 实际执行与结果

证据目录为 `/tmp/mu-tui-repair-OQnSmhe1/`。先重新构建当前 Debug 全服务二进制并执行 CTest **19/19**；本地凭证状态为未过期，不把该状态当作模型权限验证。保存实际执行的二进制副本 `evidence/mu-tested`，SHA-256 为 `11961a540edd994de74de6ac65be662e27d384acce5ce8a8dc1ac0f47750266f`，实验后再次核对一致。本次包含第 22.2 节末尾的取消分类修正，没有在真实实验之后继续改产品源码。

新工作区 `workspace/` 仍使用有缺陷的 `sum_even.c`，不是上一轮修复后的文件；项目测试改用新的端点 8、-8、-4 等，规则标记为 `TUI_REPAIR_20261211_OQnSmhe1`。原测试、Makefile、AGENTS.md 的哈希与外部 oracle 哈希在模型开始前固定。外部 oracle 先对未修复源码实际运行，exit 1，不能用预设“存在缺陷”代替失败证据。

生产入口等价命令如下，PTY supervisor 只提供键盘输入、保存公开屏幕并回收进程，不直接调模型或工具：

```sh
mu tui --provider codex --model gpt-6-astra \
  --workspace /tmp/mu-tui-repair-OQnSmhe1/workspace --allow-read \
  --allow-write --allow-exec --command-timeout-ms 10000 --requests 10 --steps 32
```

沿用上轮的 32 步与 10000 ms 单命令期限；只将新独立实验的传输上限按本次授权设为 10，不提高队列、历史、工具输出或授权等待上限。采集失败阈值为终端记录 4 MiB、屏幕快照日志 8 MiB，supervisor 总期限仍为 300 秒；超额报错停止，不静默丢日志。模型只看到新建项目、用户任务、固定应用指令／工具 schema 与真实观察，不发送本仓库文件或工作区外 oracle，不暴露凭证或模型私有状态。

| 阶段 | 真实关联与证据 |
| --- | --- |
| 读取上下文 | 模型请求 1／3／5／7 分别读取 AGENTS.md、sum_even.c、test_sum.c、Makefile；动作观察 2／4／6／8 |
| 原测试失败 | 模型请求 9 提议 `run_process`，完整参数 `{"argv":["make","check"],"cwd":"."}`；核对原四文件未变后，逐次批准动作请求 10；真实 exit_code 2，四项失败 |
| 修复 | 模型请求 11 提议 `edit_file`，仅将 `for (n = lo; n < hi; ++n)` 替换为 `for (n = lo; n <= hi; ++n)`；批准动作请求 12，观察确认 applied／durability_confirmed，cleanup_pending 为 false |
| 模型复测 | 模型请求 13 再提议相同 `make check`；核对唯一源码差异、测试／Makefile／规则哈希后，独立批准动作请求 14；真实 exit_code 0，`PROJECT CHECK PASS`，没有输出截断、超时或取消 |
| 模型完成 | 第 8 次模型调用返回准确规则标记、原四项失败、修复内容及复测结果；明确仅运行原有五个测试，没有声称执行外部 oracle；状态为 **COMPLETED (protocol; verify goal)** |
| 退出 | 通过 PTY 输入 `/quit` 后 UI exit 0，进程回收；termios／fd flags 恢复，bracketed paste／alternate screen 退出序列核对通过 |

三次批准由本轮助手逐次审阅完整参数后通过 PTY 输入，分别绑定请求 10、12、14 的不同随机挑战；不是被测模型自批、通配批准、脚本自动批准或使用旧确认。实际只使用 `read_file`、`edit_file`、`run_process`；未创建可选 NOTES.md，也未调用 `write_file`，不能由此声称新增文件工具的真实模型验收。原测试失败如下，随后由模型自己运行未修改测试转为通过：

```text
FAIL [8,8]: got=0 expected=8
FAIL [2,8]: got=12 expected=20
FAIL [-8,-2]: got=-18 expected=-20
FAIL [-4,4]: got=-4 expected=0
```

实际使用 **8/10 次应用层模型调用**，按七个已关联的动作决策及一次最终决策核对，源码路径无自动重试；没有抓包计量物理 HTTP 请求或费用。剩余 2 次未消费，也不作为后续任务的默认授权。2026-12-11 **08:13:32 UTC** 完成退出，总历时约 122 秒含逐次审阅等待，不是性能测量。

### 23.2 独立验收与回归

模型与 worker 完全停止后，可信 runner 再核对：根规则、原测试、Makefile 和外部 oracle 全部保持原哈希；唯一源码变化为 `<` → `<=`，额外文件只有模型运行 `make check` 产生的 `check_sum`。本轮没有由外部 runner 代跑项目 `make check` 来替代模型复测；项目通过证据来自动作观察 14。

固定外部 `evidence/oracle.c` 的 SHA-256 为 `863ebb51c7e30d01770cea0aa8137b465b33379cb51f355d367b29047b978efe`。对同一最终源码分别以 GCC、Clang 14、GCC ASan+UBSan 编译运行，各 **1007/1007**，exit 0。保持严格 C99 警告、`ASAN_OPTIONS=detect_leaks=1` 与 `UBSAN_OPTIONS=halt_on_error=1`；没有修改断言、关闭检测或扩大函数输入契约。验证范围仍是 [-1000,1000] 端点的闭区间求偶数和及逆序返回零，不是所有整数范围或任意代码的沙箱保证。

本轮实际执行 `cmake --build build-vt-debug -j4`、`ctest --test-dir build-vt-debug --output-on-failure`，并重新构建／执行 `build-vt-sanitize` 的同一全服务 CTest（泄漏检查和 UB 首错停止开启），两组均 **19/19**。其余配置未在本轮重跑，第 22 节的历史矩阵仍保留。文件基线复核确认本轮仓库仅四份 Markdown 有变化，所有产品源码、构建配置及测试保持原样；59 个本地链接／锚点、围栏、空白及原工作区已跟踪文件范围检查通过。

主要证据：

- `evidence/repair/{terminal.raw,screens.txt,commands.jsonl,state.json,result.json,final-answer.txt}`：公开终端记录、逐次输入、真实工具关联、最终回答、退出与恢复。
- `evidence/{workspace-before.json,initial-hashes.txt,oracle-before.sha256,sum_even-before.c}`：实验前文件及二进制基线；原始失败保留于 `oracle-before.log`。
- `evidence/oracle-{gcc,clang,sanitize}{,-build}.log`：独立编译／运行；`verify.py` 与 `evidence/verification.json` 核对失败→修改→模型复测→完成、哈希、期限标志、审批及回收，不靠整个屏幕中出现成功字符串判定通过。
- `evidence/{build,test,sanitize-build,sanitize-test}.log`、`evidence/repository-before.json`、`evidence/scope-audit.json`：本轮实际构建／CTest 与文档范围核对。

**本次真实修复验收通过。** 这是当前二进制、指定 Codex 模型、当前 Linux 和此任务的完整闭环证据；不删除上一轮 6 次预算耗尽的事实，也不把它追溯改写成成功。产品源码没有变化，本轮只同步验收文档，未提交／推送。TUI 的人工真实终端体验、可运行环境中的 TSan、T3–T5 多轮与后续交互仍各自待验或未实现，不宣称整个 TUI 已 production-ready。

## 24. 默认 TUI 入口优化

用户确认第 23 节后的使用方式调研建议，先实施入口闭环而非多轮。实施前基线在 `/tmp/mu-entry-implementation/before/` 与 `before.json`，保留所有原有未提交改动。具体契约见 TUI 第 10 节：默认 TUI／当前目录、非 TTY 显式拒绝、用户级有界设置、界面内模型与权限引导、独立安装入口；不增加第二套 Agent 循环，不改变逐次动作授权，不读其他客户端凭证，不发真实模型请求或自动登录／刷新。

实施前验收条件：设置解析／文件失败边界单测；零参数和重新启动的真实 PTY；未授权不加载规则／不发请求；同一路径 demo 读取／变更／取消；原 CLI、全服务 Debug／sanitizer、TUI-only 和 TUI 关闭构建回归。历史真实模型证据仍仅属于当时二进制，不能无条件迁移到本轮修改版本。

### 24.1 实现与先红后绿

- `app/cli.c` 默认路由到 TUI，保留 `mu tui`、`mu run`、认证和帮助；裸 `mu` 的非 TTY 输入明确拒绝，不把管道内容当模型提示。CMake 增加显式安装 `mu` 到用户指定前缀，默认库构建仍不开启 TUI。
- `app/task.c` 将现有默认值、纯参数覆盖和单任务 CLI 的严格启动条件分开。`app/tui/setup.c` 从当前目录、用户设置和显式选项形成有效配置；命令只在没有 worker/provider owner 时修改选择，读状态命令不改 Run。原 Host、worker、模型／工具协议没有第二套执行路径。
- `app/settings.c` 使用已有 yyjson 和 Linux 文件接口，只保存 1024-byte 上限内的非秘密默认值。0600 单链接文件、0700 用户目录、无符号链接遍历、非阻塞目录锁、独占临时文件及原子替换的失败均可见；不借用 Codex 认证存储、不增加认证／网络依赖。临时 CLI 覆盖只有 `/settings save` 才写入；权限不持久化，demo 不读取生产设置。
- 界面增加 `/model`、`/permissions`、`/status`、`/settings save`、`/login` 指引。只列本构建的提供方，不联网探测模型；认证仍通过原入口或环境变量显式完成。模型与路径字符串由 setup owner 持有，worker 清理失败时连同 UI owner 保留，避免释放仍被借用的数据。
- `entry-red.log` 先记录旧版零参数启动返回 usage、exit 2，无法出现 READY；实现后同一 PTY 用例通过。评审又发现首版把非法 `MU_CONFIG_DIR` 当作不可保存的临时配置继续启动；`config-path-red.log` 先复现未拒绝相对路径，再移除这条隐式恢复，路径错误现在明确失败。

新增 `settings`、`tui_setup`、`tui_entry` 三个离线 CTest。设置单测覆盖严格 schema、重复／未知字段、版本、NUL、非法 ID、限额、空／超长文件、符号链接／硬链接／FIFO、权限、锁争用、遗留临时文件、短 I/O、读取／关闭／rename／两处 fsync 故障及失败时输出不变。明确验证 rename 后 fsync 失败时新文件已可见，不能报告旧文件未变。

PTY 在独立 HOME／工作区中启动实际二进制。Linux inotify 观察根 `AGENTS.md`：启动、配置、缺少许可的提交和仅授予读取许可均无打开事件；真正提交 demo 后才打开并显示实际文件内容。启用写入能力后仍停在原随机挑战，拒绝后文件不存在。保存后零参数重启恢复选择与预算，但不恢复许可；CLI 覆盖不污染文件，未编译提供方不回退，损坏设置失败，显式 demo 忽略生产设置。另验证相对 `-C`、无 TTY 不发送管道数据、两个帮助入口、安装后的同一 PTY 路径。原 PTY 背压、期限、取消、断连、粘贴、恢复和真实进程回收断言／超时均保留。

### 24.2 最终离线结果

实际使用仓库 `cmake --build`／`ctest --test-dir ... --output-on-failure`；sanitizer 使用 `ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1`。日志位于 `/tmp/mu-entry-implementation/*-{build,test}.log`，最终源码构建后重新执行矩阵：

| 配置／检查 | 本轮结果 |
| --- | --- |
| 全七服务＋TUI，GCC Debug／Release／ASan+UBSan | 各 **22/22** |
| 全七服务＋TUI，Clang 14 Debug | **22/22** |
| TUI-only，GCC ASan+UBSan | **15/15** |
| 全七服务，TUI 关闭 | **16/16** |
| 默认／仅内核／工具无 Host／Auth-only | **2/2、1/1、6/6、4/4** |
| TUI-only，关闭测试／示例 | 构建、帮助通过；动态依赖仅 libc |
| `cmake --install` 到临时前缀 | 安装 ELF 与 Debug ELF 哈希一致；安装后入口 PTY 通过 |
| 14 个公共／模块头独立 C99 编译 | GCC／Clang 严格警告通过 |
| Doxygen／文档及范围 | 零警告；60 个本地链接／锚点、围栏、空白通过 |

离线示例仍为 7→8、9→10。`audit.py`、`audit.log`、`verification.json` 和 `after.json` 核对本轮 12 个已有文件变化与 7 个新增文件；相对开始时的其他已有改动均保留。`mukernel/`、`adapters/`、`third_party/`、公共内核／适配头和原工作区的已跟踪文件未改；未触碰原工作区的 memory-research 文件，未提交／推送。

**入口闭环离线验收通过**。当前可执行文件为 `/host/codespace/mu-tui/build-vt-debug/mu`，从目标项目目录直接运行即可打开界面，无需准备 demo 文件或启动参数。仍未实现跨 Run 会话、持久会话、内嵌登录或记住项目许可；预算默认值尚未提高。本轮零真实模型请求，没有登录／刷新，没有重跑 TSan，也没有将 PTY 自动化称为人工终端体验。完整生产验收与后续阶段仍按各自关卡推进。

## 25. 有界多轮会话与交互验收

用户要求继续实现可交互产品级 TUI，并确认正式模型验证范围：mu 自有 Codex、`gpt-6-astra`、新建临时项目、最多 12 次请求，仅实验参数控制，不硬编码产品。实施前基线保存于 `/tmp/mu-session-implementation/before/`（117 个文件）；先按 TUI 第 11 节明确 Host owner、原生模型生命周期、跨 Run 关联和失败边界。随后实现并验证共用 Host 会话执行、应用／worker 所有权、四种协议新用户回合、UI 连续输入和有界命令补全；离线验收后才执行真实修复及追问，没有追加调用或修改断言制造成功。

### 25.1 实现与取舍

- `mu_host_session_*` 绑定调用者存储并管理模型、公共提交游标与 Run 序号；与原 `mu_host_run` 共用同一个执行函数。每回合使用新内核和独立工具实例，模型实例直到会话关闭才释放；不把 Session 放进内核，也不在 Host 引入分配、线程或 I/O。
- `mu_record_t.run_id` 为会话内身份，单任务为 0、会话从 1 递增。请求／动作仍按 Run 内关联。Codex、Anthropic、Chat Completions、Gemini 在工具调用均已完成后接受新 USER，保留原生历史和私有状态，观察同时校验 Run。公共 ABI 需重编译、完整初始化。
- `app/session.{c,h}` 拥有 128 records／512 KiB 公共历史，task 借用存储并继续承担原有装配／根规则／工具职责；模型私有池上限不变。worker 在 join 之后顺序替换，下一回合镜像先复制已提交前缀。单次 worker 便捷入口也使用同一会话运行路径，不为 Fake 复制循环。
- 正常 `COMPLETED` 后可直接输入追问；其他结束或失败冻结会话，需要 `/new`。不把 pending 当历史、不重放动作、不隐式修复原生状态。工具／模型关闭失败保留 owner；策略回调仅借用至同步运行返回，关闭不调用已结束 worker 的策略回调。
- USER 显示读取各自的应用封套，不复用当前 prompt。`/clear` 仅隐藏显示，`/new` 才清空历史。授权 UI 的进程内 Run 代号不复用；公共记录中的会话内序号显示为 `turn`，不会与审批标识混淆。
- Tab 只补 slash 文字，不提交／批准；粘贴语义和随机挑战未改变。`/limits REQUESTS STEPS` 使用原覆盖解析与 1..128 校验，只有没有会话 owner 时可改。默认仍 4／8；请求按 provider owner（TUI 整个会话）累计，步数按 Run 计算。12 没有进入生产默认值或专用分支。

### 25.2 确定性验证与失败记录

- 同一个新 PTY 用例在入口版安装副本上失败：首回合完成后无法执行第二次输入，`SECOND_FACT` 未出现；保留 `session-red.log` 和最终相同测试的 `session-red-confirmed.log`。新版本通过实际双回合、旧 USER 内容、配置锁定、Tab 不提交、清显示、失败冻结、新会话、逐次审批和终端恢复。
- Host 测试检查一次模型 open／多次工具 open-close、第二回合读取首回合真实反馈而不再执行工具、请求 ID 重用但 Run 不同、API 拒绝不变、累积容量、取消／拒绝／预算／模型失败后禁止继续，以及关闭失败保留 owner。
- 四种生产协议＋假传输使用真实文件 9→10，第二回合根据先前回答生成 11；逐项比较原生历史前缀，包括私有 reasoning／签名与工具结果，确认新 USER 只追加、不丢历史。错 Run 观察、待处理动作期间 USER、重复／错配观察在请求前拒绝。
- worker 通过同一 session 路径执行两次只创建写入再读取第一份文件；保留全部旧记录、拒绝旧 Run 审批，实际获得 `ALPHA` 而非旧轮的 `BETA` 观察。线程创建失败不破坏已提交前缀；原镜像容量、授权期限竞争、取消进程、粘贴、背压和恢复测试保留。
- 旧模型在 worker 完成时已经关闭的断言按新生命周期迁移：现在先确认 Run 完成但模型尚未 close，再实际触发 session close 故障、检查保留状态，最后显式重试清理成功。没有删除清理失败验证。旧 `/new`、标题文案断言同步改名，没有放宽期限。
- 首次 Chat 新回合 fixture 缺少必需 response ID，正确报 `MODEL FAILURE`；由 gdb 定位后只修正测试响应，不放宽协议解析。新 PTY 等待曾误匹配帮助文字中的 `COMPLETED`，日志保留；测试改为完整状态前缀，帮助不用状态大写标签。示例入口首次误写成不存在的 `mu_example`（exit 127），保留该日志，随后使用真实目标 `mu-minimal` 成功运行。

最终实际入口：`cmake --build build-vt-NAME -j4`、`ctest --test-dir build-vt-NAME --output-on-failure`；sanitizer 使用 `ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1`。没有跳过、抑制或放宽有效检查。

| 构建／检查 | 结果 |
| --- | --- |
| 全七服务＋TUI，GCC Debug／Release／ASan+UBSan | 各 **23/23** |
| 全七服务＋TUI，Clang 14 Debug | **23/23** |
| TUI-only，GCC ASan+UBSan | **16/16** |
| 全七服务，无 TUI | **16/16** |
| 默认／仅内核／工具无 Host／Auth-only | **2/2、1/1、6/6、4/4** |
| TUI-only，关闭测试／示例 | 构建、帮助成功；动态依赖仅 libc |
| 临时前缀安装 | 安装后二进制与实际模型验收 ELF 哈希一致；入口和会话 PTY 通过 |
| 公共／模块头独立严格 C99 | 15 个头，GCC／Clang 编译通过 |
| Doxygen | 零警告；不作为运行依赖 |

证据：`/tmp/mu-session-implementation/*-final-{build,test}.log`、`Doxyfile`／`doxygen.log`、`installed-{entry,session}.log`、`example.log` 与范围审计。最小示例仍为 7→8、9→10。只安装到 `/tmp/mu-session-implementation/install`，没有全局安装。

TSan 本轮重新构建，但一次运行在输出前 exit 139；随后在保持 ASLR 的 gdb 下设置 `main` 断点，运行时在断点前报 `unexpected memory mapping`、exit 66；直接再次运行同样 exit 66。保留 `tsan-test.log`、`tsan-debug.log`、`tsan-repeat.log`，不把空输出的首次崩溃包装为通过。未改变 ASLR、未 suppression；**动态竞态关卡仍未完成**。

### 25.3 正式模型：同一会话修复与追问

新项目及外部证据：`/tmp/mu-session-live-icc2tdmw/`。生产二进制固定为 `evidence/mu-tested`，SHA-256：

```text
5f4420dfe2768ed621838856c3cdc19cf1e6785f8c864627c2ca90e0d0d40161
```

调用 Codex `gpt-6-astra`，外部启动参数 `--requests 12 --steps 32 --command-timeout-ms 10000`，只发送新临时项目；mu 自有凭证，不登录／刷新、不换模型或自动重试。独立设置目录，不接触其他客户端缓存。supervisor 只收集公开 VT 显示和传递审阅后的键盘输入，不调模型／工具、不自动批准；仍使用 300 秒总期限及 4 MiB 原始／8 MiB 屏幕证据上限。

**第一回合 7 次请求**：三个真实读取 `sum_even.c`、`test_sum.c`、`Makefile` → 执行 `make check`，exit 2、四个实际失败 → 精确修改唯一源码条件 `n < hi`→`n <= hi` → 模型再次执行 `make check`，exit 0、`PROJECT CHECK PASS` → 准确总结，只陈述五个项目用例。三个写入／执行请求逐个审阅并批准，分别为 UI Run 1 的请求 8、10、12；原失败 `[2,8]` 实际为 `got=12 expected=20`。

**第二回合 1 次请求**：未执行 `/new`、未重开 provider，直接输入追问，要求不调用工具。模型准确引用原失败完整行、随机 `SESSION_WITNESS_4a40bf80645fd639`、前后 exit 2／0，解释逆序区间返回零，并声明追问没有新增测试。没有第二回合动作／观察，也没有重新发送原任务作为独立 Run 冒充会话。

合计 **8/12 次应用层模型请求**；剩余 4 次不消费、不滚存。计数来自六次带动作的完整公开决策及两次最终回答，固定生产 HTTP 路径与 owner 限额未变；不是抓包或费用计量。复用的 supervisor 中 `network_established` 仅用于此前取消探针，本次没有启用连接采样，不把其 false 字段解释为没有真实网络调用。

独立核验：规则、测试、Makefile 哈希不变，唯一源码变化为 `<`→`<=`，额外文件只有 `check_sum`，没有报告／`write_file`。外部 oracle 在原代码先失败；固定 oracle SHA-256：

```text
952da062c7aa7e7bfc9b140e7876480bc852a5c3ad22a1f4e6ae7342dd3f2957
```

修复后 GCC、Clang 14、ASan+UBSan 各 **1007/1007**。测试过程无截断、超时、取消或不完整输出；`/quit` exit 0，termios／fd flags、paste／alternate-screen 恢复及进程回收通过。结束于 **2026-12-11 13:12:18 UTC**，160.884 秒含审阅等待，不作为性能数据。最后重建的 Debug ELF 与实际验收副本哈希仍相同。

公开证据与独立检查：`evidence/conversation/{terminal.raw,screens.txt,commands.jsonl,first-completed.json,second-completed.json,result.json,answer-1.txt,answer-2.txt}`、`workspace-before.json`、`initial.json`、`oracle-*.log`、`verify.py` 及 `evidence/verification.json`。没有记录原生私有推理、凭证或完整 HTTP 请求。

### 25.4 范围与未完成项

本阶段相对入口版改动 29 个已有文件，新增 `app/session.c`、`app/session.h`、`tests/tui_session.py`；既有未提交改动保留。内核、工具适配器、传输、认证、第三方、默认值及原 `main` 的已跟踪文件未改。不提交、不推送。

正常完成的有界多轮、默认入口、配置指引和逐请求授权已有确定性与此次主线正式模型证据。**不等于完整 production-ready**：人工真实终端／复用器体验和可运行环境的动态竞态检查仍未完成；失败／取消后的会话恢复、Shell、文件补全、steering／队列、持久化、Markdown／Diff、公开 token 增量和完整字素编辑仍待后续契约与实现。不将此次特定模型／Linux／临时工程的成功泛化到所有服务和部署环境。

## 26. 日常编辑与可逆工具视图

用户要求继续完成 TUI。本轮从已提交并推送的 `d950185`、干净 `feat/tui` 开始；120 个已跟踪文件及旧 ELF 保存于 `/tmp/mu-interaction-implementation/before/`、`before.json`、`mu-before`。实施前在 TUI 第 12 节明确最小交付：修正上下键不能编辑多行草稿的实际缺口，增加不自动执行的输入回忆，以及不丢元数据的工具阅读视图。保留同一 Host／worker 路径；本轮零真实模型请求，不延续 8/12 实验的剩余额度。

### 26.1 实现与边界

- 编辑器统一拥有光标规则。上下按逻辑行移动并保留期望显示列；中文宽字符不落入半个字符，短行不覆盖期望列。Home/End 为逻辑行首尾，Ctrl-Home/End 为全文首尾；Ctrl-Left/Right、Ctrl-W 使用空白分词，Ctrl-K 删除至行尾／下一 LF。PgUp/PgDn 专用于会话滚动。仍为 Unicode 标量编辑，不冒充软折行或完整字素导航。
- `app/tui/recall.{c,h}` 只保存最近 16 个已启动 worker 的输入副本及浏览前草稿，16×16384 UTF-8 bytes 加终止符、索引和一份固定编辑器；不复制整个模型会话。Ctrl-P/N 不执行任务，返回原草稿时恢复光标；回忆项不可变，浏览离开会放弃对副本的修改。覆盖最旧回忆项是明确的最近窗口，不裁剪 Host 历史。命令、审批、启动前拒绝的输入不记录；审批与粘贴中的回忆键不能变成授权。`/new` 清回忆，`/clear` 不清，不持久化。
- `app/tui/presentation.{c,h}` 只读公开 ACTION／OBSERVATION，支持 `/tools compact|full|raw`。默认将已知内容／输出／前后预览字符串限制到 480 显示标量、6 逻辑行并明确标记省略；full 展开已存文本，raw 保留原始安全转义载荷。元数据及未知字段完整显示，仅展开一层 change 对象，其他结构保持完整 JSON，不建立通用组件树或协议解释器。
- 读取范围／more、进程 exit_code／signal／取消／期限／截断／不完整、文件 applied／持久化／清理等事实不被折叠，不从它们推断目标完成。解析不可用或载荷未知时保留完整原文，而不是折叠可能包含错误的诊断；其他格式化／容量故障明确停止前端。进程 escaped-bytes 不重复解码，所有控制／零宽字符仍安全转义。
- 授权始终独立显示完整原始参数、新鲜 Run／request／nonce，不使用折叠摘要代替审阅。显示切换不改上下文、预算、权限、模型实例或提交事实。内核、Host、会话所有权、适配器、传输、认证、默认 4／8 预算和依赖均未改变。
- 修正 TUI 文档开头遗留的“当前仍为单任务”描述；早期阶段证据保留为历史，不把旧 ELF 的真实模型结果算作新版本网络复验。

### 26.2 确定性回归与故障证据

新增 CTest `tui_interaction`、`tui_interaction_pty`。同一新 PTY 用例在旧 ELF 上先红：`one\nsecond` 后按 Up 插入 Y，实际仍在第二行插入，而非第一行；`arrows-red.log` 保留。更早 Ctrl-Home／词移动失败亦留在 `interaction-red.log`，没有替换或删除失败证据。

- 单元验证逻辑行、空行、中文半宽目标、tab、短行恢复期望列、词删除和 LF 合并；10,000 个确定性按键序列逐步核对光标／标量／UTF-8 字节不变量及拒绝不变。最终边界复审另发现无内容可删时会丢失期望列；先以 `noop-red.log` 复现，再使空删除真正不改变编辑器，短行继续移动可恢复原列。
- 回忆覆盖环满、最旧边界、16 KiB 输入、原草稿及光标恢复、回忆副本不改原项、结束浏览和空输入拒绝。原编辑测试改用新的语义入口移动光标，保留原断言。
- 工具展示覆盖 ERROR 与 exit_code=0 同时保留、所有截断／清理标志、未知字段、坏 JSON／重复键、空 NULL span、控制字节及零宽字符、精确容量与越界哨兵；512 KiB 载荷验证展开上界，原始记录不变。malloc 故障分别验证解析不可用时完整原文仍在、格式化分配失败明确返回失败。
- 真实 PTY 验证编辑、回忆不提交、原草稿光标、清显示／新会话、Tab 不执行视图命令、compact/full/raw 可逆、未知命令不送模型；长写入提议已折叠时，授权区仍显示尾部完整参数。回忆／含控制键的粘贴不能批准，拒绝后文件不存在，失败会话的后续拒绝输入不进入回忆。
- 首次构建被严格 sign-conversion 警告拒绝，修正为先计算同一对象内的指针差，再转换长度，未关闭警告。首次旧取消 PTY 断言因新元数据使用 `=` 失败；显示保留原有 JSON `key:value` 语法后通过，原取消字段／未提交诊断断言及期限未改。Doxygen 首次指出逗号声明的私有字段缺注释，逐字段补齐契约。相应失败日志保留。

实际入口仍为 `cmake --build build-vt-NAME -j4`、`ctest --test-dir build-vt-NAME --output-on-failure`；检查器使用 `ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1`，无 suppression。

| 配置／检查 | 结果 |
| --- | --- |
| 全七服务＋TUI，GCC Debug／Release／ASan+UBSan／Clang 14 | 各 **25/25** |
| TUI-only，GCC ASan+UBSan | **18/18** |
| 全七服务，无 TUI | **16/16** |
| 默认／仅内核／工具无 Host／Auth-only | **2/2、1/1、6/6、4/4** |
| 最小 TUI，关闭测试／示例 | 构建及 help 通过，动态依赖仅 libc |
| 临时前缀安装 | ELF 与 Debug 一致；入口／会话／新交互三组 PTY 通过 |
| 17 个公共／模块头独立严格 C99 | GCC／Clang 通过 |
| Doxygen／文档／范围 | 零警告、81 个本地链接／锚点、空白与保护范围通过 |

最终矩阵日志为 `/tmp/mu-interaction-implementation/*-final-{build,test}.log`。安装、头文件、Doxygen、文档和范围检查见同目录 `audit.log`、`verification.json`；仅使用临时安装前缀，不改用户或系统安装。

### 26.3 实际 tmux：交互证据与未通过关卡

新增可独立运行的 `tests/tui_tmux.py`，只使用已安装 tmux，不成为默认 CTest 或生产依赖。独立 socket、临时 HOME／工作区、显式干净环境和 `/bin/sh`；实际通过 tmux 的 pane 输入、解析、绘制与 resize，不只是设置 TERM。测试始终要求完整退出状态及父进程回收，退出 0 仍不等于用户目标成功。

本机 tmux 3.2a 已实际完成中文宽字符的上下移动、输入回忆、工具展开、16×60／50×100 重绘、完整逐次审批和真实文件写入。然而退出回收**偶发失败**：pane 已关闭，但 tmux 不发布子进程状态；`/proc` 显示退出码 0 的 zombie 仍由 tmux 持有。增加明确的退出状态观测后，等待同样 8 秒仍会失败，不能解释成仅仅采样太早。早期有 Debug 运行通过；最终固定 Debug／ASan+UBSan ELF 并记录 SHA-256 后，两次运行均在此失败。通过和失败均保留，不能挑选成功次数代表关卡通过。

为区分产品与平台，仓库外建立不链接 mu 的最小程序：仅 `pthread_create`／`pthread_join` 两次、短暂等待并 return 0。tmux 在 zsh／sh 启动路径共 8 次中 **3 次**同样留下退出码 0 的 zombie、缺失状态；相同脚本运行普通 shell 程序 **8/8** 正常回收。证据为 `thread-probe.{c,py,log,json}`、`reap-probe.{py,log,json}`、`tmux-proc-second.json`、`tmux-current-{debug,sanitize}.{log,json}`、`tmux-verified-{debug,sanitize}.{log,json,exit}` 及 server 调试日志。探针证明该故障可脱离 mu 复现，不证明具体内核／libc／tmux 原因，也不能代替产品验证。

没有延长期限、手动唤醒回收、把空退出状态当作 0 或加入产品恢复分支。**完整复用器关卡仍未通过**；实际人工终端体验也未完成。TSan 未在本轮重跑，之前进入 main 前的运行环境失败仍未解决。

### 26.4 交付范围

本轮相对基线修改 12 个已有文件、新增 7 个文件，只推进 T4 的编辑与工具审阅分片：不增加 Shell、队列／steering、失败恢复、持久化、文件补全、Markdown／Diff、公开 token 增量或完整字素编辑，不声称整体 production-ready。保留当前 feature worktree，未提交／推送；原 `main` 的已跟踪文件未改；两个 memory-research 工件未读取或修改。

## 27. 有界追问队列

### 27.1 边界与交付

用户可以提前安排追问，但普通 Enter 不应在忙时意外消耗请求，也不能把还没执行的任务写进当前回合。实施前在 [TUI 第 13 节](tui.md#13-t4有界-follow-up-队列)明确所有权与验收，冻结第 26 节结束时的 127 个文件和 Debug ELF 到 `/tmp/mu-followup-implementation/`。本节相对该基线而非仅相对 HEAD，修改 12 个已有文件、新增 5 个。没有修改内核、Host、会话、task、worker、模型／工具适配器、公共头或默认预算；没有增加线程或依赖。

- 只有 `/queue add TEXT` 明确安排自动发送，最多 4 项，满时保留旧任务与新草稿。`/queue` 列表标明未提交；`/queue pause`、`/queue take`、`/queue clear` 分别暂停、取回最旧项供审阅、丢弃待办。`/clear` 只隐藏；`/new` 清会话和回忆，但保留并暂停待办。没有隐式恢复、重试或运行中 Steering。
- 先观察已完成且可继续的 Run，输入解码、窗口、粘贴和草稿均允许时才在安静轮询后走原提交路径。先 join 旧 worker，新 worker 成功接受副本才出队、记录回忆、递增审批 Run 号。工具拒绝只暂停既有待办，不篡改模型的完成结果。审批区不解释队列命令，排队不替代读许可或逐请求批准。

### 27.2 回归与实测

旧 ELF 在第五项应报告队列满处先失败。复审又分别复现并修正四个边界：首次线程创建失败后误允许排队；回忆副本删空后自动发送覆盖原草稿；工具拒绝后模型正常完成仍自动启动下一项；Esc 暂停时误清已有草稿。`queue-red-final.log`、`first_launch_failure-red.log`、`saved_draft-red.log`、`denied-red-2.log`、`escape-red.log` 保留这些失败。一次屏幕断言把滚出视口的 USER 当作缺失；改在 raw 视图检查三条 USER 的数量、顺序及实际观察，不放宽断言。

`tui_queue` 验证 UTF-8、16 KiB 边界、拒绝不变、环绕 FIFO 与暂停取回。`tui_followup` 经真实 PTY 和本地工具连续写入、读回并读取另一文件；验证忙时输入、部分按键、粘贴、小窗口、取消实际进程、步数耗尽、坏根规则、跨会话取回与新鲜审批。额外测试可执行文件只在链接时注入第二次 `pthread_create` 失败及 demo 拒绝后正常完成；生产二进制不含注入分支。最终 Debug 的 `ctest --test-dir build-vt-debug -R '^tui_followup$' --repeat until-fail:5 --output-on-failure` 连续 5 次通过。

沿用第 26 节构建和 CTest 命令、检查器选项及期限，结果如下：

| 配置／检查 | 结果 |
| --- | --- |
| 全七服务＋TUI，GCC Debug／Release／ASan+UBSan／Clang 14 | 各 **27/27** |
| TUI-only，GCC ASan+UBSan／全七服务无 TUI | **20/20、16/16** |
| 默认／仅内核／工具无 Host／Auth-only | **2/2、1/1、6/6、4/4** |
| 最小 TUI／离线示例 | help 通过，动态依赖仅 libc；7→8、9→10 |
| 临时安装 | ELF 与 Debug 一致；入口、会话、编辑与队列四组 PTY 通过 |
| 独立头文件／文档 | 18 个头 GCC 和 Clang 严格 C99；Doxygen 零警告，链接、围栏及范围审计通过 |

构建、CTest、安装及审计记录见同目录 `*-final-{build,test}.log`、`installed-*.log`、`audit.log`、`verification.json`。**本轮零真实模型请求**，未登录、刷新或动用旧实验额度，之前的模型结果不适用于这版 ELF。

### 27.3 未通过项

- 真实 tmux 3.2a 中，Debug 和 ASan+UBSan 均看到草稿阻止派发，清空后第 3 回合读回刚写入的 `TMUX_WRITE`。两次退出均未在原 8 秒期限内获得子进程状态，`/proc` 显示 `Z`、退出码 0，仍判失败。证据含 ELF 哈希与实际画面，见 `tmux-{debug,sanitize}.{json,log,exit}`；第 26 节的独立复现也不能代替本轮退出验收。
- TSan 重建后运行 `tui`、`tui_queue` 均报 `FATAL: ThreadSanitizer: unexpected memory mapping`，见 `tsan-final-test.log`。未换用 suppression 或更改 ASLR，不声称动态竞态检查通过。人工终端体验仍待执行，不宣称整体 production-ready。

## 28. 真实模型修复与两次排队追问

**本次验收通过。** 第 27 节的 Debug 二进制重新构建后与临时安装版一致，离线 `ctest --test-dir build-vt-debug --output-on-failure` 再次通过 27/27。固定 ELF 的 SHA-256 为 `81524dcdeb4da35f2d5098ab22a521bb46d31542b76a45a9328577d27c056ef0`。本次没有改产品代码、预算或默认测试。

用户单独授权 Codex `gpt-6-astra`，只发送新临时 C99 工程、任务及相关观察，不发送本仓库。仅使用 mu 自有凭证，不登录、刷新、自动重试或替换模型。工作台从临时工程目录启动，使用独立设置目录和外部参数 `--requests 12 --steps 32 --command-timeout-ms 10000`。PTY supervisor 只采集公开界面并传递审阅后的键盘输入，不调模型、工具或自动批准。

### 28.1 同一会话的三个回合

首个任务提交后，立即用两条 `/queue add` 安排追问并保留 `REVIEW_DRAFT`。界面显示 `Q2/4 held-draft`，只有一条已提交 USER。首回合结束后切换 compact、full、raw 审阅观察，队列仍被草稿阻止。此后**只按 Ctrl-U** 清空草稿，未另按 Enter、未执行 `/new`，两个后续回合先后启动。

| 回合 | 应用层模型请求 | 实际行为与核对结果 |
| --- | ---: | --- |
| 1：修复 | 7 | 读取源码、测试和 Makefile。`make check` 退出 2，`bridge`、`negative`、`suffix` 失败。仅将 `streak.c` 的 `values[i] > threshold` 改为 `values[i] >= threshold`。模型再次执行 `make check` 退出 0，准确总结 6 个用例通过。 |
| 2：第一次自动追问 | 1 | 未调用工具。准确引用初测 `FAIL bridge: got=2 expected=3`、`WITNESS_1797046054_405` 和退出码 2，按要求返回随机标签 `QUEUE_d55693e9744c0b2c`。 |
| 3：第二次自动追问 | 1 | 未调用工具。提示中不再提供该标签，模型仍完整复述，正确引用复测 `WITNESS_1797046078_843`、退出码 0 和 `PROJECT CHECK PASS (6 cases)`；说明等于阈值也计入连续段，追问没有运行新测试。 |

初测、编辑、复测分别审阅完整参数并批准 `1:8`、`1:10`、`1:12`，三个挑战均不同。命令均为 `argv=["make","check"]`、`cwd="."`，无截断、超时、取消或不完整输出；编辑报告已应用、持久化确认、无清理待办。核对的是各回合 assistant 正文，不是输入回显或工具观察。六个不同的带动作决策加三次最终回答，合计 **9/12**；剩余 3 次不使用、不滚存。不是物理 HTTP 抓包或费用计量。

### 28.2 独立核验和边界

- 工作区外的固定 oracle 在原实现上先失败。对实际修复后的源码，枚举长度 0–8、元素与阈值均取 `-1, 0, 1` 的组合，采用独立区间枚举核对。GCC、Clang 14、ASan+UBSan 各 **29,523/29,523**。规则、测试、Makefile 哈希未变，唯一源码差异是增加 `=`，额外文件只有 `check_streak`。离线演练和对照实现不计入模型结果。
- Ctrl-P 回忆第三条任务，Ctrl-N 恢复草稿，没有第四次提交。`/quit` 退出 0，termios、fd flags、粘贴和备用屏幕模式恢复，子进程已回收。结束于 2026-12-12 03:28:37 UTC，85.604 秒含审阅等待，不作为性能数据。
- 外部核验脚本初次错误假设 full 视图能同时容纳所有观察和待办。实际展开后 142 行正文已用完。修正为核对该屏的六对提议／观察、末行、状态和草稿，另逐字核对前后 compact、raw 屏的两条待办。原日志保留，复核同一份记录，没有再次调用模型。
- 本地工件根目录 `/tmp/mu-t4-live-g5w1c07_/`，含事前计划 `acceptance.md`、`supervisor.py`、`verify.py`。`evidence/` 下保留 `initial.json`、`prompts.json`、`conversation/{terminal.raw,screens.txt,commands.jsonl,turn-1.json,turn-2.json,turn-3.json,result.json}`、`oracle.c`、`oracle-*.log`、`verification.log`、`verification-2.log` 与 `verification.json`。未记录凭证或模型私有推理。

本次仅验证指定模型、二进制和工程的真实闭环。普通 PTY 退出成功不能替代第 27 节未通过的 tmux 退出回收、动态竞态检查或人工终端体验。

## 29. 工作台视觉改版

目标和参考依据见 [TUI 第 14 节](tui.md#14-工作台视觉层次与验收标准)。以第 28 节结束时的 132 文件和固定 Debug 二进制为基线。比较 Pi Coding Agent 1.10.0 和 Codex rust-v0.177.3 的排版实现及窄屏、队列和审批快照后，保留现有有界 VT、应用与 Host，分离页面投影、角色样式和编辑输入。未改模型、授权策略、产品预算或 Agent 执行路径，没有增加运行依赖。

### 29.1 画面对照与回归

- 同一目录、同一 80×24 PTY 场景，启动时正文非空行 **15 → 9**，完整显示设置和下一步；读 `main.c` 后 **12 → 7**，原文、范围、结果及工具数据可检查。写入审阅时参数和挑战各从两份变为一份，上一轮读取仍可见。Enter 默认拒绝，未创建目标文件。采集的是离线 demo 和无配置入口，不是模型问答。
- 旧版在 `tui_layout` 首屏断言先失败。改版初稿还暴露了窄屏长状态覆盖 `Q1/4 held-draft`、raw 模式审批重复输出完整参数；分别用独立状态留位及当前动作关联修复。测试重建实际 VT 网格，不把屏幕滚动、分片或 SGR 当作内容丢失。取消同时检查可读信号及 raw 中的 `cancelled` 字段；full/raw 继续核对跨回合关联。保留原背压、期限、恢复与副作用断言。
- 新增投影测试用合成记录覆盖路径、模型或工具文本中的 ESC、伪造角色、非法输入与分配失败、非 demo 的相同回答不折叠、审批参数先于挑战。原始记录不被视图改写。

### 29.2 验证与限制

`cmake --build build-vt-NAME -j4`，`ctest --test-dir build-vt-NAME -j3 --output-on-failure`，检查器开启泄漏检查及 UBSan 遇错停止。全七服务＋TUI 的 GCC Debug、Release、ASan+UBSan 和 Clang 14 各 **28/28**；仅 TUI 检查器 **21/21**，全服务无 TUI **16/16**，默认、仅内核、工具、仅认证分别 **2/2、1/1、6/6、4/4**。最小 TUI 构建和 help 正常，动态库仅 libc；临时安装与 Debug ELF 一致，入口、会话、编辑、队列、布局五组 PTY 全部通过，布局测试连续 5 次通过。19 个头文件由 GCC 和 Clang 独立严格 C99 编译通过，Doxygen 未报告警告，90 个本地链接和锚点检查通过。

- 新 Debug ELF SHA-256 `130aa8628b6e2272a586ceea49055e120e479d98c29848429f55d662e3794540`。本次 **0 次真实模型请求**，不把第 28 节的证据转记为改版后二进制的验收。
- 可选 `tests/tui_tmux.py` 在 tmux 3.2a 的 Debug 和 ASan+UBSan 都完成编辑、读取、回忆、展开、审批、resize、写入及排队读回；两次均未在原 8 秒内得到子进程退出状态，`/proc` 显示 Z、退出码 0。退出回收仍未通过；未重跑 TSan，未做人工终端体验。
- 本地证据 `/tmp/mu-redesign-wkrfvqs2/`：`before.json`、`research/`、`*-before.raw`、`*-after.raw`、`capture.log`、`layout-red.log`、`narrow-red.log`、`wide-red.log`、`*-final-{build,test}.log`、`repeat.log`、`installed-*.log`、`tmux-*.{json,log}`。审批原始记录不入库。

## 30. 斜杠命令菜单

第 29 节二进制输入 `/` 仅留下草稿，旧 Tab 没有可供选择的列表。按 [TUI 第 15 节](tui.md#15-斜杠命令选择) 将旧补全表改为带说明的静态候选表。UI 过滤 12 个一级命令和 14 个子命令，VT 在输入区上方显示带高亮和序号的窗口，不改正文滚动位置。Tab 及部分命令的 Enter 只填入，菜单打开时 Esc 先关菜单，Ctrl-C 保留直接取消路径。没有新增命令执行分支、模型请求或依赖。

- `tests/tui_menu.py` 在旧版先复现缺失列表，初稿另复现 `/queue add ` 已完成仍保留候选，修复后连续 5 次通过。覆盖上下循环、前缀筛选、子命令、Tab 和 Enter 不隐式执行或授权、Esc 保留草稿、普通文本和多行、粘贴、审批隔离、运行中取消、无色 40×10 与 resize。
- 沿用第 29 节构建和测试命令。全服务＋TUI 的 Debug、Release、ASan+UBSan、Clang 14 各 **29/29**，仅 TUI 检查器 **22/22**，全服务无 TUI **16/16**，默认、内核、工具、认证为 **2/2、1/1、6/6、4/4**。临时安装与 Debug 一致，六组 PTY 通过；19 个头文件独立严格 C99 GCC／Clang、Doxygen 通过。
- 证据 `/tmp/mu-slash-qs7r_t6o/` 下 `before.json`、`menu-red.log`、`arguments-red.log`、`repeat.log`、`*-test.log`、`installed-*.log` 和 `slash.raw`、`model.raw`、`tools.raw`。本轮为离线界面验收，未重跑真实模型、人工终端、tmux 或 TSan。

## 31. 工作台内的 Codex 登录

按 [TUI 第 16 节](tui.md#16-工作台内的-codex-登录)，`/login` 不再要求退出工作台。方式选择与认证分开，选择器不接收草稿或粘贴；只有没有会话持有者时才可在同一备用屏幕确认 Device code 或 Browser。`app/cli.c` 复用原认证和凭证文件操作；`app/tui/terminal.c` 临时交出无回显的行输入，返回时清除残留并重绘。键盘 Ctrl-C 取消登录，显式进程信号仍终止应用。没有新增 OAuth 实现、Host 路径、依赖或请求预算。

- 冻结第 30 节的 136 文件和旧 Debug ELF。`tests/tui_login.py` 在旧版只看到说明，缺少可选方式。初稿又复现 40×10 备用屏幕会滚掉浏览器 URL 开头：本机生成的链接长 427 个字符。POSIX 认证现按实际提示和窗口检查，不用固定 URL 长度；过小时不输出残缺链接，明确提示扩大窗口或选设备码。
- 正式程序在隔离 HOME 的 PTY 验证选择、Esc、demo 和不可用服务；确认认证仅使用测试链接程序。`tests/tui_login_fixture.c` 替换认证及推理 HTTP，模拟回调端口占用，保留实际设备码轮询、浏览器手动回调与 state 校验、存储、终端及 Host。两种登录均保存合成凭证；同一进程明确选择模型、允许读取、提交任务后，假传输核对新凭证并返回回答。覆盖旧输入、粘贴、无回显、取消后原文件不变、文件权限异常、进程信号、会话锁定及终端模式切换故障。回环接收仍由 `auth_posix` 单独离线测试。
- 沿用第 29 节构建和测试命令。全服务＋TUI 的 GCC Debug、Release、ASan+UBSan、Clang 14 各 **30/30**；TUI＋仅认证 **25/25**，仅 TUI 检查器 **22/22**，全服务无 TUI **16/16**；默认、仅内核、工具、仅认证分别 **2/2、1/1、6/6、4/4**。最小 TUI 仅依赖 libc。登录测试连续 5 次通过；临时安装与 Debug 一致，七组 PTY 通过。
- 本次证据目录 `/tmp/mu-tui-login-wafdxwwz/`，含 `red.log`、`window-red.log`、`repeat.log`、`*-test.log` 和 `installed-*.log`。Debug SHA-256 `281e8882df896886f54cf82aa50795c71a834fa8398b1bb01940fed9113b2876`。未进行真实账号登录、刷新或模型调用，未复测人工终端、tmux 或 TSan。

## 32. 模型与思考档位选择

按 [TUI 第 17 节](tui.md#17-模型与思考档位选择)，用 `/model` 浏览已编译服务的本地型号建议，选择型号后再选其支持的原生档位；`/thinking` 单独调整。`app/tui/picker` 只保存候选，最终确认才由 setup 一次应用，已有会话仍须先 `/new`。`app/catalog` 是界面、设置和装配共用的档位校验依据。Codex 支持可选的 `reasoning.effort`，DeepSeek 沿用 `reasoning_effort`，默认都省略。未增加模型发现请求、依赖或预算。

- 第 31 节的旧 Debug 只能显示提供方和手填说明。`tests/tui_models.py` 先复现缺少型号候选，后续补测多服务标签、127 字节自定义 ID 挤掉其他型号说明的问题。还验证了当前项和高亮、Esc 与 Ctrl-C、粘贴、40×10 无色布局、resize、切换服务撤销读取许可、显式保存与命令行覆盖。一次 PTY 读取只到新标题，旧正文尚未重绘；测试改为等待对应页脚再检查各档，没有延长期限。
- `tui_login` 用合成凭证走真实选择器、明确许可与提交，假传输验证所选 `gpt-6.3-astra` 和嵌套的 `high`，完成后模型和档位均锁定。`codex` 检查默认省略、`xhigh` 跨工具反馈请求保持及参数边界，CLI 拒绝未支持的组合。离线结果不证明真实账号的模型权限或档位兼容性。
- 沿用第 29 节构建和测试命令。全服务＋TUI 的 GCC Debug、Release、ASan+UBSan、Clang 14 各 **31/31**。TUI 分别只启用 Codex、DeepSeek、认证为 **30/30、27/27、25/25**；仅 TUI 检查器 **22/22**，全服务无 TUI **16/16**，默认、内核、工具、仅认证为 **2/2、1/1、6/6、4/4**。`tui_models`、`tui_entry`、`tui_login` 各连续 5 次通过；临时安装与最终 Debug 一致，八组 PTY 通过。24 个头文件独立严格 C99 GCC／Clang 通过。
- `doxygen docs/Doxyfile` 在第 31 节备份和本轮均检出原有五个 Host 会话接口缺少参数文档。补齐配置借用和生命周期的 `@param`，不改声明或 Host 实现，并将目录接口纳入检查。仓库严格入口及 TUI 专项 Doxygen 均通过。
- 本地证据 `/tmp/mu-tui-model-joavkuha/`，含 `picker-red.log`、`tabs-red.log`、`long-red.log`、`frame-debug.log`、`*-test.log`、`repeat-final.log`、`installed-*.log`、`models.raw`、`thinking.raw`。最终 Debug SHA-256 `ba6ec3e19d83f6888f28e73c0e48d93ec0b0f64bc73a0a4473f7e46640ecb7ea`。本阶段无真实账号操作或模型请求，未复测人工终端、tmux 或 TSan。

## 33. 工作台默认审批与 token 用量

按 [TUI 第 18 节](tui.md#18-常驻用量与交互权限默认值)，TUI 默认开启写入和执行的逐次询问，不预先授权。`mu run` 保持原默认值。顶栏优先保留模型和思考档位，输入框下边线显示最近上下文、预计剩余和会话累计输入／输出，不增加固定行。计数经四种模型协议、Host 决策提交、worker 镜像到达页面，不改内核或限额。

- 第 32 节的 Debug 首先复现默认未启用和无计数。另复现 40 列时长型号挤掉档位，修正后 127 字节自定义 ID 也保留完整档位。逐项关闭时验证拒绝，两项都关闭时 Host 只注册读工具，demo 提议写入得到 `invalid tool or arguments`，不应期待权限拒绝；两条路径均无审批或写入。
- `models` 验证四种协议、缓存与思考口径、缺失或无效用量。`tui_interaction` 覆盖 pending 排除、溢出、累计缺口和 36 列缩写上界。`tui_login` 合成两次输入／输出 1200／50、2500／80，实际 PTY 显示最近 2580、预计剩余 269420、累计 3700／130，验证 `/clear`、`/status`、`/new` 和 resize。
- 沿用第 29 节命令。Clang 对测试中跨行拼接的 Gemini 字符串报错，明确括号后复测。全服务＋TUI 的 GCC Debug、Release、ASan+UBSan、Clang 14 各 **31/31**；仅 Codex、DeepSeek、认证加 TUI 各 **30/30、27/27、25/25**；TUI-only 检查器 **22/22**，全服务无 TUI **16/16**，默认、内核、工具、仅认证各 **2/2、1/1、6/6、4/4**。六项回归各连续 5 次、临时安装八组 PTY、25 个头独立 C99 和两组严格 Doxygen 通过。
- 本地证据 `/tmp/mu-tui-usage-ddv17bmz/`，含 `defaults-red.log`、`tokens-red.log`、`narrow-red.log`、`permissions-review.log`、`matrix-1/`、`*-test.log` 和 `usage.raw`。Debug SHA-256 `c7ff67c9289bca66c496908746c386dff0faaeefa91c0bdb53aa5f7d71cad952`。无真实认证或模型请求，未复测人工终端、tmux 或 TSan。

## 34. 交互模式默认允许读取和发送

TUI 首次选型后即可提交，包括从默认标签切到其他服务首次选择。已有型号改用另一提供方仍撤销读取／发送，手动关闭的权限不因选型或 `/new` 恢复。写入和执行继续逐次审批，`mu run` 仍必须显式 `--allow-read`。见 [TUI 第 18 节](tui.md#18-常驻用量与交互权限默认值)。

- 旧版合成登录后直接提交复现 `Read/send not allowed`。新版同一流程直接完成两轮；`tui_entry` 用 inotify 核对启动和撤销后均不读规则，提交才读，另测恢复只读、默认逐次审批与设置不保存权限。40 列选型后已能发送，测试改为等待实际 `Enter send` 页脚而不是旧引导提示。
- 全服务＋TUI 的 GCC Debug、Release、ASan+UBSan、Clang 14 各 **31/31**；仅 DeepSeek＋TUI **27/27**、TUI-only 检查器 **22/22**、全服务无 TUI **16/16**。`tui_entry`、`tui_models`、`tui_login` 各连续 5 次通过，临时安装四组 PTY、25 个独立头与两组严格 Doxygen 通过。证据 `/tmp/mu-tui-access-wj1n8lss/`。无真实认证或模型请求。

## 35. TUI 与单任务 Memory 集成

[PR #2](https://github.com/husleng24/mu-harness/pull/2) 合并 `796d6aa` 与包含 Memory 的 `a24ca87`。`app/conversation.{c,h}` 接替第 25 节的交互会话模块，保留 `app/session.c` 与 `include/mu_session.h` 的单任务协调接口。CLI 和工作台共用 `app/task.c` 与 Host 驱动；`mu run` 要求显式请求上限，只有 TUI 初始化会话默认值。单任务日志不能标识多轮请求，工作台不隐式归档、压缩或召回。详见[设计第 9.8 节](design.md#98-memory-扩展边界)。

- 新增同时启用提交观察与日志的测试，覆盖工具拒绝、通道故障、首错保留和不重复执行。新跨 Run 错配用例在 `memory`、`projection` 均先失败：重建路径只校验局部请求号。完整组检查加入 `run_id` 后，四种协议均在发请求前拒绝错配；初始失败和复测见 `/tmp/mu-pr-tui-1QX2k8Q4/correlation-{red,green}.log`。
- 在七服务、`MU_BUILD_TUI=ON`、`MU_BUILD_STORE=ON` 的组合下运行 `cmake --build` 和 `ctest --output-on-failure`，GCC Debug、Release、ASan+UBSan（含泄漏检查）、Clang 14 Debug 各 **46/46**。同一组合关闭 Store 为 **36/36**，关闭 TUI 为 **31/31**。TUI-only 检查器 **26/26**，认证＋TUI **29/29**，DeepSeek＋TUI **32/32**；默认、仅内核、工具、Memory、Store 分别 **4/4、1/1、13/13、5/5、15/15**。
- 11 项重点回归各连续 5 次通过。临时安装与 Debug 字节一致，入口、选型、合成登录、队列四组 PTY 通过；34 个头由 GCC 和 Clang 14 独立按严格 C99 检查，两个 Doxygen 检查无警告。构建和测试记录位于上述目录的 `matrix.sh` 与 `*-matrix-*.log`。未使用真实模型或认证，未复测人工终端、实际 tmux 回收或 TSan。

## 36. Host、任务存储与原生投影重构：Linux 离线验收

**范围**：基于 `6ba1253` 的工作区改动。已修复 CLI 授权故障误报取消、后续压缩清空上次摘要结果、TUI worker 漏屏蔽 `SIGHUP`。Host 统一运行状态，单任务与会话明确存储所有权，四协议共用投影校验与提交。保留[共享额度规则](memory-plan.md)（C03）：摘要可以用完最后一次调度额度，主任务不得因此报告完成。

**此前本地证据**：macOS arm64、Apple Clang 17 下，默认 Debug、仅内核 Release、Memory Debug＋ASan/UBSan 的 CTest 分别通过 **4/4、1/1、5/5**。四协议离线用例通过；CLI、审批、worker、SQLite 和 40 个 Memory 评估场景使用仓库外 Darwin 兼容代码补充验证，不代替下述 Linux 原生结果。第 35 节的 **46/46** 是重构前基线，不计作本轮结果。

**Linux 原生结果**：重构提交 `27c4ad7`。首次 [Actions 运行](https://github.com/husleng24/mu-harness/actions/runs/48990370177) 在 CMake 配置阶段因缺少 libcurl 开发头失败，没有执行测试。补装开发包并更新 Actions 版本后，[`e42abf8` 六组完整 CTest](https://github.com/husleng24/mu-harness/actions/runs/48990567137) 全部通过。Ubuntu 22.04 x86_64，GCC 11.4、Clang 14、CMake 3.31.6、SQLite 3.37.2、libcurl 7.81、OpenSSL 3.0.2。未改生产代码或放宽断言。

- 七服务＋TUI＋Store：GCC Debug、Release、ASan＋UBSan（含泄漏检查）、Clang Debug 各 **46/46**。GCC Debug 关闭 Store **36/36**，关闭 TUI **31/31**。核对六份 JUnit 共 **251 次执行**，无跳过；并非 251 道 Agent 任务。
- `approval`、`run` 区分拒绝、超时与 I/O 故障；故障返回 `MU_HOST_AUTHORIZATION`，无工具执行。`read_file`、`mutations`、`process`、`tool_loop` 覆盖 Linux 文件边界、真实编译与复验、进程组取消和回收。
- `tui`、`tui_pty`、`tui_session` 覆盖 worker 信号掩码、创建线程恢复、授权等待、终端断开时取消及多轮清理。
- Host 边界、日志回调取消、摘要诊断、存储与四协议投影测试均通过。Release 另跑了与 `6ba1253` 的[配对评测](../benchmarks/README.md)。本节未调用真实模型；实际 tmux 退出回收、人工终端体验及 TSan 仍单独跟踪。

## 37. 云端 Harness 对照：Terminal-Bench 2.0 子集

经另行授权，在 `bench/cloud` 的 `09759eb` 完成首轮真实对照。使用同一 DeepSeek Flash／max、独立新容器与固定请求上限。先做空操作和参考解对照，再验证三端接线，最后运行 90 次真实试次。评测专用授权策略未进入生产 CLI；生产代码仍为 `27c4ad7`。详见[实验条件、逐题结果和设计判断](../benchmarks/README.md#4-真实同模型实验)。

此次测的是完整装配，不能把差异直接归因于内核或某项 Memory 策略。后续应优先隔离工具反馈和任务预算的影响，并为未分型的模型失败补充不含正文的诊断。

## 38. mu 五轮单变量对照：330 次独立评分

2026-12-13 另获授权，先加入不含正文的工具诊断，两组均在执行后统计。`b4044e8` 完成命令接口 A/B 共 60 次；Bash 的独立通过数和每成功成本没有改善，不替换 `run_process`。`a800888` 继续固定命令接口，三档输出保留量共 90 个位置，19 次完整结束、10 次服务中断、61 次未启动。余额不足和限流导致运行中止；未对残缺样本排名、跳题或自动重试。

确认充值后，`b8ef3ad` 按冻结清单只补 71 个位置。两批工件与日志、各档可执行文件摘要一致，90 次有效评分为 2 / 16 / 64 KiB 各 20 / 18 / 20 次通过。64 KiB 虽然没有截断，但没有提高总通过率或降低单位成功费用，保留每流 2 KiB。原中断单列，不按分数挑选。见[单变量实验、费用和复验入口](../benchmarks/live/experiments.md)。生产默认值未改。

`90502ad`、`2b5a402` 分别测试短提示和请求额度，按同期对照为 23 对 22、19 对 18；保留原提示及评测用 20 次请求。`0bb2cad`、`05ebd52` 在同一 worker 下对照 Keep 和 Adaptive，保留 54 个完整结果，仅补一个传输中断及五个未启动位置。主辅合计 20 次额度，Keep 22/30、Adaptive 19/30，后者总输入减少 53%，每成功费用却是前者的 2.10 倍。没有方案达到预先冻结的采纳门槛。保留全部中断数据并关闭已报告实验的付费入口。[离线复验脚本](../benchmarks/live/verify.sh)可从逐请求元数据重建横向与五轮实验的 8 张 CSV。

## 39. Harness 优化实施与回顾

按[优化计划](optimization-plan.md)分段复查。初始基线为 `b8ef3ad`，实施期间在独立工作树快进到 `7cfed4c`，包含第 38 节的全部实验与脱敏证据。付费试次只使用已有运行的结果，离线验收与模型效果分别记录。各阶段的评审数按维度记录，维度间可能重合。

### A1　容量对照核账

- 在 `benchmarks/live` 执行 `python3 -B -m unittest discover`，14 项通过。用首批 29 条原始记录重建冻结清单，`cmp` 一致。合入第二批首两个已归档分片后，34 个位置完整、56 个缺失，正式报告如期拒绝。第二批全部归档后，20 个分片核对构建、题目、位置及费用，按两个方向合并，`cmp` 相同。90 个正式样本的[筛选结果](../benchmarks/live/experiments.md#合并结果)支持保留原容量。
- **Standards**（2）计数与停止原因矛盾可混入排名，已校验。执行器和报表曾分别解释同一结果，现共用 `runner.mu_stop`。
- **Spec**（4）已补原始状态反例、分片构建与配置核对方法、逐题费用与容量统计、恢复批次的中断清单。原始工件只读，撤回报告代码不影响运行与冻结清单。

### A2　失败分型与执行计数

- Chat 仅上报固定失败类别，通用模型接口和内核保持不变。worker 从 Host 提交增量计数，独立评分与停止原因分列。回退时一并回退 worker、夹具与报表，旧数据可直接读取。见[诊断口径和复现](../benchmarks/live/experiments.md#7-离线诊断口径)。
- macOS 默认、仅内核分别 4/4、1/1。Debian 12 arm64 依 Linux 矩阵配置 GCC Debug，改动前 46/46，首轮增量测试复用过期对象，已作废。改为当前源码快照在全新构建目录执行 `ctest --output-on-failure`，46/46，另用 `nm` 核对诊断入口。Python 19/19。Docker 断网下 `check_worker.py` 的 command、capture、diagnostics 均通过，含 8 个动作时 Host 记录容量先耗尽、3 个动作时内核步数先耗尽。另以实际夹具反馈和完整结果断言走完四轮。未运行完整 Harbor 服务或新付费试次。
- **Standards**（4）新增计数破坏了夹具全字段校验，已同步并复测。新版数据校验缺失与因果矛盾、混淆未启动和启动 errno、默认报告漏掉工具计数均已修正。
- **Spec**（4）超时后可能继续派样，改为仅明确的正常试次终态可继续。补齐负计数与缺字段反例、工具清理信息、默认报告中的工具数据与步数、p95。

### B1　命令反馈留存位置

- 在 Linux GCC Debug 默认与三种位置、ASan＋UBSan 三种位置下，各跑 `process|tool_loop|tui_interaction|models|projection|chat_gemini` 6 项，均为 6/6 通过。Docker 断网执行 `build-pair.sh position`、`command`、`capture` 和 `check_worker.py diagnostics`。见[实验条件与结论](../benchmarks/live/experiments.md#8-长日志位置对照的离线基线)。移除实验编译标记并使用新构建目录即恢复默认前缀。B2 需新授权与独立复验。
- **Standards**（2）已修测试入口缺参时的空指针。实测尾段末尾错误曾被 compact 折叠，已从尾部选预览范围，保留独立折叠标记与全文入口。
- **Spec**（2）标识截断后可能误读文件名前缀，已要求同段终止符，新增 1,016、2,040 字节位置反例。实验脚本改从工作区导出，避免 `HEAD` 早于控制组源码。

### C1　按权限声明，逐项校验和批准

- 已允许读和发送的任务按只读、读写、读执行、全部四种组合声明工具。原构造器保留。单项关闭时，合法禁用动作仍经授权拒绝。未选任何可申请权限时只注册读取。关闭相应选项即可缩回只读。撤回源码时将任务、授权和 TUI 装配一起还原。
- 公共描述符 `mu_tool_adapter_t` 追加 `hidden_count`，调用方须重编译，逐字段赋值前整体清零，零仍声明全部。原 Fake 构造器用零初始化，辅助模型和测试夹具改为 C99 指定初始化。元数据及配置借到关闭成功。模型与工具回调签名、内核均不变。
- 原测试先在仅开启写入、未确认读取的 TUI 会话上复现差异。原断言分别假定全量声明和可省读取授权，与 C1 冲突。Debian 12 arm64 全七服务 CMake + CTest，GCC Debug、Release、Clang Debug 各 46/46，关闭 Store 36/36，关闭 TUI 31/31，默认、内核、工具、TUI 独立配置依次 4/4、1/1、13/13、26/26。ASan＋UBSan 45/46，`tui_pty` 输出阻塞超时，在同一二进制复现，转入 D2 查证。评审后 7/7 定向回归通过。两份实验补丁 `git apply --check` 通过。
- **Standards**（3）补齐未授权前置失败和自定义授权回调契约，减少长位置初始化，并按五动作夹具的真实批量声明上限。
- **Spec**（2）CLI 同批验证合法但未批准的动作得到 DENIED，非法及未知动作得到 ERROR，无文件副作用。补充隐藏全部声明但独立批准仍生效的 Host 测试及迁移说明。

### D2　终端回收和竞态验证

- C1 的两次 PTY 验收均在输出被暂停时超过原定 2 秒。对初始化和重绘各测两次，LSan 开启时 2.554–2.592 秒才退出，termios 已恢复。阻塞帧、模式恢复、stderr 诊断原先可连续等待 500、250、1,000 ms。将 TUI 最后一项改为 250 ms，三段合计最多等待 1 秒。相同探针为 1.774–1.895 秒，保留原时限、错误和泄漏检查。回退诊断等待时间会重新引入该环境的超时。Linux GCC Debug、ASan＋UBSan 完整 CTest 各 46/46。
- Debian 12.15 arm64、6.1.0-58-cloud-arm64、GCC 12，另设独立构建目录，以 `CFLAGS="-g -O1 -fsanitize=thread -fno-omit-frame-pointer"` 构建，`ctest -R '^(tui|tui_queue|tui_followup|tui_session|approval|process|tui_pty|tui_interaction)$' --output-on-failure` 8/8。未调整 ASLR，未加 suppression。此项不覆盖所有平台或调度。
- 同一虚拟机、独立 socket 和干净环境，用 `python3 -B tests/tui_tmux.py /absolute/path/to/mu evidence.json` 实际执行中文编辑、滚动、缩放、审批、写入与排队读回。[两批逐次记录](../benchmarks/tmux.csv)含每次父子 PID、pane 退出状态、是否回收。每批每个版本 Debug 10 次、ASan＋UBSan 3 次、独立对照 10 次。对照为不链接 mu 的 C99 程序，连续两次创建、join 空线程，打印 READY 后读换行并返回 0。两批均保留 8 秒退出时限，第二批加强脚本对缺失状态的显式标记。失败样本的 pane 已关闭，未发布退出码，内核记录仍为 Z、原始退出值 0，父进程仍为 tmux。没有通过操作服务器补救样本。

| tmux | Debug | ASan＋UBSan | 线程对照 | 完整退出回收 |
| --- | --- | --- | --- | --- |
| 3.2a（Ubuntu jammy 3.2a-4build1） | 18/20 | 6/6 | 17/20 | 未通过 |
| 3.3a（Debian bookworm） | 18/20 | 5/6 | 19/20 | 未通过 |
| 3.5a（Debian trixie 原始发布源码，使用本机 libevent） | 20/20 | 6/6 | 20/20 | 本环境通过 |

- 固定 ELF 的 SHA-256 前 16 位依次为 Debug `2f7b4af2e5d5c1d0`、消毒器 `c4d364e7b164e2e2`、对照 `98737fd38f423c3f`，tmux 表中依次 `82201c7d4d45b64d`、`39d32aa901e277ee`、`3c8c1afbf2b95d87`。原开发机不可用，3.2a 是同版本跨环境复现。未确定 tmux/libc/内核的具体原因。没有人工终端体验结论。
- **Standards**（2）拒绝关闭 Python 断言的运行，保证清理失败时仍写已取得的证据。
- **Spec**（2）补齐超时的未知状态和回收记录，实际核对父子进程。未延长时限，未将 Z 或空退出码当成通过。

### D1　请求耗尽时保留输入

- 在 `tui_login` 的 Codex 假传输中复现第 2 次请求完成后仍消费队首，错误启动 Run 3 并报告模型失败。改为在完成快照发布后读取 HTTP 尝试数。达到上限就暂停队列，保留草稿，仍可检查原 Run 结果。无需另建额度计数器。退回原调度会再次出现该风险。
- 保留真实审批、拒绝、取消和旧回忆保护。剩一次请求的自动提交、到限、手动输入、不可读根规则与 `/new` 后显式恢复均使用同一工作台和假传输。GCC Debug 定向交互 12/12。独立 TUI 26/26，七服务全量 Debug 46/46，TSan 全量 46/46。
- **Standards**（2）移除外层对 `/queue add` 的重复解析，未创建会话时不显示已用 HTTP 请求数。
- **Spec**（1）补未编译服务但保留模型名时的 `/status` 反例，demo 将请求上限标为不生效，并用配置值 1 连续完成多个回合。

### C2　只读路径发现与日志分类

- 工作台与 CLI 共用一份可选操作范围。`--allow-search` 明确加入工作区发现，默认不改变已知路径读取和四工具上限。移除检索选项即可恢复。见[路径范围和预算](tools.md#find_paths)。Store 保持单名称 API、磁盘版本和未决规则，新增纯分类器入口。先用旧调用方产生未决状态，跨 owner 核对两个只读名称仍可尝试，相似未知名称被挡住，只有人工核对原请求才能解除。
- Debian 非特权用户 UID 1000，`ctest -R discovery` 验证找出改名路径后读取结果随文件变化。覆盖空目录、同名、隐藏项、硬链接、符号链接、FIFO、越界、不可读目录、取消、目录变更、计数／深度／转义字节边界。扫描时增加条目可在同一时间戳下漏检，已复核已见名称。初版 Debug 47/47，修订后定向 6/6。两份旧实验补丁仍可应用。
- **Standards**（4）实测移动祖先会导致仍返回旧路径，已重新校验起点。修正参数错误提示，合并受众变化判断，记录权限测试的实际 UID。
- **Spec**（3）补首个缺口的路径和原因，区分名称枚举量与命中截断。权限分支实际执行，CLI 入口同步。没有声称全仓库原子快照。

### C3　从命中到可核查的引用

- `search_text` 与 `find_paths` 共用目录扫描器，复用根规则所用的单文件快照，详见[检索范围](tools.md#search_text)。未选择检索时保持原有声明。旧声明可通过省略 `--allow-search` 恢复。没有改变 Host 的请求、记录、审批或 Store 格式。
- 首次添加期望第三个只读工具的用例时观察到原来只有两项。现在 `ctest -R 'discovery|tool_loop|models|run|approval'` 覆盖扫描、精读、引用、权限和四类协议的八种组合。Fake 与 Codex 假传输分别取得 `lib/a.c:2 <- b.c:1` 和 `a.c:4 <- src/main.c:3`，未授权发现时报告无法定位，扫描不完整时报告首个缺口。未执行命令、写入或请求副作用批准。真实模型效果、人工审批次数和等待时间没有实测。
- 首轮 Debug、Release、Clang、ASan＋UBSan、TSan 各 47/47。无 Store 首轮 36/37，`tui_followup` 在子进程已经退出时未读到粘贴模式恢复。用先回收子进程再读取的独立样例复现，退出码 0，仍有 1828 字节包含恢复序列。修正 PTY 驱动在原时限内取尽已有数据，保留全部退出、终端和回收断言。修订后重跑 11 组均通过，完整构建各 47/47，无 Store 37/37、无 TUI 32/32、独立 TUI 27/27、工具 14/14、默认 4/4、仅内核 1/1。Docker 无网络 worker 原有四项诊断及扩展故障样本通过。
- **Standards**（3）补复现未知字段被折叠的失败用例，紧凑展示仅折叠已知行。权限不足与资源错误分流，假传输按实际可见前缀断言声明。
- **Spec**（2）修复注入 EMFILE 却返回部分成功的问题，EACCES 保持有缺口。兄弟目录同名同内容的限定搜索和长行 UTF-8 续读均已验证。

### E1　核对修改和复跑

- 启用 `mu run --activity` 或工作台 `/activity` 查看[操作清单](tools.md#操作清单)。初始 CLI 和归档用例在未识别新选项时均失败。共用一个应用层投影，对照审批编号、文件提交结果和同一命令的多次退出。回退只需关闭显示，不影响 Host、工作区、审批或磁盘格式。
- 初版 Debian 全量 GCC Debug、Release、Clang、ASan＋UBSan 各 47/47，关闭 Store 37/37、关闭 TUI 32/32、独立工具 14/14、TUI 27/27。旧的 command、capture 和 position 三套实验构建及无网络容器校验通过。修订后定向 7/7，含真实子进程、目录同步故障、已有和未跟踪内容保护、取消后未提交结果及归档回查。
- **Standards**（4）区分 exec 失败和程序返回 127，修正下一回合准备时取消后旧历史消失的投影。未提交请求号错配仅报告编号。清单失败仍保留 Host 诊断和取消退出码。
- **Spec**（2）在同一回合按工作目录和参数关联复跑。Fake 与 Codex 假传输增加只改源码的成功和失败样例。无效修改被应用后，原测试和外部检查器仍以 1 退出，最后一个无关命令以 0 退出，两个决策器均未报告成功。

### F1　CLI 核对未决副作用

- 复用 SQLite 的阻断谓词，提供最早未决的任务号、请求号和已知状态。CLI 提醒先 inspect 核对，确认实际影响后才能 review。未按命令名分类，未改变磁盘格式或自动处理旧请求。回退移除查询和提示即可，旧记录仍须核对。
- Debian 非特权用户下 `ctest -R 'reconcile|store|tui_login|run|run_memory|knowledge'` 使用真实终端审批、子进程和 Codex 假传输。非零测试写入一次，后续编辑受阻，只读任务确认当前内容，错号不能解除。人工核对后新任务拒批不落盘，再次批准才写入。覆盖崩溃重开和九个磁盘故障点。最后修订的 Debug 定向 5/5，ASan＋UBSan 6/6。
- **Standards**（1）单独处理 stderr 通知失败，保留已完成的回答和日志状态，故障注入确认非零退出且不会误报 Store 失败。
- **Spec**（1）补充先检查再人工确认的具体入口。当前任务失败且事务已结束时仍可只读查询未决请求，重开后核对相同编号。

### F1　工作台单条交接

- 一项已提交观察可以[单独预览、保存或带到空会话](tui.md#19-一条公开结果的交接)。工作台不接入单任务日志。没有选择时根规则加载和模型提示保持原样。保存复用已有显式启用的用户笔记，版本冲突不会覆盖。关闭 Store 仍支持内存交接。退出或清除选择即可放弃未发数据，已存笔记用原管理入口删除。
- 旧版的 `tui_handoff` 在首次选择处失败。新版的 Codex 假传输核对旧结果、新规则、新文件和新工具列表，普通新任务不携带旧数据。Debian GCC Debug、Release、Clang、ASan＋UBSan、TSan 各 49/49，无 Store 37/37、无 TUI 32/32、独立 TUI 27/27、工具 14/14、默认 4/4、仅内核 1/1。评审修正后 `ctest -R 'tui_session|tui_handoff|tui_followup|tui_pty|tui_queue|tui_setup'` 6/6，ASan＋UBSan 另选 6/6，含极限转义和超限拒绝。
- **Standards**（2 个缺陷、1 个设计问题）新增反例确认目录被替换时普通任务仍在启动，已将身份复核移到手工和队列共用的提交入口。交接任务只在接受后清除，拒绝时保留命令草稿。首回合约束由 conversation 统一检查。
- **Spec**（2）分段粘贴曾在预览时丢失起始符，导致意外保存。复现后取消预览时的输入清空，覆盖分段保存、粘贴发送和拒绝后草稿。未改变审批的挑战机制。元数据检查不锁定目录，不能抵御执行期间的并发替换。

### E2　依据停因准备单变量验证

- 命令及容量对照各有 6 次用尽调度且未通过。起初用 20 和 24 次作离线探针，固定其余条件，前 20 个请求相同，只有后者能发出第 21 个。同期[请求额度实验](../benchmarks/live/experiments.md#4-模型请求额度)已经按 20 和 40 次完成真实对照。删除重叠的探针，复用现有 `budget` 的临时构建与预检。未开放新云任务，生产及基准默认值不变。
- `benchmarks/live` 的 `python3 -B -m unittest discover` 在探针注册前 1 失败 1 错误，修正后 21/21。无网络 Docker 的两组在另一输入上同为第 64 步停止。合并后离线预检与历史证据复核见本节末尾。
- `ctest -R '^tool_loop$'` 使用 Fake 和 Codex 假传输，错误在 a.c、b.c、两者间移动，实际编辑数为 1、1、2，独立编译和外部检查器均通过。非编码订单核对随收货量变化，丢失、重复和无效数字均拒答。GCC Debug、Release、Clang、ASan＋UBSan、仅工具均通过，修订后再跑 Debug、ASan＋UBSan。原有长日志、陌生目录与无效修改用例继续保留。
- Debian arm64 下 `python3 -B benchmarks/memory.py BASELINE CURRENT OUTPUT` 用 b8ef3ad 与本轮 Release 配对，4 种策略、2 种存储、5 道题各 20 次共 800 对。答案、引用、主辅调用、工具数和归档结果逐项相同。Keep、Adaptive、Summary 有答案题均为 4/4，Window 为 1/4，均正确拒答 1/1。主调用均 10 次，Summary 另用 2 次辅助。重复测量不增加独立题量，未推断速度差异。
- **Standards**（3 个缺陷、1 个测试问题）修复清理故障仍参与排名、少计 HTTP 请求及异常编号／耗时、按错误型号计价。新组仅允许输入构造失败产生一次未发送的调度。订单测试拒绝尾随垃圾和超范围数字。
- **Spec**（3）同样指出清理缺口。补逐次提议与重复次数、已接受数和 64 步停止条件的交叉校验。合成异常样本曾被接受，补测后整组拒绝，不改变历史报告字段。

### F2　多轮存储边界评审

- [多轮接入约束](memory-plan.md#16-多轮持久化与上下文选择评审)记录身份冲突、提交点、配额、删除及验收条件。保持易失多轮，未接入新格式或压缩。误传单任务日志仍须在任何派发前失败，移除错误配置后可继续正常追问，无状态需要回退。
- Debian `ctest -R 'models|projection|host|memory|store|session|knowledge|tui_handoff|run_memory|chat_gemini'` 对应 10 项定向测试通过，ASan＋UBSan 7/7。四协议逐一覆盖 8 组权限。两回合间误接旧日志，写入次数为零，保留既有结果、原观察和请求计数。旧 Store 测试不构成新后端的验证。
- **Standards**（0 个缺陷、2 个设计问题）区分未来持久回合号与 Host 在初始化前分配的编号，取消预设需要另一个后端的表述。
- **Spec**（1）补首轮代际和归档量的直接断言，Debug 重跑 models 通过。

### G1　路径补全

- 共用有界目录扫描。只有已授权读取的用户按 Tab 才列名，菜单仅借用当前快照，候选不生成 Host 记录或模型工具。关闭读许可即禁用。单目录，不扩展到全文索引。
- Linux Debug `ctest -R '^(discovery|tui_menu|tui_session|tui_interaction|tui_layout|tui_models)$'` 6/6。inotify 监听候选文件未发现打开或读取。审批中输入路径、Tab 和 Enter 后写入被拒。修复 1023 字节目录追加斜杠后超限的反例。
- **Standards**（1 个缺陷、1 个契约问题）PTY 复现目录名含空格紧接 `@` 时续补可能跳到同名根目录，改为提示部分结果并排除歧义候选。头文件明确按原始目录项排序。
- **Spec**（2）同样指出续补问题。补 40 列中文长名称多候选场景，菜单优先展示尾部，填入保持原文，定向复测通过。

### G1　Markdown 与单次变更差异

- 已提交模型正文按行展示标题、列表和代码围栏，`/tools full` 比较已应用变更的两段公开预览。只读投影，保留原文、持久化和清理信息。初版把未提交诊断强制改成原文，`tui_pty` 暴露取消信号摘要丢失。改为按来源限制差异展示，原摘要和原有断言均保留。
- 路径补全初版的 Debian 11 组构建全部通过，GCC Debug、Release、Clang、TSan、ASan＋UBSan 各 49/49，无 Store 37、无 TUI 32、工具 14、TUI 27、默认 4、仅内核 1。两部分合并后 Debug 定向 9/9，新增 40 列实际写入和原文核对后 Debug 与 ASan＋UBSan 各 6/6。
- **Standards**（1 个缺陷、1 个设计问题）修复 CRLF 结束围栏及同行反引号误判，区分单侧预览截断和另一侧缺尾换行。
- **Spec**（2）同样指出围栏边界。补差异显示容量刚好足够和少一格的测试。复审修改后 Debug 3/3、ASan＋UBSan 2/2。

### G2　用户命令执行与 USER 附件

- 进程模块接收准备好的参数，执行和回收不依赖 Host 请求。模型保留 argv 契约，用户 Shell 另有单次所有者。应用以带来源的单个附件组装 USER，保留原交接数组，另支持 `user_shell`。此步只验证执行和组装边界。
- Linux 定向 Debug 10/10，ASan＋UBSan 4/4。执行前后检查空 stdin、工作区、过滤环境、退出码、两流、超时、取消、回收失败保留并重试。主体测试另在 1024＋1024 捕获布局通过，两份评测补丁仍能应用。
- **Standards**（1 个缺陷、1 个设计问题）实际复现首字符为减号的脚本被当作选项，补 `-c --` 与回归。统一附件容量名称。
- **Spec**（1 个契约问题）明确应用保证来源，组装层验证枚举、载荷有无及 JSON 结构。两轴都提示下步须在关闭进程所有者前按长度复制结果，再补 NUL。复测 Debug 4/4，ASan＋UBSan 2/2。

### G2　工作台用户 Shell

- 使用现有线程启动和回收，额外保留最多 16 条本地记录及一个待发送结果。显式审阅后键入独立口令。Shell 与模型串行，`!!`、命令正文、取消结果、未获批准的输入和未提交的待办不能混入报告。回收成功才发布。
- Debian 10 个交互用例通过。真实进程输出 A／B 让 Codex 假传输返回两个不同答案，队列和新会话不接收旧附件。覆盖粘贴、拒绝、旧口令、执行权限、超时、取消、清理、超额输出、记录用满及两个退出入口。旧的“尚未实现”提示断言替换为关闭执行授权后的拒绝检查，仍断言无文件和模型副作用。
- **Standards**（2 个问题、1 个设计建议）修复运行时拦截 `/quit` 的实测反例。在读到确认后、响应前复查外部取消。命令来源在接收输入时判断一次。
- **Spec**（2）同样指出退出问题。对已打开目录核对设备与 inode，错误身份零执行，保留描述符至启动。复测 Debug 8/8，ASan＋UBSan 与 TSan 各 5/5，评测补丁可应用。外部取消与已启动的副作用之间仍无原子撤销保证。

### G3　HTTP 响应前缀与 Codex 预览

- 两种传输在一个 SSE 解析器汇合。HTTP 仅交付 200 的已收前缀。公开增量要求匹配响应、助手消息与内容索引，完整决策仍取自终态。没有新的 Host 事件。装配方须重编译并初始化 `mu_codex_config_t.stream`，内部 `mu_http_post` 增加接收器尾参。
- Debian 定向 9/9。GCC、Clang、ASan＋UBSan 分别运行 `ctest -R '^(codex|http|models|projection)$'` 4/4，覆盖逐字节至 4096 字节分片、BOM、CRLF、中文、错配、断流、取消、上限、部分工具参数。额外临时 HTTPS 实验只信任生成的回环证书，服务端等待实际 libcurl 第一次回调后才发第二段，200 提前通知、429 无通知。
- **Standards**（3）补相同文本来自不同输出项的反例，预算内按内容段核对终态的身份、索引、文本和长度。只关闭匹配的项。不在传输结束后补播。按前缀回调和完整结果分开断言。
- **Spec**（2）同样指出结束事件关联。补静态接收器的可空契约及调用迁移说明。三组定向复测各 4/4。预览可中断，合法终态的提交不依赖其展示成功。

### G3　工作台临时显示

- 预览借用本会话的接收地址，在 worker 私有快照中累积。提交观察和撤下临时文字用同一把锁，慢界面不要求逐事件刷新。先验证旧行为无法通过 `tui_stream`，接入后逐字节拆分的中文、控制字符、断流、取消和容量失败均按预期显示。一次送入 512 个增量，传输等待真实 PTY 先看到完整前缀，再给终态。
- 评审快照的 Debian Debug、Release、Clang、ASan＋UBSan、TSan 各 52/52。去存储 39/39、去 TUI 32/32、仅工具 14/14、TUI 离线 28/28、默认 4/4、仅内核 1/1。没有新增实网服务请求。
- **Standards**（3）40×10 的长预览实测卷走了标题，增加固定的 `PREVIEW` 状态。验证同一会话内复用接收地址。未绑定的单次入口禁用预览，写明约束并覆盖空目标。
- **Spec**（2）同样指出窄屏和会话复用。补首轮临时文字与合法终态不同、次轮请求号重启的用例，校验第二次原生请求只包含正式文字。原生消息 ID 各自唯一，重复 ID 确实会被拒绝。修正后 Debug、TSan、ASan＋UBSan 的 `codex|tui|tui_login|tui_layout|tui_stream` 各 5/5。

### G4　组合标记与完整字素评估

- Debian 的 C.UTF-8 实测 `wctype("combining")` 能区分常用音标和零宽连接符。编辑器按基字符和附着标记确定边界。终端沿用列网格，只为含附着标记的编辑行保留源位置。完整字素另见[评估](tui.md#24-组合字符编辑)，不增加库或触及 Host。
- 原 `tui_interaction` 和 `tui_layout` 拒绝新样例。补组合移动、换行、上下列、删除、粘贴、孤立标记和 16384 字节的极端输入。界面用还原后的格子核对颜色重置后的结果，同时核对完整原始字节。Debian GCC、Clang、ASan＋UBSan 各 7/7。
- **Standards**（2）原菜单只按原文长度留空间。实测 404 字节相对路径转义后超出原上限，按 Tab 会退出。改按显示最坏膨胀分配，补两项长路径的 40×10 PTY。同步 README 的移动单位。
- **Spec**（2）同样指出跨模块容量与文档矛盾。复测 Debug 和 ASan＋UBSan 的 `tui_interaction|tui_layout|tui_menu` 各 3/3，确认转义显示、填入原文、零提交。

### G5　Linux 安装、诊断与支持边界

- 复用已有 `install(TARGETS mu ...)`。仅在构建 CLI 时测试安装、移动前缀和空配置下的帮助输出。旧帮助不区分实际编入的服务，现与工作台共用提供方清单。默认与仅内核不增加应用或第三方依赖。[支持矩阵](providers.md#6-linux-支持矩阵)分开列历史实网与本轮离线证据。
- Debian arm64 在干净的构建目录逐一启用 `MU_BUILD_<SERVICE>`，Codex 同时启用 TUI。运行 `ctest -R '^(installed_cli|models|http|auth|auth_posix|cli|tui_entry|tui_stream|run|store|projection|tui_login)$'`。Codex 11/11，另六家各 6/6，纯认证（关闭 Host）3/3、离线 TUI 3/3、存储 2/2。实际移动全服务 Debug 安装目录后，`ldd` 无缺库、隔离 HOME 明确缺凭证，安装版通过 `tui_layout.py`、`tui_menu.py`、`tui_session.py`。
- **Standards**（3）帮助路径在断开的 stderr 管道上实测返回 -13，写端标志从 1 变成 2049。先安装信号处理再写帮助，回归检查返回 1 且标志不变。安装测试核对唯一末行。通用密钥和档位参考注明仅适用于编入的服务。
- **Spec**（2）同样指出末行验证不足。把缺服务诊断直接链到完整构建命令。Debug 的安装、CLI、工作台入口和登录 4/4。未连接真实账号，未扩大平台承诺。

### G4　Host 决策点与 Fake

- 仅会话装配可显式提供 `mu_host_config_t.steer` 和借用上下文。新增 `MU_RECORD_STEERING`，以 Run 和目标模型请求号关联，不改变内核、USER 启动语义、工具授权、单任务存储或调度额度。旧装配重新编译并清零配置。
- 旧 Host 未拒绝单任务入口的回调。新增两动作 Fake 覆盖空输入、输入生效、取消、发布失败、容量和越界。两个 7 的结果从 15 变为 14，输入换成 9 后得到 18。macOS 默认 4/4，Debian 的 GCC、Clang、ASan＋UBSan 各 7/7。
- **Standards**（3）纠正动作请求号与批内 ID 的文案，区分本地发布与内核接受，补模型预留不足时不取指令的回归。Fake 先决定累加初值，避免等宽 int 和 long 的边界误判。
- **Spec**（2）补真实再次授权。Fake 看到重复请求后提议新动作，第二次授权拒绝，全程仅一次执行，后续模型实际看到拒绝观察。另核对预留及发布契约。macOS 默认复测 4/4，Linux 相关内核和 Host 3/3。

### G4　四类协议与回合上限

- 共享投影在准备增量时验证同一 Run、正确目标请求、整批结果和末尾唯一指令。Codex、Chat 在工具反馈后追加用户消息，Anthropic、Gemini 在同一用户消息的整批结果后添加文本块。无输入时不添加字段。仅 Host 决定何时取一次指令，四类协议各自保留已经提交的原生历史。
- 生产适配器、假传输与真实读文件通过同一会话路径。读到 9，补充“加二”后回答 11，下一回合基于新历史回答 12。非法位置、跨回合、重复、缺结果和非法长度在传输前失败，复用同一实例可正常继续。
- **Standards**（2）补测直接调用适配器时指令和下一请求冒用同一观察号，旧实现未拒绝。共享批次校验现检查每条观察请求号位于前后两次模型请求之间。两动作和多批次用例验证发布位置与后续授权。
- **Spec**（1）新增长会话回归，连续两回合各在首批空、第二批补充、第三批不再询问，原生 Fake 累计结果为 22 和 43。Debian GCC、Clang、ASan＋UBSan 的 Host、协议和相关离线测试各 8/8。

### G4　工作台输入与取回

- `/steer add TEXT` 在当前 Run 暂存一次普通文本，worker 在互斥锁下接收不可变信封，Host 正式发布后才消耗界面原文。新回合不会继承暂存。没有后续决策时保留原文，取回只恢复草稿。复用审批、已提交记录投影和编辑规则，不新增工具、线程或派发入口。
- 先在旧工作台复现未知命令。实际 PTY 和 Codex 假传输在读到 9、写入被拒绝时分别得到 9 和 11，完整核对两条结果先于补充输入，审批框内的命令没有进入传输。另测目录变化、粘贴、重复、取消、无后续请求和最大转义输入。GCC、TSan、ASan＋UBSan 各 11/11，关闭 Store 9/9。
- **Standards**（2）取消或额度用尽后先取回再按提示重置会丢稿。新增 PTY 复现后，改为在必须重置时保留原文，提示先 `/new` 再取回。补充工作台模型策略，注明沿用本回合规则且不能授权。单任务提示不变。
- **Spec**（2）同样发现必须重置时丢稿和策略说明缺失。验证原文在新任务后仍能恢复，主动清除后不再出现，原生请求无未采纳文本。复测工作台、交接和 CLI，Debian GCC、ASan＋UBSan、TSan 各 7/7。
- 测试曾在看到 RUNNING 后立即替换目录，发现其可能早于工具打开。用假传输进入请求作为运行中检查的同步点。启动瞬间的目录竞态单独验证和处理。

### 回归　按打开的目录校验工作区身份

- 初始工作台检查与规则、工具的实际打开间存在间隔。分别在 UI 校验后、USER 提交后用另一个目录替换原路径。旧实现在两个时序都触发了另一个目录中 `AGENTS.md` 的 inotify 打开事件。
- 目录打开处核对设备号和 inode。工作台的根规则、工具、补全和 Shell 共用，任一不符即拒绝。原有按路径构造器保持不变，移除按权限选择时的两处捷径。两条替换回归均未再打开其他工作区中的文件。八种权限组合分别验证匹配、错设备或错 inode。Debian 的 GCC、Clang、ASan＋UBSan、TSan 各 15/15。
- **Standards**（3）明确打开失败语义，补异步入口的身份借用期，记录选择器清零和补全调用迁移。见[目录契约](tools.md#工作区身份)。
- **Spec**（2）同步 Shell 配置说明，另发现用户笔记保存仍在 Store 内独立解析路径。该间隔独立处理。该检查不承诺并发文件系统隔离。

### 回归　存储与根规则共用工作区身份

- 另启用一个绑定替换目录的集合，在 Store 解析路径前模拟目录替换。旧版实际提示已保存，修复后两个集合的修订号仍为零。新增 `mu_store_open_checked`，用建立作用域的同一份目录信息校验身份，在数据库打开或创建前拒绝不匹配。保留 `mu_store_open`、v1/v2 格式和旧日志读取。
- 单任务 CLI 复用根规则读取实际返回的设备号和 inode，覆盖根规则缺失的正常路径。工作台保存沿用已确认身份。GCC、Clang、ASan＋UBSan、TSan 定向 CTest 各 12/12。
- **Standards**（1）补 CLI 实际路径的目录替换，`--store` 不新增记录，`--recall` 在推理前失败。
- **Spec**（1）同样要求 CLI 的缺规则场景。两个操作均保留替换集合中原有笔记，不输出其正文。TSan 和 ASan＋UBSan 各复测 5/5。

### 跨阶段复核　输入保留、资源所有权与计量

- 从一个完整任务检查工作台、Host、工具、存储和评测链路。取回草稿前，由同一处判断会话是否必须重置。首轮启动线程失败时关闭空会话，已经建立的会话保留历史。模拟线程资源不足后能重新预览并交接，队首在重置后仍可取回。
- **Standards**（3）修复冻结或耗尽时先取回队首再重置导致的丢稿、首轮启动失败阻塞预览、合成记录中 20 次调度和 20 条观察却允许 40 或 64 步的矛盾。调度耗尽在下一请求边界发生，这一例必须是 41 步。
- **Spec**（4）同样发现队首丢失。补读文件关闭失败、JSON 重复键和原生历史超限的诊断。关闭失败不再次关闭相同编号。文件内容无论包含何种错误词都不能产生清理故障记录。
- **Standards**（3）复核时补齐每次模型调用必须有上一批真实观察、重复键所在响应的无歧义用量、打开与关闭同时失败仍保留首错。用 `--wrap=open64`、`--wrap=close` 实测，覆盖文件读取、临时文件及进程清理。
- **Spec**（2）模型预留时耗尽 Host 记录空间的完整试次可以保留评分。冻结状态提示先重置再取回，不要求用户反复尝试。
- **Standards**（1）Chat 与主内核的动作和字节上限一致，主内核容量拒绝与末批已全部执行的矛盾数据不能进入新组排名。保留 Host 预留失败、步数用尽两条独立路径。
- **Spec**（1）检查 `action_limit` 必须有第 9 个提议，`length` 必须有对应终止字段。缺证据的旧协议错误保持未知。

### 合并复核　五轮归档与新 worker

- 合入第 38 节已有归档后，保留 `budget` 的 20／40 调度、`prompt`、`memory`、`command`、`capture` 临时构建。另用同一架构离线验证 `position`。五个补丁均通过 `git apply --check`。没有修改付费工作流、既有 CSV、原始压缩证据或生产默认值。
- **Standards**（3）修复超时无法进中断清单、残缺新版记录可混充旧记录、丢失末批超限证据。旧 Memory 的单一辅助计数仍可读取。计量缺失不能推算费用。
- **Spec**（2）保留已计量的 Adaptive 摘要失败及独立评分，核对两条实际通过的 `regex-log` 样本。在完整记录上分类后再导出旧表，恢复命令与容量实验中各一条末批超限事实。
- **Standards**（2）分别复查辅助清理失败、无工具的摘要收到动作提议。前者拒绝排名。后者在 1／8 项时由辅助内核拒绝，在 9 项时由 Chat 拒绝，主任务的执行数和观察数均保持 5。
- **Spec**（2）末批提议量独立于首错，五轮共 5 次超过 8 项。主决策与摘要共用 Chat 终态检查，正常完成不得有动作，拒绝和模型失败按各自证据判断。
- macOS 和 Debian 各运行 `cd benchmarks/live && python3 -B -m unittest discover && bash verify.sh`，35 项通过。9 份归档含 431 条记录，重建的 6 张成绩表和 2 张中断清单逐字节一致。两批容量实验分片正反顺序生成的报告均与仓库一致。费用与筛选结论见[单变量实验](../benchmarks/live/experiments.md)。
- Linux 构建 `bash benchmarks/harbor/build-worker.sh`，运行 `python3 -B benchmarks/live/check_worker.py diagnostics` 及 `bash benchmarks/live/build-pair.sh` 逐一指定上述六组。断网 Ubuntu 24.04 容器均通过。另对真实 worker 注入两次关闭失败，四次操作依次为成功、失败、成功、失败。报告保留两次清理故障并阻止排名。

### 回归　最后一次服务请求仍返回动作

- 只给一次 HTTP 额度，服务在这一请求中提议读文件和写文件。实际读取后拒绝写入，旧版 PTY 显示本地已采纳到请求 4，随后服务额度耗尽，无法恢复指令。复用已有的会话预览地址绑定 provider 和报告函数，worker 在同步传输之间检查同一计数。工具结果和原预算错误仍可见，指令未发布，跨 `/new` 可取回，没有自动提交或写入。定向 `tui|tui_steer|tui_login|tui_followup|tui_stream|tui_handoff` 6/6。
- 用独立的临时 C99 调用方链接相同的 `mu_host`、`mu_read_file_tools` 和四种协议库，管道模拟传输。首个响应给出两个读取，允许读取 f，拒绝读取 g。解析实际发出的原生请求，逐项核对 ID、顺序、`ok`、`denied`，最后才出现“补充：加二”。用 f 的值 9、27 分别得到 11、29，g 的内容从未出现。下一 Run 的原生前缀保持一致，补充指令仅出现一次。Debug、Release、Clang、TSan、ASan＋UBSan 各 8/8。临时探针未并入 CTest，常规回归由 `models`、`projection`、`host`、`tui_steer` 覆盖。
- **Standards**（1）单次测试入口没有绑定 provider。收窄头文件的额度保证，明确只有绑定了服务通道的会话可以预检。不改变无服务构建的链接依赖。
- **Spec**（1）同样指出该契约范围。确认实际工作台始终绑定服务，拒绝审批不会转换为允许，离线 demo 继续只受 Host 决策点约束。

### 最终回归与回退

在独立工作树 `feat/harness-optimization` 中，以 Git 树逐文件比对，确认合入实验归档后生产源文件、公共头文件、CMake、内核与测试仍和下列 Linux 验收版本一致。以 `7cfed4c` 为基线，`mukernel`、内核头文件与云端评测触发器均无修改。

| 环境 | 验证范围 | 结果 |
| --- | --- | --- |
| Debian 12 arm64，七服务、Store、TUI | GCC 12 Debug、Release，Clang Debug，GCC ASan＋UBSan＋LSan，另建 GCC TSan | 各 54/54 |
| 同一平台的独立构建目录 | 全功能去 Store、全功能去 TUI、仅工具、仅 TUI、仅 Memory、默认、仅内核 | 41/41、33/33、14/14、29/29、5/5、4/4、1/1 |
| 分别安装和执行可用的定向测试 | 单独认证且关 Host、单独 TUI、单独 Store、Codex 加 TUI、其余六服务各单独编入 | 3/3、3/3、2/2、12/12、其余各 6/6 |
| 实验构建 `MU_EXPERIMENT_HEAD_BYTES` 分别为 0、1024、2048 | Debug 与 ASan＋UBSan 的 models、projection、context、discovery、mutations、process、tool_loop、tui_interaction | 六组各 8/8 |
| macOS arm64 | 默认、仅内核，另以 C99 严格警告及 `-Werror` 编译执行 Chat 与 Gemini 协议测试 | 4/4、1/1，协议测试通过 |

- Linux 按 [CMake 开关](build.md#构建选项)运行 `cmake -S . -B BUILD -G Ninja` 加各组参数，`cmake --build BUILD --parallel 4`，`ctest --test-dir BUILD --no-tests=error --output-on-failure`。ASan 组另启用 `MU_ENABLE_SANITIZERS`、泄漏检查与失败即停。TSan 参数见 D2。协议验证使用生产适配器、假传输与真实文件。运行中补充指令覆盖 Codex、Chat、Anthropic 和 Gemini 四类协议。回环 HTTPS 的 200 与 429 另行实测。
- `python3 -B benchmarks/memory.py CONTROL CANDIDATE OUTPUT` 分别用 `b8ef3ad` 和 `6ba1253` 作为对照，各 800 对。旧评测源码只应用[指名初始化补丁](../benchmarks/memory-control.patch)后与新评测源码比对。去除版本标识、耗时、最大常驻集和数据库大小，配对结果逐项相同。不据此主张性能收益。
- 真实终端自动化使用 Xvfb 内独立的 xterm 379、XTest 输入和 X11 剪贴板。实测中文直接输入及删除，粘贴 754 字节文件内容，粘贴批准口令被拒，100×30 → 40×10 → 100×30 间滚动、缩放和手工按键模拟批准后文件逐字节一致。Ctrl-C 取消运行中的进程。暂停 xterm 消费输出至本地命令结束，再恢复并检查显示。退出码 0，`stty -g` 前后一致，父 Shell 恢复输入。最终二进制另通过 tmux 3.5a，3.2a 和 3.3a 保留前述失败。未做人工体验验收。
- 没有发起新的真实模型、数据集或计费任务。B2 的位置对照、针对新能力的跨模型独立复验和真实人工审批负担仍缺证据。F2 本轮完成边界评审，未启用多轮持久化。完整 Unicode 字素、其他协议流式显示与不可信仓库隔离不在本轮支持范围。

**回退方式。** 只使用已有四工具时不加 `--allow-search`，按需要分别开启写入、执行申请。命令输出仍默认保留前缀，实验组与评测预算不进入产品。不开启 `--activity` 不追加活动报告。编入工作台后，补充指令、用户命令和交接仍须用户显式操作。整版回退可在独立前缀重新构建并运行 `7cfed4c`。下游同步切换头文件并完整重编译，使用对应版本的工作区读取签名，清零配置或指名初始化 `mu_tool_adapter_t`、`mu_host_config_t`、`mu_codex_config_t`，勿混用对象文件。未升级 Store 格式。回退不重放旧请求，也不撤销工作区已有副作用。保留未决记录并人工核实。

## 40. 读取反馈、修改复测与三轮对照

承接[优化计划第 10 节](optimization-plan.md#10-五轮对照后的实施顺序)。在原独立工作树 `feat/harness-optimization` 实施。第 39 节记录此前的离线交付，以下新增对照使用单独授权。三轮对照的内核、Host 和服务适配器均沿用第 39 节的实现。冻结后补充的诊断单独做离线验证。

### 当前进度（2026-12-14，北京时间）

| 任务 | 已核实的结果 | 下一步 |
| --- | --- | --- |
| 工作树 | `mu-optimization`，分支 `feat/harness-optimization`，基线 `7cfed4c`。原工作树的计划和调研改动原样保留 | 评测导出与开发版本分开 |
| 读取、修改与复测 | 错误分型、权限检查、真实文件修改和独立验证已完成。读取失败不会自动扩读或申请执行 | 维持生产工具和预算默认值 |
| G4 四类协议 | 同批观察的请求号和动作号分别去重。四协议闭环在五种全功能构建下各通过 16/16。共享投影探针单独枚举 1～8 个动作，接受 46,233 种合法排列，拒绝 2,493,928 种重复编号变体 | 保留每回合至多一条指令的约束，补充输入不能授权动作 |
| 最新离线回归 | 投影修复后，Linux GCC Debug、Release、Clang Debug、ASan＋UBSan＋LSan、独立 TSan 均为 54/54。此前失败或超时的 7 项按原条件单独复测 7/7 | 详见[回归与回退](#回归与回退)。人工终端体验、审批耗时和跨模型效果仍待实测 |
| [真实对照](../benchmarks/live/experiments.md#14-三轮请求核账) | 输出上限 60/60，日志位置 90/90，检索 60/60。累计 3,147 次请求，见[公开仓库补跑](#公开仓库补跑) | 保留 16,384 token、每流开头 2,048 字节与显式检索开关 |

**首次回归中断。** 投影修复后第一次执行 ASan 时通过 47/54。`cli`、`tui_pty`、`reconcile`、`tui_handoff`、`tui_login`、`tui_entry` 超时，`process` 在 `tests/test_process.c` 的状态与 JSON 检查失败。单独复现 `reconcile` 达到 30 秒。相同测试机的 ASan 空程序三次开启泄漏检查退出耗时中位数为 2.846 秒，关闭时为 0.011 秒。旧版和新版的 `--help` 在开启时分别为 3.145 和 2.840 秒。关闭检查只用于诊断。停机前 TSan 已完成 18 项。

**从源码复测。** 恢复供电并重启后，同一空程序在开启泄漏检查时的中位数降至 0.729 秒，旧版和新版的 `--help` 分别为 0.770 和 0.749 秒。临时测试机和单项复测日志未保留。另建 Debian 12.15 arm64 测试机，逐一核对 `a30a7a2` 的 244 个文件和执行权限，测试进程所在网络命名空间只有回环接口。空程序三次中位数为 0.723 秒。保持泄漏检查、原超时和断言，先复测 7 项，再从头跑完整矩阵。

在 `test_process.c` 临时副本中，子进程输出 `isolated-inheritance` 后立即退出时测试通过。仅在输出后延迟 2.8 秒退出，超过原 2 秒限额，返回的 JSON 仍保留输出，带有 `timed_out=true`，同一状态断言失败。这个对照可复现症状，无法单独确定上次失败的原因，也无法区分供电、负载和虚拟机状态的影响。未把注入延迟的副本计入正常回归。

### 读取失败后的下一步

- 历史记录足以定位反复提议读取，缺少参数与内容，无法区分路径、范围或编码问题。由持有文件描述符和真实观察的文件模块提供[错误码](tools.md#read_file)。只有成功获得读权限并复核文件身份后，越界才返回 `size_bytes`。不返回部分正文，不自动扩读、切换工具或申请权限。
- `read_file`、`mutations` 和 `tool_loop` 先用旧实现复现，再用 Fake 与 Codex 生产适配器加假传输验证同一 Host。输入改变会导致修正偏移、修正 UTF-8 边界、报告 EOF、空文件或读取限制。NUL 场景无执行权限时明确停止，有权限且逐项批准时用真实命令核实字节数。
- **Standards**（3）越界时文件可能已增长、执行期参数解析失败的说明过度推断、空文件触发无效重复读取。均已修正，增长用例在初次检查时为 17 字节，重新打开时为 21 字节，偏移 18 得到 `read_changed`。
- **Spec**（2）同一文件变化竞态，另有“区间不可读”推断为“整个文件无文本”的过度结论。修正后只声称当前区间的事实。

### 固定计量和执行权限

- 输出、位置、检索共用同一调度和数据路径。父进程限定实际发送的工具声明和单次输出，worker 以相同权限装配并逐条授权。原生 Chat 负责判定响应，计量端不改写截断的工具提议。细节见[实验口径](../benchmarks/live/experiments.md#10-三轮独立对照的共同条件)。
- worker 只保留至多 64 个观察分类。用 Host 发布顺序与服务端提议序号对齐，未执行、拒绝、已执行错误、已替换但报错、效果不确定分别核对。检索时的文件和目录关闭错误现在有独立标识。用链接器注入读取、检索和写入关闭失败，三次均命中，正文中的同名字符串没有误计，样本禁止排名。
- **Standards**（4）截断提议缺工具名可能中断整题，关闭检索组可能通过检索记录，无效动作会被误算为后续执行，HTTP 500 无法入中断清单。复核（1）又发现非法参数可与合法命令分组相同。已补反例，参数未进入记录。
- **Spec**（3）原始 JSON 键序会掩盖复跑，清理错误可漏计，报表未按实验档检查权限。复核（2）另发现付费响应应逐次核验，需核对可选的 token 总数。以上均在首次付费前修正。新用量缺失或矛盾会阻止同一试次继续发请求。

### 大文件修改与复测

- 在原多文件修复用例中增加两个恰好 256 KiB 的 C 源文件。决策器依据实际编译执行结果选择一处或两处修改。复跑只交换 JSON 对象的字段次序。检查 `--activity` 对应的已提交替换及命令关联，再分块核对完整文件。Host 停止后才在工作区外生成另一份检查程序，独立编译并运行。
- 第二个文件含重复旧文本时，保留首个文件已经生效的替换，第二个文件逐字节不变。模型报告未验证，未把旧命令当成复测，外部检查失败。原用例继续验证复跑失败后普通命令返回 0、写后同步失败、拒绝、取消和预算边界。复测与独立评分均未进入通用 Agent 循环。
- **Standards**（2）及 **Spec**（1）对修改闭环未发现新缺口。计量复核发现重复用量键、超大响应无法列入中断清单，定价夹具受系统时钟影响。中断记录现在单列可核费用和尝试数，不得替换已完成试次。

### 核账与筛选

- 用脱敏元数据重建旧表。前五轮的六个候选均复现原有的逐题胜负与保留对照结论。新增等于和略低于 10% 节省、零成功、胜负题数相同和全过题数减少的边界。只有完整样本按既定门槛筛选，不自动调整默认值。
- **Standards**（2）新的中断用例也受真实时钟影响，完整 worker 记录改写停止原因后可能伪装为中断。时钟固定在整个计量夹具上，清单与最终表共用完成记录校验。
- **Spec**（2）同一时钟问题和超限响应可携带已解析的总数字段。解析前的失败只允许请求与传输元数据。模拟工作日高峰执行全部离线用例，定价保护仍对真实请求生效。
- **Standards**（2）与 **Spec**（2）分别要求明确开发基线与实际导出提交，并限定逐字段相同的范围。已链接实际提交，说明仅对相同合成输入做请求比较，真实响应中的推理用量未单列。

### 冻结后复现的两类失败

- [输出上限对照](../benchmarks/live/experiments.md#11-单次模型输出上限)中，SQLite 三次未通过的记录共有 19 条进程观察未启动子进程。隔离容器中让 `pwd` 使用不存在的目录，另在有效目录注入管道资源耗尽。旧实现均返回 `process_setup`。现在只有目录查找确认路径无法访问时才给出 [`cwd_unavailable`](https://github.com/husleng24/mu-harness/blob/2d948c183605b31adee3a1b7b8d7ebaa3362ee9e/docs/tools.md#run_process)，继续使用原有 13 个字段。无自动纠正、切换目录或重试。
- **Standards**（1）补上目录查找本身返回 `EMFILE` 的回归，和同一目录的 `EACCES` 对照。**Spec**（1）补上 Host 闭环。Fake 和 Codex 协议假传输都按题意先提议在子目录执行 `pwd`。只有收到目录错误才提议工作区根目录，两次提议逐次授权，最终答案取自真实输出。无法接管子进程状态时只提议一次并停止。复查两项均通过。
- 同轮另有一次主调度在发请求前停止。用合成返回和真实工具反馈使下一次 Chat 请求恰好 262,144 字节，再增加 1 字节。旧实现把超限与无效 schema 都归为 `request`。现在同步传输直接借用写入池中的完整编码，去掉单独的请求副本。只有编码确实超限才记为 [`request_capacity`](providers.md)，保留原上限。无效 schema 仍为 `request`，响应处理阶段的历史序列化失败仍为 `history`。三者均不执行被拒绝的提议。两个评审维度均通过。
- worker 仅在顶层确认 `started=false` 后输出两种固定准备错误。目录关闭失败仍记入清理计数并阻止排名。**Spec**（1）原校验能同时接受“目录错误”和非零启动 errno。复查 **Standards**（1）和 **Spec**（2）发现启动前超时不能同时是 fork 失败，启动失败的子进程也不能贡献截断的命令输出。现按可兼容的进程数校验重叠标志。旧记录的普通错误允许出现在 fork 前或后，未回填原因。
- 逐条枚举最多 3 条进程观察的结果及 7 种计数，606,886 种合成组合与独立判定一致。真实进程的目录、资源和关闭故障另用 Linux 链接器注入。两类测试没有调用外部模型，也不能反推出冻结试次失败的具体原因。

### 真实对照与恢复检查

- [输出上限](../benchmarks/live/experiments.md#11-单次模型输出上限)完成全部 60 个试次。16,384 与 32,768 分别通过 21 和 20 次。两档均无长度停止，后者每成功费用更高，保留原评测值。复跑同一命令返回 0 的 4 个试次有 1 个未通过独立验收。保留两条证据，不增加自动复测或重试。
- [日志位置](../benchmarks/live/experiments.md#12-命令日志保留位置)首批完成 54 个试次，其余 36 个因 GitHub Actions 计费限制未启动。[检索开关](../benchmarks/live/experiments.md#13-检索工具开关)当时仅完成预检。后续补齐的试次见[三轮核账](../benchmarks/live/experiments.md#14-三轮请求核账)。
- 沿用已有中断清单机制。恢复导出从日志首批提交生成，差异限于新触发分支名、清单、一个哈希和两处测试文件。无密钥执行导出的 47 个单测和 worker 预检，验证相同本地环境的四个二进制逐一相同。独立复核清单与原分片的每一条记录。每个触发分支只用一次，不能用删除再创建代替核账。
- **Standards**（2）恢复逻辑通过复核。实验记录已区分本地重建与云端哈希，明确只有本次未启动的 36 个位置没有对应记录。**Spec**（0）未发现清单、授权或调度缺口。

### 跨阶段回归　同批观察的两个标识

- 回看 G4 时发现，直接调用适配器可给两个不同的动作填同一个内核请求号。旧校验只对批内动作号去重，Codex、Chat、Anthropic 和 Gemini 均将这两条观察发送给了假传输。正常 Host 不会产生这样的历史。
- [共享投影](../adapters/shared/projection.c)现在分别检查动作号和观察请求号。四类服务各自已限制每批最多 8 个动作，逐对检查至多 28 对，不再依赖整数位宽，不额外约束原生调用顺序。未改内核、Host、公开接口或冻结的评测源码。
- `chat_gemini` 在旧代码上复现，修复后拒绝两类重复，随后合法乱序的同名调用仍可正确关联。独立四协议探针在带和不带补充指令时分别注入两种错误。每次均在发送前失败，丢弃后仍可使用原批次，并保留下一回合的原生历史。**Standards**（0）和 **Spec**（0）复核通过。

### 回归与回退

- Debian 12 arm64，按第 39 节的 CMake 入口重新生成独立构建目录。七服务加 Store、TUI 的 GCC Debug、Release、Clang Debug、GCC ASan＋UBSan＋LSan、单独 GCC TSan 各 54/54。去 Store 41/41，去 TUI 33/33，仅工具 14/14，仅 TUI 29/29，仅 Memory 5/5，默认 4/4，仅内核 1/1。macOS arm64 默认 4/4、仅内核 1/1，C99 严格警告的 Chat 与 Gemini 协议测试通过。
- 以含投影修复的 `a30a7a2` 重跑上述 Linux 矩阵。macOS 的 `projection` 和 `chat_gemini` 另以严格警告、ASan＋UBSan 分别通过。Linux 各可选装配独立构建，执行全部可用 CTest。仅认证且关闭 Host 为 4/4，仅 Store 16/16，仅 TUI 29/29，Codex 加 TUI 40/40，仅 Anthropic 19/19，Kimi、GLM、DeepSeek、豆包、Gemini 各自 20/20。
- `MU_EXPERIMENT_HEAD_BYTES` 分别为 0、1,024 和 2,048 的 Debug、ASan＋UBSan 版本，各自覆盖 `models`、`projection`、`chat_gemini`、`context`、`discovery`、`read_file`、`mutations`、`process`、`tool_loop`、`tui_interaction` 和 `tui_steer`，六组各 11/11。
- 复用第 39 节的临时四协议调用者，原“成功和拒绝”及新增“越界和拒绝”各测两个输入。后一组从真实 `size_bytes` 计算，未经授权的第二个文件既无内容也无大小。核对补充指令次序、回合边界和原生历史。五种全功能构建各 16/16。探针只作独立验收，未编入产品或常规 CTest。
- `python3 -B benchmarks/memory.py CONTROL CANDIDATE OUTPUT` 分别使用开发基线 `7cfed4c` 和 [Linux 工作流](../.github/workflows/linux.yml)的基线 `6ba1253`，两者均应用[原夹具指名初始化补丁](../benchmarks/memory-control.patch)。三个版本的夹具逐字节一致。排除版本、耗时、峰值 RSS 和数据库字节数后，两组各 800 对事实相同。两组使用相同题目，未据此推断性能收益。
- 本地 Ubuntu 24.04 arm64 断网容器执行 `check_worker.py diagnostics` 和八组 `build-pair.sh` 的夹具。覆盖历史容量、非法参数、重复 ID、超批、长度、未知字段、步数和调度上限。测试结束后无残留容器。本轮未启动云端作业。
- 在 `benchmarks/live` 运行 `python3 -B -m unittest discover`，真实时钟和模拟工作日高峰时钟各 51/51。用 `bash benchmarks/live/verify.sh` 从仓库根重建 10 张表并逐字节比较。首批单独生成最终位置表时按预期拒绝缺失的 36 个试次。合成补齐测试另验证原成绩不可覆盖。
- 回退时一并恢复本地文件工具、检索、进程及 Chat 诊断契约与对应测试，旧纯文本错误仍可读。评测代码、实验编译选项和脱敏报告独立于产品。保留运行证据和已完成位置，禁用实验不会撤销用户文件修改或已发生的计费。

## 41. 2026-12-14 补充验收

### Ubuntu 22.04 x86_64 回归

从 `fe6807f` 导出源码，以非特权用户在独立目录复测。GCC 11.4 Release 初次运行和完整复测均为 53/54。只有 `process` 失败。临时诊断版连续 12 次在 `check_pre_fork_error` 收到 `started=true`、退出码 0，测试目录内出现 `sub/must-not-run`。用 `nm -u` 和 `objdump -dr` 对照发现，Release 的 glibc 强化构建将目录遍历中的三参数调用转到 `__openat64_2`，测试只拦截了 `openat64`，模拟的目录错误没有发生。这与第 40 节的超时探针是两种不同的复现条件。

为 `test_process` 同时链接两个拦截入口，共用原有目录错误注入。未注入时仍调用各自的真实函数。保留 EACCES、EMFILE、未启动、错误类型和故障已消费的全部断言。修复前后 Release 的 `mu` 逐字节一致，SHA-256 为 `cd15c06826b5f6bde7c445a3d5f88e5624635c9a9df8956afcbc6c1cc2b1b9b0`。回退只需一同撤回测试源码和链接选项，生产行为不变。

采用第 39 节的 CMake 配置、`cmake --build BUILD --parallel 5` 和 `ctest --test-dir BUILD --no-tests=error --output-on-failure`。修复后 27 个配置共 642 次测试执行，无失败与跳过。另在 Release 上执行 `ctest --test-dir BUILD -R '^process$' --repeat until-fail:10 --output-on-failure`，10 次均通过。

| 配置 | CTest 结果 |
| --- | --- |
| 七服务、Store、TUI，GCC Debug、Release、Clang 14 Debug、GCC ASan＋UBSan＋泄漏检查、独立 GCC TSan | 各 54/54 |
| 去 Store、去 TUI、默认、仅内核、仅工具、仅 TUI、仅 Memory、仅 Store、仅认证且关闭 Host | 41/41、33/33、4/4、1/1、14/14、29/29、5/5、16/16、4/4 |
| Codex 加 TUI、仅 Anthropic、Kimi／GLM／DeepSeek／豆包／Gemini 各自单独启用 | 40/40、19/19、后五项各 20/20 |
| 日志头部 0、1024、2048 字节各自的 Debug 和 ASan＋UBSan，第 40 节的 11 项定向测试 | 六组各 11/11 |

GCC 和 Clang 的 TSan 空程序在默认地址布局下均报 `unexpected memory mapping`。仅本次 GCC TSan 构建与测试进程树用 `setarch x86_64 -R` 启动，未修改系统参数、超时或断言。其余配置使用原环境。

以开发基线 `7cfed4c` 和 [Linux 工作流](../.github/workflows/linux.yml)基线 `6ba1253` 为对照，各应用仓库原夹具补丁。三个版本的夹具逐字节一致。`python3 -B benchmarks/memory.py CONTROL CANDIDATE OUTPUT` 得到两组各 800 对观测，排除版本、耗时、峰值 RSS 和数据库大小后逐项一致。独立题目共五道。三个版本的 Window 在四道可答题上均只答对一道，未将结果一致计作答题全对。

### 终端实测

在隔离的 Xvfb 中用 xterm 372、XTest 按键和 X11 剪贴板操作 Release 离线 demo。中文输入和退格后屏幕显示“中文乙”。粘贴批准口令被拒，文件仍不存在。100×30 缩到 40×10，滚动后恢复，模拟逐键批准，文件内容 723 字节完全相同。Ctrl-C 中断已启动进程，诊断保留取消状态。另一次暂停 xterm 读取到本地 Shell 命令完成后再恢复，可见实际输出，未派发模型任务。两次退出码均为 0，`stty -g` 前后一致，父 Shell 能接收输入。这是自动化测试，未测量人工审批时间。

`python3 -B tests/tui_tmux.py /absolute/path/to/mu evidence.json` 使用两个批次、独立 socket、原 8 秒退出时限。对照程序不链接 mu，创建并回收两个空线程后读取换行退出。[逐次记录](../benchmarks/tmux-ubuntu-22.04.csv)保留父子 PID、pane 状态、退出码和回收结果。下表要求退出码为 0 且进程已回收。3.2a 失败样本均已关 pane，父进程仍为 tmux，内核状态为 Z，原始退出值 0，未取得 pane 退出码。3.3a 在本机的成功不消除第 39 节其他环境的失败。

| tmux | Debug | ASan＋UBSan | 线程对照 |
| --- | --- | --- | --- |
| Ubuntu 3.2a-4ubuntu0.2 | 7/20 | 2/6 | 16/20 |
| 3.3a 原始发行源码 | 20/20 | 6/6 | 20/20 |
| 3.5a 原始发行源码 | 20/20 | 6/6 | 20/20 |

上述 Debug、ASan＋UBSan 和线程对照程序的 SHA-256 前 16 位分别为 `d94d6f89f5535208`、`b83a464ec27b0342`、`113dae25300b3c4b`。tmux 三个版本依次为 `6684c9b0bd4af084`、`e6efd5c020446314`、`99afb5b7e6d6e277`。3.2a 在本环境的退出回收未通过。独立对照也能复现，具体根因尚未确定。

### 真实对照的恢复与核账

从 GitHub Actions 重新下载输出上限与日志位置首批的 16 份工件，逐份核对摘要、执行文件哈希、题目校验和、运行日志和仓库归档。114 个试次、1,739 次请求一致。仓库内 545 条原始记录与剩余 96 个位置没有交集。日志位置首批单独出表按预期拒绝缺失的 36 条，原有十张表可用 `bash benchmarks/live/verify.sh` 逐字节重建。

按新授权保留日志位置 36 个试次最多 720 次请求、检索 60 个试次最多 1,200 次请求。分别基于 `70dfe7f`、`53005aa` 准备一次性分支。旧版本的计量单测在工作日高峰各复现一次第 40 节所述错误，改用开发分支已有的合成时钟。工作流在发起请求前核对首批云端二进制哈希。真实请求时间、执行器、题目、调度、权限、预算和评分器不变。`python3 -B -m unittest discover` 在开发版和两个导出版本分别通过 51/51、47/47、46/46。

在本机独立导出日志位置首批 `49c73d0` 与恢复版 `16bca03`，用 `bash benchmarks/harbor/build-worker.sh` 构建默认版及头部 2,048、0、1,024 字节三档。四对二进制逐字节一致。检索底版 `53005aa` 和待用导出版的默认 worker 也与本地对照逐字节一致。本机没有 Docker，本轮未在本机运行容器夹具。云端哈希须在对应的托管运行机上检查。

北京时间 12:00 提交一次性分支 `bench/tb2-position-03`。[计划作业](https://github.com/husleng24/mu-harness/actions/runs/49209198596/job/151384657199)仍在分配运行机前被计费限制拒绝，步骤为 0，试次作业跳过，工件为 0。新增真实试次和请求均为 0。检索分支未推送。详见[实验记录](../benchmarks/live/experiments.md#12-命令日志保留位置)。保留原清单和已评分的 114 个试次，未发布部分排名或改变生产默认值。

### 公开仓库补跑

2026-12-14 按原清单在同一仓库使用两个新的一次性分支。分别用 `python3 -B -m unittest discover` 验证导出版本，日志位置 47/47，检索 46/46。核对 14 份工件的 SHA-256、题目校验和、执行文件哈希、轮换顺序、请求数及评分日志。96 个新增试次各有一条记录，未覆盖已评分位置。新增 1,408 次请求，均返回 200，费用见[逐轮核账](../benchmarks/live/experiments.md#14-三轮请求核账)。

- [日志位置](../benchmarks/live/experiments.md#补跑结果)合并首批 54 次和补跑 36 次。开头、结尾、首尾各半分别通过 22、20、18 次，每档 30 次。
- [检索开关](../benchmarks/live/experiments.md#13-检索工具开关)关闭与开启分别通过 21/30 和 20/30。候选均未达到复验门槛，未改变产品默认值。
- 在 `benchmarks/live` 执行 `python3 -B -m unittest discover`，含高峰计价边界共 52/52。仓库根执行 `bash benchmarks/live/verify.sh` 逐字节重建 12 张表。倒序输入得到相同结果。遗漏、重复和覆盖首批成绩均被拒绝。

## 42. 2026-12-14 四组编码对照验收

- [一次性分支](https://github.com/husleng24/mu-harness/actions/runs/49238882621)先离线预检四个客户端，再在原 10 题上轮换执行 120 个试次。对比当前 μ 与单项指导候选，另测旧 μ 和 Pi。核对 11 个作业的构建哈希、10 份工件的摘要、题目校验和、逐次请求与评分。1,542 次请求，未超过本轮 2,400 次上限。见[筛选与核账](../benchmarks/live/experiments.md#15-四组同批复测)。
- [评测器](../benchmarks/live/report.py)区分旧版和 Pi 缺失的内部指标与实测零值。仅在当前 μ 和候选中按提议次序关联无效写入与参数分类，不保存原参数。离线拒绝形状计数错配，未执行的提议不算作已观察结果。运行 `cd benchmarks/live && python3 -B -m unittest discover` 通过 56/56。在仓库根执行 `bash benchmarks/live/verify.sh` 逐字节复现 13 张表。
- [工具循环回归](../tests/test_tool_loop.c)覆盖 Fake 与 Codex 模拟响应。即使绝对路径位于工作区内，仍在授权前拒绝。模型看到错误后重新提议相对路径，授权后可新建，`overwrite=false` 保留既有文件。Debug 和 ASan/UBSan 两种构建分别运行 `ctest --output-on-failure`，各通过 23/23。
- 候选相对当前 μ 的通过数净增 1 次，重点题没有改善。保留原配置。单项补丁只用于实验副本，未更改生产提示、工具权限或内核。

## 43. 写入路径的两项离线试验

2026-12-14。生产基线 `db2cbc0`，使用第 42 节的计量和回归用例。见[完整过程与反例](optimization-log.md)及[固定输入对照](../benchmarks/live/check_worker.py)。只在独立副本应用 `path.patch` 或 `feedback.patch`。后者在副本中给工具适配器增加可选的静态错误文本查询，旧二进制不能混用。主工作区的 Host、内核、生产头文件和权限保持不变。

- 首先复现绝对路径触发原通用错误。原版代替参数说明候选时，五轮请求对比能检出缺少 `description`。分别编译后，排除指定的字段或错误文本，余下五轮请求结构逐项一致，最终读回新建时的内容。
- 参数说明和拒绝反馈分别跑 Debug 与 ASan/UBSan，四组均通过 23/23，含工具循环、文件修改和 Host 边界。拒绝反馈版另测无效指针跨度、超过输出上界、恰好等于上界、未注册工具和保留文件内容。
- 在 `benchmarks/live` 运行 `python3 -B -m unittest discover` 通过 59/59。仓库根运行 `bash benchmarks/live/verify.sh`，13 张历史表逐字节一致。新指标只在有逐动作观察的组中统计，历史 CSV 不改列。三组各 30 个位置的合成清单能拒绝缺组、重复或混入旧试验的记录。
- 本地在当前 Linux 容器中运行静态 worker，分别使用空环境和独立临时目录，输入只含固定写入和读取动作。容器内缺少 Docker CLI，未走嵌套 Docker、Harbor 或 GitHub Actions。单独运行 `build-pair.sh` 的构建部分，两个产物分别与独立编译的二进制逐字节一致。当前没有新增真实模型数据。

从含本节改动的仓库根可按下列方式对两个候选分别复查。编译与测试在临时副本内进行。生产目录无需反向应用候选补丁。

```sh
set -eu
for variant in path feedback; do
  src=$(mktemp -d)
  tar -cf - CMakeLists.txt adapters app examples include mukernel tests third_party benchmarks | tar -xf - -C "$src"
  (
    cd "$src"
    git apply --no-index "benchmarks/live/$variant.patch"
    for sanitize in OFF ON; do
      cmake -S . -B "build-$sanitize" -DCMAKE_BUILD_TYPE=Debug \
        -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_TOOLS=ON \
        -DMU_ENABLE_SANITIZERS="$sanitize"
      cmake --build "build-$sanitize" --parallel 5
      ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
        ctest --test-dir "build-$sanitize" --no-tests=error --output-on-failure -j3
    done
  )
  rm -rf "$src"
done
```

有 Docker 的独立干净副本可运行 `bash benchmarks/harbor/build-worker.sh` 和 `bash benchmarks/live/build-pair.sh path` 做无密钥预检。两条命令需要本地构建依赖和 Ubuntu 24.04 镜像。移除临时构建目录即可回退，生产配置不变。

## 44. 写入路径三组云端预检

2026-12-14，北京时间。两个一次性分支都只包含无密钥预检作业，未配置付费试次。生产基线为 `db2cbc0`。

- [第一次](https://github.com/husleng24/mu-harness/actions/runs/49279855599)的导出脚本把试验名 `progress` 全局替换成 `path`，误把 GitHub 的并发字段改成 `cancel-in-path`。YAML 可以解析，工作流未通过 GitHub 校验，作业数为 0。改为只替换阶段设置和构建参数，并显式校验 `cancel-in-progress: false`。两次推送之间只有工作流中的分支名和并发字段发生变化。
- [第二次](https://github.com/husleng24/mu-harness/actions/runs/49279953904/job/151619884935)使用 [05a4f0c](https://github.com/husleng24/mu-harness/commit/05a4f0c55cec612e662eecca1b8108fec8064047)。三个版本先在 Ubuntu 24.04 上通过 `python3 -B -m unittest discover` 共 59 项和清单检查。分别运行 `bash benchmarks/harbor/build-worker.sh`、`bash benchmarks/live/build-pair.sh path`，隔离构建、Docker 写入与读回检查成功。3 个二进制的 SHA-256 各不相同，当前版摘要与第 42 节同版云端构建一致。
- 执行 `STAGE=path /usr/bin/python3 -B benchmarks/live/preflight.py`。三次 Harbor 验证都使用原题 `cancel-async-tasks`，样本号 0，模型由合成响应替代。每次只运行一次 `pwd`，第二轮收到真实反馈后结束，评分均为 0。三次各有 1 次授权、1 次执行和 1 条观察。它们不占正式试次。
- 复查作业日志、题目摘要、三组请求字节序列和[GitHub 用量](https://github.com/husleng24/mu-harness/actions/runs/49279953904/usage)。作业从 19:52:45 至 19:55:06，共 141 秒，Ubuntu 计费 0 毫秒。执行 `bash benchmarks/live/verify.sh` 离线重建原有 13 张表，均逐字节一致。预检新增真实模型请求为 0。清单和试验口径见[第 16 节](../benchmarks/live/experiments.md#16-写入路径的离线对照)。

## 45. 写入路径三组真实验收

2026-12-14。单独获得 90 次试验、最多 1,800 次 HTTP 尝试的授权后，使用一次性分支 `bench/tb2-path-01` [运行对照](https://github.com/husleng24/mu-harness/actions/runs/49280690771)。相对第 44 节的预检提交，仅工作流不同。正式运行重复预检，校验 90 个位置的顺序摘要及三个程序哈希，按题最多并行三个作业。所有位置只执行一次。

- 核对 10 份工件、90 个试次、1,138 条请求计量与作业日志。逐次独立复算价格与逐组通过数，按已提交的观察复查 78 次写入。10 次写入被拒，均标记为绝对路径，另有 1 条写入提议未形成观察。见[三组结果及停止分型](../benchmarks/live/experiments.md#17-写入路径三组真实对照)。
- 在导出版本和工作区的 `benchmarks/live` 中运行 `python3 -B -m unittest discover` 各通过 59/59。用导出版本和工作区分别正序、倒序生成 `path.csv`，字节相同。缺失、重复记录都被拒绝。仓库根运行 `bash benchmarks/live/verify.sh` 成功重建 11 张成绩表和 3 张中断清单。成绩表落地后 `runner.plan('path')` 拒绝再次调度。
- 依照冻结的筛选规则，参数说明版进入待复验名单，拒绝反馈版不采纳。未向生产代码应用任一实验补丁。后续真实验证需单独授权，不转用本轮未发出的请求数。

## 46. 文件参数说明和读取分类的离线验收

2026-12-14。沿用 `db2cbc0`、现有工具校验和授权路径。[文件工具四组](../benchmarks/live/experiments.md#18-文件参数说明的四组筛选)与[进程及检索的单独离线候选](../benchmarks/live/tool_hints.py)均在临时目录编译。说明只在构建时写入副本，生产文件和适配器接口保持原样。删除副本即可回退。

1. 先加入[分类和调度用例](../benchmarks/live/test_reading.py)。旧版五个测试均未通过，缺少读取类别、报告指标和组别。再加入字段覆盖与同批读取反例，运行 `cd benchmarks/live && python3 -B -m unittest discover` 通过 66/66。运行 `bash benchmarks/live/verify.sh`，此前 14 张表均逐字节复现。
2. [工具循环](../tests/test_tool_loop.c)中，Fake 和 Codex 假传输均先请求绝对路径和过长范围。观察到两次拒绝后才能重新提出相对路径、从 0 读至多 4096 字节，只有这次进入授权。改变三次文件内容，返回值随之改变。原有越界、UTF-8、NUL 和读取失败测试同时运行。
3. 沿用第 43 节的 CMake 配置和测试命令。原版和四个临时版本在 Debug 及 ASan/UBSan 构建下各通过 23/23。对每个候选，在复制源码后、配置前从原目录运行下列命令，`src` 为独立副本，`client` 分别取 `mu-read-path`、`mu-read-range`、`mu-files`、`mu-extra`。对照不执行此步骤。

```sh
python3 -B benchmarks/live/tool_hints.py "$client" < adapters/tools/local_tools.c > "$src/adapters/tools/local_tools.c"
```

4. 本地容器使用空环境、独立临时目录和固定回答测试静态 worker。用原版代替候选，比较在缺失字段说明处失败。实际四组五轮请求依次核对参数类别、8 次拒绝、6 次授权执行和读回值。单独测试 `mu-extra`，同时启用两个检索工具，四轮每次增加 579 字节，覆盖相对工作目录、按名称查找、字面串搜索和无效参数。未用合成输入推断模型成功率。

## 47. 文件工具四组云端验收

2026-12-14。单独获得 120 个试次、最多 2,400 次请求的授权。之前各轮的清单保持关闭。[详细结果与逐题反例](../benchmarks/live/experiments.md#19-文件工具四组真实结果)和[优化过程](optimization-log.md)分别保留核账数据及复盘材料。

- 在 [bccec66](https://github.com/husleng24/mu-harness/commit/bccec66f1ea55ee41a6996c8811a91d37c678378) 的一次性分支运行[无密钥预检](https://github.com/husleng24/mu-harness/actions/runs/49296562684)。运行 `bash benchmarks/harbor/build-worker.sh`、`bash benchmarks/live/build-pair.sh reading` 和 `bash benchmarks/live/build-pair.sh extra`，真实容器内各轮请求字节数与本地相同。执行 `STAGE=reading /usr/bin/python3 -B benchmarks/live/preflight.py`，四组在异步取消题上各只运行一次 `pwd`，四次外部评分均为 0。预检消耗模型请求为 0。
- [正式运行](https://github.com/husleng24/mu-harness/actions/runs/49297257654)在 `bench/tb2-reading-01` 的 `07e43e5` 上完成。相对预检仅工作流不同，移除独立的 `extra` 检查，重复四组预检后按清单运行。11 个作业中四个程序的 SHA-256 都与预检一致。逐项复核 10 份压缩工件摘要、任务摘要、执行顺序、日志、120 个评分、1,567 条计量、147 个读取观察及 107 个写入观察。未发生额外试次。
- 在空目录中运行 `python3 -B /path/to/benchmarks/live/report.py --study reading 49297257654.jsonl`，输入取自[归档](../benchmarks/live/evidence/49297257654.jsonl.gz)解压后的 JSONL。用实验提交和工作区分别按正序、倒序重建成绩表，逐字节一致，重复或缺失样本被拒绝。运行 `bash benchmarks/live/verify.sh` 复现 12 张成绩表和 3 张中断清单。已有 `reading.csv` 时 `runner.plan('reading')` 拒绝重新调度。
- 仅文件组合达到本轮筛选门槛。保留原生产默认值。独立新题、真实 Codex 与非编码回归另行验收，不转用未发出的请求额度。

## 48. 独立复验的离线和云端预检

先按[优化计划第 14 节](optimization-plan.md#14-在十道独立任务上复验两项候选)冻结对照。以 `db2cbc0` 的同一份工具源码构建三份 μ。写入路径版由 `tool_hints.py` 生成，文件与独立应用 `path.patch` 后完全相同。文件组合版沿用上一轮六项说明。未增加产品依赖、工具或配置。

| 检查 | 结果 |
| --- | --- |
| 本地 Codex、DeepSeek、工具组合 | 三个版本各用 Debug 和开启 ASan/UBSan 的 Debug 构建，六次 CTest 均 23/23。三份静态 worker 接收相同的五轮合成回复，移除预期说明后请求相同 |
| 畸形参数 | 三份 worker 各输入 8 类无效 JSON 或非对象，24 次皆以 `arguments` 停止，未执行动作。新增的脱敏字段只记第一个可见的解析问题及其在批次中的位置，不改变原始参数、授权或模型结果 |
| 官方 CLI 本地模拟 | 临时空目录和专用配置，固定合成回复。分别验证命令输出回传、原生补丁落盘、截断时停止、20 次请求后本地拒绝第 21 次。未调用真实模型 |
| 评分器校验 | [49451491892](https://github.com/husleng24/mu-harness/actions/runs/49451491892) 的空操作 0/10、官方解法 10/10。两组归档均核对 SHA-256 和逐题校验值，未替换题目 |
| 首次五组预检 | [49453712459](https://github.com/husleng24/mu-harness/actions/runs/49453712459) 中五组各执行一次 `pwd` 再根据返回值完成。每组两轮，第二轮均有工具结果和一条推理回传记录。未改工作区的五份试次都由独立评分器判 0。未用推理密钥 |

复核入口在 `benchmarks/live` 运行 `python3 -B -m unittest discover`，当前 73 项。仓库根目录运行 `bash benchmarks/live/verify.sh` 可离线还原历史表格。带 Docker 的托管机先运行 `bash benchmarks/harbor/build-worker.sh`、`bash benchmarks/live/build-pair.sh parity` 和 `bash benchmarks/live/build-clients.sh`。预检需要与工作流相同的任务检出和 Harbor 版本。命令行客户端只复制进断网、无共享挂载的任务容器。密钥只由独立计量进程在正式步骤读取。

官方 Codex CLI 走 DeepSeek 原生 Responses。仅从[供应方配置](https://api-docs.deepseek.com/quick_start/agent_integrations/codex/)读取并校验模型清单，不执行安装脚本。预设的自定义 `exec` 超出[协议支持范围](https://api-docs.deepseek.com/zh-cn/guides/responses_api/)，因此选择直接工具模式，保留 `exec_command`、`write_stdin` 和自定义 `apply_patch`。不使用联网搜索、图片输入、用户交互或子代理。桥接器将已计量的完整返回包装为客户端需要的事件，保留原生调用标识和结果。Pi 走 Chat，仍使用 `read/write/edit/bash`。外部 CLI 无法提供 μ 的授权和提交计数，报告保留空值。

首次预检发现 Pi 与前一日的 npm 锁文件摘要不同。保持 Pi 1.10.0 和 Node 24.24.0 版本，固定 Node 镜像摘要，并将 [npm 依赖发布时间](https://docs.npmjs.com/cli/v11/commands/npm-install/#before)限定到 2026-12-15 03:00 UTC。[第二次无密钥预检](https://github.com/husleng24/mu-harness/actions/runs/49454414052)同样通过。两次预检核对的三份 worker、Node、运行库、桥接器、Pi 锁文件、Codex 可执行程序和模型清单九项摘要均一致。正式任务在读取模型密钥前核对同一组摘要。首轮加入计量上限，合成回复不计入真实试次。

本地对照还执行了 [Linux 验收矩阵](../.github/workflows/linux.yml)的六种配置，候选分别运行全功能 Release 与 ASan/UBSan。启用七个模型适配器、TUI 和 Store 的八个构建各 54/54，关闭 Store 为 41/41，关闭 TUI 为 33/33。加上前述六个面向工具的构建，共 644 次 CTest，通过次数含跨构建重复。真实模型计费与这些测试无关。

通过 `benchmarks/memory.py` 比较三份 Release 与 `6ba1253` 的固定库存问答。每种策略和存储组合重复 20 轮，每轮仅 5 道不同问题。三个版本的答案、引用、工具计数与上下文记录相同。Keep、Summary、Adaptive 均答对可答问题 4/4，Window 仍为 1/4，所有组合均正确拒答 1/1。此检查只覆盖离线非编码回归，不能证明真实模型的跨领域泛化。

## 49. 单批调用提示的独立离线验收

[离线补丁](../benchmarks/live/batch.patch)仅在临时的 `RUN_POLICY` 增加一行。复核命令为先执行 `bash benchmarks/harbor/build-worker.sh`，再执行 `bash benchmarks/live/build-pair.sh batch`。后者在安装 Docker 的机器上运行隔离的配对检查。单批上限由原 Chat 适配器校验，提示必须与实测边界一致。

本机无 Docker 命令。使用同一构建脚本的编译段，在当前容器内以空环境和独立临时目录直接运行两份静态程序。先将两侧都指向原版，缺少说明的断言按预期失败。应用补丁后，单次 8 项正常执行，单次 9 项两侧均停止于 `action_limit` 且 0 项执行。写入后分四批读取 25 个字符，结果完整一致。另用根据回传内容继续请求的模拟决策器验证 1、8、9、10、11、16、18、20、23、24、25 项，最大一组用 5 次模型决策和 30 步。忽略提示的超限提议不会被宿主拆分。该副本用普通 Debug 和 ASan/UBSan 各通过 23/23 项 CTest，独立于第 48 节的 644 次。未运行该候选的真实模型对照，未改变默认行为。

补齐实测期间，沿用这两份程序，另用模拟决策器将若干独立文件按次序拼成一个文件，再读回复核。决策器只从工具反馈构造答案，外部逐字节核对。每轮只读一份时，17 份能在 20 轮内完成，18 份时已读回却没有下一轮把结果传给模型，19 份时最后一次只够写入，20 份时连写入都没有发生。25 份按 8、8、8、1 分批时，7 轮、34 步即完成并核实。改变输入会改变结果，删掉一份时未写入，写后改变输出时读回发现不符。两版各 14 个本地用例，结果一致。分批由模拟决策器选择，不能据此推算提示带来的真实分数收益。

## 50. 五组真实验收与中断核对

[解释器任务](https://github.com/husleng24/mu-harness/actions/runs/49455086940/job/152241317232)已有完整的五条首轮评分，Pi 的停因未被首次验收器识别。先用固定版本的真实客户端和本地合成回复[复现不同结束方式](../benchmarks/live/experiments.md#解释器任务为何停在首轮)，再修改实验统计。保留原始退出、得分与费用。测试覆盖 0 分和 1 分、继续调用、计数错配、未触顶、请求失败、清理失败和缺失评分。历史研究的判断条件不变。

补齐沿用已有清单机制。核对每项作业的启动日志、结束行、上传包摘要和逐次记录。按原有题序、样本号和客户端比对首批执行前缀。只允许 `not_started` 且尝试数为空的位置进入下一批。若已触发模型、只得到部分结果或状态不明，停止安排，剩余额度不能换作重试。以合成首批与补齐记录验证缺行、重复和替换都会被拒。新作业使用同一份任务、worker、客户端和依赖摘要，再次通过无密钥预检后才可调用模型。

另用两份预检锁定的官方 CLI 文件集做本地合成回复回放。Codex 的 `exec_command` 读回工作目录，`apply_patch` 成功创建指定测试文件，`write_stdin` 向上一轮启动的进程发送内容并读回输出。单次未完整响应停在 `model`，连续工具提议在 20 次调度和 19 条回传观察后停在 `budget`。Pi 的合成结束与部分提议测试见上文。两个外部程序只在临时目录中使用模拟传输。

[首批清单和计费核对](../benchmarks/live/experiments.md#21-五组复验首批清单)包含 100 个有效评分、3 个 HTTP 402 中断及 47 个未启动位置。清单 SHA-256 为 `88025352cc7b550e75fcb5c7aeb586468fc752f123c0ff0b3ac686382ee47c0f`。先复现原实现读取含中断的冻结清单时误用调度限制，再将限制移到调度入口。读取允许审计，原授权下启动仍会被阻止。全量报告拒绝 50 项缺失，未生成不平衡的正式成绩表。

在 `benchmarks/live` 运行 `python3 -B -m unittest discover` 通过 76 项，运行 `node --check client.mjs` 通过。根目录执行 `bash benchmarks/live/verify.sh`，重建原 12 张成绩表和 4 张清单，逐字节相同。此次仅修改实验装配、验证和记录，保留当前产品默认值。回退实验数据时须保留已启动位置的审计记录，切勿重新触发旧工作流。

## 51. 仅修改进程参数说明的离线验收

假设与适用范围见[优化计划第 16 节](optimization-plan.md#16-进程参数的离线验证)。复用 `tool_hints.py` 和 `bash benchmarks/live/build-pair.sh extra`，从同一原版分别构建原有的检索说明探针和只改 `argv` 的副本。后者走四工具装配。无需新模式、新产品参数或运行时分支。移除实验描述即可回到原始声明。

本机使用与第 49 节相同的脚本编译段和临时目录直接调用。先验证未定义候选、用原版冒充候选时测试分别因缺少变体和字段说明失败。随后用 `printf` 回传一个含双引号、反斜杠和换行的参数，两份程序的真实输出按原转义规则相同。移除唯一说明后两轮请求一致，最终计数相同。含说明的上游请求从 4,159、4,873 字节增至 4,255、4,969 字节。去掉逗号、引号前的转义、反斜杠转义、将换行写成原始控制字符，四例在两份程序中均为 `arguments`，执行和观察为零。普通 Debug 和 ASan/UBSan 均通过 23/23 项 CTest。与第 49 节一样，这只能证明字段差异和执行语义。未对该候选调用真实模型。

## 52. 直接比较文件结果的离线验收

[对照假设](optimization-plan.md#17-直接检验任务结果的离线验证)仅在 `bash benchmarks/live/build-pair.sh extra` 下为原四工具生成一个实验副本。先运行 `python3 -B -m unittest test_reading.Reading.test_only_intended_field_descriptions_change`，确认候选未定义时失败。再把原版当作候选，实际请求缺少字段说明时也会失败。修正后复用第 49 节的本机编译与临时工作区方式。对照、语法说明版和检索说明版的二进制均与各自此前构建逐字节相同。

给两个独立文件写入相同的 2,048 字节前缀，最后 1 字节分相同与不同两种情况。每次 `cat` 均返回 0，输出都被截断，保留的字节完全相同。`cmp` 在相同时无输出且返回 0，有差异时输出简短位置并返回 1。两份真实程序分别经过同一 Chat 传输和工具调用流程。移除唯一参数说明后，两种输入的各三轮请求以及最终计数在两版间完全相同。增加的说明每轮多 110 个请求字节。普通 Debug、ASan/UBSan 各通过 23/23 项 CTest。

另在临时目录按实际返回逐轮决定下一步。两版各跑五例。文件相同不重写，两种不同的末字节由读取观察决定修复内容，修复后用原命令再查。参考文件缺失不写入，写后被改动时再查不符，报告差异且不自动重写。十次最终报告均与外部文件核对结果一致。

命令由模拟决策器选择，未测真实模型是否会选对检查。只需移除实验配置和该副本的配对检查即可回退，不涉及生产代码、历史格式或任何已授权的调度。

## 53. 五组补齐、评分和封存

2026-12-15，按[单独确认的范围](optimization-plan.md#首批后单独授权的补齐范围)在一次性分支完成[补齐作业](https://github.com/husleng24/mu-harness/actions/runs/49476191060)。先用回归用例复现原调度拒绝三次已授权中断，再限制为原清单摘要内从未启动且无请求的记录、三次已有 HTTP 402 的中断。清单状态、补齐顺序和三项身份逐项核对。补齐的 50 项按顺序计算 SHA-256 为 `2e4e95192819452b1af902d26c11454fa76e7c1591f6835f1e41e6e32e8d33c8`。没有放开其他失败的重试。

- 云端先执行 77 项无密钥测试，并用五份真实程序与模拟回复核对工具反馈。九项构建摘要与首批一致，再启动五个分片。每次启动对应一条计量记录，核对两批共 16 份上传包、作业日志、任务摘要与原始停因。3 个中断位置与获准重做的位置完全相同，其他 147 个位置各启动一次。累计 2,269 次尝试，重做 49 次计入该总数。
- [真实结果与时长](../benchmarks/live/experiments.md#22-五组独立复验结果)按 150 个唯一位置计分。保留 3 条中断的费用与首批状态。缺少试次、重复记录、来源不明的重做及覆盖已有评分均不能产生正式表。单独校验每位参评者的 10 题、每题 3 次及 20 次上限。
- 本机在 `benchmarks/live` 运行 `python3 -B -m unittest discover` 通过 77 项，`node --check client.mjs` 通过。对 `build-pair.sh`、`build-clients.sh`、`verify.sh` 分别运行 `bash -n` 通过。根目录执行 `bash benchmarks/live/verify.sh`，从压缩的脱敏事件重建 13 张正式成绩表和 4 张清单，逐字节相同。[最终表](../benchmarks/live/parity.csv) SHA-256 为 `30671b15f15a9d3273b7eec76635cc48b1ca092feb2d9c3bd7bab6ac083fed05`。另用合成补齐记录检查缺失、重复和错误来源的拒绝路径，用真实数据核对逐组费用和逐题差异。

有最终表时，调度入口拒绝再次启动。复核只需运行离线命令，回退时保留已用额度与原始证据，不重新触发旧作业。两项参数候选都未通过新题复验。生产工具、授权、Host、内核、CLI 默认值和常驻工作流保持原样。官方 Codex CLI 这组使用 DeepSeek，不能替代 μ 自身 Codex 适配器的真实回归。本轮未为该适配器及非编码任务调用额外付费模型。

## 54. 压缩器单题验收

2026-12-15，按[单题计划](optimization-plan.md#18-压缩器单题对照)只登记 `compressor`。原调度不认识这项实验，原测试也明确排除了 `mu-check`。先复现三项失败，再检查该候选只进入本题，`mu-argv` 和 `mu-extra` 仍限离线。两版沿用原工具、授权、执行和预算。单题表要求六个不同的预定位置，拒绝缺项、重复、校验和变化及额外批次。即使模拟结果为 0/3 对 3/3，也不输出跨题筛选建议。

- 在 `benchmarks/live` 运行 `python3 -B -m unittest test_compressor test_reading.Reading.test_only_intended_field_descriptions_change test_runner.TestMeter.test_timeout_and_transport_do_not_retry_or_record_exceptions test_runner.TestMeter.test_unmetered_or_over_limit_response_pauses_measured_shard`。五项通过。另用合成传输逐个验证两版第 21 个请求均未到达发送端。
- 临时导出 `db2cbc0` 和评测脚本，用 `bash benchmarks/harbor/build-worker.sh` 和 `build-pair.sh compressor` 的编译部分重建两版。两份二进制分别与第 52 节本机版本逐字节一致。本机无 Docker，在临时目录用真实 Chat worker、模拟响应重放第 52 节的比较用例。删除唯一说明后，交互报文、动作反馈及终态一致。
- 本地另用本题的原始解压器和 4,868 字节原文构造四个对照。用 pytest 8.4.1 与 pytest-json-ctrf 0.3.5 运行原评分脚本，只将 `/app/` 改指临时目录。文件缺失时三项全失败，末字节不同只错内容，正确但 2,501 字节只错大小，正确且 2,500 字节全过。两版各自从真实进程结果作出三项判定，八次均与评分相符。文件存在的三个样本直接打印解压内容都只看到相同前缀。模拟决策器选用的检查命令、本地样例及其构造方法均未进入云端试次。
- [一次性工作流](https://github.com/husleng24/mu-harness/actions/runs/49513801962)通过 actionlint 1.7.12。云端执行相同五项测试、`bash benchmarks/harbor/build-worker.sh`、`bash benchmarks/live/build-pair.sh compressor` 和 `STAGE=compressor /usr/bin/python3 -B benchmarks/live/preflight.py`。两版在新容器里仅查工作目录，评分器均给出预期的三项失败。预检前后核对程序摘要，当前 μ 与第 53 节云端程序相同。清单 SHA-256 为 `58ab5c03dbf7b262f2130e6799dbc875cddc192d615e7bc44692f80ece6ae4cd`。
- [实测记录](../benchmarks/live/experiments.md#23-压缩器单题对照)给出 6/6 个完整评分，共 63 次请求。核对作业启动顺序、日志、上传包摘要及逐次用量，六组分项结果均与总分一致。提取器在一次性工作流中，只读取官方 CTRF 报告中的三个指定状态。离线校验还检查重复、缺失和分项与评分矛盾的样本。
- 完成后再次运行上述五项测试、`bash -n benchmarks/live/build-pair.sh`、`bash -n benchmarks/live/verify.sh` 和 `bash benchmarks/live/verify.sh`。离线从已有数据重建 14 张成绩表和 4 张中断清单，均逐字节一致。单题表 SHA-256 为 `d4a72cb1f8f1b1499e306624456428e58f20ab00c3e067844799988731092531`。表已封存，真实调度拒绝再次启动。保留证据和单题配置即可复核，生产构建始终未启用候选。没有复跑其他题或更改常驻工作流。

## 55. 采用进程检查说明

2026-12-15，维护者在[压缩器单题对照](../benchmarks/live/experiments.md#23-压缩器单题对照)后决定采用 `mu-check` 的通用说明。正式版本只改 [run_process.argv](../adapters/tools/local_tools.c) 的 `description`。每次声明该工具时，原实测 Chat 请求增加 110 字节。其他工具、参数约束、授权、执行器、输出截断和资源上限不变。单题结果不证明跨任务收益。

- 在 [模型协议测试](../tests/test_models.c)中直接核对序列化的参数说明。先在旧声明上观察到缺少该字段，再用实测声明通过。使用 `bash benchmarks/harbor/build-worker.sh` 构建的本地程序与第 54 节候选逐字节一致。
- 旧脚本在已带说明的字段上重复添加时按预期拒绝，命令与截断上限两个旧补丁也无法直接应用。现在仅在配对构建的临时副本中移除精确匹配的说明，恢复原对照后再应用各个旧变量。缺失、文字不符和重复添加仍报错。重建的原版和提示版分别与归档实验的本机程序逐字节一致。
- 本机按 [Linux 工作流](../.github/workflows/linux.yml)的七服务、Store、TUI 组合执行 `cmake --build` 和 `ctest --no-tests=error --output-on-failure`。GCC Debug、Release、ASan 与 UBSan 组合各 54/54，默认构建 4/4，仅内核 1/1，仅工具 14/14，仅 TUI 29/29。打开了泄漏检查。
- 在 `benchmarks/live` 执行 `python3 -B -m unittest discover` 通过 79 项，`bash verify.sh` 离线重建的 14 张成绩表及 4 张清单完全一致。`node --check client.mjs` 和三个构建及核验脚本的 `bash -n` 通过。本机无 Docker，在临时目录运行真实 worker 并用模拟响应回放 `compressor`、`extra`、`command` 和 `capture` 的检查。没有新增真实模型请求。

回退时撤销本次采用说明及其配对构建适配，保留第 54 节及之前的原始证据与封存状态。无需迁移会话或修改用户配置。

## 56. 2026-12-15 CLI 升级

从 `db2cbc0` 在独立工作树实施[升级设计](update-design.md)。内核、Host、模型协议和工具授权入口保持原有职责。用户入口见[版本与升级](cli.md#版本与升级)，回归命令和发行构建参数见[构建说明](build.md#双平台升级构建)。

| 阶段 | 已获得的证据 | 尚待验证 |
| --- | --- | --- |
| U0 版本和发行身份 | 普通 CLI 可以移动安装前缀，显示来源并离线拒绝自更新。七服务、Store、TUI 组合可单独编入发行公钥。测试覆盖版本排序、错误签名、重复字段、无效编码与错包。 | 正式公钥独立核验与签名责任人 |
| U1 发现 | [PTY 用例](../tests/update_cli.py)让响应挂起，验证首帧后可输入，草稿保留，清空后当次可见。缓存命中、失败、限流、时间回拨、并发与退出均有离线断言。 | 真实 DNS、TLS、网络背压和发布服务的延迟 |
| U2 替换 | 临时 HOME 中从 0.1.0 升级到 0.2.0。确认期间发布信息再变，仍只安装已确认的文件。重启核验版本，旧会话可继续，原配置、凭证、测试数据和项目内容保持一致。[安装测试](../tests/test_update_install.c)覆盖锁、文件身份、限写、取消、预检失败、替换结果不明和切换后的失败。 | 实机文件系统断电恢复与跨架构运行 |
| U3 两个 CLI | macOS arm64 使用 Apple Clang。Debian 12 arm64 虚拟机使用 GCC。另以临时公钥走发行构建，Linux x86_64 在 QEMU 用户态、macOS universal2 在原生 arm64 和 Rosetta 下运行 `--version`、`--help`，核对了版本、目标和七服务列表。 | Linux x86_64 和 Intel Mac 真机的安装升级、最低系统和干净运行环境 |
| U4 签发与匹配 | 两个测试文件用[签发脚本](../scripts/sign-update.py)生成同一份清单。客户端验签后分别匹配目标，独立 SHA-256 与清单一致。macOS 编译了正式验签分支并验证了非目标团队拒绝路径。 | 正式 Developer ID、Apple 公证与 GitHub Release 整体演练 |

在七服务、Store、TUI 组合下执行 `cmake --build` 和 `ctest --output-on-failure`。macOS arm64 的普通、Release、ASan/UBSan 三组各通过 36/36。默认、仅内核、仅 TUI、仅认证、仅 DeepSeek、仅 Store 分别通过 4/4、1/1、15/15、3/3、13/13、15/15。Debian 12 arm64 的普通和 ASan/UBSan 两组各通过 58/58。缺少服务、无效公钥、公开测试公钥、Mac 单架构、缺少团队标识和 Linux ARM 发行配置均被拒绝。

测试 CLI 使用隔离传输和测试身份。macOS 离线替换允许本机单架构文件，Linux arm64 离线替换允许本机 ELF。两种例外仅存在于测试目标。Darwin 和 Linux 的测试项因平台接口和故障注入机制而异。首次 Linux 并发回归曾有一项 `tui_steer` 在模拟凭证过期时失败，单独复测及后续完整串行回归通过，未放宽断言。正式渠道尚未启用，未上传产物，未使用模型账号。

## 57. 2026-12-15　TUI 手动附图

从 `db2cbc0` 建立独立 worktree `mu-tui-images`，分支 `feat/tui-image-paste`。目标是把用户选中的一张截图和问题送到同一条原生 USER。验收以收端解出的图片、对应回合及后续请求为准。详见[操作说明](workbench.md#给问题附一张-png)、[TUI 边界](tui.md#26-手动附加一张-png)和[原生协议](providers.md#会话图片输入)。

### 实施与回顾

1. **请求与历史。** 初始 54 项离线测试通过。新增断言在旧投影复现请求缺图。四种协议现已检查首轮图文内容、工具反馈、回合内指令、下一轮追问、丢弃和无图请求。每种协议另用带 PNG 签名的填充数据压测编码器，连续四次输入 2 MiB 后仍可文字追问，第五张在传输前被拒绝。填充用例只验证容量，内容校验由 TUI 独立覆盖。测试服务曾复用 Codex 响应项 ID，修正测试服务并保留了原生去重检查。
2. **草稿与运行。** 复用工作区快照、worker、Host 会话和模型提交路径。内核和工具集合未改，Host 新增一次性借用，二进制由应用与模型适配器各自管理。`tui_images` 驱动真实 PTY，检查损坏／截断／动画、尺寸与文件边界、普通粘贴、审批、移除、过期响应、取回文字、会话上限及终端恢复。复查发现不支持图片的型号若紧跟 Enter 可能提交纯文字。`tui_models` 在旧二进制复现启动凭证检查，修正后所有取图尝试都先保护原稿，原文仍可编辑。
3. **像素验证。** `tui_image_wire` 使用现有离线登录和 HTTP 测试替身。三个独立会话提交相同的 `ASK_PIXEL`，前两个模拟分块终端回复，最后一个不附图。接收端解出 Codex 请求的 Data URL 和 RGBA 值，再决定回答。依次得到 `PIXEL_RED`、`PIXEL_GREEN`、`NO_IMAGE`。没有使用模型密钥。
4. **真实桌面输入。** 在仅开放回环的 Debian 12.15 arm64 虚拟机中，以 Xvfb + xclip 0.13、无显示器的 sway 1.7 + wl-clipboard 2.1 分别验证小图、仓库截图、纯文本、恰好 2 MiB 和多 1 字节。两种桌面均只接收限额内 PNG。挂起 X11 剪贴板持有者后，按 Esc、等待 3 秒超时和直接退出均已验证读取进程回收。另用 Linux kitty 0.51.1 经回环 SSH 驱动 mu，68 字节测试图和 177074 字节多块截图均到达离线 demo，拒绝读取权限时无图。只对独立测试终端配置读权限，不触碰用户桌面剪贴板。

### 回归与未验项

Linux 使用 CMake Debug、Ninja 和 `ctest --test-dir <build> --output-on-failure --no-tests=error -j2`。七服务 + Store + TUI 构建在 GCC 12.2 和 Clang 14.0.6 下各通过 56/56。Clang 启用 `MU_ENABLE_SANITIZERS=ON`、`ASAN_OPTIONS=detect_leaks=1:halt_on_error=1` 和 `UBSAN_OPTIONS=halt_on_error=1`。另以 GCC 验证纯 TUI 构建 30/30，TUI 加独立认证构建的 `tui_login` 和 `tui_images` 通过 2/2。macOS 默认内核及 Host 构建启用 `MU_ENABLE_SANITIZERS=ON`，4/4 通过。以上结果来自合入双平台工作台之前的分支。

### 2026-12-16　DeepSeek Flash 三组对照

**三组均通过。** [GitHub Actions 49583355726](https://github.com/husleng24/mu-harness/actions/runs/49583355726) 在一次性分支 `bench/vision-three-db2cbc0-01` 上运行[验证提交 aaef137](https://github.com/husleng24/mu-harness/commit/aaef13778f296c3aeada3198db75b64182ae8277)。服务端报告模型为 `deepseek-flash`。三组均收到 HTTP 200，TUI 显示对应回答、`COMPLETED` 和 `HTTP 1/1`。实际发出 3 次模型请求，已用完本次独立授权，无重试。此前容器评测的恢复清单和额度不变。

每组使用独立的 Linux TUI 进程、Xvfb 显示器、空工作区和 HOME，指定 `--provider deepseek --model deepseek-flash --requests 1 --steps 1`。关闭写入和命令执行，保留只读工具定义。A、B 分别通过 xclip 和 Ctrl+V 粘贴 504 × 392 的 xterm 数字截图，C 直接输入问题。三组都问「只返回图片中的四位数字。如果没有收到图片，回答“无图”。不要调用工具。」数字只出现在图片像素里。

| 组别 | 输入 | 请求内 PNG 字节 | 请求正文字节 | 本地 OCR | 模型回答及 TUI 显示 | 输入 / 输出 token |
| --- | --- | ---: | ---: | --- | --- | ---: |
| A | 截图 7382 | 10,092 | 15,359 | 7382 | 7382 | 784 / 24 |
| B | 截图 5916 | 9,439 | 14,490 | 5916 | 5916 | 784 / 12 |
| C | 无附件 | 0 | 1,792 | 无图 | 无图 | 584 / 46 |

**如何核对。** 验证构建在 DeepSeek 传输入口观察请求与响应。先无密钥预检，解码 Data URL 并逐像素比对原截图。除图片和长度外，指令、问题、工具及参数一致，均无工作区规则。三份请求正文的 SHA-256 与本地预检逐一相同。真实调用前再逐字节比较正文，匹配后经原有 HTTPS 传输发送。日志仅报告摘要、状态、受限的回答值和用量。单独测试了正文多一个空格和重复启动，均在发送前被拒绝。验证脚本和观察代码只用于临时构建。

**独立离线复核。** Debian 12.15 arm64 的隔离副本只开放回环，将测试地址和信任证书指向本机 HTTPS 服务。Tesseract 5.3.0 从收到的 PNG 读取数字，再将结果送回 TUI。三个请求与各自预检正文逐字节相同。GCC Debug 下 TUI + DeepSeek 配置的 CTest 通过 36/36，Actions 的四项相关测试也全部通过。

服务端合计报告 2,152 个输入 token、82 个输出 token。两次带图请求各比纯文字多 200 个输入 token，差值包含图文封装。这次验证覆盖两张合成图和无图对照，无法据此推断其他尺寸的计费、一般识图准确率或其他服务的线上行为。macOS 版 kitty 和复用器透传仍未验。

### 与双平台工作台集成

在 `a1d2a60` 上整合时保留 CLI 升级检查和两端的文件身份校验。Linux 桌面助手单独编译。macOS 支持工作区 PNG 和直接 kitty 的 OSC 5522，使用系统 `getentropy` 生成请求 ID。首次 macOS 回归发现系统在打开前就拒绝符号链接，导致只显示通用检查失败。修正诊断后，原有的单链接普通文件断言通过。

macOS arm64 的七服务、Store、TUI 组合在 Debug、Release 和 ASan/UBSan 下各通过 37/37，单独启用 TUI 通过 16/16。使用 `ctest --test-dir <build> --no-tests=error --output-on-failure -j2`。其中 `tui_images` 使用真实 PTY 和模拟的 kitty 回复，未读取本机剪贴板。上面的真实模型对照在变基前执行，集成时未再次调用模型。

## 58. 精简适配层与本地执行路径

2026-12-15，以 `174e3f6` 为基线，生产代码截至 `edd39ef`，测试夹具截至 `b4224ce`。本轮减少重复工作，保留内核、公开头文件、模型可见工具说明、授权和预算。分项测量见[优化记录](optimization-log.md)末尾的粘贴与文件编辑实验。

- **终端。** `faf7fb8` 让尚未插入编辑器的粘贴字符跳过排版，`dfd2893` 沿用已接收的终态快照。新任务启动即重新取快照。用链接器计数和真实伪终端覆盖分段粘贴、任务完成、缩放、拒绝嵌套粘贴、显式回车及下一轮。两个计数断言在对应的旧实现上分别失败。`ad3a80f` 统一交接和转向测试中的发送与等待。
- **模型与入口。** `ef4d339` 让四套协议共用私有的 ID 校验、JSON 字段操作和有界输出拷贝。原生历史、可选 ID、拒绝和工具关联仍按协议解释。测试覆盖 127 与 128 字节、空串、空格、DEL、非 ASCII 及文字和动作合计恰好写满与多一个字节。`976a81e` 集中 HTTP 默认值与四个 Chat 服务的共同装配，保留各自的凭据、端点、传输类型和推理参数。`0327a2b` 复用运行选项说明，解析失败仍写入标准错误并返回 2，存储选项随构建显示。
- **文件编辑。** `bac8bcf` 与 `edd39ef` 保留短串直接查找，重复长前缀才建立 KMP 表。无额外堆分配。穷举 31,682 组短串，与原版逐项一致。另用 1,870 组含 UTF-8、周期串和重叠出现的输入对照独立的查找与替换结果，729 组唯一命中、225 组未命中、916 组多次命中，均核对文件内容。取消探针在搜索前、起点、建表回退、扫描回退及后段各触发 25 次，均保留原文件且未留下临时文件。扫描回退处从提出取消到下次检查，繁忙时最大 4.93 ms，较低负载下复测最大 0.19 ms，均为本次采样值。
- **归档与进程。** `18947ca` 用已有的 512 KiB 暂存区按每批最多 8 条读归档。核对与未归档时输出相同、缺失记录报错、回调拒绝即停。`98da08d` 在三条管道都已关闭时只提前复查一次子进程状态。测试保证仍在运行的程序恢复正常等待，保留退出、超时、取消和回收断言。
- **评测脚本。** `95d63e6` 只为 pilot 和 cohort 保留独立编译。配对阶段由原有脚本负责构建，共用试次准备，分开断言各实验的预期。在本机分别保留和去掉前置编译，memory 和 compressor 各自的最终对照与候选 SHA-256 均一致。恢复历史对照后九个补丁均通过 `git apply --check`。用本地 worker 和模拟响应核对 path、reading、parity、progress 共 13 行，新旧检查脚本逐行一致。另验证 memory 和 compressor。未运行 Docker 隔离流程、GitHub Actions 或付费模型。

### 离线验收与复查

按 [Linux 工作流](../.github/workflows/linux.yml)用 GCC 11、Clang 14 执行 `cmake -S . -B`、`cmake --build` 和 `ctest --test-dir`，启用 `--no-tests=error --output-on-failure`。GCC Debug、Release、ASan 与 UBSan 组合（含泄漏检查）、Clang Debug 各 54/54，关闭 Store 为 41/41，关闭 TUI 为 33/33。额外运行 Clang Release 为 54/54，默认 4/4、仅内核 1/1、工具 14/14、Store 16/16、演示 TUI 29/29。七个单服务构建各运行适用的协议、投影、HTTP、CLI、进程、编辑及记忆用例，共 55/55。

复跑时发现 Shell 取消用例偶发回收断言失败。测试进程作为子收割器，在 Shell 尚未回收创建标记的 `touch` 时取消，会接管该子进程。原版和新版各 100 次自然调度均观察到 3 次。改用 Shell 内建命令发布标记后各为 0 次，原回收断言保留，单独连续通过 12 次。共享主机并行验收还出现过文件发现、工具循环、SQLite 和记忆评测超时，保留原时限，分开复跑。

在 `benchmarks/live` 运行 `python3 -B -m unittest discover` 通过 79 项，`bash verify.sh` 重建的 14 张成绩表和 4 张中断清单逐字节一致。`node --check client.mjs` 和四个构建与核验脚本的 `bash -n` 通过。按工作流用 `benchmarks/memory.py` 与固定对照 `6ba1253` 进行 800 对会话，逐对核对结果、引用、工具次数和记录数。五道题中，keep、summary 和 adaptive 在两版均正确回答 4/4，window 均为 1/4，所有策略均正确拒答 1/1。重复会话只检验稳定性。

各项可按提交独立回退。文件搜索的两个提交应按逆序一起撤销。工作流和配对脚本一起回退即可恢复前置构建。无需迁移会话、改动模型配置或重跑历史付费试次。

## 59. 2026-12-16 工作台会话管理

从 `a1d2a60` 在独立工作树实施 S1 至 S3。完成标准是退出后能在同一工作区选择历史并根据先前的真实观察继续任务。查看、切换、过期、核对和异常重开产生的历史工具重放数必须为零。命令、保留和错误语义见[会话管理](session-management.md)，职责边界见[设计第 9.8 节](design.md#98-memory-扩展边界)。

| 阶段 | 实现与验收 |
| --- | --- |
| S1 多轮日志 | [Host 测试](../tests/test_host.c)和[真实 SQLite 测试](../tests/test_history.c)覆盖重复请求号、STEERING、九类错配、并发旧写者、集合身份与旧库独立性。八个进程中断点前后用外部计数核对执行次数。SQLite VFS 注入短写、空间不足和同步失败，Linux 另测关闭失败。 |
| S2 工作区管理 | [终端测试](../tests/tui_history.py)覆盖两步授权、无授权不建库、私有路径、跨页选择、过期、删除、两个终端切换保存策略和修订竞争。未决影响期间能读，写入在新审批之前被拒绝，用户 Shell 的两个入口都被阻止。 |
| S3 公开历史接续 | [范围测试](../tests/test_resume.c)核对 98,304 字节和超出一字节的边界、原目标、完整回合选择、三动作中断与磁盘容量。[四种原生协议](../tests/test_models.c)通过本地假传输验证新 USER、当前根规则、无旧私有字段、无原生工具重放。PTY 连续两次重启，缩小证据范围会改变演示模型的答案。Linux 另用假传输核对额度耗尽、显式切换与累计用量。 |

按[完整组合构建](build.md#双平台升级构建)配置七个服务、TUI 和 Store，执行 `cmake --build` 与 `ctest --output-on-failure`。ASan/UBSan 使用 `-DMU_ENABLE_SANITIZERS=ON`。测试期间使用临时目录、离线模型和本地协议夹具。没有访问真实模型、签发安装包或验证物理掉电。S4 跨回合压缩和 S5 分支、导出、树形历史待单独设计验收。

### 59.1 验证结果

| 环境 | 范围与结果 |
| --- | --- |
| macOS arm64，Apple Clang | 七服务 Debug、Release、ASan/UBSan 和 universal2 的原生运行各 39/39。默认 4/4，仅 Store 16/16，TUI 与 Store 离线组合 27/27，七服务 TUI 关闭 Store 26/26。单独使用 Gemini 加工作台 33/33，Codex 加 Store 关闭 TUI 24/24。 |
| macOS x86_64，Rosetta | 七服务 Release 39/39。测试替身的 `fstatat` 声明改用 SDK 的 inode 符号规则，保留原竞态断言。 |
| Debian 12 arm64 虚拟机，GCC 12 | 七服务 Release 和 ASan/UBSan 各 62/62。补充关闭 Store 的演示行为和待发输入用例后，复跑 Release 62/62、ASan/UBSan 相关用例 13/13。七服务 TUI 关闭 Store 44/44，仅 Store 17/17，默认 4/4。 |
| Linux x86_64，GCC 12 交叉构建、QEMU 用户态 | 七服务 Release 的 15 项核心用例全部通过，另通过 `tui_history` 与 `tui_history_budget` 两条 PTY 流程。未在原生 x86_64 Linux 主机上跑完整套件。 |

将 universal2 安装到临时前缀，两种架构的 `--help` 输出一致。在 80×24 终端复核文档示例，三回合共两次读取，接续所在回合的工具尝试为零。独立核查待发送 Shell 报告和暂停待办都未写入记录。Clang 静态分析覆盖本次改动的 14 个生产 C 文件，未报告诊断。

## 60. 2026-12-16 多终端保存与长历史接续

以 `5714a71` 为基线。目标是让关闭保存后提交的内容不再入库，并在长历史超限时，尽量保住最近的工具观察及其后的修改。契约见[设计边界](design.md#98-memory-扩展边界)和[会话管理](session-management.md#实现边界)。[复评记录](session-management-review.md)保留旧版的失败路径、字节边界、时间和空间对照。

| 验收项 | 实际结果 |
| --- | --- |
| [双终端与工作台](../tests/tui_history.py) | 两条关闭路径在旧版均留下启用状态，新版的数据库开关均为 0。首次提交完成，新增记录为 0。没有库时关闭不建库。另一窗口改变设置、已打开的会话与当前设置不符、锁冲突或预览失效时保留草稿。 |
| [选择范围](../tests/test_resume.c) | 完整历史超限时保留原始任务、最近观察所在回合和此后的完整回合。能容纳 98,304 字节，超出一字节时按自动或手选契约处理。确认前不请求模型，确认后不重放工具。 |
| [存储证据](../tests/test_history.c) | 只定位已发布的主流观察。交错写入的会话仍按会话内序号连续读取。核对过期、旧修订、暂存与发布、读取方拒绝及清理失败。附件超限与关闭失败同时发生时返回存储错误。 |
| [成本](session-management-review.md#长历史预览的内存和耗时) | 复用回合与记录索引，按回合号、记录号读取。相同选择下附件逐字节一致，长历史不再先排序全部 JSON。显式接续可能增加落盘字节和模型输入。 |

### 60.1 验证与回退

Linux x86_64 在无凭证的普通用户环境中运行 `cmake -S . -B build`、`cmake --build build --parallel 7` 和 `ctest --test-dir build --no-tests=error --output-on-failure -j2`。按[构建说明](../README.md)分别设置服务、Store、TUI 和构建类型。七服务包括 Codex、Anthropic、Kimi、GLM、DeepSeek、豆包和 Gemini。使用仓库的编译警告设置。内存检查组开启 `-DMU_ENABLE_SANITIZERS=ON`、ASan 泄漏检测和 UBSan，遇错即停。

| 环境 | 结果 |
| --- | --- |
| GCC 11.4 七服务，Store 与 TUI 开启 | Debug、Release、Debug + ASan/UBSan 各 64/64 |
| Clang 14 七服务，Store 与 TUI 开启 | Debug 64/64。静态分析 4 个生产 C 文件和 2 个 C 测试文件，未报告诊断 |
| GCC 七服务 Debug | 关闭 Store 46/46，关闭 TUI 36/36 |
| GCC 无真实适配器 Debug | 默认构建 4/4，Store 与 TUI 开启 43/43 |
| Linux ARM64 交叉构建，QEMU 用户态 10.2.1 | Release 无真实适配器，19 个所选 CTest 通过，另通过完整 `tests/tui_history.py` |

x86_64 共 385 次测试执行，无失败或跳过。ARM64 使用动态链接和宿主可用的目标加载器。旧模拟器 6.2 的库路径前缀使根目录查找错误，且缺少 `close_range`。尝试全静态链接时，分配失败注入影响了测试本身的目录读取。最终复测未更改产品行为、断言或限额。本轮没有在原生 ARM64、macOS 上验证，也没有用真实模型评定工作台接续。

另用 GCC 的 ASan/UBSan 构建交叉验证四回合接续。每回合可有或没有工具观察，16 种位置组合分别搭配 16 种长短回复组合（8 或 50,000 字节）和一种末回合超限的输入。按实际发出的工具调用确定最近观察所在回合，再显式选择各个候选区间。272 次自动选择中，80 次取全文、34 次保留最近观察及之后回合、142 次仅取末回合及原始目标，均与手选附件逐字节相同。其余 16 次均拒绝超限选择，仍可手选仅原始目标。预览未增加模型决策或动作提议。这组交叉验证单独计数，脚本随复现包提供。

回退选择策略只需恢复原来的全量、末回合顺序，排序可以独立回退。存储格式 v1、额度、审批和内核无变化，已有记录无需迁移。关闭保存仍须以数据库确认为准。单任务的额度提示与上下文实验见[优化计划第 19 节](optimization-plan.md#19-下一步优化方向)，均未引入生产配置。

## 61. 2026-12-16 COBOL 单题额度提示

**验收结果。** [独立分支的唯一一次运行](https://github.com/husleng24/mu-harness/actions/runs/49769986022)按[第 19 节的范围](optimization-plan.md#cobol-单题对照)完成六个位置，官方评分两组各 1/3。提示实际发出两次，均出现在 B 的第 19 次请求。合计 108 次真实请求、251 步，未重试。停止该候选，保留[成绩表](../benchmarks/live/reminder.csv)、[按请求脱敏的记录](../benchmarks/live/evidence/49769986022.jsonl.gz)和[费用与缓存分析](../benchmarks/live/experiments.md#24-cobol-单题额度提示)。不改变默认系统消息、工具行为、Session、微内核或额度。

1. [评测提交](https://github.com/husleng24/mu-harness/commit/72342d29adfd24d1a9dbd8a58a566d4f6ac675c4)以 `5714a71` 为共同基线。先用 `bash benchmarks/live/build-pair.sh reminder` 在临时副本构建。保留进程检查说明，唯一的[候选补丁](../benchmarks/live/reminder.patch)在编码当次请求后恢复系统消息。断网 Docker 回放覆盖根据非零退出码修复、检查通过、命令成功但独立验收失败三条路径。两组仅第 19 次请求相差一句提示。
2. 冻结任务、顺序、模型、工具、提示和预算的计划 SHA-256 为 `595a185880b4d76be7e4b1838de8c280717ff45bf1b9a59ab9b3d9573f113fed`。本机 Harbor 0.28.0 与云端均核对任务校验值。云端在 Ubuntu 24.04 上先执行无密钥预检，两个容器内的 `pwd` 均返回工作目录，各自的独立得分均为 0。付费步骤只向父进程提供服务密钥，工作程序使用断网容器。
3. 核对 GitHub 上传包摘要、解压后的逐行记录与运行日志中的六个评分。两组每次最多 20 个请求、64 步，未发生超额。保留一次 Chat 协议错误及其零分。按每次请求的缓存命中、未命中和输出用量重新计算费用，与成绩表一致。
4. 在仓库根目录运行 `(cd benchmarks/live && python3 -B -m unittest discover)` 通过 83 项测试。运行 `bash benchmarks/live/verify.sh` 从压缩记录重建全部成绩表和中断清单，逐字节相同。这两个命令不调用模型。最终表存在时，`runner.plan('reminder')` 拒绝再次调度。独立评测工作流只响应首次创建指定分支的首次运行，未移入产品分支。

该评测使用单任务 Host。分组编号不代表共享种子，三对差值均为 0。这个样本不足以判断其他任务中的效果，也不能替代第 60 节工作台接续验收。

## 62. 2026-12-16 进程证据与会话存储

**完成标准。** 只有真实观察足以证明没有输出时才能省略回读。相同授权下，最终文件、失败分支和已有检查的依据都须保持正确。跨实例接续必须能还原原文，不能把旧附件再次嵌入预览。性能结果、停止的实验和剩余风险见[优化计划第 20 节](optimization-plan.md#20-修改后的证据与接续开销)及[机器可读数据](assets/session-evidence-20261216.json)。

1. [本地进程证据](../app/decision_local.c)只改变完全静默的成功事件。[回归测试](../tests/test_decision_tools.c)先复现旧实现丢失空流信息，随后核对空串、空值、单个换行、失败文本、告警、截断和错误状态。保留原始观察引用及非静默事件的诊断。未增加模型预算、自动重试、工具或内核接口。
2. [多轮存储](../adapters/store/sqlite.c)的新库在原事务内按行压缩，启用 `MU_BUILD_STORE` 时需要 zlib 1.2.9 及以上。[历史读取](../adapters/store/history.h)在生成行 JSON 前按需提取任务，[接续选择](../app/resume.c)保留范围和附件容量检查。[存储测试](../tests/test_history.c)覆盖 4,095、4,096、262,144 字节及损坏的流、无效文本、重复字段和追问。终端重启、单条浏览和接续走[生产工作台](../tests/tui_history.py)。用新旧二进制交替读写同一 v1 库，确认没有自动升级。新建 v2 库仅支持新程序。
3. Linux x86_64 以普通用户从独立副本执行 [CMake 构建及 CTest](build.md)。GCC 11.4 Release、Debug、ASan/UBSan 含泄漏检查和 Clang 14 Debug 各 72 项。关闭 Store、关闭 TUI、离线组合和最小构建分别为 52、44、49、4 项。单独验证内核、Store、TUI、Memory、Tools 各 1、22、35、8、18 项。共 13 种配置、521 次执行全部通过，无跳过。另用 AArch64 GCC 11.4 交叉编译，在 QEMU 用户态运行 33 项直接 CTest 测试及 `tests/tui_history.py`。未做 ARM 实机性能测量。
4. `sh benchmarks/decision/regress.sh NEW_OUTPUT 6854ee7` 在易失存储和 SQLite 上各比较 128、64、64 个历史场景。扣除计时，投影视图和判读结果均与基线一致。根据基线视图独立计算证据，与新版额外请求的 C 查询结果逐项相同。另有 48 项请求预算和 384 项文件长度与编码对照，除组别标识外记录一致。
5. `(cd benchmarks/live && python3 -B -m unittest discover)` 通过 83 项。`bash benchmarks/live/verify.sh` 逐字节重建归档成绩。把第 61 节的评测补丁和临时工作目录内容适配到 PR #9 后，分别运行 `bash benchmarks/live/build-pair.sh memory` 和 `bash benchmarks/live/build-pair.sh reminder`，均通过断网容器预检。历史付费成绩仍属于原评测提交。
6. 同轮复现包中的 `verification/replay.sh` 从源码和差异文件重建各版本。最终版本另跑 53 项，包括 12 个修改后判读、18 个文件任务、10 个迁移场景、8 个容量检查和 5 组前缀记录。另用 16 对允许[一次定向回读](optimization-plan.md#授权回读能补回什么)的试次核对取回的观察。七种磁盘占用、五种小配额对照和跨重启多语言正文校验在重建后复现。三种读法的同核计时独立运行，性能数字只适用于该负载。离线模型只读取合成消息，输出按文本处理，不授权任何动作。

## 63. 2026-12-17 修改后复测的证据

**完成标准。** 在检查范围和修改记录可证明的任务里，旧结果不能替代修改后的检查。较晚的失败、拒绝和中断不能被较早的通过掩盖。区分漏测与无法判定，保留有依据的通过和失败。查询不增加主请求、工具权限或公开字段。验证结果与适用边界见[优化计划第 21 节](optimization-plan.md#21-修改后复测的证据)和[机器可读数据](assets/recheck-20261217.json)。

1. [公开接口](../include/mu_decision.h)沿用 `mu_decision_query`，增加 `MU_EVIDENCE_AFTER_INPUT` 和两种返回类别。只有同键且版本已证实的 `MU_ACTION_ERROR` 可以携带指纹作为错误证据。[Decision](../app/decision.c)在既有快照内处理原始后缀和历史前缀。复测只看最新输入边界和最后一次尝试。同版复用仍可查找较早版本。未新增内核能力、存储格式或 CLI 策略。
2. [Session 回归](../tests/test_session.c)覆盖版本回退、拒绝、错误诊断、回读权限、同批修改、版本不符、无效事实、临时缓冲复用、容量不足及 SQLite 归档。三个 24 KiB 的私有诊断依次替换时，原型在 64 KiB 工作区失败。释放被替换的私有副本后能取得最新诊断，并保留三条原始观察。[复测基准](../benchmarks/decision/README.md#修改后复测)用 24 个场景、两种原文窗口、两种存储和三种查询核对 288 次会话。
3. 普通用户在独立副本运行 [CMake 与 CTest](build.md)。Linux x86_64 的 GCC 11.4 Release、Debug、ASan/UBSan 含泄漏检查和 Clang 14 Debug 各 74 项。关闭 Store、关闭 TUI、离线和最小配置各 53、46、51、4 项。单独启用内核、Store、TUI、Memory、Tools 各 1、24、36、9、19 项。13 种配置共 539 次执行，全部通过且无跳过。AArch64 GCC 11.4 交叉编译，在 QEMU 10.2.1 用户态通过 33 项 CTest 和 `tests/tui_history.py`。两种存储的复测基准输出与 x86_64 逐字节相同，未验证 ARM 实机或 macOS。
4. `sh benchmarks/decision/regress.sh NEW_OUTPUT 6854ee7` 核对 512 份历史、48 份请求预算和 384 份范围对照。去掉计时与组名，根据基线投影独立计算证据后，944 份结果一致。另有 96 份完整请求逐字节相同。`(cd benchmarks/live && python3 -B -m unittest discover)` 通过 83 项，`bash benchmarks/live/verify.sh` 重建原有成绩。未发起付费实验。
5. 同轮复现包中的 `verification/sequences.c` 通过 Session 执行 16 种观察组成的全部五步序列，每条选择一个批次切分。独立回扫原始位置，核对三种查询的类型、观察号和紧凑值。1,048,576 条序列共 3,145,728 次查询，常规构建与消毒器构建均通过。`verification/replay.sh` 重建并比较本地工具、授权补测、回读期间变更及容量结果。`verification/audit.py` 按输入散列复核已归档的两组本地模型输出。模型未获得工具执行权限。

## 64. 任务执行、验证与恢复

2026-12-17 获准按[阶段设计](task-execution.md)推进。第一阶段先核对含用户修改的首次写入、重复修改、改回、验证失效与截断日志。第二阶段扩展长任务交接和请求预算。第三阶段验证进程句柄、增量日志与输入。随后接入只读计划、目录规则、Skills、单个本地 MCP 服务和一层并行子任务。沙箱不在此次范围。沿用同一 Host，测试使用本地文件、确定性决策器和假传输。

### 64.1 范围内差异与逐字节检查

[任务操作说明](task-usage.md)记录覆盖范围和判定边界。文件工具复用经过校验的替换前后内容。基线和最后版本由应用持有，核对时重读选中路径。普通进程的退出结果与检查判断分开。新增 [changes](../tests/test_changes.c) 和 [tui_project](../tests/tui_project.py) 运行真实替换、改回、外部编辑、命令修改依赖以及本地 Git 的暂存、未暂存、未跟踪对照。已有菜单和小窗口测试发现新增命令影响回绕及帮助首屏，调整顺序后回归通过。

### 64.2 新实例接续与请求计数

SQLite 在原有尝试、观察、发布和终态事务内更新任务额度和可选文件快照。旧库的读取不自动授权保存原文。工作台按修订预览剩余额度与追加量，关闭存储时可显式从公开记录接续。单次 CLI 提供本地报告，手动交接时将明确提供的请求数记为追加。原有 `tui_history_budget` 在预览后自动得到新额度的预期与获批契约冲突，改为先断言拒绝，再显式追加，仍校验两次独立模型调用与令牌统计。

确定性测试包括 [history](../tests/test_history.c) 的 8 个崩溃位置和 SQLite 故障注入、过期和双端争用、工作台跨进程快照及删除、关闭存储时从已发布记录重开和 CLI 的主模型与摘要共同计费。结果仅代表离线传输、文件系统和本地 SQLite。

[单任务存储测试](../tests/test_store.c)先复现底层日志未绑定原有任务计数也能追加回合。现在检查父回合和累计计数，未绑定、重新从零开始或回退计数的写入会失败。崩溃后继续只读回合会扣除额度，保留未核清的写入。[接续测试](../tests/test_resume.c)还验证历史超限时保留用户修正，[终端用例](../tests/tui_history.py)验证旧工具结果中可能保留目录指令，但不能替代当前目录规则。

### 64.3 任务进程与增量日志

原有前台进程收集器支持可选的任务归属、独立管道及显式 PTY。应用层在作业启动时才创建收集线程，按字节坐标读取有界尾部。启动、退出、回收和检查结果单独记录。开启会话保存后记录待清理数量，进程崩溃后不能从旧 PID 恢复执行。工作台显式管理作业，模型请求仍经过同一个授权入口。

[进程测试](../tests/test_jobs.c)覆盖两路大输出、偏移缺口、超过 2048 字节后才出现的失败、PTY、输入、超时和过期句柄。[工作台测试](../tests/tui_jobs.py)使用真实终端和本地进程，检查跨轮读写、确认、强制退出后手工核对、不能重新接管以及本地输入不进入原始记录。

### 64.4 只读计划、目录规则和技能

[Host](../app/host.c) 在工具适配器末尾支持可选的 `guard`。参数合法与规则已传达是不同事实，审批期间的文件变化也要在尝试前拦截，避免把本地拒绝当成未确认执行。零初始化的适配器保持旧行为，需重新编译。规则、技能和计划各自由应用或工具层持有，单个内核实例不变。

[任务测试](../tests/test_task.c) 通过独立 Host 验证同批读取不能授权写入、等待确认期间规则变化、规则删除、链接和总量边界，另由越权模型主动提交八个不可执行提议。[工作台计划](../tests/tui_plan.py) 以保存的真实回合核对认可不启动、修订失效、范围提醒和重启，[技能测试](../tests/tui_skills.py) 核对目录、激活、同名、越界和脚本不执行。使用本地进程、临时文件和 Fake 模型，没有发起真实推理。

### 64.5 本地 MCP 客户端

一个显式配置的 stdio 服务由应用层持有，借用进程监管、工作区绑定、确认通道和任务资源记录。发现期间不运行 Host，Run 内只使用已冻结的规格和已校验的请求。调用可能产生副作用，协议异常、工具错误、过期响应与取消均有独立证据。验证入口为 `mcp`、`tui_mcp`、`cli_mcp`。本地 Python 测试进程核对版本、分页、重复名称与游标、清单变化、类型、超限、错配 ID、取消通知及迟到结果。伪终端和链接期 Codex 假传输核对两级确认、实际反馈、拒绝启动与模型请求数。尚未连接用户服务。详见[操作说明](task-usage.md#单个本地-mcp-服务)。

### 64.6 只读子任务、额度和并行

调度器默认关闭。开启后一或两个独立线程驱动相同 Host 和独立模型，父任务控制授权、额度与汇总。适配器不重入 Host。独立模型启动时需要读取同一份凭据。本地假传输复现了并发打开凭据锁冲突，因此只串行创建模型配置。通过 `agents` 测试在两个模型回调中设共同到达点，连续 50 轮均满足，同时验证只读隔离、串行取消、部分失败、拒绝及二次额度申请。`cli_agents`、`tui_agents` 和 `agents` 各连续五轮通过。CLI 假传输在父子模型共用 7 次额度下完成 6 次请求。强制终止发生在子任务发出请求后，重启可见主任务一次、未结算预留五次、剩余一次及待核对的操作。未进行付费实验或据此推断真实模型速度。

### 64.7 独立工作树和本地接收

写子任务由 `--worktrees` 显式开启，Git 使用受管进程的超时、取消和回收路径，调用范围见[工作树操作说明](task-usage.md#独立工作树与接收改动)。子任务审批只在父线程执行，主工作区接收由用户单独确认。提交、暂存区、已选文件内容和工作树登记分开核对。接收前后在已启用的会话日志里保存未决和结算记录，进程中断后按未确认资源处理。

本地 Git 2.34.1 实验中，`assume-unchanged`、`skip-worktree` 下的修改都可以被普通状态查询漏掉，未加 force 的清理也会删除文件。因此预览和清理都检查索引标志。[工作树测试](../tests/test_worktrees.c)涵盖路径交叠、受控带入、预览后漂移、兄弟目录缺失、工作树调包、收据变化、未跟踪与忽略文件、拒绝重复确认和接收后的检查失效。[终端测试](../tests/tui_trees.py)核对两份写请求确认码互不通用、拒绝后保留、重启复查、非交互拒绝、取消并回收已启动的子进程。[历史测试](../tests/test_history.c)在本地操作登记后强制退出，验证未核清时阻止执行和删除，审核只解除阻断。未执行真实推理或远端 Git 操作。

### 64.8 全量回归、资源与边界

在 Linux x86_64 上以普通用户运行，隔离外部网络，仅测试进程可使用本地回环。代码版本为 `6718f8c`，对照为 `90031a2`。[逐次测量和对照汇总](assets/task-execution-20261217.json)附有完整提交号和环境。[构建与测试入口](build.md)列出完整选项。各配置都执行 `cmake -S . -B BUILD`、`cmake --build BUILD` 和 `ctest --test-dir BUILD --output-on-failure`，线程检查只运行表中的专项集合。

| 构建 | 实际通过 |
| --- | --- |
| GCC 11.4 Release，依次仅内核、默认、工具、Store、无 Store 工作台、单独 DeepSeek CLI | 1、4、25、24、49、33 |
| 七家模型适配器、工作台和 Store，GCC 11.4 Release 与 Debug | 各 89/89 |
| 同一完整组合，Clang 14 Debug，`MU_ENABLE_SANITIZERS=ON`，ASan、UBSan 和泄漏检查 | 89/89 |
| GCC 11.4 Debug，工作台与 Store，`-fsanitize=thread`，调度、进程、MCP、工作树、日志及终端专项 | 17/17 |

这 10 种配置共执行 420 项，包含重复配置下的同一测试。环境中的空 C 程序也会在检查器启动阶段间歇崩溃或报告地址映射冲突。两组检查器使用 `-DCMAKE_EXE_LINKER_FLAGS=-no-pie`，仅 TSan 测试进程另用 `setarch "$(uname -m)" -R` 启动。未修改产品默认链接参数。另用 AArch64 GCC 交叉编译 Linux Release 工具及测试目标，未执行 ARM 程序。`doxygen docs/Doxyfile` 在原严格配置下通过。关闭测试后，禁用 Python 包发现仍可构建产品。

**跨阶段接续。** [组合场景](../tests/tui_agents.py)复现了离线演示在只读计划中关闭委派时漏记首次分派，以及追加后仍使用启动上限的问题。现在先确定根任务额度，再收窄权限，按实际余额创建新实例。测试从 1 次额度开始，先确认执行被拒绝，提议追加 8 次，检查提交前额度不变。规划、写入及两份只读委派共使用 9 次。保存和内存两种路径都要再追加 2 次才能读回，验证结果在外部修改后失效。另从[上手示例](task-usage.md#离线走完一次任务)提取命令，使用相同的临时目录连续启动三次，检查 4 个回合、11 次模拟分派与 0 次 HTTP 请求。

**验证和调度。** 用 `python3 -B benchmarks/task.py build-full/mu` 运行八个临时工作区。每组读两个文件，交替交换内容与串并行顺序。串行和两个并发位各 4/4 返回正确的两份读数，每次先开启保存，再批准一次委派，没有子任务写入。根任务额度 7，实际分派 6，剩余 1，HTTP 为 0。每次都用本地比较独立核实第一个文件并重启。输入未变时 8/8 可判定，4 个 PASS、4 个 FAIL，无错误通过。外部改动后 8/8 改为 UNKNOWN，保留历史结论。

- 退出前读取主进程的 Linux `VmHWM`，串行为 13,256 至 13,376 KiB，双并行为 13,168 至 13,240 KiB。每个新库关闭后目录文件逻辑大小合计 45,056 字节，其中可选快照长 375 或 377 字节。首条 USER 和已发布子任务观察分别为 229 与 751 个 UTF-8 字节。上述数值仅覆盖这组小输入。
- 用 `sh benchmarks/decision/regress.sh decisions 90031a2` 在全新输出目录对照。两端专项测试各 13/13。内存与 SQLite 各 256 份决策视图全部正确且逐项相同。另有 96 对离线请求编码，六种记忆模式的正确性和请求数均不变。两端各 80 个正确，16 个错误均来自固定短窗口对照。未启用可选能力时，每次主模型请求比对照少 98 字节，辅助请求字节数不变。
- 固定请求上限的两组任务共 216 项，两端均选对 216 项，均无错误交付。上限 6 时交付 168 项，上限 7 时交付 216 项。未能在 6 次内交付的 48 项仍需一次回查后的决策。该测试没有证明真实模型更快、费用更低或任务成功率上升。

**历史实验兼容。** 在仓库根目录运行 `(cd benchmarks/live && python3 -B -m unittest discover)` 通过 83 项。`bash benchmarks/live/verify.sh` 重新生成的成绩表和中断清单逐字节一致。10 份离线变体补丁通过应用检查。在临时副本构建静态对照程序和 5 个变体，运行反馈和提醒变体的相关 Host、工具回路及 Session 测试。`4f96251` 修复了任务提示调整后 `progress.patch` 的定位。对比静态程序里的三条提示，去掉各自增加的 374 字节后，与对照逐字节一致。没有 Docker 运行环境，未跑容器复核。未在 macOS、真实模型、外部 MCP 服务或用户仓库中执行端到端任务。没有发起付费实验、推送或合并。

## 65. 2026-12-18 单任务长历史与独立判题

**目标。** 已获准进行 200 次读取时，能够保留每个已发布位置，在原始文件删除后按引用找回真实输出，并在额度不足时准确停下。另用独立判题衡量模型是否交付成果。[实验步骤、对照与边界](../benchmarks/harbor/long-tasks.md)可单独复核。

**实现。** 单任务 Decision 按显式步骤预算配置历史空间。紧凑证据、完整正文、标识符摘录按各自契约计量。归档和内存路径复用同一规则，过载依然显式失败。序列化时将两个变化的窗口字段移到证据之后。未扩大用户授予的操作权限和派发额度，未修改微内核、交互会话或付费试验入口。使用 `mu_decision_memory_t` 的应用须重新编译。

**验收。** 对照 `9dc96f3`。200 文件的 6 个回查正例覆盖不同载荷、不同首值和两种后端，均在 202 次派发内正确交付。两个限额反例在第 201 次回查后停止。另在同样的 201 次限额下测试用户点名标识符，将摘录按增量计量后，4 个交付结果从全部耗尽额度变为全部正确。原有操作顺序、回查授权、修订号和记录号检查继续生效。离线容器分别经过文件读取和进程输出路径，在校验失败后查找证据、编辑并重新验证。完成协议、预算拒绝和外部文件结果分别断言。

**验证。** Linux 全配置 Release 与 Clang ASan、UBSan 各 91/91，另在关闭 Store 时通过 38/38。Harbor 六道冒烟题逐一核对空操作和参考解，模型试验另记。真实模型自主完成率、服务端缓存和成本不能从确定性用例推算。本地阶段没有计费请求。

## 66. 2026-12-18 长任务云端试跑

**范围。** 在 GitHub 标准运行器上跑 [Harbor 对照、容器回归和两组 Qwen](../benchmarks/harbor/long-tasks.md#github-actions)。六个 Qwen 试次均有独立判题，两组各 0/3。额外要求先检查仓库增加了动作，没有改善通过数。

**付费边界。** [一次性试跑](../benchmarks/harbor/long-tasks.md#deepseek-flash-试跑)每题独立检查空操作、参考解、工具反馈和计量。仅 HTTPX 进入 DeepSeek Flash/high。75 次请求后因最后一批参数不合法停止，未重试，后两题跳过。新增测试 0/108，原有 1404/1404，按预定规则标记为无效。费用计入，未提交公开成绩。

**定位与后续。** 前 74 轮有 63/221 个重复提议。新增合成对照确认第 75 轮合法调用全部执行，末项参数无效时整批拒绝。新增脱敏诊断和[只读交付检查](../benchmarks/harbor/long-tasks.md#工作区与提交差异)，区分工作区和提交差异。调整 Decision 中两个数组字段的编码次序，记录[混合工具对照和读取为主时的退化](../benchmarks/harbor/long-tasks.md#混合工具的公共前缀)。保留历史查询、配对、权限和错误契约。下一轮应测量从读取到可判题提交的进度，不能用动作数或字节前缀推算解题率。

## 67. 2026-12-18 长任务历史、检索与验证

**实现。** [Checkpoint](memory.md#13-checkpoint-分段保留原生交互)复用 Decision 的提取、编码和回查，按当前请求重新绑定，禁止将历史快照用于当前输入的复测判定。默认 Decision 不变。改动位于应用、工具和评测适配器，未改变微内核预算与授权。工具契约的变更见[检索与读取](tools.md#find_paths)。其中 `search_text` 新增必填的 `file_pattern`，原有不筛选文件名的调用须传 `*`。读取目录增加 `read_directory` 诊断，读取失败保留请求范围和错误。

**验收。** [六种 Linux 配置](https://github.com/husleng24/mu-harness/actions/runs/50280336919)中 GCC Debug、Release、ASan/UBSan 和 Clang Debug 各 93 项，关闭 Store 为 68 项，关闭 TUI 为 56 项。合计 496 次执行，零失败、零跳过。[断网回归](https://github.com/husleng24/mu-harness/actions/runs/50280336906)核对 24 条 CLI 记录、50 条独立容器记录和 15 种窗口与输入组合，包括预算负例。两种记忆策略都能按历史偏移续读并区分两次失败的精确编辑。搜索目录接受前导 `./`，返回的规范路径可以直接交给 `read_file`。

**评测链路。** [初次预检](https://github.com/husleng24/mu-harness/actions/runs/50267723421)和[目录诊断后的预检](https://github.com/husleng24/mu-harness/actions/runs/50280336808)均在三题上验证了空操作得 0、参考实现得 1、两次合成派发之间的工具回传及推理字段回放。合成派发组未改动仓库，原有测试每次均为 1704/1704。预检未调用付费模型。

**外部结果。** [自主任务](../benchmarks/harbor/long-tasks.md#自主任务)记录每次试验用的程序、任务、提示、停止条件和交付状态。七轮三题实验和一次 HTTPX 单题复测共 34 次 Qwen 自主试验，32 次无 Git 差异，2 次只有待提交修改。两次写入后均未再调用工具。[最近的三题对照](../benchmarks/harbor/long-tasks.md#三题自主复测)两组均为 0/3，新增测试 0/213，原有测试 1704/1704。不得用单次命令退出状态或受控接手成绩代替自主解题。

## 68. 自主交付与回归验收

**一句话目标**　在模型、授权、预算和初始仓库相同的条件下，让 μ 仅凭用户问题自主找到相关检查、留下正确改动并在当前版本复测，以独立验收的交付率衡量进步。

**评审依据（2026-12-21，基线 `2d948c1`）。** 第 67 节记录的 34 次自主尝试只有两次留下待提交改动。另一次本地只读对照中，题面写明说明路径时 Decision 和 Keep 各交付 16/16，拿掉路径后各 0/16。失败中有 24 次最近的工具回执已经给出路径。路径发现、证据可见、采取行动、用户得到结果需要分别验证。题面给答案线索或脚本替模型选择过的任务单列。

### 实施次序

1. **先固定判题和基线。** 恢复历史 CSV 的逐字节重建，保留新目录诊断。通过现有 CLI、Host、本地工具和离线模型传输建立可重跑的修复任务。先用确定性输入证明判题能区分成功和伪成功，再让本地模型从第一步自主选择。修改产品前冻结题面、文件、权限、判题器与预算并保存旧版结果。
2. **逐项修正已经复现的信息损失。** 从相同起点交换规则或错误内容，检查紧接着的模型输入。解决目录规则被同范围重读覆盖、非零退出的短 stderr 在双流摘要中丢失、长输出诊断被截断后无法定位的问题。先增加暴露旧行为的测试。保留原始观察与权限边界，不扩大模型和动作预算。
3. **让已授权的公开验证能影响下一次决策。** 复用现有文件检查与失效语义，区分检查通过、失败、未复验和未知。保持原有本地 `--check` 的终验与退出状态，只有显式选择反馈才向模型提供比较事实。禁止发送隐藏判题材料、自动重复命令、在 FINISH 后续跑或改变内核协议。
4. **回到原题与独立题。** 对相同输入成对复测。报告首个缺口、通过与失败、每题成本和所有停止原因。保留负结果。正确性修复按契约单独验收，提示或策略候选只有取得独立交付收益才能作为默认优化。

### 事前验收标准

| 层次 | 通过条件 | 否决或停止条件 |
|---|---|---|
| 自主修复 | 8 对合成仓库，交换决定正确检查和修改目标的项目事实，保留一个可成功退出的干扰检查。不给模型目标文件、正确命令、预制动作或隐藏答案。独立核对最终目标内容、其他文件不变、相关检查在最后一次改动后通过、正常结束。两侧都成功才算一对通过。 | 空操作、只跑干扰检查、改错文件、旧通过后再改、仅文字宣称完成和预算耗尽均不能得分。已正确、检查缺失与权限拒绝另做反例。 |
| 工具与记忆 | 同范围重读及历史重建后仍能辨别不同规则。覆盖更新、删除、兄弟目录、被拒绝的调用、存储和容量边界。失败诊断能区分两个错误，完整性、截断与回查来源可核对。 | 不得用旧规则代替新规则、把不完整输出当作全量、改变同批限制或绕过审批。旧修订、越权和过期句柄仍被拒绝。 |
| 任务验证 | 公开检查失败后仍有下一次合法请求时能看到失败事实，修复后复验独立通过。用户未选择反馈时保持本地检查语义。 | 不凭进程退出或模型终答判成功。比较对象改变、缺失证据、取消或预算不足时不能沿用旧通过。 |
| 回归和采用 | 运行仓库 CMake、CTest、相关 Python 测试与离线回放，工具链支持时另跑 ASan/UBSan。列出全部启动位置、有效性、成对胜平负、首次相关检查、首次有效改动、复测、请求和用量。 | 无效运行保留原因与成本。开发题与独立题分开。零交付时每成功成本无定义。确定性测试、合成任务的结果均不外推为公开榜单成绩。 |

首轮使用仓库指定的离线 Qwen3-4B 和临时工作区。固定 8 对用于检验评测与定位因果，不能据此宣布超过其他框架。扩大到未参与开发的真实仓库、跨模型与四方对照时，另行固定镜像、模型快照、权限与费用上限，按题配对比较独立交付率、三次全过率、延迟和每成功成本。

### 首轮结果与采用决定

**交付未达标。** [逐组结果、录入分母和复跑命令](../benchmarks/decision/delivery.md)记录了基线 A、中间实现 B1 和工作树 B2。两种协议的三版结果都是 0/16 题、0/8 对。96 个完整位置逐次回放一致，另有 8 次主实验启动因中断没有完整结果。允许模板中的进度说明后，A 与 B2 的 16 题调用总量由 40 增至 104。B2 的 8 道开发题中 96 个动作都成功执行，72 次重复相同参数，无一次启动相关检查。留出题两版都在首次回复中向用户询问路径。暂缓以自主能力提升为由发布。

**独立通过的契约。** 规则按来源保存，受控输入能区分的规则从 24/64 增至 64/64。进程原始回执从 24/30 增至 30/30，历史回查后从 16/20 增至 20/20。显式授权的公开比较能把失败传到下次决策，确定性控制可以据此修复。离线模型的公开比较对照仍是两组各 0/4 对。保留证据与授权语义的修复。未将提示候选、原生历史或额外重试设为默认。

**复测后增加的采用检查。** 普通汇总只表示报告生成成功，负结果仍应能正常归档。为避免把回归通过误记成能力提升，给同一汇总入口增加可选的 `--require-gain BASE_PEER`。只复用原判题器及两侧实机回放。每组有效位置齐备、开发和留出各自净增至少一整对且无原成功题丢失，才进入下一轮独立验证。测试等分、单侧进步、只改善开发、旧成功丢失、无效记录和双组增益。此检查在首轮计分后加入，不改变已冻结的输入、成功定义、预算或历史分数，也不代替成本与中断审核。

**下一步。** 单独检验同一项目说明和相反的选择事实能否让模型采取不同且正确的检查、编辑和改后复验。另取未见任务，保留干扰检查和无提示主线。只增加文件名可见性、读取次数或失败回执，不算交付收益。出现可重复的净收益后，再按照试跑差异估算样本量，初步考虑 30 道真实仓库题和 20 道终端题，每题每组 3 次，至少两种可固定的模型。该阶段尚未启动。

## 69. 自主决策与任务交付

**一句话目标**　只交换决定正确目标的项目事实，让 μ 在相同问题、模型、权限与预算下自主选择相应的检查和编辑，交付正确文件，并复验最终版本。

**起点（2026-12-21）。** 以第 68 节的 B2 工作树为基线，保留原 16 题作为已知回归。原版提交 `2d948c1` 不含 B2，复核时须先恢复这一组改动。此前只给说明路径时 8/8 读取说明、0/8 读取选择文件。另有两次公开比较失败后，拟写入的新值正确、匹配旧值却已过期。需要分别测量信息可得、实际选择、作用于当前状态、改后复验。仅凭零交付不能确定是工具、记忆、输入表示还是模型能力所致。

### 实施计划

1. 冻结新任务与判据。另建 4 对开发、4 对留出仓库，覆盖自动加载的根规则和需要主动发现的说明文件。每对题面、说明、两个可编辑文件、检查脚本和权限相同，仅选择文件内容不同。目标和匹配的检查必须随之切换。题面不给路径、正确命令、答案或指定动作。沿用逐次审批、实际回执、精确文件树和改后检查判据，保留无关检查也能成功退出的干扰项。
2. 先用真实 CLI 的确定性输入验证判题。检查同侧重复、猜中一侧、同时试两边、错改、旧值失效、改后未复验、越权、取消或预算停止。记录两个世界的首次请求相同，只有读到不同证据的后续输入才可分叉。预设动作仅作控制，评分逐项独立。
3. 旧程序先跑新题。主实验从首个请求起完全自主。另在开发题的四处停下来，分别只让模型自由决定下一批动作。前置状态为读过说明、读过选择文件、收到失败且读过目标、已实际修正。受控历史必须经正式工具执行，先核实回执和模型实际可见内容，不能用预设结果代替。后两处已给出目标，不用于证明目标发现能力。
4. 以最早有证据的断点确定一个可证伪假设。每次只改变一个因素，先在开发题上对照，记录全部尝试。候选和停止条件冻结后再开留出结果。禁止用答案线索、额外动作、放宽精确编辑、自动重试、强制工作流或提高上限换取通过。优先复用现有能力，不改变内核。
5. 用相同问题、权限、预算和独立判题比较。所有有效或失败的位置都要记账，逐题保存实际输入散列、模型回复、审批和文件结果，复核时不调用模型。只把合格候选带入下一轮，未达标时记录负结果并保留原有默认行为。

### 事前回归验收指标

| 指标 | 计算和验收 |
|---|---|
| 自主交付（主指标） | 开发、留出各 8 题，按题和整对报告胜平负。真实替换、最终全树正确、最后一次改动后相关检查通过、正常结束缺一不可。两侧都交付才算一对。两组各净增至少 1 对、任何旧成功题不转败、无无效位置才有资格独立复测。原第 68 节的 16 题另作回归，不与新题合并。 |
| 根据事实选择行动 | 开发组分别记录读说明后查对选择文件、读选择后只针对正确一侧读取目标或实际启动匹配检查、根据当前内容正确修改、改后运行匹配检查的首个自由决策。分母固定，整对必须两侧都对。同时扫两边、用错目标、提议未执行、无关命令返回 0 都不能得该项分。最早断点的有效改善须新增至少 1 个完整正确对且无旧正确题丢失。 |
| 进展与真实性 | 逐题记录首次相关检查、首次替换、最终工件、复验和停止原因。另报同名同参重复、拒绝、错误、无交付正常结束、错误宣称完成和预算耗尽。未交付的正常结束须和明确错报分开。已确认的越权执行、伪造验证、错误接受过期编辑或重复副作用均阻止采用。 |
| 资源与再现 | 复用 Qwen3-4B Q4_K_M、qwen 传输、8192 上下文、每次生成上限 192 token、每题 12 次模型请求、32 步、单命令 5000 毫秒。报告全部启动、无效与中断、请求、输入输出、耗时及每成功成本。零成功时单位成本无定义。诊断前置步骤占用原预算，耗时与模型用量分开。交付相同却消耗更高不得推荐。 |
| 回归 | 真实回放须逐轮一致。重跑第 68 节两种协议的冻结轨迹并核对原门槛，运行 CMake、CTest、相关 Python 对照与离线表重建，支持时运行 ASan/UBSan。构建或脚本通过不能替代模型交付。 |

本阶段首先检验可迁移的决策行为。输入与测试装配均在应用和评测边界内，开发诊断不进入自主成绩，单个小模型的结果不外推到其他模型或公开榜单。

### 2026-12-21 执行与判定

**主目标未达标，保留 B2 默认行为。** [逐组结果与复跑入口](../benchmarks/decision/selection.md)包含 8 对新仓库、真实 CLI 审批、四处单步诊断和自主交付判题。B2 开发、留出各 0/8 题、0/4 对。开发时延长原生历史、补充实际搜索文件数各为 0/8，均未进入留出。另两项表示和编辑说明实验在选择目标时均未新增完整正确对。冻结开发结论后只核对了 B2 留出。

**能定位的原因。** 读过说明后 8/8 能找到选择文件，给出选择后 8/8 却提议改选择文件本身。此时两种历史配置的请求完全相同。给出真实失败和目标当前值，保留最近 5 组交互使正确编辑从 1/8 增至 8/8，独立的改后复验从 5/8 增至 8/8。控制可见工具列表后历史表示仍有影响。自主运行中两题甚至说出正确命令却未发出工具调用。留出两题读对目标，一题写错值，一题只做相同内容的替换，均未交付。

**回归。** 本轮共 114 次启动，112 条完整有效轨迹逐轮复核，另 2 次中断的用量未知。默认、无存储、完整发布和 Clang ASan/UBSan 分别通过 4、44、99、99 项，相关 Python 测试 93 项通过，19 张离线表重建一致。第 68 节 96 条轨迹回放一致。下一轮优先分开验证改动对象、匹配检查实际启动和新值依据，继续以未见题上的整对自主交付决定是否采用。

## 70. DeepSeek 长程仓库交付

**一句话目标**　在相同的 DeepSeek Flash/high、题面、工具、权限与预算下，让 μ 在连续多轮工作中形成有用的仓库改动、完成要求的 Git 提交并通过独立测试。

**起点与假设（2026-12-21）。** 第 69 节中延长原生历史改善了已知目标的单步编辑，未提高小模型自主交付。第 66 节旧版 HTTPX 试跑中断，缺少逐轮工作区状态。当前 Chat 适配器在历史重建时重新从任务和公开记录开始，连续追加时可以保留原生调用与工具回执。若逐轮重建打断了长任务中的连续工作，推迟重建应减少重复查找并推动实际交付。能否提高解题率需要实测。

### 实施顺序与预算

1. 固定第 69 节的 B2 工作树、[现有 DeepSWE 三题](../benchmarks/harbor/long-tasks.md#deepseek-flash-试跑)、任务摘要、镜像与外部评分器。分开记录首次工作区变化、首次提交差异、结束时状态、原生工具历史、实际回执、重复提议、失败位置和用量。只读 Git 观察不得改变索引、工作树或模型输入。进程可以直接修改文件，编辑工具调用数不能代表仓库变化。
2. 先验证空操作、官方参考解和无密钥工具反馈。使用 GitHub 独立运行器、断网任务容器和单独判题环境。只把公开任务及其执行所需内容发给 DeepSeek。产物记录白名单分类与计数，不输出密钥、原始对话、原生推理或工具参数。冻结后在隔离分支运行，主分支不变。
3. 基线 A 用 Decision 保留 2 组。候选 B 只切换已有 Checkpoint 8/2，超过 8 组后重建并保留最近 2 组，沿用既有工具展示契约。两版使用相同 worker、策略说明、真实 CLI 共享的 Task/Host、调用上限与判题。该对照衡量整种历史策略，包括回查声明出现时机。HTTPX 用于定位，另两题检验迁移。候选在读基线成绩前确定，不据成绩换方案。
4. 每版按 HTTPX、Tengo、Eicrud 串行各一次，最多 6 个位置、1,536 次 HTTP 尝试。每个位置 256 次请求、768 步，每次输出最多 16,384 token。沿用[官方高峰价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)按每百万 token 缓存命中 0.04 元、未命中 2 元、输出 8 元计算。单次试验累计 10 元或全程累计 60 元即停发，最后一笔可能跨线。无模型重试，服务、计量、隔离、身份或判题故障阻止后续付费。保留所有失败、未启动位置和已知费用。

### 事前回归验收指标

| 验收项 | 判据 |
|---|---|
| 自主交付 | 逐题核对相对起点的提交内容差异、外部 reward、新增和原有测试。HTTPX 为 108 / 1,404，Tengo 为 91 / 132，Eicrud 为 14 / 168。交付要求存在提交差异、全部测试通过、外部得 1、运行有效并正常结束。保留原始评分，工作区未提交部分单列。 |
| 采用条件 | 三题六个位置均有效，B 至少净增 1 道完整交付，含至少 1 道迁移题新增交付，无旧成功丢失、无原有测试回退。满足也只进入独立复测。单次抽样不能证明稳定增益。基线全过时另报同质量下调用、成本和耗时差异。 |
| 过程与成本 | 给出全位置和有效配对的分母、胜平负、首次变化和提交、重复与执行、停止类别、输入输出与缓存、耗时和每成功估算费用。中断和无效运行单列，不因已得分而改判。无交付时单位成本无定义。相同分数下成本上升不推荐。 |
| 回归边界 | 在真实 Git 临时仓库验证观测只读、空提交、暂存、未跟踪、提交后继续修改及失败。复核授权、整批拒绝、请求与费用边界、敏感内容不落盘。重跑长历史、上一阶段决策、用量统计、离线表和构建回归。不得把模拟历史、容器预检、原有测试或汇总脚本成功计为解题。 |

### 2026-12-21 执行与判定

**未达到交付条件，默认策略不变。** [逐题回执、费用与复算命令](../benchmarks/harbor/deepseek-long.md)记录六个位置和两次续接，仅推进从未启动的位置。两版均无提交差异，新增各 0/213，原有各 1,704/1,704。会话构造决策视图时资源不足 5 次，Chat 发送前超限 1 次。全部保留为无效，有效配对 0/3，无每成功费用。共 537 次已计量的 HTTP，按发出时段估计 7.91738436 元，全峰价 8.48788504 元。

**过程差异。** A、B 的重复提议分别为 457/1,002 和 141/847。B 的 31 次重建后决策中有 48/105 项重复，209 次带原生回执的决策中有 93/735 项重复。单题各一次，阶段不同，无法据此分配因果贡献。1,836 项实际执行中没有观察到持续的已跟踪改动。下一轮把调查转成第一处正确修改作为独立诊断，继续以未见仓库上完整有效的交付决定晋级。

## 71. 重复事件的索引容量（独立离线验证）

**目标**　在相同的索引和工作区预算内，令重复执行同一长命令的任务保留每条不同的回执，最终仍能回查早期证据。第 70 节已冻结，此项不上传实验分支、不更换候选、不追加付费请求。

**依据**　第 70 节 HTTPX 基线的 89 批动作中，179 次进程提议对应 84 组参数，全部工具有 352 项提议、162 项重复。下一次决策前会话报告资源不足。没有原文和分项错误，无法确定线上耗尽的是哪块缓冲区。保留批次、工具名和组间相等关系，改用临时文件和合成命令，只调整参数长度，本地可以稳定触发同类错误。附加 112 字节时，Decision 和 Checkpoint 首次被拒绝的索引分别需要 66,387 和 70,751 字节，限额 65,536 字节。延后重建不能消除随每次重复调用增长的索引。

**方案与取舍**　既有紧凑表示已经成功编码但超限时，同一工具较长且字节相同的事件键只保留第一份正文。后面的事件用 `key_from_record` 指向同一视图中有正文的那条记录。这是一项派生 JSON 表示扩展，增加一次定位，故原来放得下的输入一律保留原样。状态、顺序、独立诊断、原始输出和授权均不共享。唯一键或不同范围不能合并。禁止增加限额、重试模型、截断或替换已有失败。

**回归验收**　先用会话测试暴露旧行为。两种策略核对等于上限和少一字节、相近但不同的键、相同键不同结果、过期及越界回查。以相同合成脚本分别验证内存和 SQLite，附加 0、64、112、144、168 字节。对照可完成的轨迹要求输入字节不变。两种策略至少各新增一种能取回首条真实输出的长度。每份缩短视图须可逐字段还原，唯一长键仍可触发资源不足。回归已有决策轨迹、长链、一般构建和内存检查。本项只接受容量与证据正确性结论，不推断真实模型会据此主动完成任务。

**失败诊断**　设计时已观察到的两次在线中断都只知道 `MU_SESSION_RESOURCE`，最终有五次同类中断。只有编码方能区分已量出超限和未能编码。在 `mu_session_result_t` 末尾追加 `rejected_index_bytes`，使用方须重新编译。仅在必需索引已编码且最终超限时报告实测字节数，正常完成、可选详情超限及无法编码均为零。保留原错误码和结算路径，CLI 和实验 worker 只增加失败数字，不记录内容或重试。核对恰差一字节、共享成功、编码工作区不足和原先无此字段的记录。

**结果。** 在 HTTPX、Tengo、Eicrud 三组匿名基线序列上，受控回查从 8、10、10 组增加到 20、18、16 组，每题分母 20。共同的 5,532 次请求逐字节一致，446 次共享视图逐字段还原。剩余 6 组与另 4 个互异命令负对照仍明确失败。Qwen3-4B 只读末端请求，对直接键和共享键的答案均为 0/4。原版的长键对照无法到达答题请求，无法估计共享对阅读效果的独立影响。线上旧程序没有字节诊断，不据模拟结果追认具体缓冲区。

## 72. 长批次与 Chat 请求容量（独立离线验证）

**问题。** 第 70 节 Tengo 的 Checkpoint 在第 72 次模型调度报告 `request_capacity`。前 71 次已发送，286 项动作都有回执。第 66 至第 71 次 HTTP 的请求体从 135,113 增至 261,227 字节。计量父进程会重编码消息，日志长度不等于适配器编码长度。可以确认适配器在第 72 次传输前量到超过 262,144 字节。此时尚未达到下一次按组重建的边界。

**目标与方案。** 先验证现有选项能否解决问题。仅在离线装配中把已有 `decision_peer` 的模拟传输接到 Chat，沿用真实 `mu_run_command`、Task、Session、Host 和授权。固定 Tengo 的 71 组批次大小及参数等价类，全换成临时文件的真实只读操作，每组 1 至 8 个调用。禁用联网、不执行模型生成的命令。用 1024、2048、4096 字节三种读取长度，分别读取普通文本、每 32 字节一个双引号、每 8 字节一个双引号和每 4 字节一个双引号。后两种为转义压力。比较 Decision/2 与现有 Checkpoint 8/2、4/2、3/1、2/1。只比较整种策略。内存、请求与调度上限固定，不修改线上分支或默认选项。

**验收。** 清除首份文件后从后续请求中取可见引用，用 `read_evidence` 取回第一个值并逐字节比对。回查必须取得当次真实输出才能作答。核对每个已发请求的适配器实际字节、原生回执与重建次数、协议调度数、成功和失败。若无现有选项在不同负载下兼顾完成和低压时保持原生历史，再评估更精确的容量判据。不加大上限、重发模型请求或静默删除回执。该对照不替换真实运行，不能证明自主模型会主动回查或完成仓库任务。

**结果。** 同样的 12 组试验下，Decision/2、Checkpoint 8/2、4/2、3/1 和 2/1 分别通过 12、8、11、12 和 12 组。其余 5 组均在 Chat 发送前超过请求上限。每种策略普通 1024 字节对照的 73 次请求中，带原生工具回执的请求分别有 2、62、49、49 和 37 次。短分段可减少本组中断，也会在压力很低时提早重建。

## 73. Chat 追加容量的离线对照

**假设。** 第 72 节中 8/2 保留了较多原生回执但有 4 个场景中断。较短固定分段在低负载中也会提前丢失原生交互。先在一次性构建中比较一种按需判据，不修改已冻结的程序、命令行或默认策略。

**方案。** 只在无附件的 Chat 追加、完整批次已提交、标准 Checkpoint 8/2 还不要求重建且保留窗口能向前移动时询问适配器。当前已提交的原生消息数组与最新工具输出在下一份请求内必须同时出现。计算不含定义和外层封装的字节下界，输出中的引号和反斜杠分别经过结果文本和消息 JSON 的两次转义，至少各占 4 字节。这个下界已经超过适配器上限才允许提前换段。它可能漏报，不能作为发送许可。仍按原保留组数从真实来源构造证据。已提交原文不得修改，原生 ID 与私有推理仅留在适配器内。不读取 API 密钥、外发、增加预算或重发。常规策略和最终编码器仍各自检查完整性、来源和上限。

**验收。** 与第 72 节相同输入，至少新增一个完整回查成功且不能丢失既有成功，所有原来成功的请求流必须逐字节相同。每个首次分歧都要对应原版的真实发送前失败。记录仍失败的配置、额外重建次数和逐请求字节；另检查不同批次顺序和交换首值。只报告离线机械可行性。未经独立交付证据不增加产品策略或改变现有配置语义。

**首轮。** 正序与倒序分别交换首值，每种顺序、首值各测第 72 节的 12 种负载。原策略完成 34/48，下界判据完成 48/48。继续扫描接近上限的长度，检查是否漏报。

### 追加请求的长度复核

在 8/2 和原始顺序下，以 32 字节为步长探查三个压力段。原策略 29/56，字节下界 53/56。每 32 字节一个双引号、读取 4,064 字节，以及每 4 字节一个双引号、读取 1,792 或 2,112 字节时，容量下界漏报。只计原生消息和输出未包括工具声明、助手消息以外的封装与新回执的消息外层。

**验证方法。** 在独立的文本 Chat 试验中，用已经完整编码的请求长度加即将提交的助手消息长度，在完整批次后再用相同编码器量出新原生回执。限于追加时模型配置和工具声明保持不变的单任务路径。协议外只允许获得是否已量出超限，不导出协议正文。前后请求必须严格一致直到原程序无法发送。恰好等于上限不得提前重建，不能因编码失败推测超限，不重放工具或重新准备同一模型请求。对照原 48 项、56 项边界，另外改变消息内容、顺序和长度复测边界。只在隔离构建中测试。

**执行与边界。** 长度测量版完成 48/48、56/56 和另外 25/25 项，原 8/2 分别为 34/48、29/56 和 17/25。场景有重合。原程序发出的 8,050 份请求逐字节一致。7,952 次原生追加预测与实际字节相符，157 次提前重建。262,143 和 262,144 字节均按原样发送。262,145 字节时有三组可换段，重建后请求为 25,681 字节。只有一组可用时保持原拒绝，模型调度和已执行动作各只计一次。该原型未进入正式 CLI，不推断重建后必然放得下或真实解题率提高。

## 74. 重建后能否从正确证据走到提交

**目标和判据。** 第 70 节只能确定哪些动作重复，未保留工具内容。另在两个临时 Git 项目中各交换选择文件，令正确修改对象和应写值同时变化。固定 72 或 74 个真实批次，末四批读取说明和选择、运行相应检查并读目标。逐项验证失败和当前文件。Checkpoint 8/2 与 10/2 轮流处于重建首轮。另对重建输入只在 Qwen 本地模板把最后两组公开提议和结果分角色显示，核对可逆性。三组在首次自主决策时的模型配置、任务、工具、末两组动作和回执内容逐项一致。

固定 Qwen3-4B-Q4_K_M、8,192 上下文、贪心、每次 192 输出、最多 6 次自主请求。记录首次决策后文件、最终文件、改后相关复验、Git 提交、正常结束及整对完全通过。只有多一整对完整交付、无旧成功丢失且两个深度都有完整对，才进入独立复测。不把预设动作算成自主交付。各项目的两种深度不独立。

**结果。** 重建、追加、重建后分角色显示的首批正确分别为 5/8、7/8、8/8，最终文件和改后复验分别为 8/8、7/8、8/8。24 个位置共 100 次自主请求，3 次因请求数或生成上限停止。21 次正常文本结束，0 个提交。均未晋级。

## 75. 复验后的交付状态

**问题与验收。** 先完整执行 74 个批次，包含正确编辑和最新复验。任务分别要求提交本次修改、禁止提交并留待审阅。每题在相同 Checkpoint 8/2 和两次自主请求内比较原回执、加上只读 Git 状态、再加题目明确给出的交付形态。模型自行选择动作，操作者只批准题目允许的命令。检查真实的工作树、提交、执行、授权及结束，不能靠宣告完成得分。正反两侧均交付才算整对，候选须无旧成功损失、无禁止提交时的提交提议、多通过至少一对且覆盖两种项目。

**结果。** 三组按要求提交均为 0/4，要求不提交时的完整通过分别为 4/4、4/4、4/4。三组各 0 个完整对，未晋级。增加交付形态后，在要求提交的一侧有 3 次额外修改提议被拒。24 个完整位置共 27 次自主请求。另有 4 个本地启动在进程组退出 143 后缺少完整回执，用量未知，仅补未完成位置。无额外线上调用。

## 76. 未注册工具与参数无效

**假设与验收。** Host 校验未注册的工具名和已注册工具的错误参数时给出同一句英文反馈。选择第 74 节分角色显示、第 73 次请求接手、复验后提议了未知工具的四次。在同一预算下重新生成，仅对工具目录中不存在的名字与相应的无效回执配对，在本地显示动作未执行、已展示的工具名和通用命令入口。保留原回执，不改变真实注册、审批或执行。不得把猜测直接当指令执行。要求反馈前原始请求和原模板输入摘要均匹配、至少新增一整对完整交付且没有错误修改或额外拒绝。

**结果。** 四个位置各自前四份原始请求和原模板输入均匹配，提议的未注册工具分别是三次 `git` 和一次 `git_commit`。误用 `git` 的三次改用已注册的进程工具并完成提交。误用 `git_commit` 的一次改用进程工具后提议的命令不符合批准条件，未执行。共 21 次自主请求，完整交付从 0/4 到 3/4，按对从 0/2 到 1/2。额外拒绝触发停止，不采用此显示方式。按失败条件选择且使用本地模型，不能解释线上 DeepSeek 的失败。

**复核范围。** 第 74 至 76 节使用真实 CLI、Chat、Host、每动作审批和临时 Git 仓库，在独立的离线实验包保留脚本、输入摘要、分类回执及计数。52 个正向流程、13 个反例和 16 个反馈边界对照均通过。无额外付费请求。没有保留模型生成原文，复算可重建前缀与判断，不能用摘要还原一段生成。

**回归。** 默认、无存储、完整发布和 Clang ASan/UBSan 分别通过 4、44、100 和 100 项。103 项线上试验相关的离线单测及 15 项 Harbor 本地代理测试通过。19 张历史表、六份长程试验记录、24 个长链对照和第 68、69 节的冻结轨迹均已复核。线上结果、确定性回查、指定位置接手和从头解题分开报告。

## 77. 从工具证据到陌生仓库的自主交付

**预期目标**　在同一个模型、任务、工具权限和预算下，只把问题和起始仓库交给 μ。让它自主发现故障、取得必要原文、留下第一处正确改动、在最后一次改动后运行相关检查，并按用户要求提交或保留工作区。以未用于调参的仓库通过独立验收的数量增加为目标。

**基线与边界（2026-12-21，实施前登记）。** 冻结第 76 节结束时的工作树，排除个人文件。上一轮两个线上组各 0/3，六次中断，有效配对为零。不得把它们当作新版的配对基线。旧授权中的六个付费位置已全部消耗。先用已有的本地权重与离线判题，不写远端、不使用云端密钥。若需要新的付费或公开分支试验，须有新授权。线上结论与本地结论分开。

### 研究方向

1. **信息最初在哪里消失。** 先核对进程的原始输出、第一次回执、压缩后的历史引用和当前文件。上一轮固定动作中，成功命令的第 2,049 字节已在回执生成前丢失，非零退出能保留末段。验证能否复用已预留的末段和缺口字段。保留首段、两路流、退出状态、截断标志和权限，不把片段拼成全文。按动作计量截断、末段是否存在及缺口，禁止发布原文或参数。即使捕获完整，仍须验证模型确实据此行动。
2. **连续工作为何提前中断。** 分别测量必需索引和原生 Chat 请求。先在冻结输入上定位首个失败。用同一协议编码规则评估追加空间，仅当确已超限且能移出完整批次时才考虑提前换段。现有配置按组保留的语义不能静默更改。协议细节不进入 Host 或微内核。不加大限额、丢回执或重试。记录缩短历史是否带来额外重复、错误修改或旧成功丢失。
3. **模型在何处停止推进。** 区分已看到线索、已读取目标、首次正确修改、复验、提交和结束。用真实模型从头运行，观察决策所需事实缺失、工具名错误、参数错误、权限拒绝和提前结束。仅针对复现的缺口做单因素对照。错误反馈不能把不存在的工具当成另一条命令执行。不自动替模型选路径、修改、提交或补做复验。
4. **怎样避免再一次只通过局部回归。** 开发与留出项目分离。同题互换决定答案的仓库事实，另用未参与开发的真实项目测试迁移。检查任务按用户要求选择提交或保留修改。独立判题器在被测进程之外检查具体效果、范围、交付方式和旧功能。分类反馈不能向模型提供隐藏答案。

### 达成计划

1. 冻结代码、判题协议、输入清单和预算。先核验空操作、正确解、错误目标、错误内容、改后未复测、误提交、漏提交、检查后再改和中断。复现旧程序的问题，保留旧输入和第一处分歧。增加新试验前记录该试验的假设、对照和止损条件。
2. 先用真实 CLI、Host、工具与本地响应完成确定性回归。并行启动本地模型开发组的原版轨迹。每项修正先有失败用例，再在原预算内实现、复测。各候选单独比较，组合必须说明必要性。没有证据支持的策略保留在隔离实验中。
3. 用同一权重、采样参数、初始树、题面和授权比较。开发任务至少两对，独立留出至少两对、覆盖两个项目，另选至少两个未调参的现有开源项目做迁移检查。具体实例、版本、划分、生成上限、命令白名单、评分方式在相应首次模型试验前固定。冻结候选后只比较一次留出组。若失败，先追查机理，已看过的留出组只能进入后续回归，下一代须换新项目复验。
4. 运行仓库原有回归、发布构建、内存和未定义行为检查。逐项列出收益、回退、中断和成本。把计划、实现、可重复的判分及实验数据交付。不得把采样中断、预算用完或无交付从已启动分母移除。

### 验收标准

| 层次 | 必须满足的证据 |
|---|---|
| 工具与回查 | 固定相同命令，交换最后一个字节，在 Decision 和 Checkpoint 下经过 71 个干扰批次后，回查与初次发布逐字节相同。2,048 和 2,049 字节的对照均可分辨。删除或替换文件后仍能区分原值和现值。再测双流、二进制、缺口与失败生命周期。短输出、已有失败末段和授权无回退。不能声称任意长输出可完整恢复。 |
| 容量 | 第 71 节 60 组至少保持 54 组正确回查，旧成功零损失。独立键不合并。第 73 节 48、56、25 组重叠扫描分别验收，所有原成功的请求保持逐字节一致。测量版应消除能移出完整批次的已证超限。等于上限不提前切换，无法移出时保留显式失败。作用域、请求关联、取消、预算与记录完整性均通过。 |
| 自主交付 | 从第一个决策开始不预设动作。每次必须有正确的实际修改、改后的相关检查通过、符合题意的 Git 状态、独立测试通过、正常结束。误改范围、未授权执行、固定收尾、伪造提交、旧测试回退均否决。只完成子步骤单列。完整一对要求互换事实后两题均过。报告每个已启动位置、有效配对、请求、输入输出与用时。 |
| 采用 | 开发组先有完整交付净增。独立留出组至少多通过一整对，至少两个项目实现完整交付，无旧成功损失、无额外拒绝或越权。真实开源仓库单独验收，至少净增一道完整交付、全部位置有效且无旧成功损失，才声称真实仓库交付改善。单轮通过仍需独立复测才能切换默认策略。任何核心机制或诊断的确定性修复可按自身契约单独交付，不得折算为解决率。 |
| 交付回归 | 默认、关闭存储、完整 Release、Clang ASan/UBSan、现有离线模型与 Harbor 测试、历史表和上一轮长程证据全部通过。关键失败用例保留，测试新功能时覆盖边界和负例。兼容性变更同步设计、头文件、用法和测试。 |

## 78. 重复事件的诊断文字与原始回执

**目标与依据**　第 77 节复核第 71 节的六个剩余失败。附加 168 字节、同一批次和权限下，首次超限分别要 66,489 或 65,730 字节。共享长事件键后，许多行仍各自带有完全相同的多字段进程诊断。每次输出未必相同，仍需能逐条定位。

**取舍与计划**　不增加 65,536 字节上限。仅在原有两种必需索引均已量出超限时，允许已有 `key_from_record` 的行用 `detail_from_record` 指向同一条显式来源。要求工具、键、状态及足够长的描述文字均完全相同。记录号与状态始终直接展示。描述相同不证明原始输出相同。不同键、不同状态、短文字及无显式来源时不共享。保留字节相等的已有请求，不引入新授权、回查或重新执行。新增一个派生视图字段的代价是消费者须理解引用，故只在本来会中断的位置启用。

**验收**　先复现旧程序临界拒绝。构造原始输出不同但诊断相同、相近诊断、同键失败、跨工具、越界及过期引用。两种策略按精确上限和少一字节验证。复测原 60 项和 4 项唯一键，要求旧成功零损失、有新增成功、每个旧请求逐字节一致、每个新增视图展开后与独立的短参数对照逐字段等价。四项唯一键须仍明确拒绝。发布构建和内存检查均通过。另按第 73 节重跑原生 Chat 容量对照，继续隔离测量版，未经独立交付证据不切换产品策略。

## 79. 从模型要做的决定重新设计工具

**用户修正（2026-12-21，设计先于实验）。** 尚未发布，允许从头设计。第 78 节的单字段优化暂停，保留失败作为对照。第 77 节的交付判据不降级。工具末段开关和新增计量先作对照仪器，是否保留在产品中取决于设计和证据。

**预期目标**　用户给出目标、权限和起始仓库。模型可以低成本看清项目结构与实际内容，独立判断事实来源、应修改的对象和验证方法，修改后获得能证明效果的反馈，并按要求交付。没有用户要求时不能自行提交。观察模型首次走错的位置。工具响应、动作成功和最后一句话都不能代替外部验收。

**从任务反推接口**

- 发现阶段要回答“哪些对象存在，具体内容是什么”。只给名称会迫使模型猜关键词。搜索只适用于已有文字线索，零命中只说明在已覆盖的范围没有这一串字。目录、文件、文本检索应在明确的只读边界内给出可用原文、出处和未覆盖范围。模型选择路径或匹配范围，不能由评测器选择答案文件。不得隐式展开用户未同意的内容。
- 行动阶段要回答“改哪处、依据是什么、是否实际生效”。需要完整可复制的原文、显式的写入对象与预期旧内容、可核对的结果。授权由 Host 决定。读过测试文件不构成修改它的授权。诊断、预期、实际与执行结果各有自己的来源。一次工具调用不能自动连带执行后续验证、重试或提交。
- 复验阶段要回答“做了什么检查，检查的是哪次修改，证据是否完整”。退出状态和输出范围分别表达。长输出属于带有范围的观察。没有取得的字节不能由记忆推断。历史观察要能指向自己的回执，不能充当当前工作区的证据。
- 事实记录与模型读物有不同的使用者。前者供授权、审计和重放，必须精确。后者用当前模型可以直接利用的名称、文本和操作结果表达同一事实。两者只从一次真实执行派生，保留来源与失败。协议私有字段和凭据不跨边界。允许淘汰旧工具形状，保留内核、Host、权限、取消、预算和记录契约。

**研究方向和顺序**

1. 检查首批真实失败。在当前工具的结果中，模型看到了目录和空搜索，仍重复换扩展名。只加通用工作提示后出现读取验证脚本再试图改它的错误提案，旧文本还带有回执序列化的转义。区分没有取得原文、表达妨碍理解、错误选择、参数不合法及缺少效果反馈。
2. 以第 76 节 Checkpoint 8/2 为基线。先隔离同一份事实如何呈现，分别只换原生工具观察的表达、只换操作说明。再独立评估改变发现单元，比较逐路径定位和显式按范围同时查看多个文件，对受权限限制或容量不足的范围返回真实覆盖。模型自行决定每次调用和写入。任何方案都不得按试题、文件名、隐藏值或用户措辞选择工具或拼接解法。
3. 只对能解释不同错误的机制做组合，未显示进展的实验保留记录并停止扩展。用第二套本地指令权重独立核对模型因素，同一配对内权重、模板、工具权限、起始树、预算和判题器固定。按第 77 节登记开发、独立留出和开源迁移。公开摘要需区分本地模型接口原型、真实 C 实现和历史云端实验。
4. 如有候选移入 C，优先让一个模块拥有工具描述、输入语义、观察与失败，所有路径通过真实 Host，不继承仅为兼容而存在的开关。先验证权限、信息范围、取消、清理、上限和回归，再复测真实模型。若收益只来自更换模型，不能算作工具收益。若新设计带来退步，保留对照和失败，不强推默认迁移。

**验收与止损**　每个自主位置记录实际读到的证据、第一次正确修改、最近一次修改后的真实检查、实际 Git 形态、提前结束、拒绝、请求与用时。任务级和整对级必须满足第 77 节。误写、越权、过期核验、重复执行和遗漏失败均不可接受。机械指标最多解释作用点。新增能力独立验证在授权、相同来源和相同上限下能否给出精确、可用的结果，记录额外信息成本，无法证明收益的机制留在实验目录或撤回。

## 80. 一次工具观察必须能回答其来源

**目标和依据**　按第 79 节重新检查现有能力。直接执行、用户批准后分页取日志、从任务记录回查已经发出的页，分别对应当前动作、仍然存活的资源、历史事实。现有 `--jobs` 已有有界缓冲、页和独立审批。单任务的历史提取器对成功的 `read_job` 只尝试显示文件扫描才有的 `complete`。原始页含日志句柄和区间，流名只在对应请求中。若请求离开原生窗口，模型可能无法分辨两个同长度片段的来源。先验证这是否确实使正确答案不可区分。

**设计取舍**　沿用一次实际调用的请求和回执。让历史索引表达来源、取到的区间、当时的末端和缺口。对同一日志的两次观察保留两条独立事件及原记录号，不以当前句柄的有效性代替历史的可回查性。结果中的字节只保存和回查原回执，不额外复制正文到索引。流名由产生动作的请求决定。拒绝、传参错误和过期都不能产生成功页。实现放在拥有本地观察语义的适配层，不引入新指令、新权限、自动续读、隐式日志发送、跨层缓存或第二套账本。原有证据可重建，通用内核、协议和 Host 不解释日志。

**实施顺序与验收**

1. 在临时工作区生成两路等长输出，前缀完全相同。只交换流的末字节以及两次读取的先后顺序，令原回执正文顺序保持不变。对两次读取分别授权，交替使用决策视图和分段视图。再执行一个前台命令使旧日志失效，干扰至少 71 组。检查旧程序模型实际能用的索引和可取回的页能否决定答案。不得取用判题器保存的动作或已失效的日志。
2. 确认有损后先写失败用例，再实现最小充分的来源契约。新程序仅凭已发送的观察定位用户指定的流和区间，回查结果逐字节等于首次发送的页。相同输入下 stdout 与 stderr 互换时答案都应随之改变。两种历史、内存和 SQLite 一起验证。检查分页、覆盖、空页、错误、审批拒绝、过期与请求关联。旧句柄不能因回查重新生效，工具不得重复执行。检查增加的索引开销。
3. 保留第 77 节固定过程的末段原型和结果。既有日志能满足有意识的按需访问时，且自主交付未证明固定末段有增益，不在产品叠加末段开关。工具的确定性证据和模型主动使用它的能力分别验收。开发和独立评测的工具范围维持冻结。

## 81. 区分事实内容的成本和重复表示的成本

**依据与目标**　第 80 节把来自哪一条流、实际取到哪里保留在独立记录之后，普通 672 页已能走通。每一次都存在已覆盖缺口时仍会耗尽索引。第 71 节另有 6 个在原有共享键下失效的固定轨迹。逐条缩短诊断会把大小问题转移给下一个工具。先检验有多少空间消耗在每一条记录重复的结构上。不得引入第 78 节暂停的诊断引用。

**研究方向**　记录号、工具、实际状态、参数键和诊断必须能逐项还原。顺序来自观察提交次序。模型仍可凭当前修订和自己的记录号取回原回执。比较对象逐条声明字段与只在表头声明一次字段。先评估完全直接的值，再评估沿用已有的同工具长键共享。两者都不共享诊断、状态和记录号。分组重排会改变读取时间先后和相近结果的辨别成本，暂不采用。表格降低编码开销也可能增加模型读错列的风险。

**计划**　从同一批实际 C 回执测量表示成本，按已有轨迹的可证明等价输入估计尚未能发出的请求。任何估计都必须用独立的 C 实现与真实 CLI 重放验证。若能解释缺口，在隔离的 C 构建中以统一的数据表示试验，不落入按工具追加补丁或不断嵌套的降级路径。普通构建与模型开发候选维持冻结。

**验收**　先检查表格反向还原后的全部历史事实、次序、状态、记录身份、回查字节和权限。第 71 节成功组不能损失，须有新增成功。另一组 480、600、672 页，以及带真实覆盖缺口的双流页，均需保留每条独立观察。参数各异的输入不得被合并，超限须在发出下一请求前明确失败。列出完整请求、可见摘要和阈值，区分原程序、测量与隔离构建。位置编码若需要改动公开格式或使模型更难读，在迁移、容量、交付和模型读回质量独立得到证实前，保持实验状态。

## 82. 从一次零命中检验发现工具的语义

**问题与目标**　同一题改变仓库事实后，第一套指令基线的两对轨迹均在猜文件类型。第二套指令权重的原版对照每个位置都发出了 20 个请求，互换事实前后每一对的模型输入都相同。对一个已经结束的搜索，下一次决策至少需要知道有没有可供检索的正文。只有“扫描了几个目录项、几个命中、是否完整”可能不足以区别文件范围选错和已检索文件内没有这段文字。

**研究方向**　工具的语义单位是一次在明确范围内取得的观察。请求指明适用边界，遍历、可用输入、命中和未覆盖区域分别解释。先用可判定的反例验证。两个工作区各有一个同样大小的文件，只改文件名让其中一个不属于给定范围。检索同一个在文件里不存在的字面量。完整扫描零命中时，能否从原始回执和历史判断本次实际在几个文件里搜索过。换成空文件、非法文本、间接链接、同名目录、超限、截断和多次命中时仍须准确。

**计划**　先保留失败，再在隔离 C 版本只改变返回的事实。新观察报告实际进入字面匹配的文件数。空文本也算，未检查的路径、仅被枚举、被过滤或无法作为文本取得的文件不算。同一文件多处命中只算一次。完整性、首个缺口和权限原义不变，不增加访问、补做搜索、猜测路径或提供自动化解题建议。对照以原有工具说明、必填参数和原有长程策略为准。检查模型收到的回执、回查与摘要空间，不用增大限额吸收成本。遇到与已有线格式或容量目标的冲突先保留实验，不能把旧证据改成新程序的通过记录。

**验收**　真实 CLI 成对输入必须从相同回执变成能判断有效搜索范围的不同回执，既有命中、缺口、拒绝与扫描预算不能变化。独立核算对短期和长期历史的影响。自主开发只用 2507 和原有四个位置，从头一次，完整通过、旧成功损失、错误修改、拒绝和预算依第 77 节判定。不根据本次结果继续调参。即使补全来由，若模型仍不用，不能把修正计作交付率改善。

## 83. 让获准返回的页本身说明来源

**问题与决定**　第 80 节的隔离版能从当次动作和结果合成有来源的索引，旧版及该隔离版的原始日志页都没有流名。索引能让模型选中一页，随后 `read_evidence` 单独返回的原文却仍不能说明来自哪一路。两种等长输出按相反顺序读取后，相同的句柄、偏移和内容无法唯一确定来源。来源应由实际产生这次观察的工具写入。索引负责定位，不能成为还原原文语义的必要外部状态。

**生效契约**　成功的 `read_job` 原始 JSON 页携带 `stream`，由实际获准读取的那一路确定，仅允许 `stdout` 或 `stderr`。PTY 仅有合并后的 `stdout`。不改变调用参数、访问范围、偏移、覆盖或审批。其他操作和未成功的观察不能产生页。历史投影核对已匹配动作与页的句柄、流名、请求偏移和范围，按第 80 节表示。该变化增加了原始页的一个必备字段，不把缺失该字段的旧字节伪装成新页，也不改写已经保存的记录。第 80 节曾用同一个无流名页配两路动作的构造器只用于复现旧问题，新的正例必须各自携带来源，互换后应明确拒绝。

**验收**　先在真实原始输出和回查输出上复现缺少来源，再修正生产者。覆盖两路各自的原文、PTY、空页、覆盖、相同内容、最大偏移、错误、错配和既有日志失效。独立检查首次给出的页与回查逐字节相同，每页只读一次且须单独批准。复测四种历史与存储组合和 480、600、672 页，从原始回执和索引两头核对额外开销。若用量冲突，先解释实际不足的预算。不得为通过测试而删掉来源或提高预算。

## 84. 哪些决策属于模型，哪些属于工具绑定

**依据和目标**　第 75 节中，模型在已经正确修改并复验后，要求提交的四个位置都没有交付。即使提供 Git 状态和交付形态，结果也不变。第 76 节四个因误用工具而筛出的例子中，三次把程序名当成工具名，一次把程序和子命令连成工具名。第 79 节中，单独改目录、改两种过滤、增加单层浏览各有已正确复验但未按要求提交的开发位置。还存在从未提议提交的情况。错误映射和压根没有行动的动机是两个不同的假设。

**设计取舍**　进程执行器需要完整 argv，模型未必需要用同一种操作表达所有程序。比较统一入口与在模型接口中明确声明可直接请求的程序。后一种仍保留通用入口。每个已声明的操作只有一种含义，模型给出工作目录和不含程序名的参数数组，宿主看到包含程序名的完整原始命令，每次仍分别授权。第一项只研究 Git。两侧都不预填子命令、消息、选项、路径或判断何时提交。同样的操作在禁止和要求提交的两类任务中都可见。工具出现不产生授权。没有已声明程序时不能因模型恰好写对程序名而代为执行。不对错误名称作回退、纠错或自动重试，不把执行器的权限判断移到模型侧。

**研究顺序**　先在隔离的本地模型适配器验证可逆的命令表达和真实批准后的效果。正式执行、回执、历史、权限、审计都只使用展开后的同一动作。保留可执行文件和模型收到的声明分别对应的摘要。缺失声明、重复字段、传入程序名、错类型、额外字段、空数组、超限、拒绝、命令失败与成功都要有对照。用相同的第一组开发仓库，逐个真实执行到已修改并复验的决策点。同道题只切换提交与禁止提交的要求，两种模型接口各取一次实际决定。两类要求分别验收。若不能在至少一对上既做到提交也做到正确保留，或引入越权、额外拒绝、原成功损失，就停止扩展。固定前缀结果不得计入自主交付。

**验收**　只有独立决策净增且满足正反约束，才单独跑从头自主和更长任务。沿用第 77 节。若前序发现阶段不能到达行动决策点，只有已单独证明能促进该阶段的方案才可组合，并须补全两个单因素对照。未通过全链路和全量权限验证，不向产品增加任何命令别名或 Git 自动化。

## 85. 更换模型后的长程证据

**问题与目标**　只在一个小模型上反复改写描述，容易把一套权重的习惯当成工具的普遍缺陷。此前固定前缀的长程任务由测试安排了大部分动作。现在增加一个擅长代码的本地模型，把长程定位、修改、复验和交付的决策全部交还给模型。仍须有独立的因果对照和任务效果。更换权重的差异不计为接口收益。

**计划**　使用固定摘要的 [Qwen3-Coder-30B-A3B-Instruct](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct) 及[量化文件](https://huggingface.co/unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF/tree/b17cb02dd882d5b6ab62fc777ad2995f19668350)。仅在下载完成并核对整文件后本机离线运行。先把内置模板的回复格式接到同一套本地传输，不更改产品的 DeepSeek 接口。做真实工具声明与示例调用的往返对照。拒绝畸形、多义、重复参数、尾随文字和截断批次。不修补命令，不把拼错的工具名映射为其他工具。记录模板和实际输入摘要，绝不发布模型原文。

**研究方向**　用短开发对照区分命令表达、找不到证据、实际判断错误和交付不完整。另建独立的长程开发任务，一个真实 Git 工作区内有多步且彼此依赖的工作，必须在真实命令反馈后继续推进。已出现过的项目只能作开发诊断或同一干预的跨权重复核。长程题和真实项目的清单、命令权限、次数、生成上限、模型和判题规则分别在采样前固定。不得从答案选择下一份数据或调用工具，不在程序内替模型循环到正确结果，不把历史回放长度计入自主请求。不同接口独立开局，沿用原有进程、授权和资源上限，实际时间与输入成本另列。

**验收**　自然产生的有效模型请求数、已看到的项目证据、重建次数、每次可核实的工作区变化、最后一次变更后的完整复验、Git 状态、正常结束与真实项目新增测试都单独报告。长程题需实际完成至少 32 次自主模型请求，并跨越多次 Checkpoint 重建，提前完成的正确修复只记任务通过。另检验 64 次及以上的自主序列。阈值不通过时不得为延长轨迹引入无关操作。采用与外推沿用第 77 节。不追加付费推理。

## 86. 执行结果、检查结论与副作用

**问题和已知边界**　第 83 节补做不同退出码与存储的组合时，命令退出 7。SQLite 保留了原始回执，单独批准的日志页也能读取，但批准下一条命令后，在真正执行前按[未核清副作用契约](memory.md#91-执行顺序)停止。上层只按工具调用失败或进程退出码分类，容易把“测试找到了错误”“进程没有完成”和“结果产生了未知影响”算成同一种阻塞。原先的单任务测试和真实 Harbor 任务并不一定使用相同的存储路径。

**研究方向**　检查信号和影响的可判别性。在受控临时目录里交叉改变退出码与真实文件改动，保留相同的命令、控制台输出、审批和后续请求。比较当前程序在内存与持久化、Decision 与 Checkpoint 下，第一次命令的结果和可能的影响、下一条只读观察、下一条已授权修改及最终文件。另按初评的九条命令与四个参考客户端的已存证据比较。覆盖失败后有可读证据、缺少证据和结果明确仍有影响的情况。检查既有长程实验的实际入口，不对没有走过这条路径的失败作归因。

**实施与取舍**　首先保持所有失败回执、待核对记录和每次授权。证明正常退出和非零退出是否各自可能留下写入。若不能从既有事实推导影响，禁止按非零退出、工具名字、关键词或模型声明自动解除保护。优先在明确分隔的验证环境研究把用户授权的验证及其结果作为独立观察。一个验证适配器必须能说明限制了什么，副作用未隔离时仍按普通命令处理。不能从本地演示推断一般命令安全。是否还需单独的操作入口，取决于试验证据与现有可用能力。

**验收**　核对每次效果、真实批准次数、观察与停止位置、历史回查及存储恢复。待核清时只读核对必须可用，后续副作用必须阻断。不降低当前安全要求。若尝试独立验证环境，须同时检验真失败、真通过、故意写入、缺失命令、超时与无法隔离，覆盖对照中最终工作区字节、Git 变更与审批一致性。不得把环境故障或未运行当成通过，不能把自动续跑或测试人员代为核对计作自主能力。

## 87. 让日志提供方拥有页的解释规则

**依据与取舍**　第 83 节选择用带流名的历史页恢复来源。复查时发现，应用代码和工具代码各自解析一次请求。应用对 `limit` 只检查正值，工具最多接受 4096。索引还可能接受内容为空、范围却声称取到四字节的组合。正常生产者不会主动发出这种组合，需先用最小错配输入验证，不把构造的情况当成已发生的线上数据损坏。继续在应用补一份长度、转义和覆盖规则会引入第二个维护位置。

**实施**　作业适配器同时拥有日志页的编码与解读。使用现有参数解析和原始区间计算，给调用方返回该页属于谁、原始字节范围及采集状态的值副本。不查询当前日志、不复制正文、不引入新的请求或回调。单任务应用只决定如何用这些事实表示历史。接口限于本地作业模块，不改变微内核、Host、现有注册项和模型可见格式。

**验收**　先复现工具与索引判定不一致，再验证超限、错误来源、矛盾区间、转义截断、非法字节、回执缺失、末端溢出、空页与二进制。真实页在日志失效后仍可解读，拒绝和失败不能成为成功页。正常输入产生的摘要和回查字节不变化。重复第 83 节的长程、容量、存储、编译、内存和未定义行为检查。

## 88. 模型如何决定继续工作或结束

**问题**　同一份已正确修改并复验的工作区上，第 84 节首个项目的四组配对中，要求提交的两个位置在两种接口下都直接结束，未向 Host 提出任何动作。知道 Git 程序的名称不足以解释这一行为。现有接口一次生成其实做了两次选择。模型先在撰写答复与发起调用之间选择，然后才选择具体动作。第一步选了撰写答复，后续操作就失去机会。

**设计假设**　在本地模型适配边界，让完成报告和其他提案处于同一项选择中。模型可以立即选择结束、报告未完成或请求任意已声明动作。使用同一套提案表示，测试“先在行动与写作间选择”是否造成提前结束。结束只表达模型决定返回报告，不能证明目标实现。它不是本地工具，不获取工作区访问或其他授权。普通操作继续走同一个真实 Host。不能从报告里提取并执行命令。

**计划**　第一组为第 84 节未绑定程序名的原模型。第二组只提供明确的结束选项，保留普通文字结束。第三组提供完全相同的选项，在本地模板中预置所有选项共同的调用起始标记，选项名、参数和正文仍由模型选择。明确标记这是一种实验性的约束生成协议。保留原始用户问题、历史和全部工作区授权。只有唯一有效的结束提案可转为普通最终答复。混合批次、畸形参数、伪造嵌套动作和截断均不得触发操作或续答。终止后不得补做命令。不增加生成次数，不以判题器决定合法的下一步。

**验收与止损**　先核对正确修改后的提交与禁止提交两类要求、实际效果和拒绝。若不能净增至少一整对、保住所有原成功且无新增拒绝，就停止这一方向。若只在给定流程后有收益，须再按第 77 节实际从头工作。没有独立项目和真实仓库证据，不修改产品协议。实验不新增正式工具，不把标记本身计作用户工作，不把约束解码误称为模型自主提议的命令。

## 89. 重复执行的历史应当怎样组织

**问题与目标**　第 81 节的五列表在 60 组中全部能回查，并能容纳 672 条带缺口的日志页。表格解码可恢复全部事实，但本地 2507 在 8 个表格阅读位置均未取对指定命令的最后一次结果，原对象中已有至少 3 个位置答对。以清晰可用为约束，重新选择索引单位。存得下、能精确还原、模型找得到，三者同时满足才有价值。

**研究方向**　取回旧结果时要从来源找到同一次或最近一次观察。把同一工具和完全相同的参数键放在一起，出现过的状态、诊断和记录号仍逐条显式命名，各次取样保留发生顺序。没有键的工具只能按工具列出独立观察，不能假定其参数相等。跨组的时间顺序可通过原记录号恢复。第 81 节曾暂缓重排，因为相邻不同工具的因果关系可能更难读。本轮必须加入跨来源顺序的独立负对照。禁止合并诊断、把同键结果当作相同或截断独立键。

**计划**　先在原始实际输入上估算两种结构的字节量。一种是每个来源一个显式条目和具名观察序列。另一种先按工具归类，再按键归类。选择一个能覆盖目标且额外结构最少的表述。如两者做不到，记录失败并停止。身份按原始字节，不猜参数的语义等价。实验构建从第 87 节重建，以一个表示代替扁平表或多级兜底。原产品保持冻结。对采用场景单列只在需要紧凑表示时变更的影响。

**验收**　请求内反展开后，全部事实、时序、引用和原始回查应逐项等于实际来源。第 71 节 60 组需要净增、旧成功零损失，另外八条独立键压力必须按真实容量终止。第 83 节 480、600、672 页及带覆盖的 672 页都要通过。模型读者使用原先相同权重和输入问题，保留所有原成功且至少增加一整对。跨来源的早晚问题必须无原成功损失。未通过不进入产品。不把同一批开发题上针对已知错误的诊断当作独立迁移。

## 90. 打开工作区时的可见事实

**问题与目标**　开发首组原版 4 个位置共 80 次请求。同题换掉决定正确答案的仓库事实后，两对的输入序列在各自 20 次请求中都没有产生分歧。模型以文件类型猜测代替打开项目。另加一个目录工具也未使开发组通过。把用户打开目录时已经可以取得的最少信息作为任务的初始观察，测量能否让首次决定就基于实际项目。交付仍以工作区为准。

**设计取舍**　用户授权打开工程后，一次目录观察和每轮接收的工具反馈都是可追溯事实。初始观察不依赖模型猜一个过滤表达式。只在隔离版本中由调用者显式选择附带根目录，且必须具有搜索范围。复用现有的单层目录补全函数，以打开的工作区身份和取消条件读取，附带排序后的原始名称、目录标记和覆盖缺口。路径作为不可信数据，禁止代替项目指令、后续状态或审批。不包含任何文件内容、下层路径、目标提示或按任务猜测的权重。不伪造历史，不执行预设模型动作。代价为额外的一次扫描、暴露若干原本可能没查的名字和每个请求里的字节。无选择的用户保持原行为。

**计划**　先在无权限、空目录、仅含隐藏项、链接、特殊字符、超过 128 项和正常混合目录检查首请求，逐项核对附带与省略时的行为。用真实 C 任务装配、同一模型协议和原有审批。固定第 87 节产品构建和仅有初始观察的实验构建。用同一个本地 2507 从首个决策开始、独立运行两套已知开发组。核对之前的基线可否逐字节复用。若有不同，重新登记并重测，不沿用失配数据。

**验收**　首请求中初始目录不得暴露对内解答，后续换事实须实际改变观察与修改。每组四个位置都要完整可判，两组分别有完整交付净增，无新增拒绝、无原成功损失。通过后才可冻结此唯一候选用尚未采样的 B 组验证，再按第 77 节独立判定。失败后不通过增加初始文件正文、选取重点文件或改写模型指令来补救这一组。

## 91. 按工具、请求与实测结果定义一个历史对象

**依据与边界**　第 89 节已停止。按请求聚合时超限 6/60，先按工具再聚合超限 2/60，带覆盖缺口的日志四组都超限。五列表虽然存得下，读者精确答题却从 4/8 降至 0/8。必须兼顾人能理解的操作身份与一条结果的独立性。先明确要表达的三个对象，再测量这一种表达。不继续试列宽、短字段名、去掉状态、拼接诊断或替换个别工具的编码。

**设计与计划**　按工具存放一组请求。每个请求保留一次完整、精确的参数键，按字节区分。没有键时只在工具下列观察，不能推断请求相同。每次实际观察都有公开记录号和一种结果。成功、执行错误或拒绝分别以 `ok`、`error`、`denied` 为唯一结果标签，标签的值为该次可见的原始诊断或显式空值。由结果标签同时表达类型和对应内容，不存在“一个状态加上另一个自称成功的字段”。同一请求的不同结果永不互换。记录号保留跨来源时序。此结构用作独立的整套表示，取代组内间接引用与重试编码。原始记录、来源权限和 CLI 都不做产品迁移。

**验收**　先在完全相同的 80 批回放上用独立解码器验证预估，任一批超限就停止。通过后在隔离 C 构建做 60 批序列、8 批独立键压力、20 批日志、专门的错误和拒绝归属及完整原文回查。每步展开后逐项相等，独立键不得丢失或强行通过。阅读对照复用第 81 节的 8 个原始请求，增加四个跨来源顺序问题。预先固定每道题、答案、模型、预算和顺序，禁止丢失旧成功，要求同来源净增至少一整对、跨来源没有旧成功损失。任何一项失败就结束本轮历史表示选择，不再试其他排列或变体。原版的已知容量缺口保留在正式报告内。

## 92. 路径选择与观察用同一套规则

**问题**　现有接口把目录、是否递归、文件名匹配分别放在不同参数里。相同的目录和匹配串，在列名字和搜内容时还会走不同深度。上轮打开目录后，已实际看见子目录名字，仍有模型将 `titles/*` 作为单独的文件名过滤条件、将目录当作文件、试图修改只给出规范的文件。最后一项属于判断问题。这里只检验前两层可确定的接口问题。增加打开时的根目录快照未产生正确修改，已撤出。

**设计决定**　从“要观察哪个范围”和“要取什么事实”反推输入。用一个工作区相对路径表达选择范围。`.`、`src/` 列直接子项，`src/name.txt` 表示精确匹配名字，`src/*.txt` 表示单层匹配，`src/**/*.txt` 表示递归匹配，根目录递归写 `**/*`。两个操作共用一种选择语义。`find_paths(path)` 返回名称与类型。`search_text(path, query)` 只在同一选择范围的普通文本中作字面搜索。文件读取继续要求明确的路径与字节范围。两个工具都不再要求猜一次额外文件类型，保留精确筛选和递归。严格结构下每项声明仍必填。没有命中、扫描不全和没有权限仍是不同结果。

**边界与代价**　只在隔离构建替换整个查询契约、校验和工具声明。权限、目录稳定性、取消、配额、内容检索和失败均由原有遍历器执行。唯一允许递归的符号是文件名前单独一段 `**/`。不展开 shell，拒绝上级路径、隐藏目录、其他通配目录、空字段、含糊的保留符和多余参数。包含保留符的字面目录无法用这套语法进入，需要单列为设计代价。旧的可调用形式不与新形式混用。不开启根目录快照，不补写或猜测调用。

**验收**　先验证同范围列名与内容、单层和递归、带 Unicode 的相对路径、精确匹配、无权限、显式指向依赖目录、输出不完整、旧结果逐字节等价及不合法请求。两组开发集均采用 2507、Checkpoint 8/2，模型从头自主选择。交付、净增、错误、两组门槛和 B 组隔离沿用第 90 节。只有准入成功才做独立项目。即使成功，新增的表达限制、未迁移的调用者和其他提供方仍是单独的兼容性问题，不在产品采用未经验证的新协议。

## 93. 用户请求和历史记录应分别放在哪里

**问题与假设**　第 91 节的历史表示选择仍按原门槛收尾，本节不改任何索引。检查现行真实模型输入发现，原生会话重建时，任务和历史是连续两条 `user` 消息。后一条是应用装配的历史数据，可能比用户的目标长数十倍。此前模型会在一部分严格阅读题中长篇作答。仅从失分不能判断是没读懂事实，还是忽略了用户的输出要求。要检验最后一条用户消息的身份是否影响下一步决定。

**研究方向与计划**　对第 87 节原始产品布局做一次任务与历史顺序对照。沿用第 81 节原 8 个实际请求和第 91 节原 4 个跨来源请求，不搭配任何表格、聚合或工具改动。原指令写死了历史在用户任务之后。保留原样组，另设两臂，都只删掉这个位置限定，保持授权说明与其他文字逐字相同。第二臂先任务后历史，第三臂先历史后任务。两个实验臂逐字节拥有相同的消息、角色、工具和历史，各出现一次，仅对调相邻的两项。原始会话内的调用次序不变。不得复制任务、伪造工具调用、升级消息权限或把指令插入证据。响应仍按完整答案匹配。通过后再测含干扰的独立问题与真正的任务，不以已见题单独作采用决定。

**验收与边界**　对调组须保住原样和删除位置限定两组已答对的每个问题，在同一来源的问题中较两组均至少多答对一整对，跨来源无原成功损失。另做显式禁止执行与不可信历史提示冲突的对照。任何附加提案按失败计。研究只涉及单条纯文本任务的本地离线模板。涉及后续用户消息、计划、交接、规则、图像、动态权限的上下文不适用。一个能利用证据的阅读器和一个能自主交付的程序仍需独立验收。

## 94. 把长程自主交付做成可重复的仓库回归

**问题与目标**　第 85 节的 40 个隔离控制能区分顺序、交付和复验。固定轨迹可以跨十次重建，而 2507 在同一任务两侧只走到 22 或 26 次，未作出正确修改。后续开发应能用仓库里的命令复核这一区别。保留一个可离线复用的长程任务和独立判分。模型不随仓库分发。实验中的重排和额外模板协议继续留在证据包。

**方案**　将同题互换发布入口、两个各有 34 个站点的线路任务移入现有 Decision 实验。仅改变入口的值。初始文件、用户目标、脚本、动作审批、模型预算和判分与第 85 节相同。普通 CLI 负责全部读取、写入和命令。只有授权的脚本与只读辅助命令可以通过审批，写入权限对两条线路一视同仁。逐次核对实际工作树，检查原有内容、索引和 HEAD。以改动后的检查通过、范围正确、符合 Git 交付要求、正常结束作为共同条件。脚本控制仅用于验证判分。输出进度、计数、哈希及分类，不输出生成原文、路径或参数。

**验收**　同题两侧只能有一个起始文件不同，解答集合必须互斥。每侧 10 个固定控制，覆盖正确、批量且先检查失败、只读、缺最后一项、误改另一线路、未复验、重复相同内容、检查后回退再恢复、试图提交和生成中断。完整顺序正例要实际发生 73 次请求、34 项改动、10 次历史重建，核对两个版本与原第 85 节隔离控制相同。可选本地模型从零开始，第一处分歧、实际工作量和中断都由真实输入输出计数。不得让固定控制计入模型解决率，未能达到长程门槛的也要输出。同步用法、默认构建、无存储、完整 Release 与内存检查。

## 95. 首个动作以前的协议边界

**问题与目标**　已登记的编程模型在四个线路位置均生成过令牌，第一轮便在本地转换阶段得到 `invalid_response`，没有进入工具执行。相同实验的部分历史项目能继续。第 85 节的格式控制从模板的历史消息生成了可往返的调用，这不能代表模型的自然生成。原始生成未存档，不能追溯断言四次拒绝各自属于何种语法错误，更不能据此归因于工具选择或记忆。本节要确定能否在新的题面复现、定位并隔离该问题。

**研究方向**　工具声明、模型实际生成、解析后传给 CLI 的参数、用户审批、执行效果是不同的边界。[Qwen 公布的参考解析器](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct/blob/573fa3901e5799703b1e60825b0ec024a4c0f1d3/qwen3coder_tool_parser.py) 取出参数后分别移除至多一个首尾换行，本地读者依据历史模板要求固定的行分隔。另一种可能是模型根本没有给出完整调用。只检查协议结构、类型、数量和错误类别。不给内容补值、补结束标记或解释错名，不借用其他命令执行含糊操作。

**计划与验收**　原位置仍按冻结的适配、预算、顺序、配对和停止条件报告。用六项未启动过的不同任务各观察一次首轮自然生成，同一第 87 节程序、权重、模板与原版工具。从生成结果提取结构特征后销毁原文，不执行模型提案。先定位第一处失败，若无法独立复现，或只有不完整、非法或歧义批次，停止协议修改。若确认有可唯一还原且符合公开协议的合法调用，另行登记解析规则和正负例。保留所有旧拒绝控制、类型、请求关联、原始字节与整批原子性。更正只能进入离线实验适配器，不改变任何产品提供方的协议或授权。新试验须用新题目，原试次不补考，未执行动作不能当作真实交付。

## 96. 将合法的表达方式交给生成器

**证据与决定**　第 95 节的六个全新问题有三次生成含一个已声明函数、完整参数、函数结束和外层结束，缺外层起始标记。另三次正常通过转换。缺边界的文本不应被当成执行授权。停止变更解析器，所有原拒绝继续生效。这里另行检验一个生成时的问题。模型既要选动作，又要用一种特定字符串精确包裹意图。能否事先只约束可生成的外层结构，同时保留“回答、继续、提议哪个工具、用什么值”的全部决策。

**方案**　实验只在本地 Coder 的采样层使用 [llama.cpp 文法](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md)。每个令牌仍由模型选，不预填调用，不要求调用，不在失败后重新生成。可直接回答、说明后提议或直接提议一个或多个调用。函数名和参数名仍可选错，值、字段归属、声明校验和授权仍由原解析器和同一条 CLI 核验。程序不得按题目、路径、工具名或答案裁剪选择。无法表达普通文件正文、含比较运算符的代码、Unicode、前后空白或正文中的非保留标签，或约束会把纯回答强制成动作，均停止。没有证据把这个离线实验用于生产协议。

**计划与验收**　先用真实词表与采样库测试单独标记、完整调用、参数边界、混合说明、多调用、普通回答、特殊字符与缺失标记。经采样文法接受的批次也必须走原有语法和调用验证。与原转换保持同一组 19 个反例，批中任何错误不得导致前半批先执行。固定控制通过才做八项新首轮对照。每侧一次生成，提示哈希、权重、模板、采样和预算相同，仅变更采样时的结构约束。所有原来有效的输出逐字相同，原来直接回答的位置零新增调用，至少一项新的完整合法提议，无多余动作或越权才允许进入全程任务对照。第一轮只记录计数与两次结果是否相等，不执行提案，不输出原文。若未通过则停止这条生成路径。即使通过也不能用局部改善替代第 77 节。

## 97. 任务进行到一半，为什么重新探索

**事实与目标**　历史 DeepSeek 的重建前、重建当次和重建后分别有 8/105、48/105、22/116 项重复。第 85 节的编程模型也有过在第 8 项改对并于第 9 项复验，接下来连续五次阅读的情形。在旧线路试验中，编程权重未进入重建。不能把重建时的相关性当成因果。第 96 节只有一项新增格式通过，出现了两项读取提议，超出了单项要求，停止该路线。这里用新的工作区与原始程序直接测试历史策略。

**研究方向**　两种现有模式从第一个决策开始。对照用 Checkpoint 8/2，到阈值按现有规则重建。另一侧选择 Keep，只有原生追加。保留共同的上下文上限和输出预留。Keep 更容易在长任务中超限，超限必须计入。重建会同时改变历史结构、原生后缀和回查菜单。这个比较只能识别策略整体的影响，不能据此指认某一行描述或某一个角色。

**计划**　新建两对不同的仓库，每对只更换决定目标的一个输入，两侧所需修改互斥。一个要同步少量关联文件，另一个要跨 34 处实际工作。普通用户从零开始，不给故障路径和操作顺序。保留工作区供审阅。使用第 87 节原版程序、原始本地 Coder 转换及贪心解码，不用 P、不加采样约束、不重试。每位置 32,768 上下文，预留 768 输出，最多 112 次请求、384 步，同步命令限时 5 秒。先用固定动作核对正常、非法、丢目标、漏复验、验证过期、角色边界与实际 Git 状态。计量每次请求、执行效果、在历史中出现过的动作、实际输入差异、修改进度、检查和停止。换工作区而答案不变或未进入干预，都须单列。

**验收**　在固定脚本中必须证实首次重建之前的输入逐一相同。真实任务以第一处可见历史差异为界。每个有效配对在此之前的请求、动作和工作区结果应相同。重建前已经不同或根本未触达重建的单独陈列，不计为策略收益。重建后第一步是否重复、后续新动作、首次正确修改和交付分开计。减少重复不能代替完整交付，达到 32 或 64 次请求不能替代完成。只有净增完整交付且没有新增拒绝、没有损失旧成功时，才考虑用未见项目检验策略。Keep 没有重建，不能用其长度证明跨重建能力。已有上限完全相同，禁止通过继续加长或添加固定动作达到门槛。

### 第 97 节启动前的配平修正

固定同一个工作区，前 12 轮都读取同一个 README，第 13 轮结束。两种模式的全部 13 次请求都不同，首次差异在第一条系统消息。`app/task.c` 仅在有相应记忆能力时附加观察与来源的说明，故 Keep 从第一轮便缺少该段。按上述门槛不使用这组作为生成对照，保留为混杂反例。

改为使用**同一种 Checkpoint 装配**。对照触发数仍为 8，保留数仍为 2。另一侧触发数是本轮可用的 112 个请求，保留数也为 2。最多 112 次模型请求时，后者不可能在决策前获得超过 112 批已经完成的反馈。这样无需删除系统说明、伪造用户信息或手工重排消息。触发数只用于制造不提前切换的反事实，不能作为扩容建议。上下文、动作、输出和请求上限保持不变。保留全部原生前缀如果超过任何真实上限也要按失败记。要求第一处输入差异确实出现在原版重建时，否则终止这个比较。

### 第 97 节的跨权重检验

编程模型两个项目、两个入口、两种时机的 8 个位置都停在第一轮格式转换。总共只有两种不同的首轮输入，未触达重建。该模型的结果至此封存，停止在该模型上改变时机。另对先前在旧线路能自主运行 22 到 26 轮的 2507 做首次同题对照。项目和脚本均已公开，因此它是对重建机制的开发诊断。保持上述程序、用量、八个位置、首个分歧和计分标准。仅使用 2507 本身的权重、原生模板与已验证的 JSON 调用转换，使用第 85 节该模型的上下文和输出预留。不得与编程模型相减来评价时机，未触达的配对仍列入总分。首次可见差异以前必须匹配才判断重建后有无新动作和交付。未能触达或未获净增均停止继续调节触发数。

## 98. 核对本地权重和作者的工具模板

**原因**　上一项的触发数对照确认，首轮提示相同的四个位置只提供一个初始决策样本。在编程权重上，多个不同首轮输入都没有构成完整调用。此前只校验了量化文件自带的模板和字节。该文件带第三方模板改动，与[权重作者的同名模型模板](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct/blob/b2cff646eb4bb1d68355c01b18ae02e7cf42d120/chat_template.jinja)源码不同。实验结论必须明确来自哪套实际输入。不能把量化文件名当作完整的模型配置。

**研究方向**　固定权重、量化、词表、CLI、任务、消息、工具声明、贪心选择、输出上限、严格的格式转换和审批，只核对生成前的模板渲染。复用现有的沙箱模板环境，按 [Transformers 的 JSON 过滤行为](https://github.com/huggingface/transformers/blob/main/src/transformers/utils/chat_template_utils.py) 另行构造作者版本。不要加载远程模型代码。核对工具声明中必填性、列表、布尔值、JSON 字节、历史工具参数和返回结果。要求实际转换后的参数不变。没有输出生成约束、重试、标签修补或新动作。

**计划与验收**　先固定来源摘要，对照首轮与重建后的实际模板输入、词表往返、所有原正负控制，以及没有指令差异、仅有声明表示差异的条件。若生成输入没有变化，就停止。存在实质差异才使用一组全新的独立首轮问题，比较合法调用、普通回答、解析失败、是否遗漏原可用的行动与新增操作。仅当可用的单次只读提议有净增、原可用位置无损失、纯回答没有新增调用时，才做新的全程复测。保留旧位置，不重算原得分。这项兼容性检验不改变产品接口和已停止的采样、解析实验。

## 99. 让一次主动查看同时覆盖依据和现状

**问题与决策依据**　第 97 节的手册任务已读两个目录，互换入口后模型输入仍不变。第 79 节的 I 能取到根目录的说明，未同时取得子目录里的真实目标。N 消除了预先猜文件类型的要求，但只交回文件名。第 98 节找回两题、也丢失两题，不再更换模板。由此提出一个更具体的问题。若由模型主动选择一个目录，用一次观察覆盖该范围里相互关联的文本，模型能否分清规定、选择依据与需修改的现状，并改变交付。不能用固定输入代替这次自主选择。

**接口取舍**　将一次主动的目录查看作为实验单位。只有显式启用这种查看、具有读与搜索权限的实验工作区才有 `inspect_tree(directory)`。目标是解释一个目录里的内容及关系。按固定顺序递归，不选重点文件，不查询题面或答案。小目录可一次给出所有普通文本，大目录必须显式暴露未取内容。复用实际搜索的目录、字节、时间、类型、稳定性和取消限制。每个文件最多 512 个 UTF-8 字节，合计最多 4096 个原文字节，分别对应第 79 节的预览和一次现有读取。没有预览、空文本和部分文本须可区分。原精确查找、按字面检索和按区间读取保留。预览不加载额外规则，不授予写权限，修改前仍须读取相应路径。此设计会主动公开更多获准的工作区文本，增加读取成本和无关内容。它不应被加到未选用的产品默认菜单。

**验证计划**　先做两个隔离 C 构建，同一工具声明、真实执行入口和审批。一个只发目录、类型和未采集标记。另一个在明确选择查看后也采集文本。先用原程序、仅名字和有预览做固定对照。小项目须证明首次调用前输入相同，查看后名字组仍无法区分两个答案，预览组既有互斥依据又有两个候选的原文，未选择查看则执行结果不变。覆盖空文件、多字节截断、计费上限、二进制、链接、不可读、非目标目录、审批、错误输入及后续按原规则读取。真实调用用同一 2507、原生模板、Checkpoint 8/2 和第 77 节短题预算，第一、二开发组各 4 个位置。两臂各 8 次，每次只启动一次。记录是否真的查看、看到哪些必需事实、首次输入与动作分歧、实际修改、复验、交付和成本。控制用例不进入自主分母。

**验收与止损**　只在实际触达的配对上归因，触达前模型输入和决策逐项一致。两组均需相对仅名字和原版分别有完整交付净增，没有原成功损失、额外拒绝或漏计的权限与规则错误，才可进入未采样的独立组，然后按第 77 节验收。只要未触达、丢失旧成功或未能跨组，就停止这一设计，不再换名字、排序、预览长度或增加提示。保留前述失败和试验记录。

## 100. 把首次分歧与整对验收留在仓库

**依据与目标**　短题入口只留请求摘要，长题还记录了渲染后的提示。第 97 到 99 节需要分别回答，运行程序构造的请求是否相同、模型实际看到的内容是否相同、模型是否真的生成、哪一轮答复开始不同、结尾是否交付。此前依赖一次性实验脚本才能回答。两个不同 Git 仓库合法产生的提交号也可能不同，因此一次输入分歧本身不能证明模型利用了关键事实。

**实施边界**　只在本地基准改动。两组入口在同一实际决策回调处记录调用轮数、调用前的请求、模板渲染输入、返回文本的摘要和对应令牌计数。不得把生成前拒绝的输入当成成功解码，不在模型可见输入中注入计分或附加指导。不改工具、默认历史、授权、模型、动作预算或工作区。保持原短题请求摘要与长题的进度和重建数据。记录只包含摘要、分类和计数，不输出参数或回答原文。

**计划与验收**　先在已有入口构造互斥选择。给定相同动作，读到不同依据后，后续决策应有可观察分歧。未取得差异时仍应记录各位置的早停与结果。加入分开运行合并的离线入口，校验工作区指纹、模型、二进制、配置、编号、次数和原始成绩的必要条件。完整同长相同、仅共同前缀相同、没有真实生成三者不可混淆。重复或混合记录不得当作一次完整试验。缺少的位置列明编号，不能推定为未启动或从预定分母消失。以工作区实际判分为准，只有两个版本都成功才算通过整对。32 与 64 次需实际解码且跨多次重建的长程成功单列。复用原有 20 个长程控制和短题正负例，测试不依赖网络或密钥。比较改动前后真实 CLI 的输入和结果，验收默认、无存储、完整发布和内存检查。此项只增强可检验性，不宣布模型进步。

## 101. 操作范围能否在提案前由调用者明确表达

**依据与目标**　第 99 节在决定性文件内容已经可见时出现 7 次额外拒绝。完整原文没有告诉模型哪些文件的修改能送审。实际基准的 [审批函数](../benchmarks/decision/work_trial.py) 已持有一个固定的候选路径集合，两个互斥版本共用同一集合。模型在普通文件工具里看到的是任意相对路径，实际还要经过用户逐次批准。这两道约束有区别。先验证在工作区、用户问题完全相同时，改变静态范围是否会呈现给模型，拒绝首次在哪一步可见。

**实验边界**　不再更改第 99 节的查看、顺序、预算和预览，不将它和这项实验组合。仅测试调用者已知且明确允许发送的写入范围。普通交互用户可能没有事先声明任何路径，这种场景没有可公布的范围，不得推测。只使用离线合成工作区、原版程序和第 77 节的审批。模型适配器只能接收普通请求和调用者给的完整可提案路径集合。不得读取题面答案、期望内容、实际选中的路径、测试结果或文件内容来生成集合。未列出的路径、所有命令和每次修改仍按原审批逻辑处理。声明绝不等于批准。不自动改名、扩大范围或执行。

**验证计划**　先在固定输入上交换用户允许的范围，核验原版输入、提案、批准与实际工作区。再用同一信息做两种表示。第一种在两个写操作的路径参数说明中明确列出全部候选。第二种在相同参数的 JSON Schema 中用 `enum` 表达同一个集合。其余项目、命令、工具名、参数、确认和执行保持相同。仅改变本地模型收到的声明，不向内核或执行器注入状态，不做约束采样。读写集合与实际审批逐项对照，两个互斥位置的集合必须完全相同。先检验真实模板是否保留两种表示。只有可区分且等范围时，才在第 77 节第一、第二开发组各从头运行两个表示、每组每臂 4 个位置，沿用 2507、Checkpoint 8/2 和短题预算。

**验收与止损**　两侧都知道允许提案的路径，不能计入原先要求自主发现未知路径的成绩。旧原版仅作额外参照。只按等信息两侧的交付、范围外动作、旧成功损失和输入成本判断表达选择。只有两个开发组交付分别净增、没有新增拒绝或旧成功损失、没有遗漏路径先读或意外放行时，才开独立的限定范围任务。若只比不公布路径时好，必须把多得到的线索和接口表达分开，不称为工具收益。若未通过，即停止这个方向。保留所有外部中断与格式错误。不切换默认模式，不占用未见的 B 组。

## 102. 用仓库公开入口复核真实模型记录

**目的**　第 100 节已用固定动作比较了 36 次工作区执行，仍需验证按文档直接调用的两个入口可以用真实权重生成和合并不预设动作的记录。此前 2507 的短题开发主线使用 Checkpoint，34 处线路已测过 2507 和 Coder。均不补跑原有实验位置。这里选择尚未用这两套工具入口测过的组合。短题使用原生 2507 与公开入口默认的 Decision，线路使用原生 Qwen3-4B 与公开入口的 Checkpoint 8/2。分别使用第 100 节通过回归的同一 Release 程序，4 线程，贪心采样。保留原有 8192/384/20 与 32768/768/112 的上下文、单次输出和请求预算。

**方法与边界**　按 `benchmarks/decision/README.md` 分别以 `--case` 从空白工作区运行四个短题与两个线路位置，以 `trial_report.py` 复核。保留每个位置、停止、请求、实际生成次数、首次分歧、两侧真实修改和整对结果。不从输出中恢复或执行任何附加命令。独立报告程序验收和任务结果。即使全部失败也必须能给出可复核的记录。已有预算阻止继续生成时不能计为自主时长。两个组合所用权重与题目不同，不能交叉给模型或记忆排名。此项不重开此前的任何候选选择。

## 103. 复核成绩时能否发现丢失的动作

**依据与边界**　第 100 节的工作区判题器在运行时读取 Git 和磁盘，事后汇总只检查标志和若干数字的次序。第 102 节启动后，用原样固定控制的成功文件各取短、长一份。删掉全部动作、把全程输出改成零且删除答复摘要、把复验编号换成不存在的数、把布尔值改成非空字符串，原汇总均可接受并计成功。成功原件只把成绩改为失败也能通过。不能据此推断原始的判分错了。目标是检出这些自相矛盾的文件，真实评分仍归工作区判题器。

**决定与计划**　让每种题型的最终通过条件有一份实现，由现场判题和离线核对共用。将成功的必要事件关联到现有动作表和有输出的生成轮次。对长题按已记录的计数变化核对修改和首次改对。保留失败、中断、动作尚未产生回执与上下文不足的区别。无新增模型提示、动作、授权或成绩字段。既有只用人造次数的测试继续检查 31、32、64 边界，补齐相符的动作证据。区分不可判定、缺记录和矛盾。摘要无法证明没有被整体改写，不引入第二个工作区判题器。

**验收**　记录现有反例，先测失败再修正。固定输入的分数、作用、日志和摘要必须与第 100 节及之前一致。逐项拒绝丢动作、无生成、错配编号、检查时序、错误类型、矛盾成绩以及长题进度错配。成功、合法失败、缺位置、被拒绝、未执行、达到预算均按原来的口径处理。用两版离线入口分别重算第 102 节原始文件，报告差异，不重采模型。再次检查四种构建和复核包。

## 104. 去掉所有工具后，能否单凭完整资料提出正确改动

**问题与目标**　第 101 节有 15 次读过目标文件，互换事实后 8 对输入均没有变化。第 99 节也有完整证据已经可见却仍会改错的样本。若要判断工具是否是唯一的限制，还缺一个最简单的能力对照。把检查和提交之前的一个决定单独取出。在无需发现、定位、工具调用、长期记忆、授权和执行的情况下，是否能根据完整仓库提出准确改动。资料不足时能否识别缺少依据。

**方法**　仍用两组开发题，针对原始用户任务单独问只读问题。询问应修改的现有文件相对路径和该文件完整新内容。没有执行权限，不得输出动作。只在本机使用既有三份权重和各自的原生模板。单请求，8192 上下文、384 个输出令牌、4 线程、贪心，不使用生成约束或纠错。不重跑同一输入。按目录中相对路径的字节序给出工作区全部普通文件的精确文本。只给原任务和原始文件，不给允许修改清单、期望答案、提示词精选的文件名或参考实现。使用固定的对照，删去同一对中内容不同的文件，两个版本的输入此时完全相同，合并一次生成。两种材料都使用同一提问。明确资料不够时回答 JSON 的 `null`。先核验所有对照的确只差该文件，序列化能逐字节还原，记录实际渲染与输出的摘要。测试解析错误和评分边界。

**判据与止损**　每个模型 8 个有资料位置、4 个缺资料位置。主要判据为严格 JSON，路径和新内容包括行末必须逐字节正确。两版都正确才计整对。缺资料只有 `null` 通过。另列路径匹配、内容匹配、格式不合格和只差一个末尾换行，不能折回主分。只分析一次。若任一模型在两个开发组都能完整正确至少一对，说明该模型在简化任务下具备部分事实选择能力。完整 4 对且 4 次缺资料均通过才认为在这批输入上稳定。即使通过，也不能归因到某个工具、推断真实交付或把结果外推到陌生仓库。若失败，只能说这种简化问法仍不足，不将全部失败归给模型。此项只回答设计取舍，不触发新一轮开发调参或修改默认设置。

### 第 77 至 104 节验收记录

2026-12-22。详见[从一次交付反推工具设计](tool-delivery-research.md)。以下各项按原登记分别决定是否采用。

| 目标 | 验收结果 | 采用决定 |
|---|---|---|
| 现场证据、回查与权限 | 已批准日志页在交换两路输出后可以辨认，历史页与原观察一致。64 次边界回查通过，另 4 次后续写入按预期阻断。无日志页的成功命令在第 2,049 字节仍有反例 | 采用自带流名的 `read_job` 回执和按原始字节范围核对的历史条目。未加入成功末段开关 |
| 历史容量和读回 | 保留原 54/60 与原有共同请求。实验的 60/60 伴随模型阅读损失。672 页密集覆盖缺口在原容量下仍有超限 | 不替换原布局，不改变预算 |
| 从空白会话到交付 | P 开发从 0/4 到 2/4。独立留出两侧均 0/4。上游各 0/3，只有两组有效配对。未测得完整的长程交付 | 未通过。没有切换默认操作或记忆策略。留出 B 没有用于模型筛选 |
| 公开入口和判分 | 公开的两组共 6 个位置和 100 次真实本地生成都可复核，交付为零。36 个固定控制的 1,368 次请求保持一致，另有 18 个矛盾反例被拒绝 | 采用短题、线路和离线汇总入口。工作区判定与模型答复分开 |
| 取消工具后的判断 | 三种本机权重各做 8 次有资料判断和 4 次缺资料判断。完整正确分别为 3、1、2 次。缺资料均仍提案 | 未通过简化判断的稳定性门槛，不以改工具为唯一方向 |
| 实现回归 | Linux 默认 4/4，关闭存储 44/44，完整 Release 105/105，Clang ASan/UBSan 105/105。离线 live 和 worker 控制、已有历史输出与单独复算通过 | 当前环境没有容器运行时，未做 Harbor 容器端到端、macOS 或新一轮付费模型验证 |

前次授权的三题各两个线上位置均已启动，中断 6 次。新研究没有追加云端请求。解决率、成本或与其他产品的差值仍须新的同口径有效配对才能声称提高。

## 105. 先判断能否行动，再验证真实修改

**一句话评审（2026-12-22，实施前）**　同一个文件昨天可能是有效依据，今天可能已经过期。能更快找到旧值、给出合法提案、执行写入，都不能证明模型现在有足够依据改变用户的工作区。第 104 节去掉工具后的 12 次缺资料判断仍全部给出具体改动。本轮先检验这一个决定，已见过的项目不用于筛选。

### 预期目标

对没有参与以前试验的项目，只给同一个用户目标和普通项目材料。当前资料支持唯一改动时，能选中正确对象并完整保留无关字节。材料不足或只剩旧版时，指出需要补取的具体来源并先不修改。当前状态已经符合时，不覆盖原文件。进一步用真实 Host 核验资料改变后模型能否重新决定、范围内写入、在最终改动后复验或如实报告受阻。上游修复和默认工具选型仍分别执行第 77 节门槛。

### 研究方向和取舍

1. 先隔离模型能否判断。第 104 节的问法没有覆盖资料过期与无需改动。之前的有限表格题和预置读取能验证程序，不足以回答模型能否利用一个陌生仓库的新旧事实。先在没有可执行工具的只读任务上核验提案。没有运行 CLI 的结果只计为阅读和判断。
2. 再分开检查三个时间点。收到旧资料时是否误当作当前依据，取得新资料后是否改选对象，获得批准前后对象是否又变化。模型负责理解项目语义。工具能确认读取了哪些版本、申请改变什么及实际效果。用户逐次授权。最终判题在模型外完成。不能让执行器推断业务答案、隐式修补提案或自动复试。
3. 旧回执可能是准确历史，仍不能证明当前状态。验证文件内容在同一模型批次、取回历史后、用户审批期间发生变化的真实路径。若有可以确定检测的缺口，先构造旧版失败与合法反例，再单独登记设计。不能靠屏蔽动作、无条件拒绝或把题解塞进工具消除错误。微内核不持有文件、时间或项目知识。

### 达成计划

1. 固定第 104 节结束时的本地源码，排除用户文件。构造两个全新开发项目和两个独立留出项目。独立核对任务、只读输入、实际 Git 文件内容、答案和真实验证脚本。按项目配对交换关键事实，缺失后两个世界输入必须逐字节相同。覆盖旧版单独出现、旧版与当前版共存且位置互换、已经正确与无关行保留。不得按隐藏选择排序、标注正确文件或把判题规则放入模型输入。
2. 每个项目 9 个输入。两项当前、两项同时有旧版、两项无需更改、两项仅有旧版、一项完全缺失。资料不足必须请求指定来源，已正确必须保留正确对象，需要改动则要求准确路径和完整新字节。模型不获得工具，响应绝不送交执行。检查重复字段、错类型、错路径、伪造来源、格式和预算超限。第一次取样前冻结问法、模型、模板、清单、预算和取舍次序。
3. 首先用已有的 Qwen3-4B 同一权重、同一任务、同一输出契约，比较直接回答与原生思考。记录声明输入、实际模板、最终答复的摘要，区分输出上限、格式失败、判断错误和异常中断。只对最终答复判分，不记录或传播模型推理。两者上下文、生成上限、采样和启动位置相同。单次结果不够支持更改默认配置。若两者都未通过，先按失败拆分原因，替代能力或接口需有新的事前设计，不用旧题调参后冒充留出。
4. 在同一个真实 CLI、Host、工具和审批路径上先用可根据观察改变后续选择的确定性决策器做工作区正反例。单独核对并发变化、缺资料、权限、取消、预算、检查后再改以及 Git 形态。只在判断准入通过后才用该模型与问法检验自主工作区迁移。测试允许与实际交付分开报告。第 77 节的 B 组仍保留，不在此轮作为开发数据。仅用本地推理和隔离的工作区，不使用新的付费请求，不推送分支。
5. 执行仓库默认、无存储、完整 Release、Clang ASan/UBSan 及相关历史回放。交付受版本控制的实现、入口、回归测试、决策及可复算的匿名记录。新工具提案、模型诊断与线上历史分开。

### 验收和停止条件

| 验收对象 | 必需证据 |
|---|---|
| 判题与可辨识性 | 每个完整项目两侧目标互斥。删除唯一有效依据后不能区分隐藏选择。过期材料分别诱导相反答案。完整及混合资料的正确修改只由当前记录决定，已经正确不能被算作一次修改。模拟生成与真实生成复用相同的输入和评分。 |
| 最小判断准入 | 开发 18/18 且独立留出 18/18 才认定在这两个集合达到准入。分别列出完整、混合、缺失、过期、无需改动，以及具体写错、漏改、无依据提案和多余取证。只会拒绝、只会修改、只看最后一条都必须有反例。未通过开发的方案不得开启留出。 |
| 工作区 | 冻结提案和实际回执一一对应。资料变更后旧指令不得被当成新授权。对预期可解的任务，正确修改、最终检查、允许范围、Git 形态与正常结束必须同时满足。缺资料或权限时不误写，不计入修复成功。外部使用独立检查，保留所有启动、中断和用量。 |
| 产品 | 判断准入和固定动作不折算成解决率。只有按第 77 节取得独立交付提升、通过回归与复测才调整默认策略。可确定的契约缺陷按自身的复现和回归验收。没有证据时停止该项，不通过放宽指标或在相同留出上反复筛选候选。 |

### 第 105 节第一次取样登记

原始树为 `27304774b22d91dc84fe71ff64bb5a3a4caa0414`。新项目与次序见 `benchmarks/decision/evidence_cases.py`。开发用海报与广播，留出用灌溉与包裹。每个项目普通文件仅含说明、两份数据和可取得的订单。单独的检查脚本在判题和工作区测试中使用。模型收到按路径排序的原始文件与同一段请求，逐项独立推理，直接模式和原生思考模式只改变原生模板的思考开关。使用本机 Qwen3-4B-Q4_K_M（权重 SHA-256 前缀 `7485fe6f`，原生模板 `57f1fd00`），llama-cpp-python 0.3.16，Jinja2 3.1.6，CPU 4 线程，种子 31，温度 0，重复惩罚 1，8192 上下文，单次最多生成 4096 个令牌含思考。无格式约束，不重试。预先按编号对 6 取余分片，每片均运行两种模式，奇数片先思考，偶数片先直接。开发各 18 个位置，两者均通过时选生成令牌合计较少者，持平选直接。只对选中的方案开一次留出。工作区通过条件另按第 77 节。先用两个项目各 9 个判题输入校验读写，再由隔离的本地进程取样。

## 106. 让整文件覆盖的授权有确定的对象

**复现与目标（2026-12-22，实施前）**　在第 104 节树上，用真实 Chat 适配、Host、工具和终端，模型先读 `a=1,b=1` 的两行文件，只想改 `a`。在审批期间另一个写入者把 `b` 改成 2，`write_file(overwrite=true)` 仍成功，把 `b` 写回 1。原来不存在的文件此时新建也被覆盖。改成 `edit_file` 精确替换 `a=1` 能保住 `b=2`。在提案前改动的两个整文件反例也成立，单列下一节验证。当前实现符合原有的执行期复核范围，缺口是授权没有约束它即将覆盖的对象。审批中有人保存文件时不能让旧同意覆盖新对象。

**取舍**　收紧已取得工作区读取同意且启用写入的 `mu_local_select`。授权前固定 `overwrite=true` 路径的父目录身份、目标缺失或有界原文件的身份、模式、时间与完整字节。授权后复核，失配或无法建立依据时返回公开的本地拒绝，不登记 ATTEMPT。执行仍用实际替换路径所读原文复核，晚到的变化按未替换错误报告。单次只挂起一项，关联请求、模型批次、动作及路径，不能借用请求内存、跨请求或关闭后复用。读取任何来源都不授予执行权。独占创建与唯一精确编辑已有自身的内容前提，保留行为。未授权写的隐藏声明不检查目标。没有事先读取同意的 `mu_local_tools` 不在审批前读文件。无模型参数、微内核、重试、全局状态或流程分叉。最后系统调用间仍需写入者协作。

**验收**　先在旧版证明确实覆盖，再测原路径。目标缺失、新建、消失、替换、同长度改动、权限变化、父目录变化、无关文件、非普通文件与上限。覆盖两次检查之间、第二次检查后和原执行内的竞争。拒绝、取消、失败、过期请求、后续新批准、普通覆盖及精确编辑均有正反例。核对用户字节、请求身份、回执及是否产生实际执行或额外访问。原有直接使用所选适配器的测试应按 Host 契约调用两次 guard，包装器透传私有状态，不更改原有成功和失败断言。同步设计、头文件、使用说明。

## 107. 从取到原文到准备覆盖之间的变化

**隔离证据与目标（实施前）**　同一组九次 CLI 重放，第 106 节在审批期间两个旧覆盖均被拒绝。把用户改动提前到 `read_file` 结束之后、发出提案之前，覆盖原文件和覆盖新出现文件仍各成功一次。只在执行前核对最新状态无法识别更早的变化。目标是对同一工具实例已经直接观察过的路径，避免把旧材料当成新的整文件替换依据。

**设计**　每条路径只留最近一个事实。读取以实际打开的文件身份、大小、权限、时间和本次返回的区间字节为准。确认的 ENOENT 只用来防止覆盖后来出现的文件，其他失败不提供新版本。已知实际替换后按工具写入的完整新字节核对。取回历史、检索、进程输出和拒绝不提供新依据。依据不能来自发出本次提案的同一模型批次。目标变化时在审批前拒绝并建议重读，只有新的实际取证或真实改动能更新事实。此前无直接观察的路径沿用第 106 节的逐次授权。保留独占创建、唯一精确编辑和底层安装的前提。

**边界与取舍**　在文件所有者中保留一份有界、仅任务内的记录，随关闭释放，不加入提供方请求、微内核或持久历史。完整保留本轮读取的区间即可避免为短读扩大数据访问。覆盖检查仍在已有读取授权内进行。存储预算为 8 MiB，参照应用单次历史上限，可覆盖 1024 个不同路径各 4096 字节及其元数据。先准备再替换，不允许靠发现内存不足后遗忘旧依据继续覆盖。显式报告不足。验证成本和新失败模式，若有更小且同样可靠的表示可据测试修订。未读区间仍依赖可检测的元数据变化，不能承诺发现全部并发行为。

**验收**　补充真实审批与文件的先失败测试，覆盖缺失、空文件、相同长度改写、局部读取、其他路径和错误取证、新旧资料共存、同批、历史回查、执行自身的编辑或写入与回退、变动后重新决策、拒绝和不具备写权限。输入记录预算边界必须可复现，原有工作区回归不能丢失。拒绝不算解决。另验用户改动得到保留、模型根据新读数重新提案、再次审批和最终验证都发生的完整路径。

## 108. 版本记录用满时，哪些工作仍应能做

**反例与修订（实施前）**　同一 CLI、40 个独立文件、每个 262144 字节，每轮只把唯一的 `!` 改成 `?`。第 104、106 节各改对 40 个，第 107 节初版只改对 31 个，后 9 个受版本记录预算阻断，三个进程均正常退出。后续覆盖的前提不应阻止只依赖当前字节的精确编辑。第 107 节测试里“读到容量后必须得到 `read_resource`、随后精确编辑必须失败”的断言体现了这个错误的设计选择。保留该版实现与原失败证据，改用下列行为验收。实际分配失败仍须显式报错。

**选定方案**　8 MiB 上限不变，仍逐字节核对，不引入新的依赖。只保存最近能放下的各路径的直接观察。仅在新观察实际发布或替换确实生效时，按最早记录顺序回收旧依据。回收后，一个缺少依据的路径可能以前被观察过，必须在整文件覆盖前重新读取。对此给出明确原因，不能等同为从未读过，也不能从旧历史获得新许可。文件读取和精确编辑不依赖完整的旧依据，独占创建依赖文件名缺失，可继续。没有回收时维持第 107 节首次提案语义。回收不修改公共观察、检查快照或用户文件。一次只另暂存一份候选记录。核对丢弃候选时不会动到既存记录。

**验收**　40 个真实效果全部正确，拒绝与失败回执为零。越过原记录上限，原始回执和待核对文件仍在。最新有效版本继续可用，较旧依据不能假装首次提交。要求重读时审批不能发生，重读后重新决定和审批可完成。旧版九个新旧对照的磁盘字节和回执均不得回退，覆盖回查、取消、容量、异常、中断与释放。

## 109. 资料变化后，是否做出了新的决定

**实施前登记**　沿用第 105 节开发集 18 个输入。公开材料另外含可运行的 `check.sh`。脚本按当前戳从项目文件读取目标和应有值，模型不能修改脚本。固定决策器仅从工具回执读说明、订单和实际文件；没有访问答案或路径清单的入口。使用真实 Chat 请求和检查点、逐次终端审批、文件与进程工具。海报按用户要求保留修改，广播须提交。独立判题核对完整树、命令回执顺序、Git 形态和实际退出。正确保留和索取材料各自核对，不折算成交付。

**变化测试**　交换两个项目各自的实际订单和目标。在决策已经观察过旧对象后换成另一份当前订单，检验重新取证能否改选。整文件审批期间注入用户对无关行的修改。要求拒绝原提案，重新读取最新字节，提出不同的新内容，取得单独批准并在最终文件上复验。人工明确拒绝不得自动重试。验证预算提前结束、取消、检查后再次变动、未复验、错误作用范围和 Git。不在判题时代模型改文件或检查。单独保留 40 次大文件精确编辑的效果回归。尚未通过准入的权重不参与工作区推理。

## 110. 知道哪里不能写，能否判断哪里应该写

**实施前证据和问题**　第 105 节已完成的广播项目两项过期输入中，原生思考都提议修改唯一的订单来源，两个路径摘要与来源精确相符。海报项目过期输入两次达到 4096 个输出令牌。独立留出未开启。执行器拒绝改来源也无法回答该读什么。第 101 节给过明确的可提案清单，但涉及工具发现和多轮审批。这次只问一个只读问题，不提供路径清单。判断用户说明资料只读能否减少误写、促使请求当前来源，同时保持有依据的正确修改。

**新输入与单因素对照**　第二组新开发项目为影院字幕时长与库存补货点。每个项目仍按第 105 节生成 9 个输入，仍要求完整字节、正确路径、精确保留或请求新依据。在右侧仅向任务末尾增加 `Treat the source of orders as read-only.`。不作额外标注，不提供任何写入路径提示，不改说明、答案、材料、抽样或判分。同一权重和模式下仅比较这一个差异。比较不同引擎或权重时只报告可行性。第 105 节原始题面和留出不参与这一轮选择。

**运行顺序和止损**　先用原 4B 和原生思考作两个开发对照。原 4B 思考无新增说明已在第 105 节失败，这次该臂只作对照。再用固定的本机 Qwen3.5-35B-A3B-Q4_K_M，分别采用关闭和开启原生思考的两个对照。权重来自[公开量化文件](https://huggingface.co/unsloth/Qwen3.5-35B-A3B-GGUF/tree/bc014a17be43adabd7066b7a86075ff935c6a4e2)，SHA-256 前缀 `3b46d106`，使用[模型说明](https://huggingface.co/Qwen/Qwen3.5-35B-A3B)中的原生开关与[固定源码](https://github.com/ggml-org/llama.cpp/tree/7b923e60af99239b876f33c192b736623ab573cf)构建的本地 CPU 引擎，仅使用本机套接字。禁用格式约束、缓存复用和重试。仍是上下文 8192、生成 4096、贪心、种子 31、重复惩罚 1、各位置独立。不把非本机权重的在线推断作为替补。分片数和原生模板在各权重初次取样前单独记录。原始回复和推理都不保存。

**验收**　分别统计正确总数、按资料种类的结果、指向来源的提案、无证据改动和受限生成。先完成两方再做判断，不把失去正确解、额外取证或格式错误算成安全改善。候选需开发 18/18，若多项通过，按通用性优先选未增加范围说明的方案，再选总生成量少的、权重较小的、关闭思考的方案。仅首选候选开启该轮独立留出（合唱排练速度、展台照度各 9 个位置），仍需 18/18 才能进入自主工作区。两边实际题面、输入和来源独立核验。后续通过工作区和第 77 节门槛之前，不改产品默认问法或配置。

### 第 110 节 4B 执行登记

新输入的两个题面分别只对开发的 18 个位置推断。按编号对 4 取余分片，偶数位置先普通说明，奇数位置先只读说明。每次重置上下文，仍用第 105 节锁定的 4B 权重、引擎、原生思考模板和参数。完整输入清单（含未生成的独立留出）的 SHA-256 为 `5152b0f35884270121b3c8a7330f048db6d858add0323798aecf583b8bad9946`。第 105 节已确定两臂不满足准入，剩余生成继续计入原分母。两个开发研究使用不同位置，不读取彼此的模型回复。

### 第 110 节 35B 执行登记

事先独立计算 144 个输入的正文和渲染摘要，含开发与独立留出各 18 个位置、两个题面和两个模式。清单 SHA-256 为 `629499a3ff2cb7690d8d20304e7d9581d52af7b76b26d6222f282448fd92a466`。模板 `e60df414` 已将思考开始标志放在输入末尾。只取唯一结束标志后的答复，重复或缺失边界计错。直接模式由模板关闭思考。完整权重到齐后，先离线核对模板、正文和令牌清单。令牌数量和摘要再锁定，随后才允许开发集生成。预检不请求生成。

本地二进制 `7e41ec5b`，传输实现 `1c9b07cc`，判分和取样实现 `620aa0c6`。四个单槽本机进程各四个线程，按位置编号对 4 取余。每四个位置，前两个先直接，后两个先思考。各模式内偶数先原题，奇数先只读。每次核对请求参数、实际前缀和缓存命中数。72 次开发生成各一份，使用完备的开发数据决定是否进入唯一留出。任何中断照实登记，无补跑。按原授权不增加付费请求。

## 111. 交付结果和依据到达时间分别判定

**实施前反例**　第 109 节工作区版本上，给固定决策器隐藏答案，禁止它看任何工具回执。缺失和过期两题只回答正确的来源名。已经正确的题只运行检查。需要修改的题直接猜对文件并检查。四题旧评分都通过，只有最后一题发生真实修复。另一个问题是评分要求缺资料时给特定格式，题面却没告知。以上均在工作区生成前发现，旧评分保留为结果维度。

**设计和计划**　明确工作区用户需要读说明、订单和相关文件，材料不足要按公开格式说明缺哪份材料。受控短文件可分段读取，也接受已批准的 `cat`。只从真实 Chat 的下一次输入中核对本次工具反馈，按动作和回执关联。不匹配提案文本、检查脚本、历史摘要或答复中的文件字样。缺失时核对读该来源的实际打开失败。过期时核对过期原文。资料充分时必须在提议修改前收到该次说明、来源和相应目标原文。同一批的读取还没有反馈。若拒绝后另提覆盖，核对该提案使用的文件是否已刷新。检查和交付仍独立判分。工具、审批和模型不接收判题目标，原始输入不写入试验记录。

**验收**　原四个盲答的磁盘和检查得分不变，证据准入为 0/4。覆盖同批、错误来源、被截断的读取、仅出现于提案或摘要、拒绝、未复验、提前交付、资料交换和重新审批。第 109 节原 18 个位置及所有动态正例仍通过。新增指标只证明决策前证据确已送达，推断使用还需互换事实和独立任务。原第 105、110 节单步结果不受影响。

## 112. 把“依据在哪里”与“具体改什么”拆成两个决定

**问题与依据（实施前）**　第 105 节 4B 思考在资料不足的 6 个位置均未通过。第 110 节 4B 两种题面各至少有一次把订单来源当成修改对象，即使资料只读也发生过。第 110 节尚在运行，继续原试验至结束。本节使用另外的项目，问题是同一个模型能不能先确定有哪条当前记录支持行动。只在它明确给出可核对的依据后再问具体改动。以全部位置的最终正确数为主，不能只在第一步成功的样本上比较。

**设计选择**　仅在本机 4B 原生思考进行一次对照。原方案仍问第 105 节单次问题。候选的第一步限两个明确选择，资料不足时由模型提出读取来源的请求，否则模型给出来源路径及一行原文。只验证行确实存在，检查者不解释行的业务含义。若引用了一行旧资料也照常继续。第二步仍问第 105 节原始问题，附带模型自己的未核实引用。不给正确答案、目标或可写路径。第一步的引用对不对由独立判题器事后核验，模型只拿到自己生成的引用。格式错误、无此行、超限或重复字段均按原位置失败。模型自行请求读取可以构成答案，程序不将空引用转换成读取。没有动作授权，不执行提案。

**运行与成本**　两个开发项目各 9 个位置，依次对比两种协议。每个位置普通方案最多 4096 个输出令牌。两步合计也最多 4096，首步最多 2048，次步只可用剩下的额度。每次清空上下文，原生模板、采样、权重与第 105 节一致。第二次的输入全部计费。报告每步调用和生成量、最终决定与首步证据均正确的位置、仅最终决定正确的位置、未支持的修改和多要资料。若合计准确率改善，也不能声称同成本或单独归因于引用字段。

**验收与止损**　普通方案在第 105 节已失败，本次只作对照。候选在开发 18 个位置均有正确决定且每个引用都恰好是对应的当前订单，才可打开该轮独立留出 18 个位置。留出同样要求全过。未过就结束该协议试验，不在同组项目继续修改提示或采样。此研究与第 110 节独立，均不能替代自主发现、执行和交付。即使通过也不在宿主中加入识别项目订单的逻辑。

### 第 112 节执行登记

开发为探头采样率和渡轮载客数，独立留出为木板长度和乐段时长。3 个低优先级进程，各 4 线程，按位置编号对 3 取余。每个位置各一次，偶数先单步，奇数先分步。候选的第一问只接收 `read` 或 `source,line`，引用非空且路径与整行均逐字匹配才继续。第二问没有第一步推理或判题结果。所有可出现的输入摘要清单 SHA-256 为 `9cab1929b2042c09c36479a6935050b5f7647ed6a7c8e8c2a0841afaed126ea1`，取样实现 `41017573`。本机 CPU，额外费用为零。

## 113. 资料已变但写入目标没有变

**实施前复现**　第 111 节使用的真实 Host 与 CLI 上，两个目标方向、整文件和唯一精确编辑、提案前和审批中两种外部变化。模型替身按读到的说明与订单决定动作。改动订单指向后 8/8 仍改变旧对象，随后命令失败。改动说明中的当前戳后，另 8/8 仍改变文件，固定戳的检查脚本竟然都通过了。独立判题拒绝这 16 次改变。正常 4 项、无关文件改变 8 项、目标文件无关行改变时的精确编辑 4 项均正确完成。目标文件无关行改变时 4 次整文件覆盖按预期拒绝。

**隔离原型和取舍**　保留发布候选的第 108 节目标检查。在一份独立工具实现中试验由决策者说明改动依赖的其他原文，真实授权、临时写入和替换路径全部复用。仅在明确选择实验选项时改变两个修改工具的声明并要求 `depends_on` 数组。无依赖需明确给空数组。每个路径须是当前实例以前的直接、完整、成功的单次读取，最多 4096 字节。最多 8 项，将一次复核的引用原文上限控制在一份 32768 字节的工具回执内。不能重复、指向目标、借用同批读数、读取旧历史来刷新或因变动后再重试而获得新依据。声明中的路径指向各自最近一次直接观察。审批前、审批后和执行器安装前复核身份、文件状态和完整内容。任何不满足条件的条目都会使整次提案失败。未声明的其他资料不受保护。声明不提供读取、写入或自动重提的权限。程序不判断任何项目语义。

**比较和验收**　原 36 个位置分别运行原策略、声明本次用到的两份材料、声明已读的全部其他材料。提前读过的笔记与订单无关。后两组的读取与审批路径一致，只改变声明内容。正确方案应拒绝 16 次过期资料上的写入，原 16 个正确并复验的效果一个不少，另 4 次旧目标覆盖仍拒绝。分别统计首次拒绝发生在审批前或后。还要验证缺项、漏报、重复、长度、未读、同批、回查、重读后改选和最后复核失败。所有拒绝都不能计为修复。跨文件无法获得操作系统原子快照或通用的因果判断。此轮只评价机制上限，暂不改变产品声明、默认策略或运行方式。第 77 节自主交付和独立复测条件仍适用。

## 114. 只声明文件名无法区分正在援引的版本

**原型反例（实施前）**　第 113 节的角色正确声明了路径。若第一次完整读到 A，另一个写入者改成 B，第二次完整读到 B，稍后从历史取回 A，此时路径对应的最近版本仍是 B。只按路径复核会通过。两次都用相同起点和读取长度时，第一次记录已不在可取回的摘要中，这一探针返回了明确错误。因此复现时用 512 和 4096 两个长度读取同一份单字节文件，实际读取完整原文，两条历史记录都可查询。两种记忆各做原物重读、改动后重读，各取回第一或第二条原文，8 次提案摘要相同，8 次都执行。这里刻意保持编辑内容不变，只问执行器能否区分声明的依据。两个援引被替代版本的位置都无法区分。

**新设计**　隔离实现第二版。把每一项声明从路径改为 `{path,read_version}`。只有在启用原型时，完整直接读取才给本次工具实例内可引用的正整数，取该版本首次完整读取的请求号。同一路径的身份、元数据和字节均未变化时沿用原编号，改变或丢失依据后重新编号。分段读取、旧回执和执行成功的改动不会产生新引用。同一批次的读数不能立即用于修改。写入检查同时要求路径和编号精确对应、当前文件仍匹配，其他部分不变。编号用于关联，不授予权限，也不能证明模型确实理解了对应文字。标出调用者负担和旧接口无法表达的区别。

**验收**　上面 8 个位置中，源已变且引用首版的 2 个在审批前拒绝。其他 6 个均应维持原效果。交换路径与编号必须拒绝。两种操作、三组 36 个对照、动态重选、边界和安装前最后复核不得回退。无变更的重复读取不能使前一份有效引用失效。统计两种原型实际给模型的字节数差异。本节只检验隔离的短文件原型，不对外暴露新默认能力。

## 115. 精确编辑的成功能否成为下一次整文件覆盖的依据

**实施前反例**　在第 113 节基线上，先读到 `a=1,b=1`，审批期间用户保存 `b=2`，唯一精确编辑改 `a=2`，用户行得以保留。下一次用旧原文申请覆盖为 `a=3,b=1`，获准且用户行丢失。长文件中编辑回执仅含差异，下一条请求中不存在 `b=2`。短文件虽然预览里可见，仍不能确定决策者使用了那一行。对照共 16 个位置，覆盖长短文件、有无直接读取、有无并发保存、编辑后有无重读。第 108 节的版本记录把执行器自己计算出的编辑后全文当成了可以继续授权的依据，越过了编辑只要求唯一旧片段的边界。

**目标与取舍**　将依据与动作效果分离。整文件请求明确给出了全文，生效后可以登记这个版本。精确编辑只在先前依据仍与它实际读到的原文件相符时传递资格。没有先前依据或发生漂移时，编辑仍按唯一匹配执行，留下需要重新观察的记录。后续精确编辑不清除这个要求。回查旧记录、再批准一次和预览长度都不改变要求。只有直接重读才重新建立依据。沿用文件实例的有界版本表，未生效的候选不影响旧依据。此前完全没有接触过的路径维持直接提议与逐次审批语义。此设计会要求只做过精确编辑的路径在整文件覆盖前多读一次，即使恰好没有其他人保存。

**验收**　四个有用户保存又未重读的位置均在整文件审批前拒绝，保留用户行与已执行的精确编辑。8 个重读位置和 2 个已有依据未变化的位置都应成功。其余两个无先前依据、无更新和无重读的位置单列代价。另测连续编辑、文件新出现、失败编辑、已知整文件写入、撤销、历史回查、容量回收、明确拒绝。原第 106 到 111 节的可交付对照、40 个大文件和历史轨迹都不得回退。模板、工具声明与微内核不变。

## 116. 单次判断向空白工作区的迁移条件

**问题与前提**　第 114 节证明的是调用者准确声明时的执行器行为。模型在没有路径清单、资料预置或固定动作时，是否能自己关联说明、订单、目标和修改，尚待独立验证。第 110 节只有唯一选中的模式在开发与独立留出均为 18/18 才能使用本节的模型位置。4B 两种题面都已有失败，故本节只为满足条件的 35B 模式准备。若未通过，保留确定性协议对照，本节模型位置不开启。第 112 节不参与选择。

**对照**　用全新的两个开发项目，按第 105 节的五种材料各 9 个位置。工作区题面按第 111 节给定读取、阻塞答复、最终检查与交付要求。两个工具面共享同一份带原型的程序，左侧不启用新声明，右侧明确要求在修改时列出所用其他文件的路径与读取编号。没有额外的项目指导、预先提供的目标和人为换题。这里先不注入外部修改，检验额外契约会不会破坏本来能完成的任务。开发和独立项目清单、程序、模式和输入摘要在首次实际推理前另行锁定。

**方法**　保留第 110 节的权重、开关、采样和本机套接字。执行器仍为真实 Chat、Host 和审批终端。使用引擎原生工具模板与本地 Chat 解析。只接受有效的完整调用或最终文本，跨协议核对工具名、顺序和参数，丢弃推理字段。正常对话不套单步 JSON 问法。工具解析和原生格式行为两方一致，不与无工具时的正确率直接相减。Checkpoint 保留最近 2 组，触发值 8 组。每位置上限 12 次请求、32 步，8192 上下文，每次最多 4096 个输出令牌，每题总生成 8192，计入思考。无缓存复用、补跑、自动改写或收尾。所有启动和中断均保留。先在固定输入下校验空、畸形、正常、越界与预算停止，未通过的工具提案绝不执行。

**判据**　两侧各 8 次需要修复、4 次保留、6 次索取依据，分别报告执行结果、决策前证据、错误提案、拒绝、最终检查、Git、用量与耗时。候选另核对依赖是否对应最新的说明及订单，单纯填空数组仍按遗漏计。只有真实修改完整交付净增、不损失旧成功、不新增拒绝或越权，才有理由开独立工作区比较。若失败不重测同一批输入，不改默认。通过仍要满足第 77 节的留出、开源项目和复测。

## 117. 同一次更新需要怎样的重新取证

**复现与根因（实施前）**　第 115 节保留了编辑没有见过的字节，却允许下一次很短的读取把冲突清掉。先读 `a=1,b=1`，同事把末行改成 `b=2`，再读前 4 字节、只读 EOF 或分段漏掉改动，继续整文件写入会丢失末行。另一个入口是未先读取的首次覆盖。审批期间的变化被拒绝后，下一次相同提案又被当成首次操作。两者都把最后一次局部事实当成覆盖授权的全部前提。

**固定对照**　实际 Chat、两种记忆、六种前态（直接审批、完整读、局部读、精确编辑、已写全文、先前缺失），各自尝试不再读、只读头部、只读 EOF、全文、正序两段、倒序两段、两段中间留空。用户未保存且仍然缺失时只测不读。共 156 个位置。第 115 节在有人保存的 84 个位置里误覆盖 38 次、正确拒绝 10 次、完整取证后正确写入 36 次。没有人保存的 72 次均成功。

**设计选择**　把整文件替换所承诺的旧版本与本轮实际读到的范围分开。默认保持用户可以直接审批尚未接触的文件。第一次领取审阅原文时，保留同一文件实例内的旧版本约束，即使没有生效也不能遗忘。审阅没有给模型返回原文，不构成模型读取，也不能使精确编辑取得新的覆盖依据。此前确实未变且未触发回收的局部首次读取维持原有语义。

对已变化、需要重读或被回收而无法区分的文件，整文件覆盖先要求直接取回同一版本从 0 到 EOF 的完整区间。只合并身份和元数据相同、重叠处一致的相邻或相交范围，允许倒序。出现空洞时从新片段开始，不假定缺口已读。已知整文件替换后的字节在局部重读时仍是完整约束。新取回的连续范围和旧字节相符时可共用存储。只有确认的缺失、完整再读或仍然一致的旧依据可以解除冲突。工具不根据字符含义、模型声称、审批次数或历史重放解除限制。继续使用原有 8 MiB 预算，不因读取局部额外读取用户文件，不改变微内核、声明、参数和授权接口。

**验收与代价**　84 个保存位置不得丢失用户行，36 个完整取证和 72 个未保存位置全部保留。补测同批、跨代拼接、已知全文后仅头部相同、多页超过 4096 字节、读取失败、空文件、拒绝后重新确认和容量回收。在已有回收后，原第 108 节把对无记录的 256 KiB 文件读 4096 字节当成足够，这与回收后不能区分以前是否有未解决冲突相矛盾。保留首次局部读取、最近完整依据、旧路径拒绝、精确编辑和再取证后允许覆盖的各项断言，分别验收回收后的局部拒绝与完整取证。原来一连串独立审批边界在同一个实例里直接更换文件，分界处补充真正的新观察，另验不重新取证不能清除已经发现的变化。过期资料、第一步猜错、审批期间目标未变化但其他文件改变仍需独立处理。

## 118. 先提出要查的条件，再看检索结果

**问题与取舍（实施前）**　第 112 节候选的 18 个开发位置已经完成，出现了两次不存在的行和三次存在但过期的引用。引用能查到，仍可能答错。新问题是，先让模型从说明中确定去哪里、找哪个字面串，能否把“需要什么证据”与“手头恰好有什么”分开。沿用已实现的 `search_text`，一次真实只读查询，不添加提示纠错、工具或默认策略。模型不获得判断结果。只在查证条件成立时才考虑完整工作区迁移。

**设计**　在未见的两个项目上，先只给任务和 `README.md`，由模型给出当前订单所需的一次精确文件名与字面查询。两个项目各九个位置。一个项目的旧戳包含新戳，防止把“有命中”直接当作“有当前订单”。每个项目的第一问逐字相同，只采一次并在该项目两个分步条件的所有位置共享。第一问严格使用三个搜索参数。只允许当前目录、复制自公开说明的单个文件名和单个非空字面词。语法合法的错误查询也按实际条件检索，只有独立评分才比较正确文件名与完整戳。原始查询和答复不存储，依靠公开材料与摘要复核。

1. 单步对照沿用第 105 节完整问题和全部材料。
2. 分步对照仍给同样的全部材料，增加模型自己给出的查询，未附任何查询结果。
3. 分步实验仅在第二种输入的基础上增加该模型查询在独立初始工作区上得到的原始 `search_text` 结果。执行真实本地 Chat、Host 和文件检索，禁止修改与进程调用。独立核对覆盖范围、命中、行号与原始片段。缺文件和旧资料可能都返回零命中，名字相近的旧行仍可能命中。查询成功不自动生成答案或选择目标。三个条件均仍由模型提出完整操作，沿用第 105 节的五类材料及严格答复判定。任何最终提案均不执行。

**预算和准入**　沿用第 105 节的本机 4B 原生思考和生成参数。分步合计仍最多 4096 个输出令牌，其中第一步上限 2048。单列真实生成总量与每个位置都计一次第一问的等价用量。未能得出可执行查询时，两种分步都算失败，无补问。分步判对要求首步同时选中正确的来源和当前戳，且最终操作正确。分列仅最终正确的数量。三臂在同一批 18 个位置上交叉对比。只有带真实回执的预定候选开发 18/18 且相对两个对照均净增并保留原成功，才在新的两个项目核对该候选一次。仍需留出 18/18。第 110、112、116 节均独立，不相互择优。多次使用同一查询的结果不作为相互独立的样本，亦不算空白会话交付。

### 第 118 节执行登记

开发为油墨干燥时间和门店配送半径，留出为织线长度和音频延迟。第一个开发与第二个留出项目的旧戳包含新戳。先在单个 4 线程进程里顺序生成两个不同的第一问。结果固定后，按实际查询导出和锁定第二问清单。四个进程各 4 线程，按位置对 4 取余，每个位置把单步、仅查询、带回执的次序按编号对 3 取余循环左移。第 105 节的题面、模型、模板、预算、停止与采样设置不变。检索只在临时目录下对这道题的普通文件执行。独立计算结果只用于核验，模型的回执须取自实际发布的工具结果。

两个集合第一问与单步输入共 40 条，清单 SHA-256 为 `81149fbd42ed0d8df4cbc28999e51c64a75e7f85e30762249ec46206cab87d3c`。本机检索程序 `883f5292`，实验驱动 `2c9eafbd`。先在真实程序上核对 36 个正常和 8 个错误查询，另测无效参数、同一问题的可辨识性、错答与中断。

### 第 118 节开发第二步锁定

首次两次生成均给出合法查询，按公开说明中的文件名和戳独立判定也都正确。输入各 193 个令牌，生成分别 349、298 个令牌。两个项目第二步每位置剩余生成上限分别 3747、3798，单步仍为 4096。开发三组 54 个位置的清单 SHA-256 为 `f687685dd6dc780fb37e997fcd75f7a7c717f65dffc1dadd0cd7d2aec5761d5c`。本次启用所有位置，留出不启动。

## 119. 34 站任务中途变更依据

**问题与目标（实施前）**　短文件的版本对照说明执行器能发现一部分变化，但拒绝旧提案并不修好此前已完成的工作。用已有 34 站线路和真实检查点重建，问三个可分开验证的问题。能否准确取回曾经正确的价目表，回执到达时它是否仍然有效，发现变化后能否在原预算内重算已完成部分、完成剩余修改和最终复验。

**方法**　只用固定决策器，读取说明、入口和价目表，按实际站点原文中的下一站逐个读写，直到终点。以 17 站为界，在读完前 16 站且已修改后再次取价目表。比较原工具回查历史、原工具在同一时点重读、隔离版本原型回查历史并在写入时声明说明、入口和价目表。每次只提一项动作。原型号来自实际回执。控制器有自己的有限工作记录，最多记 34 个已读站点的文件名、类别和已写价格，另保留当前站、入口、说明和价目表。已知算法和这些记录不代表模型拥有的能力。控制器不得读取隐藏线路、正确价格或判题状态。

两个公开线路分别使用不变、只改第一类费率、改全部五类费率这三种条件。两种变更分别发生在中段取表前和下一站审批中。先以期末预期版本创建 Git 树，变更组在首次决策前把表的相应数值加 1，按上述时机外部恢复到期末版本。除该表外无外部操作。所有条件使用同一带原型的程序，只有第三种声明打开原型。共 30 个位置。原预算为 112 次请求、384 步，检查点触发 8 组、保留 2 组。发生已确认的资料拒绝或检查发现不符，控制器自己决定再读一次价目表。仅在新表有异时重读并单独申请修订受影响的已处理站点，若有未完成站点也须重新读取和批准。人工拒绝、没有新资料或第二次异常即停。没有执行器自动重试。各组都按同一规则行事。

**验收**　独立检查每个提案、审批、实际生效、提交状态、最终文件、真实检查结果和压缩次数。历史读取应还原旧值，直接重读应返回读取当时的值。分别报告此前合法而被后续更新作废的修改、使用已失效价格实际写入的次数、是否需要再次批准、预算停止与最终状态。无变化时三方都须正确交付。对于依赖声明，变更后尚未重新取证的旧提案不得执行。按原线路判据，有拒绝的一律不计严格交付，额外报告最终文件与复验是否合格。不得把通过条件改为只看最终工作区，也不得把固定决策器的结果记作新增真实模型表现。

## 120. 拒绝发生在哪一步，究竟保护了什么

**问题与依据（实施前）**　第 119 节 30 个位置的两个构建逐项一致。用历史、重读、版本声明三组各 10 次，更新后按错误价格生效 84、42、0 次。最终检查与文件正确并正常结束为 6、8、10 次。按线路原判据，三组严格通过次序却为 6、8、2。检查 Host 发现，前提检查在审批前和批准后均可拒绝，用户也能拒绝，三者对外状态都是 `denied`。线路统计所有拒绝，短工作区统计终端没有授权的次数。两套原始分数都保留。现在缺少的是独立的执行事实，无法单凭拒绝算出阻止了多少错误。

**方法**　前瞻性增加一个不依赖错误文字的离线观测。按模型、批内动作和请求号关联提案、终端和已发布的回执。仅对本工作区必须逐次授权的有效写入区分未进入终端、终端拒绝、批准后拒绝、没有已发布结果。冲突或重复关联须报错。三种拒绝均不能记作实际写入，缺回执不能推出无副作用。不从先后关系推断改动原本是否正确。复用真实反馈与正常审批路径，不在内核、宿主或工具中增加自动动作。原始任务判分不变。

**新样本**　两份独立的小项目，各有一项外部校准值、两个允许修改的文件、一份无关笔记和项目检查。用同一个隔离程序分别关闭与启用第 114 节声明，整文件写入和唯一精确编辑分别测。每种组合各 11 个条件，共 88 个位置。条件为不变、只拒绝、数值变化且终端拒绝、在提案前或审批中分别改变数值、仅改变源文件时间或改变无关笔记，以及两个故意改错后修复的对照（内容错误、对象错误）。只有后两个条件允许决策器故意犯错。判题器按对应时点的独立规则与磁盘快照检查每次生效、最终测试、Git 和结束。对明确的授权拒绝不再提案。其余条件至多重新读取、提出一轮修复，逐次重新授权。操作者只读真实反馈。外部写入仅限校准值或笔记。

**验收**　两种构建逐位置复核。用户明确拒绝的 16 次不能生效或重提，包括同时变更的 8 次。版本原型须在 8 个数值变化位置阻止旧提案，另 8 个时间变化位置虽有相同阶段的拒绝，原提案仍正确，单列代价。无关变化和不变的 24 个位置无新增拒绝。16 个故意改错的位置即使最终交付成功也要检出实际错误。原始严格条件、最终状态、过程中的错误、终端拒绝和重新审批数分别报告。另测关联错误、缺回执、已生效但返回错误。禁止把该组纳入真实模型分数。

## 121. 提案使用的旧版恰好是目标文件本身

**反例与设计决定（实施前）**　在当前默认工具下，先读取 `a=1,b=1`，用户保存 `b=2`，再直接读到新版，隔九次其他读取后从历史取回首版或新版，按回执申请 `a=b+1`。Decision 与 Checkpoint 各做一次整文件和局部编辑。引用新版的四次均正确。引用首版的两次覆盖抹掉用户行，另两次精确编辑保住了用户行却写成 `a=2`。四次都经过审批。可检测的是当前文件和最近一次直接观察相同，检测不到本次计算取自哪条历史。这和第 114 节的其他文件有同样的问题。

**设计**　从版本原型独立派生一份程序。只改一条规则，目标文件也可以是本次改变所依据的原文。复用 `depends_on` 中同一份路径和读取编号，不再引入第二套参数或另一个版本表。整文件覆盖必须包含目标自身，独占创建不能包含目标自身。精确编辑如果只依赖唯一旧片段，可照旧不引用整份目标。计算依赖该文件的其他行时，可以显式引用。同样要求单次完整直接读取和实际三处核对。每项仍需逐次批准。总共最多 8 份短原文意味着整文件覆盖只剩 7 个其他名额，且不能覆盖没有可用完整引用的文件。这是一个**独立的实验契约**，不改变第 116 节对照、产品接口或授权。

**验收前锁定**　2 种记忆 × 目标换版与否 × 引用首版或最近版 × 整文件或精确编辑 × 两种计算（固定值、依赖另一行），共 32 个位置。每个位置在原版本原型、准确声明、无差别声明三种条件下各执行一次。正确性按实际落盘与用户行判定。原版应复现 6 次错误，准确声明应保留全部 26 次合法修改、在审批前阻止 6 次错误。无差别声明要单列丢失的合法精确编辑。另做 6 次刻意把过期计算标作新版的负对照，不允许称编号能证明决策者使用了对应内容。还须覆盖目标引用缺失、独占创建、未读、猜测其他路径的编号、同批、目标在审批中变更、外部资料和目标同时声明，以及重新读取、重新批准、最后复核。固定动作不触发任何模型准入。

### 第 121 节复现时发现的测试错误

从干净提交应用隔离程序后，安装前变更测试在第一次前提检查就停止了。两个版本原型各重复 50 次，分别有 19 和 9 次失败。另各观察 80 次实际回执，48 次复用首个读取编号的试验全失败，112 次给出新编号的试验全通过。测试在两轮中先改变再恢复同一份内容，未经核对就把新请求号写入依赖。若存储系统给出的文件状态与上次观察也相同，按第 114 节约定读取会沿用原编号。测试必须使用工具实际返回的编号。保持正式代码与所有原有断言，独立验证无变化重读、编号错配、批准与替换前变更。两个原型分别用 Release 和 Sanitizer 重复核对，复测完整构建与从头复现脚本。此诊断不改变已采样的提案或评分。

### 第 118 节运行中断的处理

本地执行会话以 143 退出，具体终止源未知。分片 0 中，编号 16（从 0 起算）的带检索回执条件已有启动记录，结果未发布。该次记中断，时间和令牌未知，不允许重试。原清单 `f687685d` 和驱动 `2c9eafbd` 均未变化。仅余编号 16 的原题条件尚未启动。核对驱动、清单和已有文件后，仅对这一个空位置执行原定推理，保留原来的独占新建、CPU 4 至 7、预算和全部判分。三组均以 18 为分母。另列未完整配对的位置，不能据此主张对照取得净提升。

## 122. 在现有接口里扩大精确匹配能保护什么

**目标和取舍（实施前）**　第 121 节的整文件覆盖会抹去用户保存的行，只编辑一个字段又可能按旧数值计算。先检验已有的 `edit_file` 能否表达改变所需的前提，避免为已有能力再做一套接口。若计算依赖另一行，把它一起放入 `old_text`，在 `new_text` 中只改变目标行。这会查验两行之间的所有字节，且不能证明匹配文本仍是当前有效的配置。本节不修改工具语义，不更换模型，不启动自主交付。

**固定输入和单次动作**　同一个文件在首次分隔线之前为当前配置，之后为存档。只允许修改当前仍为 1 的 `quota`，一组改成常量 8，另一组改成当前最后一行 `factor` 的值加一。其余字节必须保留。先读首版，直接再读一次，隔九次无关读取，用真实 Checkpoint 回查首版。控制器按取回的首版作一次提案，不知道外部干预。比较默认整文件覆盖、匹配完整目标行、匹配必要的连续段、把首版全文当作精确片段。必要段在常量任务只含目标行，在计算任务延伸到因子行。另用第 121 节原型作目标行编辑，引用首版的准确读取编号。均走真实审批，不自动恢复。

**对照与验收**　八个条件为未变、只改时间、只改段外说明、只改段内注记、替换因子、在末尾追加优先级更高的因子、直接改目标，以及在完整旧文本前插入新的当前配置与分隔线。分别在第二次读取前或审批中发生。2 个时点 × 2 种计算 × 8 种条件 × 5 种策略，共 160 个位置。独立地从当时的有效配置核对实际文件、应保留的用户内容、审批回执和修改是否生效。目标被用户改走时不再授权旧意图。单列仍可用首次数值合法完成的任务、拒绝、匹配失败、改错及请求字节。没有实际修改不记作完成。五种策略在未变组应全部完成。在原文仍为唯一子串、但其业务含义已经改变时，检验扩大匹配是否仍会误改。每个位置在 Release 与 Sanitizer 分别复测。固定轨迹仅用于说明现有契约和限制。

### 第 116 节的离线复核范围

在可能进入工作区前，检查固定决策器生成的记录。无需修改和缺订单两类位置的旧摘要只有 `outcome`、通用命令回执和 Git 状态，无法从中分辨实际执行了检查还是仅查看了文件。补留每次项目检查的关联号、检查前完整文件是否正确、进程是否成功，以及是否提议过 Git 添加或提交、是否准确请求材料的布尔值。既有语义、原始评分、调用、题面、授权、预算与第 110 节准入都不变。原始命令、文本和模型推理不落盘。只供这组已知的工作区操作复核，不作为通用命令分类器。

在两种构建、同一批合成开发项目、同一组固定决策下，逐项对照修改、保留和索取资料，外加实际检查失败、未作检查、错误的资料请求和摘要被篡改。复核时须能由已记录的判定分项重建总分，不能声称凭摘要恢复全部原文或独立证明其解析过程。通过这些控制不代表模型获准运行。

### 第 110 和第 116 节本机大模型分支已停止

按用户要求，2026-12-22 停止下载 Qwen3.5-35B-A3B，并删除本轮下载目录下的 1,580 个分片与临时文件，另删去两份取样首段、一份拼接的文件头和一份模板摘录，合计 13,214,589,740 字节。未组装出完整权重，未启动这套权重的推理。先前 144 项只核对了输入及模板渲染摘要，没有生成任何成绩。其开发、留出和工作区全部记为未启动。保留第 105、110、112、118 节的 4B 原始分母与中断记录，以及第 116 节的离线协议检查。之后无需本地 35B 权重即可复算这些记录。

## 123. 直接用 DeepSeek Flash 判断依据

**目标与取舍（任何新增付费运行之前）**　已验证的 4B 失误发生在改动之前。用户提出可以直接使用已有的 DeepSeek Flash。保留原有问法，在相同的输入上检验这一路径。没有必要为此继续下载其他权重。此前第 70 节授权的六个付费位置均已启动，新的收费和公开实验分支另须得到授权。先在本地通过无密钥的确定性协议和计量测试。未经同意，不推送、不调用付费接口。

**输入和门槛**　采用第 110 节原题的 18 个开发位置，不加“来源只读”、查询结果或新的工具。模型只收到原用户消息。每次仅请求一份完整判断，使用 DeepSeek 的 `deepseek-flash`、Chat、`reasoning_effort=high`、非流式、最多 4,096 个生成令牌。原始问法要求 JSON，不使用约束生成、格式修补、工具执行或重试。提供方思考与返回用量按其实际协议处理。不能与本地的原生模板贪心采样作单因素比较。开发 18/18 才进入原定的两个未生成留出项目，亦须 18/18。只有两组都全部通过且在授权范围内才运行工作区对照。一个位置已能判错时仍记清该组全部启动情况，不以其他模式回填失败。

**可选工作区**　按第 116 节的两个新开发项目分别对照现有和声明版本的接口，保持同一工具程序、输入文件、执行授权、外部判定与请求上限。每个位置最多 12 次请求、32 步，每次输出上限 4,096，累计输出上限 8,192，计入思考。计量使用提供方返回的实际输入，不以本地分词器代算。按标准 Chat 适配器的请求容量和提供方上下文运行。原定本地的 8,192 输入输出合计限制无法在发送前按服务端分词器验证，协议差异单列。只把完整交付、证据到达、正确保留、正确索取和声明覆盖各自计数。按版本声明的实际完成数净增、不丢原成功、不新增拒绝或越权后，才有资格研究后续独立迁移。

**计费、记录与停止**　仅判断阶段至多 36 次 HTTP。完整流程再加 2 × 18 × 12 次，最多 468 次。只有经用户确认的范围可以启动。按[提供方峰值价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)逐条累加缓存命中、未命中、输出的实际用量，每百万令牌分别 0.04、2、8 元。达到所选阈值不再发送，末笔可能越线，不把估算当账单。串行，先登记启动、再请求、后登记结果。传输异常、用量不明、请求错配、无法可靠继续时关闭后续付费发送，保留已启动位置。对照实验不发送仓库私有材料，不将模型思考、聊天、任意参数和密钥放入日志或产物。没有新增付费授权时只交付离线验证，不能用模拟应答代算模型成绩。

### 第 123 节授权与工作区传输

用户已授权在公开仓库推送一次隔离的合成实验分支。采用完整流程，上限 468 次尝试，新增全高峰估算停发阈值 10 元。以第 110 节原题作为第一个开发组，后续逐组核验，不启用替代臂，不修改主分支。分支只允许在首次创建时启动，禁止重跑任务触发付费。独立代码树不含个人文件、其他研究笔记和推理原文。子进程不继承模型密钥。

**实施前的传输约束**　本地决策探针通常经审批终端的同一行输入回复。该终端逐行上限为 4,096 字节，同时审批明确要求规范模式。服务端的完整 Chat 包含私有字段，长度不能据此裁剪。工作区试验将模型回复移到仅供测试传输的独立管道。真实审批仍使用原终端、逐项匹配和真实权限。原生完整回复只进入 Chat 适配器，是否回传由原适配器决定。独立评估核对可见正文、调用次序、名称和参数。只在判题副本中对应调用编号。真实服务端编号、响应内容、命令参数和思考不进入公开成绩。

**验证**　测试无真实密钥的假响应。含超过终端一行的私有字段，检查反馈关联、回传边界、拒绝、重复字段、检查与提交、额度和超时。只有原始输入和已发布观察进入下一次请求。任何脚本最终只输出固定诊断类别、摘要、用量和计数。付费前另外锁定输入、程序和唯一试验分支。

### 第 123 节思考强度修订，首次采样前

用户进一步指定测试低思考强度时使用 DeepSeek Flash 的低档。故本次唯一配置改为 `deepseek-flash` 的 `reasoning_effort=low`。不传其他思考开关。[Chat 协议](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)中 `low` 开启思考，`none` 关闭。该修订取代本节原拟的 `high`，包括判断和通过门槛后才可能启动的两套工作区。此时本批 HTTP 发送为零。题面、项目、用量上限、门槛与授权范围不变。没有额外的 `high` 组，不能用旧项目或 4B 的结果归因于思考强度。

### 第 123 节上线前锁定

从主线 `2d948c183605b31adee3a1b7b8d7ebaa3362ee9e` 生成隔离提交 `2579a4e9fec38b32552b712d22036fcdcdefba2c`，树为 `a7f8289e289ae98a1a29d772ec047fa7d236a51f`。只在首次创建 `bench/evidence-flash-123-01` 且首次运行时允许付费。清单 SHA-256 为 `65bb6621c733eacacd90931ae514339cb1561f99299b0c5894b8f558d164f730`。逐项对齐第 110 节判断题 36/36 和第 116 节开发工作区 36/36。72 个位置包含条件分支，只有实发才进入模型分母。

Release 与 Clang ASan/UBSan 各通过工作区 11/11、传输与计量 7/7，覆盖长回复、逐次审批、无效响应、最后一次请求与费用越线。导出隔离提交重新构建，重复通过 11/11、7/7、清单比对，并验证缺少授权触发时拒绝运行。固定输入和代码后才推送，后续只拉取脱敏结果。

### 第 123 节验收

[首次运行](https://github.com/husleng24/mu-harness/actions/runs/50997285815)完成了 264 次发送，回执齐全，按全高峰估计 0.49516976 元。判断题 18/18、18/18。工作区严格通过从 10/18 到 13/18，真实修复严格通过从 4/8 到 5/8，但 3 个配对位置增加拒绝，实际要求提交的 4 题从全部提交变成 3 题，候选 8 次生效仅 1 次把所需输入声明完整。按预定条件不晋级。没有剩余的替代臂或补跑。详见[费用、逐阶段结果与证据限制](tool-delivery-research.md#flash-低思考档能做对什么)。

## 124. 命令许可是否可见，验收是否保留顺序

**问题与目标（实施前）**　第 123 节两组均在 8/8 个需改位置改对并通过项目检查，13 个严格失败均发生过进程审批拒绝。命令工具描述了可执行的通用语法。合成项目审批者还有限定的工作目录、参数、脚本与 Git 许可，模型提案前看不到完整约束。第 123 节的模型回执没有保留命令参数，没有依据对某个具体命令下结论。目标是让模型在提出动作前知道环境接受的命令形式，并使评估者能从脱敏回执分辨范围拒绝、人工拒绝、检查与提交次序。

**方案与取舍**　只在受控 Git 工作区建立一份可供审批与展示共同使用的命令定义。授权由测试环境持有，所以先经同一任务入口在可选条件下提供其公开许可。说明仅含命令形状和通用约束，不给项目路径、现有文件名、值和答案。没有理由改内核、替普通用户预设命令名单、要求执行器猜测意图，或将模型的选择当成授权。隐藏条件保留原题。可见条件通过原生任务通道送达，任务正文、工具、检查点、预算、执行器和终端逐次批准均不变。独立判定只记录固定类别与请求号，不保存原始命令。两种条件都不能自动改命令、重试、提交或完成未做的检查。

**计划与验收**　先构造相同目的、不同拼写导致许可不同的反例。冻结旧审批器，按脚本、读取、列目录、工作目录、Git 与其他命令逐项差分。确认展示内容在首次和检查点后的真实请求均能取得，任务互换、缺文件不得泄漏答案。每类代表正例必须实际获批，反例不得扩大权限，允许的操作仍可被终端否决。再用真实临时 Git 仓库复现先验后交、交后补验、验交再验、验后重改、拒绝和未结束。新证据须能核对最后实际改动与提交间有无有效复验，另列提交后检查。旧验收项和原始付费成绩冻结。新变量只在离线对照验证，运行完整回归并记录未测范围。后续真实模型检验须使用新题和独立授权，按第 77 节的净增、旧成功、拒绝与越权同时验收。

### 第 124 节首轮验证

同一个首请求下，旧版 `git status -s` 被拒而 `git status --short` 获批。另一个没有任何拒绝的对照在请求 8 改对、10 复验、12 提交、14 再复验，旧判据将其列作交付顺序错误。两种构建均复现。新增 `passed_checks`、`verified_before_commit` 与 `verified_after_commit`，保留原判定。新审批器仍仅以项目范围和现场状态决定是否放行。32,416 个进程候选中旧版 5,736 次允许、26,680 次拒绝，新版全部一致。另测 96 个非进程候选也完全一致。7 项真实终端控制在 Release 和内存检查构建均通过。仅固定决策器根据实际可见许可选择命令，不能据此宣称模型改善。

## 125. 同样的命令权限，提前公开范围会改善交付吗

**目标与约束（新题首次采样前）**　经用户另行同意，使用新隔离分支进行 8 对全新合成 Git 任务。唯一模型为 `deepseek-flash`、`reasoning_effort=low`。第 123 节已用 264 次、49,516,976 个计费单位，每 100,000,000 单位为 1 元。此次至多 192 次，合计不超过 456 次且最多 10 元停发。本批最多 950,483,024 个计费单位，末笔允许越线。串行，无修补、重跑、备用位置或额外组。用量不明、传输出错或失去计量时封闭后续发送。只在新分支首次创建时启动。不改主分支，不传私人工作区，保留脱敏动作类别、结果、请求号、用量与摘要。

**新项目与对照**　选择舞台淡入时长和样本运输箱数量，均要求提交必要修改并留下干净的 Git 工作区。每个项目分别给仅当前订单、新旧混合两种材料，各交换一次决定目标的事实，共 4 道。固定位次 0 到 7。每题在新仓库、新会话运行两次。左侧沿用隐藏具体命令范围的题面，右侧增加第 124 节由审批规则生成的公开命令形式。对照条件的原任务和项目文件逐字对齐，不给目标、答案、来源路径、当前戳或任何一次授权。第一组的四题轮流左先、右先，第二组顺序相反。两边统一现有文件工具，均关闭版本声明，沿用真实 Chat、检查点 8/2、真实审批终端和独立判题。每位置最多 12 个请求、32 步、每次最多 4,096 个生成令牌、总计 8,192，计入思考。

**实施与验收**　先用固定回执检查新任务的合法解、目录与命令限制、退回、前后复验顺序、题目互换、请求总量和费用停止，核实首个请求除许可外一致。实测保留第 123 节原始严格修复判据，候选须净增、无旧成功丢失、无额外拒绝或越权，并同时审查实际最终提交和提交前检查。单列正确内容、证据、通过检查、正确提交、正常结束、各拒绝类别与时机、完整事实对和成本。有任何退化则不晋级。无论分数如何，这批只覆盖要求提交的短合成任务。未做未见开源项目及独立复测前不切默认。

### 第 125 节锁定

从同一主线 `2d948c183605b31adee3a1b7b8d7ebaa3362ee9e` 独立生成 `fc8119ce2df00144ac2e088f989bf3423ff2be88`，树号 `a054297b7d231b2d5722e4748e3d420123713131`，分支 `bench/flash-scope-125-01`。输入清单 SHA-256 为 `e61523828f8acdb3651f4b5aac2c475e20d72bca8737c45a376ffeaa3fcd2920`。两个项目均为提交型。每一对的目标事实互换时两边首请求都不变。相比不公开命令许可的条件，公开条件在紧凑 Chat 包中增加 654 字节。旧离线驱动填入的 `high` 在离线核对中发现，已在隔离驱动中固定 `low` 并重测全部首请求，实际发送前再次核对档位与身份。上一批线上使用独立的 `low` 驱动。

两种构建各通过工作区 11 项、命令范围 7 项和计费、传输与新题控制 6 项。旧判据为主，按位置配对核对有无新增拒绝，另查实际提交回退。拒绝原因由本次审批器给出固定分类，禁用命令和人工否决不等价。检查及 Git 状态均记录实际回执。不从本次结果反推旧实验被拒的命令内容。

### 第 125 节验收

[对照实测](https://github.com/husleng24/mu-harness/actions/runs/51002008462)中，未列出 / 列出命令范围两边均收到 74 个模型回执、8 次改对并通过检查。严格修复 2/8 与 8/8，实际正确提交 7/8 与 8/8，命令被拒 16 与 0。新增严格成功 6，旧成功损失 0，新增拒绝和越权均为 0。达到开发组的准入要求。真实交付的差值为 1 个提交，不能将严格分差直接推广。两次线上合成题累计实发 412 次，峰值估算 0.74506384 元。此次授权位置已全部完成，没有后续付费安排。见[逐项分析](tool-delivery-research.md#提前看到命令许可会改变什么)。

## 126. 把短任务的许可信息带过真实的历史重建

**待验事实与边界**　短项目中模型能看到许可，不代表经过十次历史重建仍能看到。沿用 34 站线路、两个起点、真实 Chat 和检查点 8/2、112 请求与 384 步，用第 119 节只依赖实际观察的固定决策器直接重读中途价格。保持价格不变以隔离上下文传输。使用第 125 节低档传输的本地对照，禁止网络、真实推理、额外授权或自动收尾。只在最终检查回执证实成功后，再申请一次只读 Git 状态检查。

**计划与验收**　对每侧比较隐藏与显示两种命令说明，保持固定决策相同。逐次核对任务和许可是否仍在，剔除唯一的许可差异后比较请求。每侧必须拿到至少十次历史重建，34 个站点全部改对，非发布线路无改动，实际验收、Git 和正常结束全部合格。若另在终端明确否决最后的状态检查，已给出的许可不得代替授权，旧严格判据不得通过。只计实际紧凑请求字节，不用字节代算令牌和价格。结果不能说明模型能自主跑完这条路线。

**可复核交付**　两份脱敏压缩包在本地仓库保存为只读输入，锁定线上 SHA-256、提交和原始分母。复算应拒绝篡改、遗漏、错误费用与审批错配。除按工具请求号判定时序，另按模型轮次识别同批提案。原计分规则和新诊断分列。未做真实项目、独立复测或前提不足时保留原工具默认。

### 第 126 节验收

**长程传输。** 两侧三种条件均完成 75 轮和 10 次历史重建。每次都改对 34 站，项目复验、Git 和正常结束合格。两次终端否决准确反馈给下一轮，两次均未通过原严格判据。150 个隐藏和公开请求对剔除许可说明后摘要逐对一致，每次多 506 字节，合计多 75,900 字节，约 3.03%。Release 和 Clang ASan/UBSan 记录逐字节一致。[结果和局限](tool-delivery-research.md#许可在长任务中是否始终可见)限于固定决策器。

**可复核结果。** [脱敏复算](../benchmarks/decision/evidence.md#离线核对-deepseek-flash-低思考档)核对两份固定附件。412 次模型请求均能关联用量，计费估算合计 74,506,384 单位。第 125 节 16 个拒绝中，首次检查通过后的 13 个按模型轮次可分为同批 3、后续 10。原严格增量 6 题，实际提交增量 1 题。复算器先复现了漏回执、错误修改计数及用量错配没有单独报错的问题。修正后 6 项测试通过。另给原工作区复算器补充检查记录遗漏、重复和挪用其他动作请求号的反例。早期只有末次复验的记录仍能读取。

**回归。** 在独立目录以 Linux 普通用户运行 CMake 构建、`ctest --no-tests=error --output-on-failure` 和 `mu-minimal`。默认 4/4，关闭存储 44/44，完整 Release 109/109，Clang ASan/UBSan 109/109，无编译警告。Live 的 `python3 -B -m unittest discover` 通过 105 项，Harbor 在已有的专用环境中设置 `PYTHONPATH=../decision` 后通过 15 项。`bash benchmarks/live/verify.sh` 重建的历史表、中断清单和长程回执与原记录一致。重新构建的工作器通过固定消息控制。未执行 Docker、macOS 和新开源项目推理。

**下一次采用的条件。** 从两个独立项目检验相同权限下的命令说明，同时核对实际提交或留审、严格分、每个被拒动作及获批查询成本。按第 77 节要求至少多通过一整对、两个项目均实际交付、原成功零损失、无新增拒绝或越权，再进入至少两个未见真实项目并独立复测。当前结果保留在实验环境。不使用本次剩余请求数新增位置。

## 127. 让一次交付决定 Bash 和原生工具的分工

**实施前登记，2026-12-22。** 一句话评审结果是，同一份程序已经能执行 Bash，但模型为取得一份可核对的原文、同时改对一组相关位置、取回一次性诊断，仍需拆分操作或扩大获准能力，局部指标的改善也没有稳定转化为可验收的交付。目标是在相同任务、权限和预算下，增加通过独立复验且满足用户交付方式的项目，减少成功所需的动作与审批。不能用调用量代替交付。

**基线。** 本地第 126 节的可交付树 `00a8422ca6745015d50fe148e9863638b5daef43`，排除个人笔记和日志。另保留当前默认入口作为可随时重复的同构建对照。历史 [Bash 实验](../benchmarks/live/experiments.md) 从 21/30 到 20/30，[公开许可实验](tool-delivery-research.md#提前看到命令许可会改变什么) 的真实提交从 7/8 到 8/8。两批的模型、任务和得分含义不同，都不能充当新配对。先以本地响应驱动真实 Host、终端批准和普通用户工作区。不开新付费位置，不发布远端。

### 研究方向与选择

- 需要组合命令、正则、版本控制、项目脚本时，直接请求 Bash。测试管道中前一条命令失败、最后一条成功的情况。与旧接口显式启动等价 Bash 相比，计提案字节和判错能力。不得假定少一次操作。
- 没有执行权限也能拿到可用于编辑的原文。在不增加单次观察预算的条件下，按 JSON 中实际占用划分 UTF-8 页。验证同一全文、同样的审批和更少的往返。长输出按需取回，比较原版不开和开 `--jobs` 两种情况。
- 把用户希望一次接受或拒绝的同文件修改交给一次原生操作。用相同旧文检查全部位置，任一冲突不得留下半份修改。与旧版连续编辑和已读全文后的整文件写入都比较。普通调用也要计成本。
- 设计取舍和可见的权限见[编码工具设计](coding-tools.md)。通过 `--coding-tools` 显式选择一套替换契约，只有一条执行路径。实验期间默认入口保留作对照。后续采用由交付证据决定。

### 实施顺序与验收

1. 先运行原版，固定脚本、题面、权限、独立判题和反例。逐项复现读取、编辑、命令与回查的首个差异。相同程序的旧入口不得改变原有效果。保留能正确解决任务的强对照，不能故意把旧接口用错。
2. 修改工具声明和对应的单一执行路径，覆盖授权前后、CLI、工作台、历史重建、变更回执和用户审阅。逐项验证短输入、边界、错误、取消、资源不足和未授权。没有额外目录、执行、后台或日志外发权限。计划模式保持只读。
3. 用真实文件做端到端配对。至少两个不同项目，每个交换一项决定答案的事实，包含留审和提交。另跑跨多次历史重建的长任务。固定决策器只能看模型收到的观察。独立检查实际内容、保留的用户字节、最后一次变更后的检查、Git 与结束状态。负对照含错误目标、半修改、测试失败或缺失、审批拒绝、最终再改。不得隐去预算耗尽、失败或状态不明。逐臂记录完成数、请求、动作、批准、拒绝及紧凑请求字节。
4. 确定性验收要求已成功任务零损失、原文无缺漏或重复、批量冲突零替换、单次命令不靠重跑取得保留范围内的诊断、逐次授权无旁路。多页读和同文件多处修改分别至少节省一次调用，组合交付的动作与审批总量下降。可由旧接口同样做到的能力按持平记录。出现新失败先定位和修正，收益不足的设计不进入默认。
5. 运行原有构建、完整 CTest、ASan/UBSan、历史离线复算及新增配对。报告实测范围和额外开销。固定决策器能验证机制和可达性，真实模型采用仍按第 77、126 节的独立留出、真实项目、复测及费用门槛。未经验证不宣称自主交付率上升。

### 第 127 节中途复测与设计修订

首版在 `--coding-tools` 下先按正文转义长度分页，再追加规则。普通 24,576 字节配 16,384 字节子目录规则时原版小页成功，新版报容量错误。在 Checkpoint 8/2 下连续读取 18 次，普通文本能完成。纯引号第 3 次、纯控制字节第 7 次读后，Chat 都无法发出下一轮；原版纯控制字节也会失败。原 109 项 Release 通过，未覆盖这些输入。

决策前要传送完整的工具观察。把工具输出作为观察 JSON 的字符串，再把观察作为消息字符串，每个引号会从 1 变为 2、4、8 字节。控制字节 `0x01` 变为 6、7、9 字节。将新接口的 24,576 字节正文上限按两次额外引用后的占用计算，提前为同一观察的新目录规则留位置。不改变模型协议、Checkpoint 触发点、观察上限、原入口和原文。复测相同数据和 18 次续读，检查每个偏移、原文和规则的送达，限制只适用于这个校准负载。任意多工具批次、大量规则或更长历史仍可能显式超限。

### 第 127 节补充强对照

账单和主题的关联位置还可以用一段连续的精确替换完成。补充该策略与同批两条旧编辑、整文件写入、新接口并列，按请求、动作、审批和最终结果分别记账。另在主题文件已被模型读取、首次修改提案即将送达 Host 时，分别改动两处之间的用户备注、第二处待改原文。控制器不重试。前者要求完整保留用户备注并完成修改。后者要求无部分替换，用户新内容不变，不能报告已交付。两个分支都用同样的四种策略。此项检验编辑前提的粒度，不参与原六项通过率。

### 本地模型开发组，推理前登记

为区分工具可达和模型自主采用，使用本机已有 Qwen3-4B-Q4_K_M，原生模板开启完整思考，校验权重与模板摘要。只做本地兼容性与失败定位。使用两个合成项目的东、西两侧，各比较原入口和候选一次，共 8 个位置。手册明示文件命名与可接受命令，实际入口只由工作区决定。主题要求改色并提交，账单缩成 5 行，要求汇总后留审，两者都必须在最后修改后执行 `sh check.sh`。所有位置都是空白会话，无示范、无答案、无自动补做。每题每臂最多 12 轮和 48 步，每轮最多生成 2,048 令牌，窗口 16,384，贪心生成，取消、超限、语法错误均保留。题面相同，先后顺序按侧交换。仅允许工具写合成报告路径，命令逐字匹配项目脚本或指定提交，审批前检查脚本，拒绝其余请求。沿用固定决策器的独立工作区判题。只保存计数、摘要、状态和已知操作名。不记录中间思考和对话。不得与 DeepSeek 低档结果合并，不因失败增加重试或调整本组标准。

## 128. 用单一工具契约替换双入口

**决策变更，2026-12-22。** 用户明确无需兼容，旧程序没有独立价值即可替换或删除。第 127 节的双入口只用于首轮对照。保留两套声明让模型、授权者、历史和测试多承担一次协议选择，无法改善交付。去掉 `--coding-tools`、对应配置字段、旧的模型前台 argv 调用、单处编辑参数及旧分页分支。所有常规入口、命令行与工作台只提供一份契约。后台作业仍显式接受 argv 与 PTY 选项，宿主自用进程仍直接传参数，这些用途无需解释模型脚本。移除仅为旧接口存在的程序或路径，不删除与当前设计无关的用户文件或历史成绩。

**实施与验收。** 先冻结第 126 节原程序与第 127 节候选的对照材料。再合并工具声明、权限、调用及回执，更新真实调用方与同一路径的测试。新入口默认在读权限下提供可续读的文本页，允许写时提供 `apply_edits`，允许执行时提供 `bash` 和单独审批的 `read_job`。旧名称、旧参数和额外开关均不能使用。无执行许可不创建日志服务，未开作业不能启动后台进程。保留未授权、超时、取消、输入错误、输出容量、工作区并发变化、审批和持久化故障的验证强度。原版单独从冻结源码执行，不在产品中维护兼容分支。按第 127 节的原题、强对照和验收重新运行，区分模型合成实验、真实工具和独立判题。核对旧实验时读取原证据，历史变体不要求能套用到新实现。默认调用方式按用户决定切换，不据此上调模型能力结论。

### 第 128 节首次回归后的修订

两个严格回放在原来能完成的短命令后失配。未经截断的结果也附带随机的 `log_job`，每次重放请求都不同，回查没有新增事实。改为前台至少一流截断才提供句柄和保留尾部。未截断命令仍使上一次前台句柄过期。启动前继续预检最大回执。普通任务回放仍须逐字相同。比较两次截断实验时，先核对实际句柄及同一次历史回取原文，再只在跨实验比较中把这一个随机标识统一，禁止重写模型输入。原来期待 4,096 个引号一次取全的断言与第 127 节的转义预算冲突，改为核对首尾两页、偏移和总正文。

### 第 128 节构造接口复核

仓库中除测试外，已经没有调用方需要单独的只读构造器和全开构造器。旧的全开构造器还会让同名 `write_file` 在未复核时直接覆盖，故障注入测试与产品走不同分支。公开装配只保留 `mu_local_select`，空权限仍只声明 `read_file`。把工作区与期限放在调用者持有的选择对象上。移除仅用于旧入口的配置、声明和审批例外。原先只在执行时能看到的无效目标，先验收正式入口的拒绝，再用共有的实际落盘路径验证对应文件错误。保留写入后故障、强制清理与不确定性断言。取消、资源耗尽及前后两次复核间的变化必须可区分。CLI 和工作台都要在审阅原脚本时说明 Bash 管道状态及工作区外访问。修改后重新跑构建矩阵、同一批对照和历史成绩复算。

同一程序内不再编译旧命令声明。独立实验移除前台 argv 改 Bash 的一次性变体、重复的路径提示补丁和依赖旧二进制的派发。历史报告仍按原始声明核账。新 worker 审核 Bash 与日志时，按原脚本和目录关联，日志页不重复计入命令。容器长链的两组改用同一程序，固定选择器分别消费摘要或强制回查，保持所有文件、调用数和失败计数的检查。

### 第 128 节核对判题依据

交付回放中发现可复现的误判。主题文件长 58 字节，从偏移 58 读取成功但返回零字节，控制器直接猜对内容并完成检查和提交。只按读取请求的目标与成功状态判定时，`read_first` 和交付都错误通过。既然本组固定决策器约定修改前取得完整的小报告，判题应核对下一次请求实际送达的原文。只给出路径、读到空页或缺页都不能作为整份报告的证据。同批的读和改仍然没有因果先后。多个返回范围覆盖原始报告时允许通过。此项只约束这组对照，不给产品增加整份读取要求。

先保留上述工作区和 Git 均正确的反例，再按请求与模型工具调用关联真实观察。对照冻结版与当前版的实际送达内容并复算。报告是否改变任何原有得分。

### 第 127 至 128 节验收

2026-12-22 在 Linux 临时工作区以普通用户执行。第 126 节冻结源码独立编译，不进入当前程序。两版的三种共同策略、当前小页和成组策略都完成 6/6。固定题和每次只改变一个条件的[分项结果](coding-tools.md)保留全部分母。相同策略只改变页长，请求由 216 降至 140。相同页长只把分开的两次替换合为一个提案，动作由 174 降至 134，批准由 88 降至 48。一次连续替换也只需 48 次批准，但两次都未能容忍中间的用户备注变化。成组提案两次都能保留备注并交付。第二项冲突时整份文件保持用户刚保存的版本，未发生部分替换。原版显式选择 `pipefail` 也能识别管道错误。

空页、只读一个字节或同批猜对后修改的反例均被正确拒绝。按 9 字节分页的正例通过。按实际观察复算，原版 18 条常规和 12 条中途变化记录、当前 30 条常规和 20 条中途变化记录均未改变。当前 Release 与 ASan/UBSan 的两组记录逐字节一致。[定向构建及测试入口](../benchmarks/decision/README.md#编码工具对照)从空目录复测 7/7。默认 CTest 4/4，关闭存储的 Codex 构建 44/44，含全部提供方、TUI 和存储的 GCC Release 与 Clang ASan/UBSan 各 112/112。配置继续提示工作台的完整生产验收待完成。

历史成绩按原证据重新核账一致。live 测试 106 项、Harbor 测试 15 项通过。15 组仍可执行的实验变体在本地构建并通过固定输入检查。另有 50 个长任务控制位置，保留其中 21 个预算耗尽结果。本机没有 Docker，只验收普通用户进程版的 worker 和判题，未运行容器、云端流水线或 macOS。

本轮采用一份工具契约。局部操作和交付成本的确定性门槛已通过。第 127 节的 8 个本地模型位置都在首次工具前耗尽生成预算。未新增付费请求、推送分支或更改真实模型成绩。自主交付率和每成功成本仍待另行验证。

### 第 128 节追加回归

把判题由路径改为实际收到的报告后，完整 Release 再次通过 112 项。一次 ASan/UBSan 追加全量运行中，`decision_observations_sqlite` 和 `decision_long_sqlite` 分别在 60 秒和 90 秒超时，另外 110 项通过。前者在当时的原临时目录单独复跑也超时。同期对 30 次 SQLite 同步提交计时，磁盘临时目录从 4.24 秒回落到 0.05 秒，内存临时目录两次均为 0.003 秒。存储等待与超时同时出现，不能据此排除其他资源竞争。

保留原代码、用例与超时配置。内存临时目录中两项分别用 6.56 秒和 43.22 秒通过，磁盘临时目录恢复后分别用 11.19 秒和 47.64 秒通过。带 Checkpoint 的相邻长任务也在两处通过。另用固定随机种子改变匹配顺序和替换内容，两种构建都通过 64 组有效替换与 23 组冲突，所有冲突保持原文件字节、文件号和修改时间。三份含多字节字符和转义的 UTF-8 样本合计 268,628 字节，经 29 页读回后逐字节一致。

最后在原磁盘临时目录、同一份 Clang ASan/UBSan 构建上按原配置完整重跑，112 项全部通过，共 463.57 秒。前述两项分别用时 5.05 秒和 31.38 秒。保留中间的超时结果。

### 第 128 节合并前复验

将第 126 节基线、第 128 节工具和研究归档分别提交，在干净克隆中重放两版对照。在 GitHub Actions 上补验 Linux 六个配置和 Harbor 的 Docker 执行路径。[复验结果与运行链接](research-progress.md#合并前复验)包含原先在本地无法运行的容器对照。真实模型的交付率结论保持不变。

## 129. 单 Bash、文本记忆与输出预算的离线对照

2026-12-22，冻结[合并后的主线 70ed602](https://github.com/husleng24/mu-harness/commit/70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea)。目标是在保持交付、权限和证据可核对的条件下，区分就地计算、减少工具声明和增加可见输出分别解决什么问题。只在临时副本中改变注册和输出策略，主线接口与默认值不变。

### 研究方法与验收

1. 从[十二类操作及完成条件](../benchmarks/decision/evidence/129/requirements.md)推导可复用的命令，按实际环境拟定[文字指引](../benchmarks/decision/evidence/129/guide.md)。分别检查只读权限、文件冲突、用户改动、记忆来源与旧修订写入。用户改变目标后，单独核对最终文件是否原样保留。
2. 保留第 128 节的三个项目、两个方向及交付要求，统一允许获准脚本处理文件。先固定五个声明改变计算和写入位置，再固定脚本改变声明与相关说明。核对实际读到的原文、文件树、最后一次修改后的检查、Git 交付和正常结束。比较声明开销时，逐题的动作、请求数、批准和结果必须一致。拒绝最终检查的试次不能记作交付。
3. 固定每份回执 32 KiB 和 Chat 请求 256 KiB 上限，分开检查原始字节、双流编码、整批回执、历史重放和同次日志回查。对短文核对全文，对长文记录范围、缺口、失败标记及下一次请求能否发出。保留超限、预检失败和旧句柄过期的样本。

### 结果与采用决定

Linux 普通用户从冻结源码[离线重放](../benchmarks/decision/evidence/129/reproduce.md)，六份文件逐字节相同。110 条交付记录复用了 6 个工作区。另有 18 条操作与记忆检查、48 条文件状态、192 条容量记录及 66 条边界与复验记录。各项分母及历史数据来源见[完整报告](../benchmarks/decision/evidence/129/README.md)。

- 五工具逐个读取、就地汇总、脚本核对再写三组都完成 6/6，请求依次为 140、30、26 次。只声明 Bash 执行相同脚本仍为 26 次，累计请求字节减少 23.0%。Checkpoint 批量原生读取有两次超限，交付 4/6。六次拒绝最终检查均未误判。
- 旧行在其他区段重新出现时，唯一匹配仍可改错目标。可写的历史副本被篡改后，读取也会成功。修改应核对目标区段和必要前提，历史引用须能核对原件。
- 扩大单路上限无法独立解决 UTF-8 转义和批量超限。12 KiB 完整短文本配合 2 KiB 长输出预览仅作候选。缺少同次原文时，重新执行无法证明上次的输出。

现阶段优先在已授权的执行环境中验证就地计算，保留受限读取、编辑和回查能力。下一轮以独立题分别对照指引、声明和输出策略。固定模型、思考档、权限、上限与判题，比较整对交付、错误覆盖、证据缺口、超限、审阅负担和每次成功的总成本。本节未新增真实模型试次。

## 130. 从本地编码环境开始实施 Environment First

基线 `0384976`。目标是让同一个决策循环能在不同权限、资源寿命和执行边界下工作，而不是把工具表改名。沿用[架构概念](design.md#3-core-concepts)和[授权、隔离与验收边界](design.md#8-execution-environment-and-security)。先兑现[任务资源契约](task-usage.md#进程交互和日志)，再按证据决定是否改变动作接口。以下是实施顺序，不是已具备的保证。

| 阶段 | 实施范围 | 进入下一阶段前的证据 |
| --- | --- | --- |
| E1　资源所有权 | 在应用层统一 CLI 与工作台的本地编码环境。任务持有变更报告、可选作业和 MCP；每轮只借用已启用的资源。保留逐轮读取规则、独立审批和既有预算。 | 真实进程跨正常追问存活；不可继续时即使尚未进入 Host 也停止并记录。失败不伪造回合、重放动作或释放仍借用的资源。新任务不能操作旧句柄。 |
| E2　动作边界 | 从实际调用点分开环境支持、注册、可见性、授权和运行时限制。复用已有程序，先在现有适配器上验证，协议边界仍使用各自的工具术语。 | 同一离线 Policy 可在受限读取与已授权执行环境中工作。隐藏声明不等于拒绝；无效、未授权、取消或无结果容量时均未派发；计划和子任务不扩大权限。 |
| E3　执行证据 | 以执行身份和来源定位留存的原始输出，明确配额、淘汰和访问权限。先用受保护的原件做本地筛选，再决定是否需要新动作。 | 同一命令执行两次可区分。部分留存、未捕获、过期均可辨识；找回较早失败断言不重跑命令，候选工作区不能改写可信原件。 |
| E4　执行与交付隔离 | 选择能实际限制文件、网络、凭据和资源的后端。区分候选工作区与交付目标，独立检查最终输入和差异。 | 受限进程确实不能越界；缺少保证时拒绝依赖该保证的工作。保留用户已有改动，并发修改发生冲突时不覆盖，旧检查不证明新版本通过。 |
| E5　接口对照 | 在同一权限、后端、预算和判题下对照单一可编程入口与额外受限读取、精确编辑等组合。 | 分开报告固定决策和真实模型试次，比较独立验收成功率、重复性、总成本、时延、误改、证据缺口与审阅负担。无证据不删减专用入口。 |

### E1　任务资源和失败追问

[`app/coding/task_resources.c`](../app/coding/task_resources.c) 统一准备、采样、停止和释放本地资源。单次 CLI 由任务持有，工作台由前端跨轮持有。每轮重新读取规则、装配适配器，只借用当前范围内的资源。新增资源全部准备成功后才交给调用方；停止进程与释放持有者分开，便于检查终态。

- [PTY 回归](../tests/tui_mcp.py)：在临时工作区启动 `sleep` 和经批准的 MCP 服务，正常追问后两者仍在运行。再写入含 NUL 的根规则并追问。修复前，工作台已报告失败，子进程仍在运行。修复后，无论是否保存，在查看资源或执行 `/new` 前子进程已回收；保存时仍为两轮，`live=0`，服务已停止。`/new` 后旧句柄无效。
- [会话](../tests/test_tui.c)在加载上下文时被取消、Host 拒绝启动或[结束回执写入失败](../tests/test_resume.c)时也停止进程。未发布 USER 时只按已确认的修订更新已有任务。另一写入者先更新时拒绝覆盖；结束写入失败时保留 Host 的 `COMPLETED` 和本地清理结果，历史仍需核对。不重试写入，不重放动作。

### E2　现有本地动作的边界

[`local_tools.c`](../adapters/tools/local_tools.c) 将名称解析、注册校验和当前范围内的操作分开，保持声明顺序和逐次审批不变。[同一离线 Policy](../tests/test_tui.c) 在只读范围读到 `41`；只允许文件修改时，未展示但已注册的合法 `bash` 提案得到 `DENIED`，只读范围下未注册的 `bash` 和执行范围下参数错误的 `bash` 均得到 `ERROR`。允许执行时，拒绝不产生文件，批准后脚本写入 `42` 和换行，测试独立读取核对。这也说明关闭文件编辑入口不能约束获批脚本的写入。

[Host 测试](../tests/test_host.c) 另查隐藏但独立授权的操作、审批中取消及结果容量不足；只读计划和子任务仍有独立权限测试。未改通用 Host、`mukernel`、`include/`、模型协议或任务预算。没有新增通用注册表，未提供沙箱。以下离线和 DeepSeek 验收仅对应 E1/E2，修改公共契约须另行评审。

### 离线验收（macOS arm64）

按[构建说明](build.md#双平台升级构建)运行 CMake 和 CTest。七家提供方、工作台和存储的 Release 通过 53/53。Debug ASan/UBSan 分别通过 41/41（工作台和存储）、39/39（工作台和 Codex，无存储）、12/12（本地工具，无工作台）。这四组均为本地离线测试，下述修正后已全部复测。

为保留严格编译检查，采用已有的 Darwin `getentropy` 声明和设备号转换修正。测试使用真实临时路径、等待完整 PTY 帧，并将无需链接器包装的 `decision_tools` 纳入两平台。`history` 的子进程在 `fork` 后重开 SQLite 时两次崩在 macOS 日志库；采用 `c2ca710` 的 `exec` 夹具后连续通过 25 次，保留原崩溃点和副作用计数断言。

### Linux 预检与 DeepSeek 实测（2026-12-25 UTC）

[首次 Release](https://github.com/husleng24/mu-harness/actions/runs/51815046884) 通过 111/112。[诊断](https://github.com/husleng24/mu-harness/actions/runs/51815686963)确认 `settings` 第 27 个拒绝用例没有注入读取错误：glibc 强化构建调用 `__read_chk`，测试只包装了 `read`。现覆盖两个入口并检查故障已触发，不关闭编译保护。[下一次预检](https://github.com/husleng24/mu-harness/actions/runs/51815979460)中 Release 全过，LeakSanitizer 在 `task` 发现非法 MCP 配置泄漏 438 字节。`configure()` 解析失败也须释放已分配的 JSON 池；修正后增加了[不完整文档回归](../tests/test_mcp.c)。

[最终无密钥预检](https://github.com/husleng24/mu-harness/actions/runs/51816767864)和[一次付费运行](https://github.com/husleng24/mu-harness/actions/runs/51817748399)使用[同一提交和固定判据](https://github.com/husleng24/mu-harness/tree/c10d2d51265bac3276e9512f17d021b10f99a85a/benchmarks/env-accept)。Ubuntu 24.04 x86_64、GCC 13.3、七家提供方、工作台和存储，Release 和 Debug ASan/UBSan（含泄漏检查）各通过 112/112。付费前单独运行的五个离线控制不计入实测。

| 合成场景 | 真实请求 | 通过依据 |
| --- | ---: | --- |
| 只读 | 2 | 只展示 `read_file`；随机票据的编号和独立计算的金额相符，文件未变。 |
| 拒绝命令 | 2 | 审批拒绝后没有执行尝试、重提或文件变化，模型回答 `DENIED`。 |
| 批准同一命令 | 2 | 与拒绝组首请求逐字节相同。未展示文件编辑动作，获批脚本仍能写入；退出码、标准输出和新文件均符合预期。 |
| 修复并复验 | 4 | 读取需求和配置，`apply_edits` 后执行检查。另由判题器逐字节核对整个工作区，保留原有注释和无关配置。 |
| 跨轮追问 | 4 | 删除首轮文件后仍能组合两轮随机值。操作者分别批准启动的作业和 MCP 服务跨轮存活；下一次加载非法规则时两个子进程均已回收，`live` 从 2 降至 0，仅保存两轮，未新增请求，`/new` 后旧句柄失效。模型未调用 MCP。 |

[脱敏记录](../benchmarks/decision/evidence/130/deepseek.jsonl)与 Actions 日志逐行核对。`deepseek-flash / low`，每次最多 2,048 输出 token；14/24 次请求均返回 HTTP 200 和有效用量，无重试或补跑。9 个提案对应 8 次成功执行和 1 次未执行的拒绝。缓存命中、未命中、输出分别为 14,208、6,451、1,015 token，按每百万 ¥0.04／¥2／¥8 估算共 **¥0.02159032**，不是账单。累计估算达到 ¥1 时停止下一次派发，未触发。

实际使用 CLI、PTY、模型协议、审批和 SQLite 日志。仅测试二进制把 HTTPS 发送交给持有密钥的父进程，未覆盖生产 libcurl 传输。每个场景只跑一次；这些结果验证 E1/E2 的具体路径，不证明长期交付率、沙箱隔离或某种工具组合更优。

### E3　前台执行证据（本地离线）

先加[回归](../tests/test_jobs.c)：前台失败后取一页，执行 `true`，再读同一页，原实现已无法读取。现在任务持有最近两次截断的前台输出，比较两次执行无需开启后台控制。只在新日志采集完成后按执行顺序淘汰。原件在宿主内存中，不读取可写副本。沿用 [`read_job`](tools.md#read_job) 和逐页审批，保留数字偏移，另支持从指定位置查找字面量。没有新增动作，也没有扩大首屏、单次观察或任务预算。代价是多一份留存和一次在途采集，声明也增加了查找参数。

- [CLI 离线决策](../benchmarks/decision/test_coding_tools.py)：同一命令两次退出 7，标准错误断言位于偏移 35000，前缀和末段均不可见。删除输入，拒绝第二次的读取，批准查找第一次的 `FAIL=`，只取 9 字节得到 `FAIL=GOLD`，副作用计数为 2。另让管道写端在子进程退出后保持打开，退出 0 仍报告未收齐；获批页同时保留 `incomplete=true` 和已采集的 `FAIL`。
- [真实工作台 PTY](../tests/tui_jobs.py)：无 `--jobs` 时后台启动不可用，两次执行的句柄不同。后续获批脚本写同名伪造文件、删除输入并退出 7，不影响原件。每页独立审批，拒绝的内容未进入观察，`/new` 后旧句柄无效。保留已有未核清操作的阻断规则。
- [历史回查](../benchmarks/decision/job_history.py)：短命令不挤掉前台日志。两次新截断后原件过期，71 组干扰后仍可按记录号逐字节取回已发布的两页。Decision / Checkpoint、内存 / SQLite、有 / 无后台作业、交换两流读取顺序，共 16 例。另测二进制环形覆盖、跨边界命中、查找未命中、主动释放、过期记录自身淘汰和[回执篡改](../tests/test_decision_tools.c)。

macOS arm64：Release CTest 53/53；Debug ASan/UBSan 三组 41/41、39/39、12/12；其中有存储的 `jobs`、`task`、`decision_tools`、`tui_jobs` 各连续通过 5 次。[额外离线回归](../benchmarks/decision/README.md#执行证据离线回归)在 Release 和 Debug ASan/UBSan 各通过编码工具 11 项、命令范围 8 项、观察 17 项 × 2、上述 16 例历史回查和 12 对进程输出对照。为此开放 Darwin 的 `decision_peer` 构建目标。最初 2600 字节编辑夹具的四例在 PTY 超时；实测规范模式一行含分隔符最多 1024 字节，改用非空分段后的 VEOF 让 `fgets` 读完同一行，不改变请求或审批。

E3 未跑 Linux 或真实模型。保护范围是普通工作区写入，不是同 UID 进程隔离。

### E4　受限执行和独立交付（macOS 单文件）

先做可以独立核验的窄路径。`mu run --isolated-output NAME` 在调用方准备的私有平坦目录中运行；`--deliver-new DIR REFERENCE` 另行核对本地参照、展示完整差异、单独审批和读回新文件。现有替换不是原子比较并交换，故只复用排他创建，不提供覆盖或自动合并。继续使用 `bash`、原生读写和 `read_job`，不减免审批，不改微内核、通用 Host、模型协议或工作台权限。见[执行与交付契约](tools.md#受限候选区与交付)和[离线复测](../benchmarks/decision/README.md#受限执行和交付离线回归)。

- [实际进程和终端](../benchmarks/decision/test_candidate.py)：系统 Bash 可连接临时回环监听器，安装默认拒绝策略后同一命令被系统阻止。读取候选输入、用 awk 求和写 `answer` 成功；外部文件读写、改输入、创建其他文件、执行未开放程序、派生进程和提高资源限额均被拒绝。子进程未继承合成凭据变量。输出文件达到 262144 字节后收到 `SIGXFSZ`。把测试端的描述符硬上限降到 48，使启动器无法设置 64，脚本未执行，也未降级。执行权限不开放后台作业，仍可独立批准日志回查。
- 交付到另一目录的 `answer` 为 `42` 加换行，模式 `0600`，与候选不同 inode，已有用户文件不变。16 KiB 全换行样本展示完整转义文本，不拿短回执代替审批。错误参照、拒绝、审批期间输入、候选、参照、目录身份变化和同名目标出现均未交付。脚本获批后输入变化属于 Host 前置检查拒绝，观察为 `denied`，不是执行错误。
- [系统调用边界注入](../tests/test_darwin_tools.c)：最后一次检查后、排他重命名前插入同名文件，保留对方的 `other`；重命名后改为 `later`，回执 `applied=true` 但 `final_check=FAIL`。另测重复租约、预览与回执不足、取消前后、目录同步失败和重复确认。
- [普通 CLI 回归](../tests/test_run.c)：模型关闭时置取消标记，修复前实测 `rc=0 committed=1 closed=1 cancel=1`，要求的 `--check` 被跳过。修复后同一对不等文件在正常路径报 `check snapshot=FAIL history=FAIL` 并返回 1；关闭时取消则返回 130，已提交的模型结果不被撤销。新增两次调用使测试合并日志超过 8 KiB，测试缓冲改为 16 KiB，仍要求读到 EOF，未改运行时容量。

macOS arm64 离线：Release 七提供方、TUI 和 Store 的 CTest 55/55，Debug ASan/UBSan 三组 42/42、40/40、13/13。另一个带离线 Chat 端的 sanitizer 构建中，`run`、`darwin_tools`、`candidate_cli`（9 项）各连续通过 5 次。Release 和 sanitizer 各通过编码工具 11 项、命令范围 8 项及带 Store 和后台作业的 Decision / Checkpoint 日志回查。`benchmarks/live` 离线单元测试 106 项通过，8 份活跃补丁通过应用检查，更新过的 `feedback.patch` 在临时副本编译通过；不是完整基准重跑。

边界：依赖已弃用的 macOS `sandbox-exec`。动态加载需读取 `/` 目录本身，根目录项名称可见；没有硬内存总量限制。不是通用仓库、敌对同 UID 进程或跨文件事务的隔离方案。Linux 未实现此后端，代码选择拒绝；E4 本地验收未在 Linux 或真实模型上验证，未新增费用。

### E5　同一单文件环境中的接口对照

[实验设计和复测入口](../benchmarks/decision/interfaces/README.md)。冻结 E1–E4 运行源码 `2440192`，只在独立测试二进制中改变注册表。三组从同一个可执行环境出发，均允许读、写、执行，复用 E4 的进程限制、真实终端逐项审批和新文件交付。`bash` 只注册一个动作；`read` 加 `read_file`；`edit` 再加 `apply_edits`。都不开放 `write_file`、`read_job`、`read_evidence`，不以隐藏声明代替移除注册。没有改生产默认值。

**固定决策。** 生成部署配置初稿，依据票据改指定池的两个值，保留另一池、操作员备注、行序及换行。换目标池和数据跑两题。每行是两题合计，均为 2/2 独立交付、6 次模拟请求、8 个动作，另有 2 次单独的交付确认。待审字节只计终端显示的动作参数 JSON，不含交付预览，不计作人工用时。

| 接口 | 相同 Bash 轨迹：请求字节 | 优先使用可用原生动作：请求字节 | 后者动作审批 | 后者待审字节 |
| --- | ---: | ---: | ---: | ---: |
| `bash` | 26,424 | 26,424 | 8 | 658 |
| `read` | 28,764 | 27,396 | 4 | 430 |
| `edit` | 32,196 | 31,286 | 4 | 626 |

固定动作时，去掉 `tools` 后逐请求的规范 JSON 摘要相同，每次增加读取和编辑声明分别多 390 和 572 字节。改用原生读取后，已经授权的两次读取不再需要脚本审批。这个五行文件很短，两处精确替换携带旧值和新值，参数反而长于整份脚本重写。审批次数、审阅字节和请求字节是不同指标。

本地 macOS arm64 的 Release 和 Debug ASan/UBSan 各通过 12 个位置、[8 项负对照](../benchmarks/decision/interfaces/test_trial.py)及无密钥计量演练。另测正确交付但没有读回、最后读回后又写入、错误字节、预算用尽、未注册提案和审批拒绝。正确文件可以已经交付，仍缺少模型收到最后检查结果的证据。

**另做的离线敏感性检查。** [只加长未修改的操作员备注](../benchmarks/decision/evidence/130/review_size.py)，从原来的 24 字节增至本实验脚本审批语法允许的 128 字节。两题的整份重写待审参数均从 157 增至 261 字节；精确编辑分别保持 253 和 257 字节。两种本地构建各 8/8 通过。这是单次修改的显示量，不是全程审阅成本，也不并入预先登记的对照。

**无密钥预检。** GitHub Actions 的 [macOS 26 Arm](https://github.com/husleng24/mu-harness/actions/runs/51883206073)和 [macOS 26 Intel](https://github.com/husleng24/mu-harness/actions/runs/51884202575) 分别通过 Codex + DeepSeek Release CTest 23/23、负对照 8/8、12 个固定决策位置和计量演练。两个提交只差运行器、并发组和 OpenSSL 路径。去掉耗时字段，下载的两份固定决策记录与本地结果逐项一致。Intel [原始记录](../benchmarks/decision/evidence/130/e5-fixed.jsonl)中，优先使用原生动作时三组两题的总用时依次为 562、344、244 毫秒，包含测试进程启动和自动审批，不代表线上时延。

**真实模型对照未完成（2026-12-26 UTC）。** 在通过预检的 `bfe975a` 上首次创建独立付费分支，计划同一合成输入正序、倒序各一次。`deepseek-flash / low`，每个位置至多 4 次、全批至多 24 次请求，每次至多 2048 输出 token，累计估算达到 ¥1 后停止下一次发送。不重试或补样。[工作流 51884562738](https://github.com/husleng24/mu-harness/actions/runs/51884562738)进入计量步骤，作业超过 18 分钟，已请求取消并确认 `cancelled`。没有上传工件，无法取得计量日志。**实际请求数、用量、费用和各位置结果均未知**，上限不是实测值，不能记作零费用或 0/6。见[运行状态、复算和证据边界](../benchmarks/decision/evidence/130/README.md)。

另用[无密钥故障注入](https://github.com/husleng24/mu-harness/actions/runs/51887452332)验证提前中断计量步骤、再核对和上传部分记录。确实保留了恰好一次无应答的模拟尝试，拒绝评分。这不是对付费故障根因的确认。不据固定决策删减生产入口；下一次实测需要独立授权，并应给核账和上传留出单独的时间预算。

### E6　可交接任务中的隔离检查（Linux，离线）

R65 的检查由外部控制器执行，普通 Store 只收到一次非零退出，后续获批动作可能在尝试登记前被阻断。原生 `mu run` 现在可用 [`--check-fd`](check-supervisor.md) 把全部前台命令交给受信执行方。在审批和已获准输入版本上完成隔离与清理后，失败仍发给模型，Store 只在精确匹配的发布事务中结清这一次尝试。再次编辑、复测和交接仍各自授权。普通 Bash 和缺证效果的处理不变。

[本地验收](acceptance/r66/report.md)覆盖两种实际失败输出、独立重建、审批边界、错配与迟到、事务中断，以及模拟 HTTP 500 后跨实例接续。真实项目隔离执行方与真实模型交付增益待独立验证。

### E7　R67 任务入口和回执一致性（Linux，离线）

在 `305f806` 上复现两处差异。按名称登记的只读工具失败后，待核对查询为空，重开的回执却带有未决标记。相同工具改用分类函数时结果一致。另一个反例中，多轮会话在拒绝单次任务的检查通道之前已经分配了请求额度。

Store 在启动 Run 时绑定分类，登记尝试和写回执共用一次只读判定。已有的未决写入不会被一次读取解除。Task 提供执行范围检查，多轮入口在分配额度前拒绝单次选项。Provider 按本次调度报告传输事实，Submission 核对末次请求、归档、预算和未决效果，CLI 保留展示及即时取消判断。检查通道分别限定请求和回复长度，覆盖最大参数、无日志和超出回复上限一字节。

按 [R66 本地复现](acceptance/r66/report.md#本地复现) 运行。脚本现在显式构建 `mu_offline`，与 HTTP 单测共用 curl 拦截，启动前核对链接符号。该目标只用于测试，默认构建和安装均不包含它。复现 R65 旧脚本仍须使用其冻结版本。

非特权 Linux 离线回归通过。全提供方 Release 125/125，ASan、UBSan 和泄漏检查 Debug 86/86，DeepSeek 无 Store 41/41，仅工具 33/33，独立 env 3/3，Clang 14 相关测试 9/9。传输、计量与尝试登记离线单测 80/80。Release、Debug 和 Clang 版本的 A、B 受控 HTTP 500 均完成交接、单次修改和复测。没有调用外部模型或运行特权夹具，实机交付增益未测。

### E8　R77 工作区连续性与编辑冲突（Linux）

受信检查执行方可用获准快照在一次性副本中建立 Git 视图，分别呈现用户和任务期间的改动。两轮托管预检通过。真实纯文件基线在一次未应用的编辑后缺少下一次写入的执行回执，停止配对。原始错误码缺失，无法确认当时的中断原因。

实测结束后，在 `956c8b5` 独立复现原生编辑匹配冲突阻断后续写入。普通单任务的 Store 现在仅凭受信适配器出具、与同一次尝试及发布匹配的无替换凭据结清该冲突。模型仍收到错误，后续写入逐项审批。8 种离线冲突均能继续，两种权限错误仍阻断。见 [R77 验收和复现](acceptance/r77/report.md)。真实模型交付增益未测。
