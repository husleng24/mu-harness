# 构建、嵌入与测试

从仓库根目录运行下列命令。默认构建提供内核、宿主和离线示例。若要使用 `mu`，请按需构建[终端工作台](workbench.md)或[命令行与模型适配器](cli.md)。

[构建选项](#构建选项) · [嵌入应用](#接口与调用方式) · [测试](#验证入口) · [历史验收](#早期验收记录)

## 构建与运行

需要兼容 C99 的编译器和 CMake ≥ 3.16。已验证环境为 Linux、GCC 11.4.0／Clang 14.0.0、CMake 3.22.1。

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug
cmake --build build -j2
ctest --test-dir build --output-on-failure
./build/mu-minimal
```

离线示例输出：

```text
fixture=7 answer=8
fixture=9 answer=10
```

这两次运行经过同一个 `mu_host_run`：模型请求 `lookup`，工具返回 fixture 的实际值，下一次决策读取已提交观察并计算答案；没有测试专用调度循环。

## 构建选项

默认构建会为 GCC／Clang 启用严格警告并视为错误。

| 选项 | 默认 | 用途 |
| --- | --- | --- |
| `MU_BUILD_HOST` | `ON` | 共用 Host；关闭后不构建 Fake、Host 测试和示例 |
| `MU_BUILD_TESTS` | `ON` | 离线确定性测试 |
| `MU_BUILD_EXAMPLE` | `ON` | 启用 Host 时构建 `mu-minimal` |
| `MU_ENABLE_SANITIZERS` | `OFF` | AddressSanitizer 与 UndefinedBehaviorSanitizer |
| `MU_BUILD_AUTH` | `OFF` | Codex 认证、`mu auth` 和认证测试；需 libcurl／OpenSSL Crypto |
| `MU_BUILD_ENV` | `OFF` | 独立本地环境（Linux/macOS、POSIX 线程）。不需要 Host、内核链接、模型、JSON 或存储。构建动作、模型或工作台时自动启用 |
| `MU_BUILD_TOOLS` | `OFF` | 本地动作适配器使用 `mu_env` 与已有 yyjson，不需要 libcurl、OpenSSL 或模型。构建测试时需要 Python 3 启动本地 MCP 测试程序 |
| `MU_BUILD_TUI` | `OFF` | 有界 VT 会话工作台。需要 Host、POSIX threads 和 libpng ≥ 1.6 的读写开发文件（含 zlib）。完整生产验收待补。剪贴板程序见[运行环境](workbench.md#运行环境) |
| `MU_BUILD_MEMORY` | `OFF` | 独立会话／摘要离线模块及测试；要求 Host，使用已有 yyjson，不需要模型或网络库 |
| `MU_BUILD_STORE` | `OFF` | 文本记录、管理 CLI 和交接。与 `MU_BUILD_TUI` 一起启用时提供[可选工作台会话管理](session-management.md)。要求 Host、系统 SQLite ≥3.37（含 JSON 函数）和 zlib ≥1.2.9，自动构建会话模块，不自动下载依赖 |
| `MU_BUILD_CODEX` | `OFF` | 包含认证、Codex SSE、本地工具、`mu run`；要求 `MU_BUILD_HOST=ON` |
| `MU_BUILD_ANTHROPIC` | `OFF` | Anthropic Messages、同一 CLI／工具；要求 Host，不包含 Codex 认证 |
| `MU_BUILD_KIMI` | `OFF` | Moonshot 中国站 Chat Completions；要求 Host |
| `MU_BUILD_GLM` | `OFF` | 智谱通用 API Chat Completions，非 Coding Plan；要求 Host |
| `MU_BUILD_DEEPSEEK` | `OFF` | DeepSeek 官方 Chat Completions；要求 Host |
| `MU_BUILD_DOUBAO` | `OFF` | 火山方舟北京区 Chat Completions；要求 Host |
| `MU_BUILD_GEMINI` | `OFF` | Google Developer API 原生 generateContent，非 Vertex AI；要求 Host |

启用任一模型或工作台都会编入本地工具。仅在启用 `MU_BUILD_TESTS` 时才需要测试程序的 Python 解释器，产品不调用它。`/git` 与写子任务的工作树操作需要系统 Git。工作树测试需要 `/usr/bin` 或 `/bin` 中有可用 Git，测试只在本机临时仓库运行。

目前没有 `MU_BUILD_OPENAI` 或 `MU_BUILD_CLI` 选项。配置、构建和测试不会下载依赖或触发模型调用。

### 双平台升级构建

Linux 和 macOS 使用同一套构建选项。macOS 为实验支持，工作台使用系统 CoreFoundation，正式升级还需 Security。完整离线回归使用以下命令。需要 libcurl、OpenSSL Crypto、SQLite、libpng 1.6、zlib、POSIX 线程、Git 和 Python 3.9 以上版本。

```sh
cmake -S . -B build-full -DCMAKE_BUILD_TYPE=Release \
  -DMU_BUILD_TUI=ON -DMU_BUILD_STORE=ON -DMU_BUILD_CODEX=ON \
  -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON \
  -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON
cmake --build build-full --parallel 4
ctest --test-dir build-full --output-on-failure
```

上述 `mu` 仍为源码版。全组合的 `update_cli` 会在临时 HOME 里用两个独立测试 CLI、公开测试向量和本地传输模拟发布。单跑更新用例可用 `ctest --test-dir build-full -R '^update_' --output-on-failure`。测试目标不进入安装规则。全组合中的 `ctest --test-dir build-full -R '^environment_pair$' --no-tests=error --output-on-failure` 用本地 Chat 测试端点运行 [Decision 和 Keep 同题预演](environment-pair.md)，需要 PATH 中的 `cc`，不使用在线模型。

发行构建在独立构建目录中使用相同组合，另传 `-DMU_UPDATE_PUBLIC_KEY=<64个小写十六进制字符>`，内容为 Ed25519 的 32 字节原始公钥。Linux 目标为 x86_64 glibc，候选预检使用 glibc 2.34 起提供的文件描述符关闭操作。macOS 还需 `-DCMAKE_OSX_ARCHITECTURES='arm64;x86_64'`、双架构依赖和 `-DMU_UPDATE_APPLE_TEAM_ID=<10位团队标识>`。构建标识本身不证明发布者身份。

按[发行顺序](update-design.md#一次发布的顺序)核对最终两端文件，将它们放入专用目录。签名环境要求 Python 3 和 OpenSSL 3 命令。用 `python3 scripts/sign-update.py vX.Y.Z dist --key /private/path/to/ed25519.pem` 独占生成 `dist/mu-update-v1.json`。签名工具只计算文件哈希并签署元数据。版本、两种架构、运行库、Apple 签名及公证须另行验收。私钥留在独立签名环境，不通过 CMake 传入。

## 接口与调用方式

只验证环境和仓库调用边界，不构建模型或 Host：

```sh
cmake -S . -B build-env -DMU_BUILD_HOST=OFF -DMU_BUILD_ENV=ON
cmake --build build-env --target test_env test_repository_guard
ctest --test-dir build-env -R '^(env|repository_guard)$' --no-tests=error --output-on-failure
```

`MU_BUILD_TOOLS=ON` 同时提供可分别链接的 `mu_mcp`（服务）、`mu_git`（Git 协议）、`mu_guidance`（规则与技能）、`mu_verification`（核对与快照）、`mu_candidate`（受限输出与交付）、`mu_worktrees`（工作树管理）。服务、核验和交付不链接 `mu_tools`；参考 `test_mcp`、`test_verification` 和 `test_delivery`。路径发现改用 `workspace/discovery.h`，任务报告、工作树和本地交付分别用 `workspace/changes.h`、`workspace/worktrees.h`、`workspace/transfer.h`。

保留默认 `MU_BUILD_HOST=ON` 并启用 `MU_BUILD_TOOLS=ON` 即可嵌入编码应用，无需 CLI、TUI、模型服务或网络。一次性任务链接 [`mu_submission`](../app/coding/submission.h)：`mu_run_options_defaults` → 填入获准范围、任务和预算 → `mu_submission_open` → `mu_submission_run` → 检查 `mu_submission_result` → 如需交付另行确认 → `mu_submission_close`。失败也要关闭非空所有者。跨轮会话链接 [`mu_conversation`](../app/coding/conversation.h)。参考 [submission](../tests/coding/test_submission.c) 和 [conversation](../tests/coding/test_conversation.c)；`ctest --test-dir build -R '^(submission|conversation|run|run_memory)$' --no-tests=error --output-on-failure`。持久化须另行编译 Store 和明确选择，启用 Store 不等于同意记录。

普通 C 调用方链接 `mu_env`，包含 [`env.h`](../env/env.h)，用 `mu_env_open` 和 `mu_env_close` 管理 `mu_env_t`。[独立示例测试](../tests/env/test_env.c) 演示条件写、按 argv 运行项目程序、用保留日志核验一次执行和显式关闭。未启用执行的环境不会启动程序；普通执行继承操作系统权限，关闭原生写入并不能限制程序写入。受限模式必须借用已准入的 Darwin [`mu_stage_t`](../env/workspace/stage.h) 或 Linux [`mu_runtime_t`](../env/runtime.h)，不能用普通工作目录代替。`mu_env_run` 返回 0 只表示可以检查结果；非零退出、超时、输出不完整和清理失败不是同一件事。

[工作区内容](../env/workspace/content.h)提供 `mu_env_range` 原始字节采样和 `mu_edit_text` 纯变换。调用者选择范围，需要 UTF-8 分页时为 `mu_text_prefix` 另留一字节前瞻。变换不写盘，应用批准后才可用 `mu_env_replace` 核对原始字节并发布。构建使用与库一致的 64 位文件偏移。

[独立 MCP](../adapters/mcp/mcp.h) 在显式启动后用 `mu_mcp_methods`、`mu_mcp_accepts` 和 `mu_mcp_invoke` 发现、校验、调用。结果区分 RPC 失败与服务返回的 `isError`。动作投影 `mu_mcp_specs`、`mu_mcp_validate`、`mu_mcp_call` 改由 `actions/local_tools.h` 和 `mu_tools` 提供。字节跨度由 `mu_bytes.h` 定义，`mu.h` 仍导出原类型。

`MU_BUILD_ENV=ON` 同时提供独立的 [`mu_repository`](../app/coding/repository.h)，仅链接 `mu_env`。`repository_guard` 验证缺少后端时的拒绝与只读核对，**不运行特权配置或仓库命令**。受限仓库的真实编译、Fake 任务与故障注入需要另建一次性 Linux 客机，见[专用验收入口](repository-runtime.md#离线验收)。这些结构的调用方须零初始化并重新编译；普通 CLI 不自动选择仓库模式。受信部署可以通过 [Submission 管理清单与独立审阅](repository-runtime.md#由一次性提交管理仓库)。

任务执行扩展在 [`mu_tool_adapter_t`](../include/mu_adapter.h) 末尾增加可选 `guard`，在 [`mu_host_config_t`](../include/mu_host.h) 末尾增加 `reserve_model` 和 `budget_context`。拒绝分派时报告 `MU_HOST_BUDGET`。所有调用方需完整零初始化并重新编译。未设置新回调时沿用原有派发，`mukernel` 的公开接口和依赖保持不变。

适配器已按职责归类：各服务位于 `adapters/models/<服务>/`，四家 Chat 的共同协议位于 `adapters/models/protocols/chat_completions/`，通用本地工具位于 `adapters/actions/`，实际共享机制位于 `adapters/shared/`。具体归属和后续扩展规则见[模块布局](design.md#41-module-layout)。

升级现有工程时，独立环境改用 `MU_BUILD_ENV` 选项、`mu_env` 目标、`env.h` 头文件和 `mu_env_*` 前缀。应用通过 `mu_local_selection_t.env` 将环境句柄借给动作适配器。请重新配置并编译所有调用方。CLI 用法不变。

优先链接 CMake 目标继承头文件路径。手工编译本地动作需包含 `include/`、`env/`、`adapters/`、`app/coding/`，并更新为 `#include "models/codex/codex.h"`、`#include "models/anthropic/anthropic.h"`、`#include "actions/local_tools.h"` 等限定路径；不提供旧路径转发头。`mu_adapter.h` 包含独立的 `mu_cancel.h`，取消类型与调用契约不变。受限动作的 `mu_local_selection_t` 改借 `.stage`，只传执行区，不传应用的交付句柄；应用从 `mu_candidate_stage()` 获得它。后续 MEM-1 增加保留实例接口；当前任务内 Memory 切片进一步将 adapter 的 `prepare` 参数改为 `const mu_model_input_t *`，调用者须显式提供投影（旧 Identity 调用可初始化 `.context = &context`，其余字段为零）。内核与 `mu_host_run` 签名不变，当前不承诺稳定 ABI。

- [`include/mu.h`](../include/mu.h)：独立内核，不分配堆、不执行 I/O、不调用适配器。调用者提供字节 arena；无需额外对齐，大小通过 `mu_storage_size` 查询。
- [`include/mu_adapter.h`](../include/mu_adapter.h)：同步模型／工具契约。模型私有状态通过不透明句柄管理，提供方协议不进入 Host。
- [`include/mu_host.h`](../include/mu_host.h)：应用提供 kernel arena、记录数组和字节池，装配适配器与授权策略，然后调用 `mu_host_run`。完整示例见 [`examples/minimal.c`](../examples/minimal.c)。跨回合保留原生实例使用 `mu_host_session_*`；单任务内按模型边界选择上下文使用 [`mu_session_run`](../include/mu_session.h)。两者共用 Host。跨回合写日志可在初始化时用 `mu_host_session_init_logged` 绑定 `mu_turn_journal_t`，单任务 `config.journal` 仍单独使用。`mu_host_session_t` 布局有变化，嵌入方需要重新编译。

配置没有隐藏默认预算。`max_steps` 是领取的模型／动作请求次数，`max_actions` 是单批动作数，`action_bytes` 是该批名称与参数的总字节数。Host 的记录容量以条目计、数据池以字节计；适配器声明每次输出的上界，Host 在外部执行前预留。示例的 3 步、1 个动作以及固定数组容量只服务于该离线 fixture，不是生产推荐值。

### 在模型请求前协调上下文

普通嵌入继续使用 `mu_host_run`。需要外层协调时，调用者另提供 `mu_host_state_size()` 字节的控制存储（无需额外对齐），使用：

```text
mu_host_start -> mu_host_advance -> MODEL_BOUNDARY
             -> external coordination outside callbacks
             -> mu_host_advance -> ... -> STOPPED
```

`MODEL_BOUNDARY` 表示上一动作批已闭合、下一模型请求已领取但尚未 prepare；再次 advance 是继续该请求，**不是查询操作**。返回的 context 默认是只读完整历史，启用 `journal.read` 后则是 USER 和热后缀，遗漏的 `1..archived_records` 可从 journal 读取。`mu_host_config_t` 新增末尾 `journal` 指针，旧调用者请零初始化或显式设为 NULL。不得直接裁剪数组、修改内核或注入摘要；当前可通过 `mu_host_set_context` 提交绑定此边界的完整组选择。边界之间的独立任务可以使用同一 Host 实现，但须独立存储与模型状态；辅助完成不推进主任务。

设置共享取消标志后 advance 走正常取消。无法继续的外层调用 `mu_host_abort`，得到明确的 Host 放弃结果，不伪造内核取消／完成。必须驱动到 STOPPED 或 abort，处理交还的清理 owner 后再释放资源；终态再次驱动会拒绝且不重复 close。控制存储不能复制、移动或持久化，暂停不等于崩溃恢复。

契约见 [`mu_host.h`](../include/mu_host.h)，调用／错误／清理示例见 [`test_host_boundary.c`](../tests/test_host_boundary.c)。运行默认 CTest 即包含新测试；也可单独验证：

```sh
ctest --test-dir build --output-on-failure -R '^host(_boundary)?$'
```

### 返回值与资源生命周期

- `MU_OK` 只代表调用被接受或返回了宿主运行结果；应继续检查 `mu_host_result_t.kind`、`error`、`has_finish` 和 `finish`。协议完成不证明用户目标实现。
- 授权回调为空或拒绝时不执行工具；未知工具或参数校验失败也不执行。微内核不是沙箱。
- 终止原因在生成 `FINISH` 时确定，领取通知不改变结果。取消不撤销已经发生的副作用。
- 宿主失败停止调度，不伪造内核结束、不自动重试。`context` 是已提交记录，`pending` 只是未提交诊断；两者都借用调用者存储，不可据此恢复执行。
- 适配器返回超限／无效观察时，`observation_missing` 明确标记无法保存完整观察；请求和执行事实仍保留。
- 清理失败会交还 `unclosed_model`／`unclosed_tool`；调用者须通过原适配器的 `close` 显式处理，并保持其依赖的配置／资源有效。已经领取 `FINISH` 也不能掩盖清理失败。
- 同一实例串行调用。取消查询须保持请求标志，适配器须协作检查；内核／Host 不安装信号处理器，也不提供抢占式中断或异步后台操作。Linux CLI 负责把 SIGINT／SIGTERM 转成该取消标志。

## 验证入口

完成上面的完整构建后，可单独运行[任务验收](implementation-plan.md#64-任务执行验证与恢复)。以下命令使用临时目录、真实终端协议、本地 Git、测试服务和离线决策器。

```sh
ctest --test-dir build-full --output-on-failure \
  -R '^(changes|task|history|jobs|mcp|agents|worktrees|tui_(project|jobs|plan|skills|history|history_budget|mcp|agents|trees)|cli_(mcp|agents))$'
python3 -B benchmarks/task.py build-full/mu
```

ASan／UBSan（需要工具链支持）：

```sh
cmake -S . -B build-sanitize -DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON
cmake --build build-sanitize -j2
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-sanitize --output-on-failure
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 ./build-sanitize/mu-minimal
```

优化构建中的断言同样生效：

```sh
cmake -S . -B build-release -DCMAKE_BUILD_TYPE=Release
cmake --build build-release -j2
ctest --test-dir build-release --output-on-failure
```

仅构建内核和内核测试：

```sh
cmake -S . -B build-kernel -DMU_BUILD_HOST=OFF
cmake --build build-kernel -j2
ctest --test-dir build-kernel --output-on-failure
```

内核也可不经过 CMake，直接编译并测试：

```sh
mkdir -p build-direct
cc -std=c99 -O2 -Wall -Wextra -Wpedantic -Werror -Iinclude \
  mukernel/mu.c tests/test_mukernel.c -o build-direct/test_mukernel
./build-direct/test_mukernel
```

第二编译器可使用相同入口，例如 `cmake -S . -B build-clang -DCMAKE_C_COMPILER=clang-14`，随后构建并运行 CTest。仅启用内核、工具或各服务时仍使用同一组选项。未提供 sanitizer 的工具链使用普通 Debug／Release 测试，不将其称为检查器验证。

### 公共契约注释检查

文档生成可选，不是 CMake 构建、测试或运行依赖。安装 Doxygen 后，在仓库根目录单独运行（本轮使用 1.9.1）：

```sh
doxygen docs/Doxyfile
```

配置扫描 `include/` 及认证、模型、文件工具和装配模块的契约头文件，检查未文档化对象、解析错误和参数文档，警告使命令失败；HTML／XML 输出到已忽略的 `build-docs/`。这能发现绑定／语法问题，但零警告不证明契约完整或符合实现。

注释验收还须从调用者视角逐项核对前置条件、输入输出、失败是否改状态、所有权／有效期、并发和副作用，并对照实现及测试。当前复核范围与证据见[实现计划](implementation-plan.md)第 10–17 节，不能用编译或 CTest 通过替代它。

## 早期验收记录

以下保留 M1 至 M4 的原始验证范围和当时的请求统计。后续版本的实测范围见[模型支持矩阵](providers.md#6-linux-支持矩阵)和[实施记录](implementation-plan.md)。

<details>
<summary>展开内核、认证和早期模型任务记录</summary>

内核与 Host 测试覆盖直接完成、拒绝、多动作／多批次、工具与模型失败、授权、关联错配／重复／迟到、不可改写的终止结果、取消、步数／容量、存储分阶段检查、偏移 arena、输入复制、多实例、预留／提交违约及清理失败所有权。本轮另补充 `open` 返回成功但句柄为 NULL 的拒绝，以及同一请求内重复取消查询不导致重复执行的测试。

公共头文件另行通过 Doxygen 解析／绑定检查和逐操作契约复核；这与运行测试是不同的证据。此前运行测试通过时，注释验收尚未完成，不能追溯宣称当时已完整验收。

认证新增严格 JSON、PKCE/state、设备轮询、刷新、文件权限／原子替换、锁、同步失败、终端回显与恢复失败、满输出管道、手动回调及回环 HTTP 测试；它们与真实服务端授权是不同证据。真实授权进展见[实现计划](implementation-plan.md)。

经用户授权，已用请求模型 ID `gpt-6-astra` 完成两轮独立临时文件的真实闭环：每轮 2 次模型请求、1 次文件读取；数字加一结果及随机校验串均与工作区外的独立 oracle 完全匹配。合计记录 4 次应用层 HTTP 尝试，未发送仓库数据。第一轮使用 libcurl 默认版本协商，第二轮已固定 HTTP/1.1；未记录第一轮底层是否发生内部流重发，不把应用计数泛化为抓包证明。随后补充的 FIFO 无副作用拒绝等边界修复通过离线回归；请求额度已用完，最终加固版本未再次调用真实模型。详见[实现计划的 M2 记录](implementation-plan.md)。

DeepSeek 的 `deepseek-flash`＋`reasoning_effort:max` 在更新 key 并另获授权后，已通过一次真实文件闭环：2 次模型请求、1 次文件读取，530011→530012，随机 seal 与工具目录外的独立 oracle 精确匹配（仅忽略终止换行），CLI 退出 0。经同一个 Host 和生产适配器执行，没有新建 Agent 循环或发送仓库内容。此前 3 次任务 POST 均在 401 后停止；另有两次独立认证 GET（401→200）。截至该只读实验，DeepSeek 累计 5 次任务 POST 与 2 次认证 GET，未自动重试。原始响应／私有推理／key 未保存；成功只覆盖本次模型参数与临时任务，不证明其他型号、模式、长期配额或编码能力，详见计划第 16.8 节。

四工具的历史实现证据见计划第 17 节；根规则、Fake／Codex＋假传输共同修复闭环、实际 CLI 装配和 GCC／Clang 回归见第 18 节。根规则缺失、容量／编码／权限／取消／关闭错误和来源 framing 均有离线测试；JSON 任务不能伪装成应用规则封套，规则中的预先批准不能绕过 Host／CLI 授权。

2026-12-11，经新授权，DeepSeek `deepseek-flash`＋max、每次 `max_tokens=4096` 完成仓库外小型 C 项目修复：**6 次请求、8 次工具观察、4 次逐次确认**。实际 `make test` 从失败 5/8 到通过 8/8；仅修复源文件一行并创建报告，头文件、测试、构建脚本和根规则均未变。Agent 停止后，外部固定 oracle 由 GCC、Clang、ASan/UBSan 分别独立编译执行，各通过 **1007 个案例**。另一次 HTTPS 连接建立后的终端 Ctrl-C 验收仅用 1 次请求，CLI 退出 130，无工具动作和工作区修改。详见计划第 19 节。

本轮 **7/7 次额度已用完**；DeepSeek 历史累计为 12 次任务 POST 尝试及 2 次认证 GET。M3 参考 CLI 与 M4 当前 Linux 验收已完成，但不表示发布、提交或跨平台／全服务认证。模型报告中的“未访问网络／未触及工作区外”不作为隔离证据：模型通信、编译器系统访问确实存在，Ctrl-C 也不证明服务端计算或计费被撤销。真实 Codex 编码、browser 登录／刷新、其他体系结构／libc、其他服务账号和真实网络故障仍未验证；后续真实请求须重新授权。

</details>

架构与后续验收见 [设计文档](design.md)、[实现计划](implementation-plan.md)、[模型提供方扩展](providers.md)、[OpenAI 参考应用](openai-agent.md)。工具范围与取舍见[工具设计调研](tool-design-research.md)和[优化计划](optimization-plan.md)，分阶段结果、评审和回退见[实施记录](implementation-plan.md#39-harness-优化实施与回顾)。
