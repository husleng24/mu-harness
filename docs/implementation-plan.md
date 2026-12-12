# mu-harness 实现计划：mukernel + adapters + host

- 状态：M0 离线所需契约已落实到公共头文件；M1 离线运行测试通过，公共契约注释经本轮修复与独立复核补齐。两类证据分别记录于第 10 节。
- 当前进展：M1／M2 已通过既有验收；七服务共用 Host，Codex 与 DeepSeek 有真实只读证据，其他五家仍仅离线验证。M3 四工具、逐次授权、根规则和离线修复已完成（第 17、18 节）；DeepSeek 指定模式已通过真实编码与 CLI 在途取消验收，M3／M4 当前 Linux 范围完成（第 19 节）。browser 登录／refresh、其他服务真实编码及其他平台仍未验证。此前首页滞后于第 18、19 节，本次仅同步当前状态，历史记录不回写。
- 后续工作：用户已批准在独立 `feat/memory` worktree 分阶段实现 Memory；蓝图、验收及 MEM-0 起的阶段见 [Memory 实现计划](memory-plan.md)。这不是 M1–M4 的未完成欠账。任务内切片的离线证据、首次 DeepSeek 摘要失败、续接说明调整及两组 Release 真实只读验收分别见该计划第 6–8 节。MEM-4 可选文本账本、热历史回收、工件与显式交接的离线证据见该计划第 9 节。MEM-5 显式文本知识的修订、作用域、召回和撤销见该计划第 10 节。第 11 节记录另获授权的 DeepSeek 真实只读验证：持久化、交接、无记忆对照、召回与更新均通过。MEM-6 编码／非编码集成与离线资源基线见第 12 节。第 13 节记录真实 DeepSeek 同任务策略对照：完整历史和摘要各完成两组，窗口两次重复读取至调度额度耗尽。第 14 节记录后续显式 Adaptive 策略的离线验收：优先保留完整公开证据，超过候选容量才使用辅助摘要。第 15 节记录单独授权的 DeepSeek 真实验证：Adaptive 四组均完成，原始版无辅助调用，加长版各一次。
- 历史验证记录曾记载 C99 + ASan/UBSan 的 `memcpy` 探针通过，但当前仓库未附探针源码、命令与工具链记录，本轮未复核；它不作为内核实现、API 或阶段验收证据。
- 依据：[框架与 mukernel 设计](design.md)、[OpenAI 首版参考应用](openai-agent.md)、[实施规则](../AGENTS.md)。
- 当前构建、使用和验证入口见 [README](../README.md)；M1、认证、M2 闭环与多提供方扩展证据分别见第 10、11、12、13 节。第 10–13 节保留实施当时的文件路径；当前目录以设计文档第 11 节为准，迁移对应关系与回归见第 14 节；五家服务扩展见第 15 节，DeepSeek 参数／真实只读实验见第 16 节，本地工具离线实现见第 17 节，根规则与 M4 离线验收见第 18 节，DeepSeek 真实编码／CLI 取消及当前验收结论见第 19 节。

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

M1 已建立下面的验证入口；完整的优化构建、sanitizer 和直接编译命令见 [README](../README.md)：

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
