# mu-harness 实现计划：mukernel + adapters + host

[第 71 节](#71-2026-12-19-配对结果与离线复核)记录六题实测和无效试次。[第 72 节](#72-2026-12-19-离线交付与工程验收)记录后续修复的独立验证。

[优化计划](optimization-plan.md)涵盖工具反馈、只读审阅、工作台可靠性和任务验收。[第 39 节](#39-harness-优化实施与回顾)记录初次交付。[第 62 节](#62-2026-12-16-进程证据与会话存储)记录进程证据和工作台接续验收。早期阶段保留当时的结果和限制。

- 状态：M0 离线所需契约已落实到公共头文件；M1 离线运行测试通过，公共契约注释经本轮修复与独立复核补齐。两类证据分别记录于第 10 节。
- 当前进展：M1／M2 已通过既有验收；七服务共用 Host，Codex 与 DeepSeek 有真实只读证据，其他五家仍仅离线验证。M3 四工具、逐次授权、根规则和离线修复已完成（第 17、18 节）；DeepSeek 指定模式已通过真实编码与 CLI 在途取消验收，M3／M4 当前 Linux 范围完成（第 19 节）。browser 登录／refresh、其他服务真实编码及其他平台仍未验证。此前首页滞后于第 18、19 节，本次仅同步当前状态，历史记录不回写。
- 后续工作：用户已批准在独立 `feat/memory` worktree 分阶段实现 Memory；蓝图、验收及 MEM-0 起的阶段见 [Memory 实现计划](memory-plan.md)。这不是 M1–M4 的未完成欠账。任务内切片的离线证据、首次 DeepSeek 摘要失败、续接说明调整及两组 Release 真实只读验收分别见该计划第 6–8 节。MEM-4 可选文本账本、热历史回收、工件与显式交接的离线证据见该计划第 9 节。MEM-5 显式文本知识的修订、作用域、召回和撤销见该计划第 10 节。第 11 节记录另获授权的 DeepSeek 真实只读验证：持久化、交接、无记忆对照、召回与更新均通过。MEM-6 编码／非编码集成与离线资源基线见第 12 节。第 13 节记录真实 DeepSeek 同任务策略对照：完整历史和摘要各完成两组，窗口两次重复读取至调度额度耗尽。第 14 节记录后续显式 Adaptive 策略的离线验收：优先保留完整公开证据，超过候选容量才使用辅助摘要。第 15 节记录单独授权的 DeepSeek 真实验证：Adaptive 四组均完成，原始版无辅助调用，加长版各一次。
- 历史验证记录曾记载 C99 + ASan/UBSan 的 `memcpy` 探针通过，但当前仓库未附探针源码、命令与工具链记录，本轮未复核；它不作为内核实现、API 或阶段验收证据。
- 依据：[框架与 mukernel 设计](design.md)、[OpenAI 首版参考应用](openai-agent.md)、[实施规则](../AGENTS.md)。
- 当前入口见[构建与测试](build.md)、[命令行](cli.md)及[终端工作台](workbench.md)；M1、认证、M2 闭环与多提供方扩展证据分别见第 10、11、12、13 节。第 10–13 节保留实施当时的文件路径；当前目录以设计文档第 11 节为准，迁移对应关系与回归见第 14 节；五家服务扩展见第 15 节，DeepSeek 参数／真实只读实验见第 16 节，本地工具离线实现见第 17 节，根规则与 M4 离线验收见第 18 节，DeepSeek 真实编码／CLI 取消及当前验收结论见第 19 节。

[第 56 节](#56-2026-12-15-cli-升级)记录 Linux 和 macOS CLI 升级实现与发布前验收进度。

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
- [x] 按设计第 3.2 节落实预留、暂存、接受和提交的公开操作及所有权，私有内存和协议步骤留在各模块内部，不引入通用事务框架。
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

适配器已按模型接入、工具和共享机制归类，完整当前目录与扩展规则见 [设计文档第 11 节](design.md#11-目录结构与扩展归属)。以下列出主要入口；待后续阶段使用的 fixture 目录不提前创建：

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

- [输出上限对照](../benchmarks/live/experiments.md#11-单次模型输出上限)中，SQLite 三次未通过的记录共有 19 条进程观察未启动子进程。隔离容器中让 `pwd` 使用不存在的目录，另在有效目录注入管道资源耗尽。旧实现均返回 `process_setup`。现在只有目录查找确认路径无法访问时才给出 [`cwd_unavailable`](tools.md#run_process)，继续使用原有 13 个字段。无自动纠正、切换目录或重试。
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

## 68. 2026-12-19 同模型样题与交付检查

**问题。** [评测调研](agent-benchmark-research.md)指出，公开分数受到模型、任务版本和运行器影响。按[优化计划第 24 节](optimization-plan.md#24-2026-12-18-固定模型的两组交付实验)分开验证历史窗口和已验证修改的交付。沿用 `2d948c1` 的单任务工作进程、工具和权限，不给微内核增加完成判定。配对和验收逻辑均在评测侧。

**实际路径。** [断网回归](https://github.com/husleng24/mu-harness/actions/runs/50333498321)复核真实工具反馈、50 条容器修复记录、15 组历史窗口与输入组合。75 批合成响应中的最后一批若有一项参数错误，整批都不会执行。有效前缀观察数为 221，正常版本为 224。报告器按实际的历史重建边界比较原生工具消息，回查记录不重复计算写入。

**交付。** [Git 接手首轮](https://github.com/husleng24/mu-harness/actions/runs/50329522475)中，20 次待办样本有 12 次文件正确，10 次同时通过指定检查，0 次交出正确提交树。另 4 次已完成样本和 24 次文本终答对照分开统计。任务明确要求提交，接手后由模型选择动作，评测器不补交付。

**外部验收。** [完整预检](https://github.com/husleng24/mu-harness/actions/runs/50333142293)核对六个首请求摘要、12 个独立运行器的工作进程及 24 个判题对照。模型费用和异常试次按[配对报告](../benchmarks/harbor/paired.md)核算。另用 [Terminal-Bench 4.1 与 SWE-Bench Pro V2 对照](https://github.com/husleng24/mu-harness/actions/runs/50337453953)验证两道 CPU 样题和 Open Library 的独立补丁回放。这两题未调用模型。

## 69. 2026-12-19 工具批次失败的计量与回归

**问题。** [正式运行](../benchmarks/harbor/paired.md#参数失败与用量)中，完整 Chat 响应包含用量，但工具参数无效时决策提前返回。在旧适配器用真实 Host 注入 120 个输入和 30 个输出 token，失败记录把用量记为未知。评测侧逐笔计量没有依赖这个字段。

**修改。** [65a7b41](https://github.com/husleng24/mu-harness/commit/65a7b41) 在 Chat 确认外层响应后取用量，仍由原解析器检查完整批次。调用 ID 重复、参数错误和生成长度停止均可保留有效计数。外层无效、总数不符时仍为未知。诊断明确整批未执行。没有修改内核、工具授权、请求上限和重试规则。回退该提交即恢复此前的 Chat 计量时机，不影响已保存的证据。

**验证。** [Linux 六组](https://github.com/husleng24/mu-harness/actions/runs/50341067447)的六份 JUnit 记录合计 496 项通过，零失败、零跳过，含 GCC ASan 与 UBSan。[无密钥长任务](https://github.com/husleng24/mu-harness/actions/runs/50341079420)在五种配置下各测完整、首项分隔符错误和末项转义错误三种批次，执行数分别为 224、221、221。六题正式对照仍使用冻结的工作进程，修复版没有新增付费请求。

**本机验收。** AppleClang 严格 C99 构建需要系统头文件声明 `getentropy`，以及在工作区身份边界显式转换带符号设备号。Store 测试使用规范目录，80 列布局测试固定短目录，历史预览测试等完整终端帧后逐字节比对。七个提供方、Store、TUI 全开，Release 和 Debug 加 `-fsanitize=undefined` 分别通过 52/52。默认、仅内核、仅 TUI 分别通过 4/4、1/1、29/29。本机 ASan 在运行时初始化时停滞，独立空程序也可复现，未取得本机 ASan 结果。

## 70. 2026-12-19 已发布观察与历史容量

**边界。** 会话在准备下一次请求前遇到资源错误时，可能已经发布完整的上一批观察。[回放](../benchmarks/live/long_report.py)核对请求、已接受批次、步骤、动作与回执。只有全数吻合时才统计可核对的前缀，仍按原规则保留无效标志。缺终包的动作列留空。重新读取以此前成功的同一调用为准，区分完整保留的观察和中间可能发生修改的情况。

**实现。** [4740ef7](https://github.com/husleng24/mu-harness/commit/4740ef7) 只收紧历史进程诊断的编码。输出不完整、进程失败与两路截断仍能分别判断。缺一个标志时保留未知，原始报告和调用者的权限不变。没有调整历史容量，也没有在会话失败后自动恢复。详见[契约](memory.md#123-本地进程的短报告)。

**验证。** [容器对照](../benchmarks/harbor/paired.md#历史容量的独立回归)把相同的两条截断命令反复加入历史，分别在 88 和 94 批后显式停止，新版在第 90 批后仍可回查最早的观察。另有 50 条合成任务记录、15 组批次检查和 4 项长历史 CTest。[Linux 六组](https://github.com/husleng24/mu-harness/actions/runs/50345605769)合计 496 项通过、无跳过。将无需 Linux 链接器包装的 decision_tools 纳入 macOS，Release 与 UBSan 各通过 53/53，单独 TUI 通过 30/30。

## 71. 2026-12-19 配对结果与离线复核

[正式记录](../benchmarks/harbor/paired.md#六题正式结果)含 12 个位置、573 次请求，约 4.81 元。两组均只通过投资组合。7 个无效位置仍占用费用，不补样。三道 DeepSWE 题每侧新增测试均为 0/213，原有测试均为 1704/1704。两次超量批次、三次会话资源停止、四次进程参数错误、一次长度停止需要分开处理。

[原始记录](../benchmarks/live/evidence/50338355473.jsonl.gz)已去掉模型与工具正文。运行 `bash benchmarks/live/verify.sh` 可从脱敏记录重建 20 张表并逐字节比较。[仓库镜像](../benchmarks/harbor/paired.md#仓库镜像里的命令环境)和[参数保真度](../benchmarks/harbor/paired.md#补充参数说明能否防止失败)使用独立无密钥运行。正式对照没有接收这些实验里的提示、参数或环境改动。

## 72. 2026-12-19 离线交付与工程验收

**交付检查。** [Git 接手实验](../benchmarks/harbor/paired.md#在检查通过后提醒一次)用本地 Qwen 在 20 对待办样本中比较一次提醒的作用。12 对确实触发提醒，两组各有 12 次文件正确、10 次检查仍有效、0 次交付。已完成的 4 对样本最初因提交日期不同导致请求不一致。[4d3648f](https://github.com/husleng24/mu-harness/commit/4d3648f) 固定两条合成提交的日期，单独重测后 4 对请求逐轮一致，均保持原提交。未增加默认提醒或自动提交。

**批次数量。** [8、9、10 项对照](../benchmarks/harbor/paired.md#批次数量)两组实际执行数均为 8、0、0。[6cf136a](https://github.com/husleng24/mu-harness/commit/6cf136a) 仅在 Chat 失败诊断中说明上限和整批拒绝，保留已知用量。回退该提交可单独恢复旧提示，不影响动作校验。

**独立回归。** [Harbor 容器](https://github.com/husleng24/mu-harness/actions/runs/50350211865)核对 4 项长历史 CTest、50 条工作进程记录和 15 组批次结果，复现第 70 节的资源边界。本机 macOS 全功能 Release 与 UBSan 各 53/53。Python 3.11、3.12 和 3.13 分别通过 108 项评测测试、11 项接手与预检测试，另在 Harbor 0.24.0 环境通过 26 项。工程回归不新增付费样本，不更新第 71 节的得分。

**Linux 验收。** [最终矩阵](https://github.com/husleng24/mu-harness/actions/runs/50351905730)六份 JUnit 均对应 [ca54863](https://github.com/husleng24/mu-harness/commit/ca54863f02bd2b43ffd7798755add57b766fc3a4)。GCC Debug、Release、ASan/UBSan 和 Clang Debug 各 93 项，关闭 Store 和关闭 TUI 分别 68、56 项。合计 496 次测试执行，零失败、零跳过。Release 还从归档重建了全部结果表和中断清单，逐字节一致。

## 73. 2026-12-19 进程参数、仓库交付与资源停止

**目标与范围。** [第 29 节](optimization-plan.md#29-2026-12-19-执行与交付的分项验收)的三个问题分别验证。[实验记录](../benchmarks/harbor/execution.md)列出判据、失败的运行、脱敏数据和两轮评审依据。使用独立分支 `feat/agent-execution-02`，从 `18afcfe` 开始。没有发出付费请求，六题有效性和费用保持原记录。

**进程与交付。** [参数检查](../benchmarks/live/argv_probe.py)与[同一工作进程](../benchmarks/live/check_worker.py)逐项核对解码、参数、已执行数量和实际输出。首轮 Qwen3-4B-Q4_K_M 每组各生成 8 次，均能解析，完全正确从 3 次增至 5 次。示例只用于对照。[仓库检查](../benchmarks/harbor/check_environment.py)在三个固定镜像上分别复现缺工具、缺提交身份和完成交付。完整配置均能完成合成改动的失败复现、编辑、复测和一次显式提交。未放宽生产进程环境或授权。

**会话。** [会话结果](../include/mu_session.h)末尾增加定长诊断，嵌入方需重新编译。工作区构建失败不推算所需大小，成功编码后才能确认摘要超限。CLI 和工作进程读取同一结果。[Harbor 回归](https://github.com/husleng24/mu-harness/actions/runs/50435623536)中确定性脚本 16/16，坏批次 3/3 零执行。重复截断命令在 94 批后止于 65,916 字节的必需摘要，原上限为 65,536 字节。旧会话缺少阶段数据，无法追认原因。历史选择与窗口大小未变。

**本机回归。** 用 `cmake -S . -B build-full -G Ninja` 按[七提供方配置](../.github/workflows/linux.yml)打开 Store 和 TUI，执行 `cmake --build build-full --parallel 4` 与 `ctest --test-dir build-full --no-tests=error --output-on-failure`。macOS Release 和单独的 Debug UBSan 各 54/54。默认、仅内核、单开 Memory、单开工具、单开 TUI 分别为 4/4、1/1、5/5、13/13、31/31。`run_memory` 去除了对 Linux 临时路径的假设，增加 macOS 覆盖。ASan 在 Linux 验证。

**云端回归。** [Linux 六组](https://github.com/husleng24/mu-harness/actions/runs/50435628039)对应 [eead957](https://github.com/husleng24/mu-harness/commit/eead95763bf52b25dc38b5640692320672c1e972)。核对 JUnit，GCC Debug、Release、ASan/UBSan 和 Clang Debug 各 93 项，关闭 Store 和关闭 TUI 各 68、56 项，合计 496 项，零失败、零跳过。Linux 的 `test_session` 通过链接器单独注入会话启动和恢复记录表的分配失败。无生产故障开关。`bash benchmarks/live/verify.sh` 逐字节复现 20 份历史表和中断清单。

**回退。** 评测夹具与示例不进入 CLI。回退会话改动时同步恢复头文件、库和调用方并重新编译，无需迁移数据库或回放动作。新报告仍可读取省略阶段的历史记录。生产工具定义的调整须按第 9 节另行复验。

**留出复验。** [32 条生成记录](../benchmarks/harbor/evidence/50435207512.jsonl.gz)中，原题重跑与新八题的两组完整通过数均为 3 和 4。留出题增两题、退一题，保留原工具定义。首次前检拒绝了正确的非 ASCII 输出，按进程字节转义契约修正判题后才生成，题目校验和不变。[三仓最终验证](https://github.com/husleng24/mu-harness/actions/runs/50436616650)包括本轮请求与观察核对，拒绝截断标记，Git 因信号终止后不再发起下一步。[已交付回归](https://github.com/husleng24/mu-harness/actions/runs/50436196395)的 12 条记录全部保持原提交。

**离线复核。** 按[复核命令](../benchmarks/harbor/execution.md#复核)，Python 3.11、3.12、3.13 分别通过 114 项评测测试与 15 项仓库检查，另在 Harbor 0.24.0 环境通过 30 项。混合表只在有阶段信息时追加三列，全量历史文件不变。初始化失败必须核对零活动，即使外部判题或清理另有错误。没有执行新的上游自主解题或对外提交排行榜成绩。

**最终验收。** [六组 Linux 验收](https://github.com/husleng24/mu-harness/actions/runs/50436694929)的全部 JUnit 均指向 [6103966](https://github.com/husleng24/mu-harness/commit/610396643f5b5222729a55cc8f3a07590c5d4f1d)，496 项零失败、零跳过。Release 另通过 114 项评测检查、15 项交付与预检检查，并复现旧表。与工作流固定的 `6ba1253` 对照，在同一题目、策略、存储方式与迭代上配对。1,600 条记忆基准样本形成 800 对，除版本名、耗时和进程峰值内存外其余字段一致。试题只有 5 道，重复测量不用于外推自主解题能力。

## 74. 2026-12-19 真实模型的三仓合成交付

按[第 30 节](optimization-plan.md#30-2026-12-19-三仓合成任务自主交付对照)完成六个位置。[预检](https://github.com/husleng24/mu-harness/actions/runs/50438765573)中空白对照 0/6，脚本正例 6/6。每次模型运行重建工作区。[真实模型](https://github.com/husleng24/mu-harness/actions/runs/50439143486)使用相同的工作进程和首轮输入摘要约束。基线、候选均交付 3/3，分别使用 41、27 次请求。68 次发送前登记与计量回执全部对应，按当时费率估算 0.10880056 元，另计 Actions。无重试，无新原题样本。

[报告与离线复核](../benchmarks/harbor/autonomous.md)列出逐题成绩、时间分布、费用和评审修正。[归档读取](../benchmarks/live/trial_archive.py)共用运行机身份、账本及计价规则，原有和本轮试验保留各自的预检与评分逻辑。生产工具、工作进程、记忆、权限和 CLI 默认值均未变。回退时可分别移除无密钥的 `delivery` 入口与本轮报告，保留冻结输入和历史证据，无需迁移应用数据。

[Linux 六组回归](https://github.com/husleng24/mu-harness/actions/runs/50439663981)针对 [12a71b4](https://github.com/husleng24/mu-harness/commit/12a71b475473bf16236efb5260cd18fd2f3defb9)。GCC Debug、Release、ASan/UBSan 和 Clang Debug 各 93 项，关闭 Store 和关闭 TUI 各 68、56 项。JUnit 共 496 项，无失败和跳过。Release 的 Python 3.10.12 通过 125 项评测检查、15 项交付与镜像检查和全部 21 张表的逐字节重放。离线记忆回归的 800 对样本剔除版本、用时和进程峰值内存后其余字段一致。

[归档类型检查](https://github.com/husleng24/mu-harness/commit/c9934ca58c456a342a5f6fa24b6b5eb2a0ea0873)在 Linux 回归后完成。本机 Python 3.11、3.12、3.13 各通过 125 项评测测试和 15 项交付与镜像测试，Harbor 0.24.0 环境通过 30 项。`bash benchmarks/live/verify.sh` 再次复现全部 21 张表及中断清单。没有重跑付费试验。

## 75. 2026-12-20 自主定位、长反馈与检查入口

按[优化计划第 31、32 节](optimization-plan.md#31-2026-12-20-从公开失败定位到受影响的文件)从 `5f8fd31` 推进。[真实模型](https://github.com/husleng24/mu-harness/actions/runs/50610413944)只运行了 HTTPX 合成定位任务。点名和自主各 2/2，均为 17 次请求。四个位置都在首次变化时改对了文件，均有同条件复测和独立提交证据。授权上限 128 次，实发 34 次，全部有计量回执。估计 0.052176 元，按高峰折算 0.104352 元，Actions 另计。没有补样。定位不依赖点名的结论仅限这两对观察。

[报告与逐次证据](../benchmarks/harbor/localization.md)记录判定、反例、评审与离线命令。[加严后的预检](https://github.com/husleng24/mu-harness/actions/runs/50614507530)通过 4 个正例、拒绝 24 个负例。[撤下入口提示](https://github.com/husleng24/mu-harness/actions/runs/50614778386)的固定脚本在四种组合均选对检查和文件。无关通过、初始正确和程序缺失均无修改。原有检查身份、Git 状态与计量规则继续共用，判题事实不送入下一次模型请求。

[Harbor 回归](https://github.com/husleng24/mu-harness/actions/runs/50614511793)复验 50 条容器路径、直接参数和 16 份双路径脚本，七个无效批次零授权、零执行。[长反馈测试](../tests/test_long_feedback.c)走同一 Task 和 Host，11 个场景覆盖有效换代、缺失证据和两处预算边界。未提高摘要上限或自动开启作业。未变更微内核、应用、生产适配器或默认权限。回退评测可单独撤下两个无密钥入口，保留离线证据。没有产品数据迁移。

本机原版 `history` 的子进程在预定崩溃点前偶发段错误，复现在 macOS 上 fork 后重新打开 SQLite 的系统日志路径。[测试修复](https://github.com/husleng24/mu-harness/commit/80c112825b28e889f9740f76d61be00b5ed313a0)让子进程立即重新执行测试程序，仍要求 8 个日志中断点及操作交接都按约定退出且副作用计数正确。独立工作树中 `history` 连续 75 次通过，存储回归 16/16。七提供方、Store 和 TUI 的 Release 与 ASan/UBSan 各 55/55。Python 3.11、3.12、3.13 各通过 152 项评测和 15 项镜像、交付检查，Harbor 0.24.0 环境 30 项通过。重放全部 22 张 CSV 和中断清单逐字节一致。

[最终 Linux 验收](https://github.com/husleng24/mu-harness/actions/runs/50615112030)针对 [8089645](https://github.com/husleng24/mu-harness/commit/8089645d12085574fd6feb57435e59fcf5e15e84)。逐份核对六份 JUnit 与源提交。GCC Debug、Release、ASan/UBSan 和 Clang Debug 各 94 项，关闭 Store 和关闭 TUI 分别 69、57 项，合计 502 项，零失败、零跳过。Release 中的 Python 3.10.12 通过 152 项评测和 15 项交付、镜像检查，全表重放相符。与固定对照 `6ba1253` 配对的 800 组记忆记录，排除版本、耗时和进程峰值内存后其余字段一致。这些结果用于回归，不计入自主解题成绩。
