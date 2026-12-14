# mu-harness（μ）

采用 `mukernel + adapters + host` 架构的 C99 Agent 框架。

**M1 离线闭环与 M2 首个真实只读闭环已通过**：默认构建仍是有界内核、共用 Host、Fake 和离线测试，不依赖网络、密钥或第三方库。可选 Linux 构建提供独立 Codex 登录及 `mu run`：通过同一 Host 调用模型、读取授权工作区文件、反馈结果并完成回答。Anthropic、Kimi、GLM、DeepSeek、豆包和 Gemini 实现同一模型接口，已通过离线协议／契约测试；其中 DeepSeek 的 V4.1 Flash／max 现已通过一次真实只读闭环，其余五家仍仅有离线证据。写入、精确编辑、进程工具、逐次确认和根 `AGENTS.md` 加载均已实现；Fake 与 Codex＋假传输已通过同一真实 C 修复离线闭环。2026-12-11 已用 DeepSeek `deepseek-flash`＋max 通过真实 C 修复与 CLI 在途 HTTPS Ctrl-C 验收；Codex 的 TUI 只读、在途取消和新授权的真实编码修复闭环也已有证据；仍不能推及其他服务、平台或整个 TUI 的生产就绪。

## TUI 开发状态

**改版后的工作台默认显示对话，不显示协议日志。** 顶栏标出模型、思考档位和工作区；`›` 是用户输入，`•` 是助手回答，`→` 是工具提议，`✓`／`!` 标出结果或需要审阅的内容，`↳` 是尚未发送的待办。底部输入区随内容增至四行，按键提示随状态切换。`/help` 查看完整命令和快捷键，`NO_COLOR=1 mu` 关闭样式。见[布局与离线验收](docs/implementation-plan.md#29-工作台视觉改版)。

**改版前的 T4 二进制已完成一次真实修复和两次自动排队追问。** 该次验收使用 Codex `gpt-6-astra`，共 **9/12 次请求**。模型复现 3 个失败用例、修复一处比较条件并自行复测，6 个项目用例全部通过。两次追问均未调用工具，准确区分初测和复测的运行标记。独立 GCC、Clang 14、ASan+UBSan 检查各通过 29,523 个用例。[验收记录及限制](docs/implementation-plan.md#28-真实模型修复与两次排队追问)中的请求上限仅为实验参数，不是产品默认值。

启用 `MU_BUILD_TUI` 后，**默认入口是有界会话工作台**：裸 `mu` 在当前目录打开界面，缺少配置时进入引导；正常完成后可直接追问，保留公共历史和同一原生模型实例，`/new` 才清空会话。CLI 与 TUI 复用同一个 Host 执行函数，不另写 Agent 循环。支持中文／多行编辑、安全粘贴、滚动、逐请求授权、取消、命令 Tab 补全及界面内限额设置。

Debian arm64 的 [TSan、xterm 自动交互与 tmux 3.5a 验收](docs/implementation-plan.md#39-harness-优化实施与回顾)已通过。tmux 3.2a、3.3a 的退出回收仍有失败，人工终端体验待验。文件补全、用户 Shell、Markdown 子集、Diff、组合音标、Codex 公开增量和单条回合内补充指令已通过离线测试。多轮持久化和其他服务的增量展示仍未开放。分阶段证据：[单任务](docs/implementation-plan.md#23-重新授权的真实修复验收)、[有界多轮](docs/implementation-plan.md#25-有界多轮会话与交互验收)、[编辑与工具视图](docs/implementation-plan.md#26-日常编辑与可逆工具视图)、[追问队列](docs/implementation-plan.md#27-有界追问队列)。

需要 Linux、POSIX threads、UTF-8 locale、同一前台输入／输出 TTY；测试另需 Python 3。私有 VT 后端接受 `xterm`、`screen`、`tmux` 及其 `-256color` TERM，拒绝其他声明；不再依赖 ncurses／pkg-config，也不自动安装或降级。视口上限 256 行、512 列且不超过 32768 cells；超过明确失败。TERM 声明的 PTY 测试不等于实际终端／复用器的人工体验验收。

### 日常入口

安装包含 TUI 和所需提供方的应用后，只需：

```sh
cd /path/to/project
mu
```

不安装也可从任意项目目录执行构建出的 `mu` 的绝对路径。第一次进入后：

1. 输入 `/model` 并回车。←/→ 切换已编译的提供方，↑/↓ 选择型号，Enter 确认。支持调节思考强度的型号会接着显示档位，选好后再按 Enter。`▸` 表示光标，`*` 表示当前生效项，Esc 放弃整次选择。候选是本地建议，不代表账号权限；未列出的型号用 **Custom ID...** 或 `/model PROVIDER MODEL`。
2. Codex 用户输入 `/login`，用 ↑/↓ 选择 **Device code**（适合 SSH／远程环境）或 **Browser**（手动打开显示的链接），再按 Enter 登录。Esc 关闭选择器，登录中 Ctrl-C 取消；结束后自动返回工作台，无需重启。成功会替换 mu 自己的 Codex 凭证；已有会话先 `/new`。不自动刷新，也不读取其他客户端凭证。其他服务的 `/login` 显示各自的环境变量指引。
3. 直接输入任务并回车，成功完成后可继续追问。TUI 默认开启读取、发送、写入和执行。提交后，任务、根 `AGENTS.md` 和工具结果可能发送给所选提供方；**每次修改文件或运行命令仍须单独批准**，直接回车拒绝。

只调整思考强度时用 `/thinking` 打开列表，或直接输入 `/thinking high`。`/thinking default` 恢复服务默认值，不等于关闭思考。可选档位因型号而异，见[模型与原生参数](docs/providers.md#2-当前装配)。`/settings save` 才会记住模型、档位和限额。首次选型无需执行权限命令；已有模型改用另一提供方时，须用 `/permissions read` 重新允许读取和发送。

选定型号后，顶栏显示模型与思考档位。输入框下沿的 `Ctx` 是最近一次已提交响应的输入加输出，`~… left` 是按本地参考窗口估算的剩余 token，`In`／`Out` 是本会话累计输入／输出 token。未知显示 `?`；`/clear` 保留统计，`/new` 清零。这不是账单或下一次请求的保证额度。

`/status` 查看未缩写的计数、有效模型、思考档位、配置来源、权限和限额。`/permissions` 查看访问范围，`/permissions write off`、`/permissions exec off` 分别关闭写入或执行，`/permissions none` 关闭全部权限。配置变更须先用 `/new` 清理旧任务，即使旧任务已经完成。`--workspace` 或 `-C` 可覆盖当前目录，支持相对目录；不会自动扩大到 Git 根目录。非 TTY 明确拒绝并提示 `mu run`，不自动消费管道输入。

用户设置位于 `$MU_CONFIG_DIR/settings.json`，默认 `$HOME/.mu/settings.json`。仅显式保存才写盘；命令行覆盖不自动保存，demo 不读写生产设置。目录须为当前用户的 0700 目录，文件为 0600 单链接普通文件；拒绝符号链接、未知／重复字段、超限及损坏内容，不静默回退。仅保存版本、提供方、模型、可选思考档位、请求／步数限额，不保存密钥、任务或授权，不加载项目设置。默认预算仍为每会话 4 次模型请求、每 Run 8 步，不保证足够完成复杂编码任务；可在空会话用 `/limits REQUESTS STEPS` 设置（各 1..128），或用 `--requests`／`--steps` 覆盖，显式 `/settings save` 记住。追问不重置请求额度，不自动增加额度或重跑；配置变更先 `/new`。

从源码构建并安装到用户指定前缀（以 Codex 为例，需已安装的 libcurl／OpenSSL 开发依赖；不自动下载）：

```sh
cmake -S . -B build-tui -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON
cmake --build build-tui -j4
ctest --test-dir build-tui --output-on-failure
cmake --install build-tui --prefix "$HOME/.local"
export PATH="$HOME/.local/bin:$PATH"
```

### 安装后核对与故障定位

先用 `"$HOME/.local/bin/mu" --help` 检查刚安装的文件，再用 `command -v mu` 核对路径。帮助写到标准错误，最后一行 `Compiled model providers` 来自实际编译的注册表，不读取凭证、设置或工作区。默认和仅内核构建不安装 CLI。各项实测见[Linux 支持矩阵](docs/providers.md#6-linux-支持矩阵)。

| 现象 | 核对方法 |
| --- | --- |
| 缺少 `bin/mu`、动态库载入失败 | 检查是否启用了 TUI、认证、存储或模型服务。对自己构建的文件运行 `ldd "$HOME/.local/bin/mu"`，在目标环境核对所需运行库。安装只复制程序 |
| `Compiled model providers: none` 或 `provider not enabled` | 只编入认证时也会显示 none。按[七服务构建命令](#kimiglmdeepseek豆包gemini)启用目标服务，重建和安装。没有 Codex 时要明确选择已编入的服务 |
| 缺凭证、过期、HTTP 拒绝 | Codex 用 `mu auth status` 检查本地状态。其他服务核对[变量名和端点](docs/providers.md#2-当前装配)，不要打印密钥。服务权限和配额另行核对，无自动刷新或重试 |
| TUI 启动失败或过小 | 检查前台同一 TTY、UTF-8 locale、受支持的 TERM 和窗口大小。至少 40×10；上限见[工作台状态](#tui-开发状态)。用下面的 demo 排除模型因素 |
| 任务停止或命令返回非零 | 对照终止原因、`model_http_attempts`、Host 阶段和 `--activity`。有 `unresolved_effect` 时先[人工核验](#可选文本记录与交接)。不重放未知结果的命令 |

进程拥有当前用户真实的系统权限。工作目录、过滤后的子进程环境和工具可见性都不提供安全隔离。不要将评测容器中的自动授权用于不可信工作区或无人值守任务。

### 零费用离线演示

```sh
cmake -S . -B build-tui-offline -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_TUI=ON
cmake --build build-tui-offline -j4
ctest --test-dir build-tui-offline --output-on-failure
workspace=$(mktemp -d)
printf '7\n' > "$workspace/value.txt"
./build-tui-offline/mu --demo -C "$workspace"
```

此构建不需要模型、认证、curl 或 OpenSSL。`--demo` 必须是第一个 TUI 选项；可输入 `read value.txt`、`write note.txt hello`、`wait`，通过真实本地工具运行，最终显示实际观察。这是 Fake 决策器的测试语法，不是生产模型的自然语言要求。写入只创建文件，`wait` 是受管理的 `sleep 30`；两者默认都需逐次批准。demo 不产生模型 token，不显示用量。demo 也通过同一会话路径，每条命令读取本回合的实际观察。

- Enter 提交；Ctrl-J 换行；左右按基字符和附着标记移动，上下按逻辑行移动并保留显示列；Home/End 到逻辑行首尾，Ctrl-Home/End 到全文首尾。Ctrl-Left/Right 按空白分词移动，Ctrl-W 删前词，Ctrl-K 删至行尾／下一换行，Ctrl-U 清空。软折行不是导航单位；PgUp/PgDn 滚动会话，空输入时 End 跟随最新。
- Ctrl-P/N 回忆最近 16 次已启动 worker 的输入／返回原草稿（含光标），不自动提交；切换回忆项会放弃对副本的修改，原项不变。命令、审批和未被接受的提交不记录；审批时禁用回忆。仅内存保存，`/new` 清空，`/clear` 不清。
- Codex 的 [Live preview](docs/tui.md#23-codex-公开文本预览) 仅临时显示公开文本。中断时显示 `Preview incomplete`，以最终记录及任务状态为准。
- `/tools compact|full|raw` 只切换显示：默认 compact 显示操作、路径、结果和有标记的折叠预览（至多 480 标量／6 逻辑行）。full 展开已存文本和已应用变更的[预览差异](docs/tui.md#21-原文与变更预览)，raw 显示安全转义的原始载荷和 Markdown 源文，二者均保留关联编号。退出／截断／持久化／清理等元数据始终保留；未知观察不折叠。工具自身的捕获／预览上限不会因展开而消失，审批始终另行显示完整原始参数。
- bracketed paste 只插入文本，不能提交或批准。输入上限 16384 UTF-8 字节，超限／不支持字符的粘贴整次拒绝，不保留半截。常用[组合音标](docs/tui.md#24-组合字符编辑)随基字符一起移动、折行和删除。暂不支持孤立音标、零宽连接或完整 emoji 字素编辑。
- 模型动作批准需输入屏幕上本次完整的 `yes RUN:REQUEST NONCE`；Enter 默认拒绝。参数完整保留、可滚动审阅；旧响应无效，终端故障不能变成批准。
- **`!!命令` 只在本地展示，`!命令` 将报告附到下一条手动任务**。两种[用户 Shell](docs/tui.md#22-用户-shell)均需执行权限及本次 `run shell NONCE` 确认。使用实际系统权限，命令输出可能含有敏感信息。运行不触发推理。`/shell` 查看，`/shell clear` 取消待发送报告并清理本地命令记录。
- 在普通草稿末尾输入 **`@目录/前缀`** 后按 Tab，启用读取权限时[补全工作区路径](docs/tui.md#20-本地路径补全)。候选可见时按 ↑/↓ 选择，Tab 或 Enter 只填入文字。文件内容不会随路径附加。
- 在空输入框键入 **`/`** 显示命令列表，继续输入筛选。↑/↓ 选择，Tab 补全；`/tools `、`/permissions `、`/queue `、`/steer `、`/settings `（含空格）显示子命令。候选可见时 Enter 只填入，完整命令再按 Enter 执行。Esc 收起列表并保留草稿。
- Ctrl-C 或菜单关闭时的 Escape 取消当前任务；Ctrl-D 或 `/quit` 取消并回收后退出。外部 SIGINT/SIGTERM/SIGHUP/SIGTSTP 请求取消并退出；不支持挂起／恢复。绘制写入限时 500 ms，退出模式恢复限时 250 ms，失败仍尝试恢复 termios／fd flags。SIGKILL、背压或断连可能使屏幕模式无法恢复，不能保证撤销已写出的字节。
- `/help` 显示帮助，`/clear` 只清显示，`/new` 在回收后开始空会话。正常 `COMPLETED` 后可直接追问；Run 被拒绝、取消或失败后要求 `/new`，不重放副作用或伪造缺失观察。忙时普通 Enter 只保留草稿，不自动排队；未知命令不送模型。
- 会话公共历史限 128 records／512 KiB，原生历史另有协议上限；耗尽显式失败，不静默裁剪。每个新回合重新快照根规则；不持久保存会话、不支持失败 Run 恢复或跨提供方迁移。
- UI 正常退出 0 不等于任务成功；结束原因、Host 故障、未提交诊断分别展示。取消不撤销副作用，模型完成也不替代实际目标验证。所有工具边界和根 `AGENTS.md` 策略继续适用。

### 选择一条结果交给新任务

从 `/activity` 选一条已提交的观察，例如 `/handoff 1 2` 表示第 1 回合第 2 个请求。预览后用 `/new`，重新核对工作区和模型，用 `/permissions read` 授权，再用 `/handoff` 预览、`/handoff send 重新核对当前文件` 发送。普通任务不会自动带上选择。保存为本地笔记需要单独操作，见[工作台交接](docs/tui.md#19-一条公开结果的交接)。

### 在当前回合补充指令

任务运行期间可用 **`/steer add TEXT`** 补充一条指令，例如 `/steer add 请先核对失败原因`。仅在整批工具结果提交后，下一次模型请求前采纳。它不能中止本批动作、替代审批或触发新的请求。界面中的 `Instruction for request #N` 表示本地采纳，不能证明服务已收到。

没有下一次决策、上一批已用尽服务请求额度，或采纳前就取消时，[未采纳的原文](docs/tui.md#25-在当前回合补充指令)保留在本地。等回合结束后用 `/steer take` 取回草稿，或 `/steer clear` 丢弃。若会话已冻结或请求额度已用尽，先 `/new` 再取回。它不会自动发给模型。退出后不保存。

### 提前安排追问

有正在运行或正常完成的回合时，输入 **`/queue add TEXT` 并按 Enter 就是明确安排稍后自动发送**，例如 `/queue add read value.txt`（离线 demo）。最多 4 项，整行含命令前缀受同一 16384 字节输入上限约束；不接受空白、slash 命令或 Shell。只有上回合正常完成、编辑区空闲且没有未完成的粘贴／按键时才按顺序启动，不插入当前回合。**生产服务会消耗同一会话的剩余请求额度**，仍逐次审批写入和执行。回合结束时查看 `HTTP 已用/上限` 或 `/status`。用尽后仍可检查本轮结果，发送新消息会保留草稿，自动发送暂停。待办可在 `/new` 后用 `/queue take` 取回。普通草稿只留在当前编辑区，`/new` 会清空编辑区和回忆。

| 命令 | 行为 |
| --- | --- |
| `/queue` | 列出完整待办；`armed` 可自动发送，`held-draft` 被草稿或回忆挡住，`paused` 已暂停 |
| `/queue pause` | 只暂停后续发送，不取消当前任务。按 Ctrl-C 或菜单关闭时的 Esc 也可暂停并保留草稿；若任务仍在运行，同时请求取消 |
| `/queue take` | 最早一项移到编辑区，剩余项暂停。会话冻结或额度用尽时保留队首，须先 `/new`。检查后另按 Enter 提交 |
| `/queue clear` | 丢弃所有未启动项，不取消已接受的任务，也不回滚文件 |

清空草稿会解除 `held-draft`；浏览回忆时，仅删除回忆副本内容仍会保护原草稿，Ctrl-N 可返回原草稿。取消、工具拒绝、非正常结束、启动失败或 `/new` 会暂停现有待办；不会自动重试，也不会因手动提交成功而恢复。`/new` 不自动发送或丢弃待办，`/clear` 不清队列；退出不保存。暂停后只能逐项取回或明确清空，队列空后可重新添加。

生产服务需启用已有服务构建选项；原显式入口 `mu tui --provider codex --model MODEL_ID --workspace /directory --allow-read --requests N --steps N` 仍可用于固定参数的实验。配置／进入界面不自动提交任务；真实账号、额度和数据范围须明确授权。默认 CTest 永远不调用真实模型。真实实验范围、用量与证据见实施计划；未消费额度不会自动用于后续任务，也不复用历史授权。

如已有 tmux，可另行运行实际复用器集成（不进入默认 CTest、不自动安装依赖）：

```sh
python3 tests/tui_tmux.py /absolute/path/to/mu /tmp/mu-tmux-evidence.json
```

在 Debian 12 arm64 上，tmux 3.5a 的工作台测试 26 次均正常退出。3.2a、3.3a 仍有未回收进程，在不链接 mu 的双线程程序也能复现。这两个版本的完整退出验收未通过。见[实测与限制](docs/implementation-plan.md#d2终端回收和竞态验证)。

**`mu run` 的 Memory**：已接入完整历史／完整组窗口／模型摘要、四协议显式重建及主辅共享调度额度。默认仍为易失历史。可显式启用[文本记录与交接](#可选文本记录与交接)，支持按完整组回收热历史。支持[显式跨任务文本知识](#跨任务文本知识)，没有向量数据库、embedding 或自动召回。`mu run` 必须显式指定 `--requests`，不继承工作台的默认限额。TUI 只追加本次会话的历史，不接受 `--memory`、`--store`、`--handoff` 或 `--recall`，即使编译了 SQLite 也不会自动保存对话。2026-12-12 首次 DeepSeek 摘要验收失败；明确 CLI 续接说明后，未插桩的 Release 版通过两组真实只读任务。两组都移除了全部旧交互组，最终答案与外部预期完全一致。另一次 DeepSeek 实验在移走源文件后通过了跨进程交接验证；对同一问题，不召回时回答 `UNKNOWN`，显式召回和更新后分别给出正确的新旧结果及校验串。这些合成任务不代表长任务或其他模型的总体表现。详见 [Memory 计划](docs/memory-plan.md) 第 7、8、11、13 节及[功能蓝图](docs/memory.md)。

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

## 验证入口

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

默认构建会为 GCC／Clang 启用严格警告并视为错误。构建选项：

| 选项 | 默认 | 用途 |
| --- | --- | --- |
| `MU_BUILD_HOST` | `ON` | 共用 Host；关闭后不构建 Fake、Host 测试和示例 |
| `MU_BUILD_TESTS` | `ON` | 离线确定性测试 |
| `MU_BUILD_EXAMPLE` | `ON` | 启用 Host 时构建 `mu-minimal` |
| `MU_ENABLE_SANITIZERS` | `OFF` | AddressSanitizer 与 UndefinedBehaviorSanitizer |
| `MU_BUILD_AUTH` | `OFF` | Linux Codex 认证、`mu auth` 和认证测试；需 libcurl／OpenSSL Crypto |
| `MU_BUILD_TOOLS` | `OFF` | Linux 本地工具及离线测试；只用已有 yyjson，不需要 libcurl／OpenSSL 或模型 |
| `MU_BUILD_TUI` | `OFF` | Linux 有界 VT 会话工作台；要求 Host，仅此选项引入 UI／POSIX threads；完整生产验收待补 |
| `MU_BUILD_MEMORY` | `OFF` | 独立会话／摘要离线模块及测试；要求 Host，使用已有 yyjson，不需要模型或网络库 |
| `MU_BUILD_STORE` | `OFF` | Linux 文本记录、管理 CLI 和交接；要求 Host、系统 SQLite ≥3.37（含 JSON 函数），自动构建会话模块，不自动下载依赖 |
| `MU_BUILD_CODEX` | `OFF` | 包含认证、Codex SSE、本地工具、`mu run`；要求 `MU_BUILD_HOST=ON` |
| `MU_BUILD_ANTHROPIC` | `OFF` | Anthropic Messages、同一 CLI／工具；要求 Host，不包含 Codex 认证 |
| `MU_BUILD_KIMI` | `OFF` | Moonshot 中国站 Chat Completions；要求 Host |
| `MU_BUILD_GLM` | `OFF` | 智谱通用 API Chat Completions，非 Coding Plan；要求 Host |
| `MU_BUILD_DEEPSEEK` | `OFF` | DeepSeek 官方 Chat Completions；要求 Host |
| `MU_BUILD_DOUBAO` | `OFF` | 火山方舟北京区 Chat Completions；要求 Host |
| `MU_BUILD_GEMINI` | `OFF` | Google Developer API 原生 generateContent，非 Vertex AI；要求 Host |

目前没有 `MU_BUILD_OPENAI` 或 `MU_BUILD_CLI` 选项。配置、构建和测试不会下载依赖或触发模型调用。

### 本地工具

```sh
cmake -S . -B build-tools -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_TOOLS=ON
cmake --build build-tools -j2
ctest --test-dir build-tools --output-on-failure
```

提供 `read_file / write_file / edit_file / run_process` 和可选的 `find_paths / search_text`，通过既有工具接口与同一个 Host 调度。文件语义用 C 实现，底层复用 Linux 文件接口；进程管理复用 POSIX/Linux，编译、测试、Git 与 shell 使用现成程序。

文本 `mu run --allow-read` 默认只声明读取。加 `--allow-search` 授权列举路径、扫描工作区文件内容并发送匹配片段及路径。需要只读审阅时只开这两项。`--allow-write` 添加写入和精确编辑，`--allow-exec` 添加进程。两个开关均**需要逐次终端确认**。每次显示完整参数并要求新输入 `yes`，非交互默认拒绝。进程超时可通过 `--command-timeout-ms` 指定（默认 120000，1..3600000 ms，须同时开启 `--allow-exec`）。

只读审阅示例会使用真实模型和额度。只在已授权的服务与工作区执行。扫描忽略隐藏项、链接和特殊文件，未读取忽略文件规则。结果含路径、行号、可精读的字节区间和完整性标记，见 [search_text](docs/tools.md#search_text)。

```sh
mu run --provider "$MU_PROVIDER" --model "$MU_MODEL" \
  --workspace /absolute/authorized-workspace --allow-read --allow-search \
  --requests 4 --steps 8 -- 'Locate the definition and callers of mu_host_run. Cite paths and lines. Report any gaps.'
```

修改结果区分目标未替换、已替换与结果不确定；不会因替换后的同步失败或未知结果自动重试。进程初始环境不继承 API key，双流输出和清理有界，但不是沙箱，也不限制任意子进程的内存、网络或文件访问。

用 `mu run --activity`（另需原任务参数）或在工作台完成后输入 `/activity`，按回合核对动作号、已替换路径、持久化和命令退出。CLI 显式开启后会在 stderr 显示变更路径，请妥善处理日志。审批提示和操作清单使用相同的请求号。命令可能间接改动其他文件，程序无法凭退出码判定是否执行了有关测试。见[操作清单](docs/tools.md#操作清单)。

完整参数、结果、容量、平台条件与使用入口见 [Linux 本地工具](docs/tools.md)。离线修复测试以 Fake 和 Codex＋假传输分别装配同一个 Host：先观察真实 C 测试失败，再修改、复测，最后用工作区外固定 oracle 独立核验；不把它当作真实模型编码成功。

### 工作区根规则

文本 CLI 的 `--allow-read` 和 TUI 默认开启的读取／发送权限都包括在任务开始时读取并发送工作区根 `AGENTS.md`，包括只读任务。只读一次，不发现父目录／嵌套规则，不展开文件引用，不自动加载其他源码或 `.env`。

- 上限 **16384 字节**，完整 NUL-free UTF-8；空文件有效，文件缺失正常继续。
- 链接、非普通文件、无权限、超限、非法文本或读取／清理失败均在推理前报错，不截断或静默忽略。
- 初始 user 输入统一封装 `task` 和 `workspace_rules`；来源为 `workspace-root/AGENTS.md`，缺失时为 `null`。原始任务保存在 `task` 字符串值中，规则不进入 system/developer。
- 规则不能扩大权限、替代逐次确认或授权读取密钥；日志仅记录存在性、来源和字节数。发送前请检查所选工作区规则中的敏感信息。

契约与并发／非沙箱边界见[设计第 9.3 节](docs/design.md#93-根工作区规则与初始上下文)。直接使用内核、Host 或工具构造器不会隐式加载规则。

### Codex 登录（M2 当前可用部分）

需要 Linux、libcurl ≥ 7.61 和 OpenSSL Crypto ≥ 1.1.1 的开发文件；yyjson 0.12.0 已固定纳入仓库，见[依赖记录](third_party/yyjson/README.md)。认证不依赖 Pi、Node、Python 或 Codex CLI，不读取其他应用的凭证。

```sh
cmake -S . -B build-auth -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_AUTH=ON
cmake --build build-auth -j2
ctest --test-dir build-auth --output-on-failure
./build-auth/mu --help
```

认证测试使用合成响应、临时私有文件、伪终端和本机回环 socket，不访问外网或真实账号。Linux 故障注入与离线传输替换需要支持 `--wrap` 的 GNU 兼容链接器，仅作用于测试程序。启用 TUI 和 `MU_BUILD_CODEX` 或 `MU_BUILD_AUTH` 后，可在工作台用 `/login` 选择并确认登录，无需先选模型或授予读取许可。浏览器链接放不下时扩大窗口再试，或选设备码。**完整回调 URL 只能在登录专用的不回显提示下输入，不能贴进任务编辑器。** 也可从终端显式登录：

```sh
./build-auth/mu auth login device
# Alternatively: ./build-auth/mu auth login browser
```

- **device**：在浏览器打开显示的网址，输入一次性验证码并确认。账号可能需要先启用 device code 登录；这不是自动申请 API Key，也不保证任意订阅都有模型权限。
- **browser**：打印授权链接，等待 `127.0.0.1:1455` 回调；也可粘贴完整回调 URL。手动输入同样严格验证 state，不接受裸 code；端口占用时明确提示手动粘贴，不切换认证方式。不自动启动外部浏览器进程。
- 只授权你刚在 mu 中发起的登录；不要把 token、完整回调 URL 或凭证文件贴进聊天。公开客户端标识与 Codex／Pi 一致，授权页可能显示 Codex；mu 不是独立注册、经官方认证的客户端。
- 凭证默认存放在 `$HOME/.mu/codex.json`。可通过 `MU_AUTH_DIR` 指定仓库外的绝对私有目录，父目录须已存在；拒绝符号链接、`.`／`..` 路径分量、过宽权限、非当前用户文件、多硬链接及 `.git` 工作区内的位置。不保护同一 UID 下的恶意程序。

```sh
./build-auth/mu auth status
./build-auth/mu auth refresh
./build-auth/mu auth logout
```

`status` 只检查本地缓存和有效期；`refresh` 只进行一次刷新并保存轮换结果；`logout` 只删除 mu 的本地凭证，不撤销服务端授权或影响其他客户端。认证期间持有独占文件锁，另一个进程会明确报告 busy。

保存使用 0600 临时文件、fsync 和原子替换；持久化未确认时报告失败，不伪装成旧文件未变。若进程被强制杀死留下 `.codex.tmp`，后续保存会拒绝覆盖：确认没有运行中的认证进程后，方可手动清理该私有文件并重新登录。刷新失败可能已改变远端状态，不自动重试或回滚。

| 认证边界 | 当前值／依据 |
| --- | --- |
| 登录总时限 | 15 分钟；对应参考 device 流程的窗口，browser 也使用同一有界等待 |
| 刷新／单次 HTTP | 最多 30 秒；连接最多 10 秒，并受剩余总时限约束；本地防永久阻塞上限，不是服务 SLA |
| 设备轮询 | 使用服务端 interval，最小 1 秒；slow_down 增加 5 秒，不重试 5xx／传输错误 |
| 单个回环连接 | 最多 5 秒接收请求行，且不延长登录总时限 |
| HTTP／缓存 JSON | 最多 64 KiB；这是本地资源界限，不是提供方最大响应承诺 |
| access／refresh 字段 | 各 16 KiB 缓冲（含 NUL）；超限失败，不截断 |
| JSON 内存 | 每个解析／写入池最多 852224 字节，不代表整个 TLS 进程内存上限 |

可另外启用 sanitizer 验证认证路径：

```sh
cmake -S . -B build-auth-sanitize -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_AUTH=ON -DMU_ENABLE_SANITIZERS=ON
cmake --build build-auth-sanitize -j2
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-auth-sanitize --output-on-failure
```

**登录成功不是 GPT 实际任务验证通过。** 仅启用 `MU_BUILD_AUTH` 的构建仍只有认证命令；任务运行需显式启用以下选项。

### Codex 只读任务（M2）

```sh
cmake -S . -B build-codex -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_CODEX=ON
cmake --build build-codex -j2
ctest --test-dir build-codex --output-on-failure
./build-codex/mu --help
```

运行文件工具需要 Linux `O_PATH` 与挂载的 `/proc/self/fd`；缺失时明确失败，不降级为存在类型检查竞态的路径重开。文件边界测试另用本机 inotify 检查拒绝 FIFO 不会产生 `IN_OPEN`。

构建和 CTest 目标不访问模型服务。`codex` 测试使用合成 SSE 和真实临时文件，通过同一个 `mu_host_run` 验证观察会改变后续回答；没有测试专用 Agent 循环。

下面的任务命令会实际向 Codex 服务发送任务、根 `AGENTS.md`（若存在）、工具 schema 和随后读取的文件内容。先确认模型权限、额度和工作区数据范围，再执行：

```sh
# Replace this path and model with explicitly authorized values.
./build-codex/mu run --model "$MU_MODEL" --workspace /absolute/test-workspace \
  --allow-read --requests 2 --steps 3 -- \
  'Use read_file to read sample.txt with offset 0 and length 4096, then answer from its contents.'
```

- `--model`、绝对 `--workspace`、`--allow-read` 和 `-- TASK` 必须显式提供。当前工作区路径须为非 `/` 的目录，不能包含空／点分量或尾随斜杠。`--allow-read` 授权该工作区内的普通文件范围读取及上述根规则加载，不授权写入、进程或越界访问。
- `--requests` **必填**，限制一次 CLI 主任务与摘要合计的模型调度许可；调度后发生的本地初始化／容量／取消失败也可能消耗许可，每次调度至多一次 HTTP。实际 HTTP 尝试另报，不重试、不退回额度。`--steps` 是主内核领取的模型／动作请求总数，默认 8；两者允许本机 `size_t` 可表示的正整数，不再任意限制为 128。提高次数不扩大事实存储容量，也不是费用上限；多次 CLI 的总额度由操作者另行控制。
- `read_file` 的参数为 `path`、`offset`、`length`，后两项以字节计，采用无符号 JSON 整数字面量，不接受小数／指数写法；offset 不超过 INT64_MAX。结果报告 `bytes`、`more`、`content`；拒绝绝对／点路径、符号链接、多硬链接、非普通文件、NUL 和非法 UTF-8 范围，不把部分读取冒充全文。UTF-8 范围若切断字符会明确失败，不偷偷扩大范围。
- 仅传输完整终止 SSE 响应产生的决策。非最终 commentary、空／纯 ASCII 空白答案、截断、重复 ID 或未知执行项不会触发工具／伪装成完成。
- 凭证只从 mu 私有存储加载。过期时先由用户显式运行 `mu auth refresh`；不自动刷新、重试、换模型或切换服务。不会把 token 传给工具。
- stdout 为最终回答或有界模型失败说明，转义 ASCII 控制字节但保留换行／TAB；stderr 日志为请求关联、HTTP 状态和结束元数据，不记录原生推理、完整观察或原始响应。启用写入／执行后，逐次确认会另外向交互终端显示动作参数；非交互拒绝不显示正文。退出码 0 只表示模型声明完成；内核取消终止为 130，参数语法错误为 2，服务／模型配置拒绝及拒绝／预算／运行失败为 1。

| 只读参考应用边界 | 当前值／依据 |
| --- | --- |
| 单请求网络时间 | 120 秒总时限、最多 10 秒连接时间；本地等待预算，不是计费硬上限 |
| HTTP 传输 | 独立 easy handle、固定 HTTPS 端点、HTTP/1.1、校验证书、不重定向；避免 HTTP/2 流错误内部重发绕过尝试计数 |
| SSE 总量 | 1 MiB，包含增量事件及终止结果；完整接收后解析，不提前动作 |
| 请求／私有历史／单事件 JSON | 各最多 256 KiB；超限失败，不裁剪历史 |
| 解析／构造内存 | 读取按有界输入计算 yyjson pool；每次 prepare 的 writer 固定 8 MiB，无隐式增长 |
| 单决策 | 最多 8 个动作；文本、名称、参数合计 64 KiB；原生 ID 最多 127 字节 |
| 工作区与文件路径 | 1023 字节；逐组件打开且不跟随符号链接 |
| 单次文件范围 | 最多 4096 字节；最多额外读 1 字节判断 more；观察容量 32 KiB，覆盖 JSON 最坏转义 |
| 公共历史 | 128 条记录、512 KiB 字节池；原始任务与根规则各最多 16 KiB，JSON 封套占用同一历史预算；不足时在模型／动作工作前预留失败 |
| JSON 对象 | 被解释的协议对象最多 64 个唯一键，以限制重复键检查成本；未知普通元数据不作为执行授权 |

上述为首个有界实现的本地限制，不承诺接受提供方所有合法规模。文件描述符边界不是对同一 UID、目录移动、恶意文件系统或任意程序的沙箱；文件 I/O 取消是 syscall 之间的协作检查，不是抢占阻塞文件系统。

可按相同入口验证优化和 sanitizer 构建：

```sh
cmake -S . -B build-codex-release -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON
cmake --build build-codex-release -j2
ctest --test-dir build-codex-release --output-on-failure
cmake -S . -B build-codex-sanitize -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_CODEX=ON -DMU_ENABLE_SANITIZERS=ON
cmake --build build-codex-sanitize -j2
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-codex-sanitize --output-on-failure
```

### 多提供方与 Anthropic

只构建 Anthropic，不拉入 Codex 认证：

```sh
cmake -S . -B build-anthropic -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_ANTHROPIC=ON
cmake --build build-anthropic -j2
ctest --test-dir build-anthropic --output-on-failure
./build-anthropic/mu --help
```

同时构建两种真实协议实现并运行共同契约测试：

```sh
cmake -S . -B build-providers -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON
cmake --build build-providers -j2
ctest --test-dir build-providers --output-on-failure
cmake -S . -B build-providers-release -DCMAKE_BUILD_TYPE=Release \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON
cmake --build build-providers-release -j2
ctest --test-dir build-providers-release --output-on-failure
cmake -S . -B build-providers-sanitize -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON -DMU_ENABLE_SANITIZERS=ON
cmake --build build-providers-sanitize -j2
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-providers-sanitize --output-on-failure
```

`--provider codex|anthropic|kimi|glm|deepseek|doubao|gemini` 只在任务开始时选择服务；省略时仍选择 Codex，未编译的服务明确失败，没有自动替换。所有实现都使用同一 `mu_model_adapter_t`、Host 和工具契约；`mu run` 默认只读行为不变，新写入／执行须另行逐次确认。

Anthropic 采用固定 Messages 端点、API 版本 `2026-10-21` 和非流式完整 JSON。真实调用前，操作者须独立确认 Developer API key、模型、额度和数据范围，将 key 通过受控环境提供为 `MU_ANTHROPIC_API_KEY`；组织级 key 如需工作区，另设 `MU_ANTHROPIC_WORKSPACE_ID`。不接收命令行 key、不读取其他客户端缓存、不做 Anthropic OAuth。不要把 key 放入聊天、仓库、日志或 shell 历史；环境变量也不隔离同 UID 的进程。

以下命令会实际发送数据，**不是离线测试，本轮未执行**：

```sh
# Supply the API key through a controlled environment before running this.
./build-anthropic/mu run --provider anthropic --model "$MU_MODEL" \
  --workspace /absolute/test-workspace --allow-read \
  --requests 2 --steps 3 --max-tokens 4096 -- \
  'Use read_file to read sample.txt with offset 0 and length 4096, then answer from its contents.'
```

`--max-tokens` 默认 4096，CLI 允许 1..65536；Anthropic／四家 Chat 服务发送 `max_tokens`，Gemini 发送 `generationConfig.maxOutputTokens`；Codex 拒绝该选项，不静默忽略。它不统一模型计量，也不保证服务接受该值：部分模型将思考计入该额度，部分豆包型号仅限制回答，不能作为总费用硬上限。各协议共享请求／历史、输出、时间和 Host 的本地容量政策；非流式模型的 1 MiB 限制完整 JSON，Codex 限制完整 SSE。

当前已验证同一文件反馈、原生历史／签名回传、schema 保留、提交／丢弃、关联、拒绝、截断、容量与取消。HTTPS 测试在 libcurl 边界拦截；CLI 二进制测试运行本地拒绝路径，另用 Fake 装配验证真实 `mu_run_command` 的上下文与授权，不链接 HTTP 库。没有实际连接 Anthropic，也未追加 Codex 请求。具体支持范围、扩展调用方式及尚未实现项见 [模型提供方扩展](docs/providers.md)。

### Kimi、GLM、DeepSeek、豆包、Gemini

使用与认证组件相同的系统依赖，默认构建不受影响。五家均可独立启用；例如仅 Gemini：

```sh
cmake -S . -B build-gemini -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_GEMINI=ON
cmake --build build-gemini -j2
ctest --test-dir build-gemini --output-on-failure
```

全量构建及离线验证入口：

```sh
providers='-DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON'
cmake -S . -B build-all-providers -DCMAKE_BUILD_TYPE=Debug $providers
cmake --build build-all-providers -j2
ctest --test-dir build-all-providers --output-on-failure
cmake -S . -B build-all-providers-release -DCMAKE_BUILD_TYPE=Release $providers
cmake --build build-all-providers-release -j2
ctest --test-dir build-all-providers-release --output-on-failure
cmake -S . -B build-all-providers-sanitize -DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON $providers
cmake --build build-all-providers-sanitize -j2
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-all-providers-sanitize --output-on-failure
```

Memory 之前的基线：全量 GCC Debug／Release／sanitizer 及 Clang Debug 各 **16/16**；五家单独构建各 **13/13**。工具含 Host 为 **9/9**，关闭 Host 为 **6/6**。MEM-1 新增 `host_boundary` 测试后的实际矩阵另记于 [Memory 计划](docs/memory-plan.md)，不沿用旧计数作为新修改证据。故障注入测试使用 GNU 兼容链接器及本机 glibc 符号（如大文件 ABI 的 `fcntl64`）；尚未验证其他 libc。完整矩阵和证据分层见计划第 18 节。测试使用合成协议／key 和真实临时文件，不访问模型网络。Chat 四家共用一份协议实现；Gemini 单独处理原生 contents/parts 和签名，但仍走同一 Host／文件工具。

| `--provider` | 只读取该 API key 环境变量 |
| --- | --- |
| `kimi` | `MU_KIMI_API_KEY` |
| `glm` | `MU_GLM_API_KEY` |
| `deepseek` | `MU_DEEPSEEK_API_KEY` |
| `doubao` | `MU_DOUBAO_API_KEY` |
| `gemini` | `MU_GEMINI_API_KEY` |

key 由操作者通过受控环境提供，不放在命令行、聊天、仓库或日志；环境变量不隔离同 UID 进程。这里的 key 对应具体开发者服务，不是网页会员或其他产品的订阅凭证。端点固定，不接受任意 base URL；详细服务／区域和协议边界见 [提供方文档](docs/providers.md)。

下面是**会发送真实请求的命令模板**。执行前须另行确认服务、模型、账号、工作区数据范围和请求预算；不能把模板当成各服务均已实测成功：

```sh
# Set MU_PROVIDER and MU_MODEL explicitly; inject only the selected service key.
./build-all-providers/mu run --provider "$MU_PROVIDER" --model "$MU_MODEL" \
  --workspace /absolute/test-workspace --allow-read \
  --requests 2 --steps 3 --max-tokens 4096 -- \
  'Use read_file to read sample.txt with offset 0 and length 4096, then answer from its contents.'
```

模型无隐藏默认值。豆包填写已开通的模型或接入点 ID；Gemini 填裸模型 ID，不带 `models/`、URL、查询或斜杠。未指定原生选项时，思考模式由所选服务／型号决定，返回的 reasoning／encrypted content／thought signatures 仅在适配器私有历史回传，不显示为答案。超限、截断、未知执行内容或缺失关联明确失败，不自动续写／重试。历史 Codex 四次额度已用完，不能复用于新服务实验。

`mu run` 可用 `--reasoning-effort LEVEL` 指定原生思考档位。Codex 目录内型号支持 `low|medium|high|xhigh|max`（`gpt-5.5` 不支持 `max`），DeepSeek 支持 `none|low|high|max`。其他服务和不支持的组合明确拒绝；省略时不发送该字段。

DeepSeek V4.1 Flash 当前官方 ID 为 `deepseek-flash`，例如在上述真实命令中使用 `--provider deepseek --model deepseek-flash --reasoning-effort max`。`max` 是推理强度，不是 `--max-tokens`；本地默认输出上限仍为 4096，达到限制而截断会失败，不自动放宽重试。实际验证范围记录于[实现计划](docs/implementation-plan.md)第 16 节。

### 公共契约注释检查

文档生成可选，不是 CMake 构建、测试或运行依赖。安装 Doxygen 后，在仓库根目录单独运行（本轮使用 1.9.1）：

```sh
doxygen docs/Doxyfile
```

配置扫描 `include/` 及认证、模型、文件工具和装配模块的契约头文件，检查未文档化对象、解析错误和参数文档，警告使命令失败；HTML／XML 输出到已忽略的 `build-docs/`。这能发现绑定／语法问题，但零警告不证明契约完整或符合实现。

注释验收还须从调用者视角逐项核对前置条件、输入输出、失败是否改状态、所有权／有效期、并发和副作用，并对照实现及测试。当前复核范围与证据见[实现计划](docs/implementation-plan.md)第 10–17 节，不能用编译或 CTest 通过替代它。

## 接口与调用方式

适配器已按职责归类：各服务位于 `adapters/models/<服务>/`，四家 Chat 的共同协议位于 `adapters/models/protocols/chat_completions/`，通用本地工具位于 `adapters/tools/`，实际共享机制位于 `adapters/shared/`。具体归属和后续扩展规则见[设计文档第 11 节](docs/design.md#11-目录结构与扩展归属)。

目录迁移未改变既有目标、CLI 含义和函数签名；后续扩展新增可选提供方目标／选项及 DeepSeek 原生推理强度配置。直接引用适配层头文件的调用方，使用 `adapters/` 作为搜索根，并更新为 `#include "models/codex/codex.h"`、`#include "models/anthropic/anthropic.h"`、`#include "tools/read_file.h"` 等限定路径；不提供旧路径转发头。该目录迁移保持当时的共同契约不变。后续 MEM-1 增加保留实例接口；当前任务内 Memory 切片进一步将 adapter 的 `prepare` 参数改为 `const mu_model_input_t *`，调用者须显式提供投影（旧 Identity 调用可初始化 `.context = &context`，其余字段为零）。内核与 `mu_host_run` 签名不变，当前不承诺稳定 ABI。

- [`include/mu.h`](include/mu.h)：独立内核，不分配堆、不执行 I/O、不调用适配器。调用者提供字节 arena；无需额外对齐，大小通过 `mu_storage_size` 查询。
- [`include/mu_adapter.h`](include/mu_adapter.h)：同步模型／工具契约。模型私有状态通过不透明句柄管理，提供方协议不进入 Host。
- [`include/mu_host.h`](include/mu_host.h)：应用提供 kernel arena、记录数组和字节池，装配适配器与授权策略，然后调用 `mu_host_run`。完整示例见 [`examples/minimal.c`](examples/minimal.c)。跨回合保留原生实例使用 `mu_host_session_*`；单任务内按模型边界选择上下文使用 [`mu_session_run`](include/mu_session.h)。两者共用 Host，不可把单任务日志直接挂到多轮会话。

配置没有隐藏默认预算。`max_steps` 是领取的模型／动作请求次数，`max_actions` 是单批动作数，`action_bytes` 是该批名称与参数的总字节数。Host 的记录容量以条目计、数据池以字节计；适配器声明每次输出的上界，Host 在外部执行前预留。示例的 3 步、1 个动作以及固定数组容量只服务于该离线 fixture，不是生产推荐值。

### 任务内 Memory：使用与边界

默认 `--memory keep` 沿用完整历史。`--memory window` 保留原任务及最近完整交互组，可能丢失旧证据；`--memory summary` 先用独立、无工具、单决策的 Host 从原始记录生成摘要，再整体重建模型输入。四种协议均把派生记忆作为 USER 级历史数据，不回放旧原生工具调用／签名，不承诺原生推理连续性。

`--memory adaptive` 在换代时保留最近至少一组原始交互，把更早的公开记录（含提案、观察状态和全文）按顺序编码为带来源的 `mu_progress` 文本。编码结果 **不超过 8192 字节** 时不调辅助模型；超过才用同一服务和型号生成有损摘要。选择此模式即明确允许这类辅助请求，仍从 `--requests` 扣除。编码、读回或摘要失败都停止，不丢弃证据继续。重编码可能增加输入字节，并不保证节约 token 或阻止模型重复读取。

**如何选择**：历史能放下时优先 `keep`。希望尽量保留原文、必要时才用模型摘要，可显式选 `adaptive`。需要跨多轮合并旧证据时，可在允许辅助调用的情况下使用 `summary`，核对关键结论及来源。只有最近几组足以继续任务时才选 `window`。持久化不会自动把归档内容放回模型视图。两组真实 DeepSeek 库存核对中，`keep` 和 `summary` 都答对所有日期；`window` 仅保留最近一组时两次都重复读取，耗尽请求额度。发现类似情况，先检查记录，不要仅增加额度。另一次真实验收中，`adaptive` 完成同两组原始报告及其加长版，均无重复读取；原始版不调辅助模型，加长版各调一次。样本有限，不代表其他任务或模型。

非 keep 模式必须显式给出 `--memory-trigger-groups` 和 `--memory-keep-groups`，满足 `trigger > keep >= 0`，其中 `adaptive` 要求 `keep >= 1`；当前投影的完整组数 **超过** trigger 才重建。一次决策及其全部动作／观察为一组，错误和拒绝也属于该组，不按任意记录数截断。下面只是命令模板，不是本轮真实调用授权：

```sh
mu run --provider "${PROVIDER:?}" --model "${MODEL:?}" \
  --workspace "${WORKSPACE:?}" --allow-read \
  --requests "${MODEL_REQUEST_LIMIT:?}" --steps "${MODEL_STEP_LIMIT:?}" \
  --memory adaptive --memory-trigger-groups "${MEMORY_TRIGGER_GROUPS:?}" \
  --memory-keep-groups "${MEMORY_KEEP_GROUPS:?}" -- 'Answer using the authorized workspace evidence.'
```

摘要使用显式选定的同一服务／模型、独立模型状态和摘要 instructions；这会再次发送当前任务及已获准的历史证据。它不授予写入／执行／永久保存／跨任务召回权限。模型输出必须满足来源修订、覆盖范围和引用格式；格式正确不证明摘要准确。失败停止，不暗换策略、修复 JSON、放宽容量或重试。

CLI 应用资源配置：热历史仍为 128 条记录／524288 字节；进度或摘要候选最多 8192 字节（含来源 JSON，不含外层请求转义），辅助 USER 输入最多 131072 字节，临时 JSON 写入池最多 8 MiB。它们是明确的本地容量边界，不是模型尝试次数、token 或进程总 RAM 上限。库调用者通过 `mu_session_config_t` 设置相应容量与总调度额度；模型／工具私有内存另计。未启用 `--store` 时压缩不回收事实存储；任何模式下满额均明确失败。

诊断中 `main_dispatches`／`summary_dispatches` 是保守许可计数，`model_http_attempts` 是主辅实际 HTTP 合计，主辅 HTTP 状态分开报告。`memory_error` 为 `none|resource|policy|budget|summary|archive`；`none` 仍须检查主任务是否 COMPLETE，更不能代替外部目标核验。清理失败交还 owner；CLI 只做既有的最后一次显式 close，不恢复任务。

仅构建离线会话测试，不链接网络传输：

```sh
cmake -S . -B build-memory -DMU_BUILD_MEMORY=ON
cmake --build build-memory
ctest --test-dir build-memory --output-on-failure
```

默认构建仍无第三方依赖；可选会话模块使用仓库已有 yyjson，不下载新依赖。正式模型构建自动包含会话模块。`mu_memory_policy()` 提供无分配的选择；`mu_summary_policy()` 加入有界 JSON `finish` 验证；`mu_session_run()` 只编排 Host 边界，不复制模型／动作执行循环。显式跨任务知识使用可选 Store。离线资源测量、三策略真实对照及 Adaptive 离线与真实结果见 [Memory 计划](docs/memory-plan.md) 第 12～15 节。

### 可选文本记录与交接

记录、摘要、工具参数和观察正文都是 UTF-8 文本。SQLite 只负责本地事务与按编号访问，不需要向量服务。`export` 输出可逐行阅读和解析的 **JSONL**。数据库本身不是可直接编辑的文本文件。

```sh
cmake -S . -B build-store -DMU_BUILD_STORE=ON
cmake --build build-store
ctest --test-dir build-store --output-on-failure
```

独立构建提供 `build-store/mu memory`，无需模型、密钥、curl 或 OpenSSL。要在 `mu run` 中保存记录，在原模型构建上另加 `-DMU_BUILD_STORE=ON`。以下命令是模板，不是模型调用授权：

```sh
umask 077
mkdir -m 700 "${STORE:?}"
mu run --provider "${PROVIDER:?}" --model "${MODEL:?}" --workspace "${WORKSPACE:?}" \
  --allow-read --requests "${REQUESTS:?}" --store "$STORE" \
  --memory window --memory-trigger-groups "${TRIGGER:?}" --memory-keep-groups "${KEEP:?}" -- '检查当前任务的进展'
mu memory inspect "$STORE"
mu memory export "$STORE" > "${PRIVATE_EXPORT:?}"
mu memory artifact "$STORE" "${RUN:?}" "${OBSERVATION_RECORD:?}"
mu run --provider "$PROVIDER" --model "$MODEL" --workspace "$WORKSPACE" \
  --allow-read --requests "${NEW_REQUESTS:?}" --store "$STORE" --handoff "${LATEST_RUN:?}" -- '核对当前状态，再继续未完成部分'
```

- `STORE` 是预先创建、当前用户独占的 0700 规范绝对目录，不能位于 Git 检出树中或和工作区互相包含。一个目录对应一条任务链，只支持可信本地文件系统。首次执行创建 0600 的 `memory.sqlite3`。`--allow-read` **不**授权保存；`--store` 明确允许本次主辅任务、工作区规则、公开模型输出和实际采集的工具内容明文落盘。不要把密钥或其他不准保存的材料作为任务或工具数据。导出到新的私有文件，检查退出码，异常时丢弃部分输出。
- 继续已有任务链必须用 `--handoff` 显式选择最新 run。它授权将原目标、上一任务目标、最后一批动作相关证据、终态、已激活的摘要或进度文本（可能包含更早的完整工具输出）及未解决尝试等选定材料发送给本次指定的模型。最多 98304 字节历史条目（含分隔开销），超限拒绝，不静默截断。会启动**新的** Host、预算和规则快照；不继承批准，不自动重放，不是原进程恢复。失败时先重新 `inspect`，不要假定 run 没创建或工具没执行。
- 如果 `mu run --store` 的测试命令非零退出，日志会把它当作待核对的潜在副作用。现在 CLI 会列出原 `run`、动作 `request`、`state` 和本轮受阻的 `blocked_request`（若有）。`no_observation` 表示没有已记录结果，`unpublished` 表示结果尚未确认提交，`published_error` 表示已发布失败。仍可使用只读工具核对。先执行 `mu memory inspect "$STORE"`，检查实际文件和命令影响。仅核实后，按原始编号执行 `mu memory review "$STORE" "$RUN" "$REQUEST" --reconciled`。该命令只解除这一条阻断，不能撤销影响。后续任务仍要重新批准修改和执行。
- `inspect` 只输出元数据。`finish:null` 表示未确认终态；`observed` 表示有关联输出；`published:0` 表示未确认提交，不是可重放请求。`artifact` 的两个编号是 run 和主历史观察下标，不是请求 ID；只返回当时采集的文本，保留工具本来的截断标记。`export` 包括未提交证据，`stream=0` 是主任务，正数是独立辅助任务。
- `unresolved:1` 表示可能有副作用但没有已提交的成功观察。即使有失败输出，也保守冻结后续写入和命令，仍允许授权的只读核对。人工核实后才可执行 `mu memory review DIR RUN REQUEST --reconciled`；这只记录已核对，不代表旧动作成功，不授权或重试动作。`mu memory delete DIR LATEST_RUN --confirm` 逻辑删除**整条任务链**（包括工件、摘要及未解决记录），不清除导出、备份或远端数据，不等于物理擦除。
- 只有 `window`／`summary`／`adaptive` 成功换代后才回收已持久化的旧组，诊断标记 `archived_records`，详细历史用 `export`。`keep` 不回收。摘要仍从原始记录重建，长到超过摘要输入上限时会停止。数据库主文件最多 16 MiB；回滚日志、文件系统空间、SQLite 内存和外部导出另计。权限和锁不是同 UID 沙箱。

### 跨任务文本知识

`MU_BUILD_STORE=ON` 提供下列命令。**交接**接续一条执行链，**知识**只把用户明确选择的一个条目交给另一个新任务。两者都不会自动保存模型的猜测。

先准备符合上述权限的绝对路径 `STORE` 和 `WORKSPACE`。`enable` 是一次性显式升级：创建空账本或将版本 1 升到版本 2，绑定当前 UID 和该工作区。旧版程序不能打开版本 2，已有记录升级前请先按保留策略备份。仅执行 `keys`、`find` 或 `run` 不会升级数据库。

```sh
mu memory enable "$STORE" "$WORKSPACE"
mu memory keys "$STORE" "$WORKSPACE"
mu memory remember "$STORE" "$WORKSPACE" format pref-v1 0 0 -- '报告先列出失败项，再列出通过项。'
mu memory find "$STORE" "$WORKSPACE" pref-v1 '失败项'
```

`remember DIR WORKSPACE KEY VERSION EXPECTED UNTIL -- TEXT` 新建或替换一个键。`VERSION` 是调用者提供的适用版本，例如偏好版本或已核实的源码修订，不会自动读取 Git。`EXPECTED` 来自 `keys` **第一行**的集合修订，空集合初始为 0；不是条目自身的修订。`UNTIL` 是不含该秒的 Unix 到期时间，0 表示不按时间到期。发生冲突后重新检查，不自动覆盖。若依据工具观察，改用 `--observation RUN RECORD` 代替 `-- TEXT`，只接受已提交、成功的主任务观察。

以下 `run` 只是调用模板，需另外授权真实服务、模型、数据和请求预算：

```sh
mu run --provider "${PROVIDER:?}" --model "${MODEL:?}" --workspace "$WORKSPACE" \
  --allow-read --requests "${REQUESTS:?}" --recall "$STORE" format pref-v1 -- '按获准的偏好整理检查结果。'
mu memory keys "$STORE" "$WORKSPACE"
mu memory forget "$STORE" "$WORKSPACE" format "${EXPECTED:?}" --confirm
```

- `keys` 含过期条目的元数据，不含正文。`find` 在当前有效且版本精确匹配的键和正文中做区分大小写的字面子串匹配，按键排序，输出 JSONL；空结果与读取失败不同。每个集合最多 64 个键，键、版本和查询各 1–128 个 UTF-8 字节，正文 1–8192 字节，不截断。命令行文本可能被进程列表或 shell 历史记录，**不要输入秘密**。
- `--recall DIR KEY VERSION` 只给本次只读任务注入一个精确匹配。缺失、过期、版本不符、工作区不符或锁冲突时不发推理。材料始终是 `verified:false` 的 USER 级数据，不是当前验证或执行许可。不可与 `--store`、`--handoff`、`--allow-write`、`--allow-exec` 组合。若另选摘要策略，获准的任务材料也会进入同一服务的辅助请求。
- 召回使用期间持锁，管理操作遇锁会失败而非等待。`forget` 删除指定知识，但不删原执行记录；`memory delete` 删除任务链时同时撤销引用其观察的条目，保留独立用户笔记。两种删除均推进集合修订，旧写入不会复活数据。`export` 导出的是执行账本，不含独立知识。逻辑删除不撤回已发送、已导出或备份的材料。

### 离线策略对照与资源测量

不在本机下载任务或镜像时，可用[云端验收与评测](benchmarks/README.md)。Linux 回归、固定决策器、Harbor 接线和评分器检查用于离线验证。真实模型结果见 [Terminal-Bench 2.0 同模型对照](benchmarks/README.md#4-真实同模型实验)，共 10 题、三种装配、每题三次，附[逐次成绩与用量](benchmarks/live/trials.csv)。[单变量实验](benchmarks/live/experiments.md)单独列出每轮对照、成本、停因和未完成位置。运行 `bash benchmarks/live/verify.sh` 可以离线重建并核对成绩表和中断清单。

Linux 下可用固定输入比较四种策略和两种存储装配。无需密钥、模型服务或额外下载：

```sh
cmake -S . -B build-eval -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_STORE=ON -DMU_BUILD_TOOLS=ON
cmake --build build-eval
ctest --test-dir build-eval -R '^(tool_loop|eval_.*)$' --output-on-failure
for policy in keep window summary adaptive; do
  for storage in volatile sqlite; do
    ./build-eval/test_memory_eval "$policy" "$storage"
  done
done
```

`tool_loop` 对实际 C 文件执行编译、修复和独立复验；`test_memory_eval` 用确定性决策器处理乱序库存与更正，逐题输出 JSONL。`answered` 不等于可回答题数：只保留最近一组可能让本可回答的问题缺少证据，拒答也算漏答。测试分别核对答案和来源下标。`peak_view_records` 只计主视图的记录槽，不含 `derived_summary` 中的进度文本或摘要，不能代表模型输入总量。`session_us` 含可选建库、持久发布及关闭，`reopen_us` 为重开并核对一条工件的耗时（易失模式为 0）；`process_maxrss_kib` 是进程累计峰值，`db_bytes` 是关闭后的主库长度。结果不是线上模型质量、token 或网络延迟。

### Host 模型边界（MEM-1）

普通嵌入继续使用 `mu_host_run`。需要外层协调时，调用者另提供 `mu_host_state_size()` 字节的控制存储（无需额外对齐），使用：

```text
mu_host_start -> mu_host_advance -> MODEL_BOUNDARY
             -> external coordination outside callbacks
             -> mu_host_advance -> ... -> STOPPED
```

`MODEL_BOUNDARY` 表示上一动作批已闭合、下一模型请求已领取但尚未 prepare；再次 advance 是继续该请求，**不是查询操作**。返回的 context 默认是只读完整历史，启用 `journal.read` 后则是 USER 和热后缀，遗漏的 `1..archived_records` 可从 journal 读取。`mu_host_config_t` 新增末尾 `journal` 指针，旧调用者请零初始化或显式设为 NULL。不得直接裁剪数组、修改内核或注入摘要；当前可通过 `mu_host_set_context` 提交绑定此边界的完整组选择。边界之间的独立任务可以使用同一 Host 实现，但须独立存储与模型状态；辅助完成不推进主任务。

设置共享取消标志后 advance 走正常取消。无法继续的外层调用 `mu_host_abort`，得到明确的 Host 放弃结果，不伪造内核取消／完成。必须驱动到 STOPPED 或 abort，处理交还的清理 owner 后再释放资源；终态再次驱动会拒绝且不重复 close。控制存储不能复制、移动或持久化，暂停不等于崩溃恢复。

契约见 [`mu_host.h`](include/mu_host.h)，调用／错误／清理示例见 [`test_host_boundary.c`](tests/test_host_boundary.c)。运行默认 CTest 即包含新测试；也可单独验证：

```sh
ctest --test-dir build --output-on-failure -R '^host(_boundary)?$'
```

### 必须注意

- `MU_OK` 只代表调用被接受或返回了宿主运行结果；应继续检查 `mu_host_result_t.kind`、`error`、`has_finish` 和 `finish`。协议完成不证明用户目标实现。
- 授权回调为空或拒绝时不执行工具；未知工具或参数校验失败也不执行。微内核不是沙箱。
- 终止原因在生成 `FINISH` 时确定，领取通知不改变结果。取消不撤销已经发生的副作用。
- 宿主失败停止调度，不伪造内核结束、不自动重试。`context` 是已提交记录，`pending` 只是未提交诊断；两者都借用调用者存储，不可据此恢复执行。
- 适配器返回超限／无效观察时，`observation_missing` 明确标记无法保存完整观察；请求和执行事实仍保留。
- 清理失败会交还 `unclosed_model`／`unclosed_tool`；调用者须通过原适配器的 `close` 显式处理，并保持其依赖的配置／资源有效。已经领取 `FINISH` 也不能掩盖清理失败。
- 同一实例串行调用。取消查询须保持请求标志，适配器须协作检查；内核／Host 不安装信号处理器，也不提供抢占式中断或异步后台操作。Linux CLI 负责把 SIGINT／SIGTERM 转成该取消标志。

## 当前证据与边界

内核与 Host 测试覆盖直接完成、拒绝、多动作／多批次、工具与模型失败、授权、关联错配／重复／迟到、不可改写的终止结果、取消、步数／容量、存储分阶段检查、偏移 arena、输入复制、多实例、预留／提交违约及清理失败所有权。本轮另补充 `open` 返回成功但句柄为 NULL 的拒绝，以及同一请求内重复取消查询不导致重复执行的测试。

公共头文件另行通过 Doxygen 解析／绑定检查和逐操作契约复核；这与运行测试是不同的证据。此前运行测试通过时，注释验收尚未完成，不能追溯宣称当时已完整验收。

认证新增严格 JSON、PKCE/state、设备轮询、刷新、文件权限／原子替换、锁、同步失败、终端回显与恢复失败、满输出管道、手动回调及回环 HTTP 测试；它们与真实服务端授权是不同证据。真实授权进展见[实现计划](docs/implementation-plan.md)。

经用户授权，已用请求模型 ID `gpt-6-astra` 完成两轮独立临时文件的真实闭环：每轮 2 次模型请求、1 次文件读取；数字加一结果及随机校验串均与工作区外的独立 oracle 完全匹配。合计记录 4 次应用层 HTTP 尝试，未发送仓库数据。第一轮使用 libcurl 默认版本协商，第二轮已固定 HTTP/1.1；未记录第一轮底层是否发生内部流重发，不把应用计数泛化为抓包证明。随后补充的 FIFO 无副作用拒绝等边界修复通过离线回归；请求额度已用完，最终加固版本未再次调用真实模型。详见[实现计划的 M2 记录](docs/implementation-plan.md)。

DeepSeek 的 `deepseek-flash`＋`reasoning_effort:max` 在更新 key 并另获授权后，已通过一次真实文件闭环：2 次模型请求、1 次文件读取，530011→530012，随机 seal 与工具目录外的独立 oracle 精确匹配（仅忽略终止换行），CLI 退出 0。经同一个 Host 和生产适配器执行，没有新建 Agent 循环或发送仓库内容。此前 3 次任务 POST 均在 401 后停止；另有两次独立认证 GET（401→200）。截至该只读实验，DeepSeek 累计 5 次任务 POST 与 2 次认证 GET，未自动重试。原始响应／私有推理／key 未保存；成功只覆盖本次模型参数与临时任务，不证明其他型号、模式、长期配额或编码能力，详见计划第 16.8 节。

四工具的历史实现证据见计划第 17 节；根规则、Fake／Codex＋假传输共同修复闭环、实际 CLI 装配和 GCC／Clang 回归见第 18 节。根规则缺失、容量／编码／权限／取消／关闭错误和来源 framing 均有离线测试；JSON 任务不能伪装成应用规则封套，规则中的预先批准不能绕过 Host／CLI 授权。

2026-12-11，经新授权，DeepSeek `deepseek-flash`＋max、每次 `max_tokens=4096` 完成仓库外小型 C 项目修复：**6 次请求、8 次工具观察、4 次逐次确认**。实际 `make test` 从失败 5/8 到通过 8/8；仅修复源文件一行并创建报告，头文件、测试、构建脚本和根规则均未变。Agent 停止后，外部固定 oracle 由 GCC、Clang、ASan/UBSan 分别独立编译执行，各通过 **1007 个案例**。另一次 HTTPS 连接建立后的终端 Ctrl-C 验收仅用 1 次请求，CLI 退出 130，无工具动作和工作区修改。详见计划第 19 节。

本轮 **7/7 次额度已用完**；DeepSeek 历史累计为 12 次任务 POST 尝试及 2 次认证 GET。M3 参考 CLI 与 M4 当前 Linux 验收已完成，但不表示发布、提交或跨平台／全服务认证。模型报告中的“未访问网络／未触及工作区外”不作为隔离证据：模型通信、编译器系统访问确实存在，Ctrl-C 也不证明服务端计算或计费被撤销。真实 Codex 编码、browser 登录／刷新、其他体系结构／libc、其他服务账号和真实网络故障仍未验证；后续真实请求须重新授权。

架构与后续验收见 [设计文档](docs/design.md)、[实现计划](docs/implementation-plan.md)、[模型提供方扩展](docs/providers.md)、[OpenAI 参考应用](docs/openai-agent.md)。工具范围与取舍见[工具设计调研](docs/tool-design-research.md)和[优化计划](docs/optimization-plan.md)，分阶段结果、评审和回退见[实施记录](docs/implementation-plan.md#39-harness-优化实施与回顾)。
