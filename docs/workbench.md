# 终端工作台

第一次使用可以先运行[离线演示](#离线演示)。要使用真实模型，请先[构建并安装](#构建并安装)，再[选择模型和登录](#日常入口)。完整交互设计见[工作台设计](tui.md)。

启用 `MU_BUILD_TUI` 后，运行 `mu` 在当前目录打开界面，缺少配置时进入引导；正常完成后可直接追问，保留公共历史和同一原生模型实例，`/new` 回收当前实例并开始空会话。CLI 与 TUI 复用同一个 Host 执行函数，不另写 Agent 循环。支持中文／多行编辑、安全粘贴、滚动、逐请求授权、取消、命令 Tab 补全及界面内限额设置。

## 运行环境

支持 Linux 和实验性的 macOS。需要 POSIX threads、UTF-8 locale 和同一前台输入／输出 TTY。构建需要带简化读写接口的 libpng 1.6 和 zlib 开发文件（Debian／Ubuntu 可安装 `libpng-dev`），测试另需 Python 3。私有 VT 后端接受 `xterm-kitty`、`xterm`、`screen`、`tmux` 以及后三者的 `-256color` TERM，拒绝其他声明。不再依赖 ncurses／pkg-config，也不自动安装或降级。视口上限 256 行、512 列且不超过 32768 cells；超过明确失败。TERM 声明的 PTY 测试不等于实际终端／复用器的人工体验验收。

## 单次受限任务

用 [`mu tui --runtime restricted`](restricted.md) 提供部署、清单和授权。编辑一次任务后按 Enter 进入审阅，按 Esc 取消。此模式关闭时回收独立资源，不把工作区或租约带入其他会话。

## 离线演示

```sh
cmake -S . -B build-tui-offline -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_TUI=ON
cmake --build build-tui-offline -j4
ctest --test-dir build-tui-offline --output-on-failure
workspace=$(mktemp -d)
printf '7\n' > "$workspace/value.txt"
./build-tui-offline/mu --demo -C "$workspace"
```

此构建不需要模型、认证、curl 或 OpenSSL。`--demo` 必须是第一个 TUI 选项；可输入 `read value.txt`、`write note.txt hello`、`wait`，通过真实本地工具运行，最终显示实际观察。这是 Fake 决策器的测试语法，不是生产模型的自然语言要求。写入只创建文件，`wait` 是受管理的 `sleep 30`；两者默认都需逐次批准。demo 不产生模型 token，不显示用量。demo 也通过同一会话路径，每条命令读取本回合的实际观察。

## 构建并安装

以下示例将启用 Codex 的工作台安装到 `$HOME/.local`。请先安装 libcurl 和 OpenSSL 开发文件。其他服务见[命令行与模型配置](cli.md)。

```sh
cmake -S . -B build-tui -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON
cmake --build build-tui -j4
ctest --test-dir build-tui --output-on-failure
cmake --install build-tui --prefix "$HOME/.local"
export PATH="$HOME/.local/bin:$PATH"
```

### 日常入口

安装后，在可信项目目录中启动工作台。

```sh
cd /path/to/project
mu
```

不安装也可从任意项目目录执行构建出的 `mu` 的绝对路径。第一次进入后：

1. 输入 `/model` 并回车。←/→ 切换已编译的提供方，↑/↓ 选择型号，Enter 确认。支持调节思考强度的型号会接着显示档位，选好后再按 Enter。`▸` 表示光标，`*` 表示当前生效项，Esc 放弃整次选择。候选是本地建议，不代表账号权限；未列出的型号用 **Custom ID...** 或 `/model PROVIDER MODEL`。
2. Codex 用户输入 `/login`，用 ↑/↓ 选择 **Device code**（适合 SSH／远程环境）或 **Browser**（手动打开显示的链接），再按 Enter 登录。Esc 关闭选择器，登录中 Ctrl-C 取消；结束后自动返回工作台，无需重启。成功会替换 mu 自己的 Codex 凭证；已有会话先 `/new`。不自动刷新，也不读取其他客户端凭证。其他服务的 `/login` 显示各自的环境变量指引。
3. 直接输入任务并回车，成功完成后可继续追问。TUI 默认开启读取、发送、写入和执行。提交后，任务、适用的 `AGENTS.md`、选用的技能信息和工具结果可能发送给所选提供方；**每次修改文件或运行命令仍须单独批准**，直接回车拒绝。

只调整思考强度时用 `/thinking` 打开列表，或直接输入 `/thinking high`。`/thinking default` 恢复服务默认值，不等于关闭思考。可选档位因型号而异，见[模型与原生参数](providers.md#2-当前装配)。`/settings save` 才会记住模型、档位和限额。首次选型无需执行权限命令；已有模型改用另一提供方时，须用 `/permissions read` 重新允许读取和发送。

### 管理当前任务

用 `/plan 目标` 做只读规划，`/plan accept` 选定版本，`/plan start` 开始执行。也可直接输入小任务。用 `/diff` 检查改动，`/check 实际文件 参考文件` 逐字节核对，`/checks` 复查结果是否有效。命令的退出码不证明当前文件已通过检查。

前台 `bash` 脚本与日志页需要逐次批准。若要使用后台和交互进程，用 `/jobs` 管理，`/skills` 选择方法，`/mcp` 核对本地服务，`/agents` 查看委派结果和额度，`/trees` 审阅工作树。启动参数、启用步骤和限制见[任务操作说明](task-usage.md)。

### 退出后继续

在上面的构建命令中加 `-DMU_BUILD_STORE=ON` 并重新构建，需要带 JSON 函数的 SQLite ≥3.37 和 zlib ≥1.2.9。保存默认关闭。空工作台里用 `/sessions enable` 检查保存范围和期限，再用 `/sessions on` 确认。这个工作区后续提交的公开文本会保存在私有目录。新库会按需无损压缩较大的追问，所有内容均未加密。`/sessions off` 停止保存，已有内容仍可浏览。

下次在同一工作区运行 `mu -c` 预览最近会话，或 `mu --resume` 从列表选择。空输入按 Enter 预填接续命令，检查选定的记录、当前模型和本次额度后，用 `/resume send 新指令` 提交。普通输入不会附带这份预览。离线验证、范围选择、删除及未决操作见[会话管理](session-management.md)。

### 权限、用量与设置

选定型号后，顶栏显示模型与思考档位。输入框下沿的 `Ctx` 是最近一次已提交响应的输入加输出，`~… left` 是按本地参考窗口估算的剩余 token，`In`／`Out` 是本会话累计输入／输出 token。未知显示 `?`；`/clear` 保留统计，`/new` 清零。这不是账单或下一次请求的保证额度。

`/status` 查看未缩写的计数、有效模型、思考档位、配置来源、权限和限额。`/permissions` 查看访问范围，`/permissions write off`、`/permissions exec off` 分别关闭写入或执行，`/permissions none` 关闭全部权限。配置变更须先用 `/new` 清理旧任务，即使旧任务已经完成。`--workspace` 或 `-C` 可覆盖当前目录，支持相对目录；不会自动扩大到 Git 根目录。非 TTY 明确拒绝并提示 `mu run`，不自动消费管道输入。

用户设置位于 `$MU_CONFIG_DIR/settings.json`，默认 `$HOME/.mu/settings.json`。仅显式保存才写盘；命令行覆盖不自动保存，demo 不读写生产设置。目录须为当前用户的 0700 目录，文件为 0600 单链接普通文件；拒绝符号链接、未知／重复字段、超限及损坏内容，不静默回退。仅保存版本、提供方、模型、可选思考档位、请求／步数限额，不保存密钥、任务或授权，不加载项目设置。默认预算仍为每会话 4 次模型请求、每 Run 8 步，不保证足够完成复杂编码任务；可在空会话用 `/limits REQUESTS STEPS` 设置（各 1..128），或用 `--requests`／`--steps` 覆盖，显式 `/settings save` 记住。追问不重置请求额度，不自动增加额度或重跑；配置变更先 `/new`。

生产服务需启用已有服务构建选项；原显式入口 `mu tui --provider codex --model MODEL_ID --workspace /directory --allow-read --requests N --steps N` 仍可用于固定参数的实验。配置／进入界面不自动提交任务；真实账号、额度和数据范围须明确授权。默认 CTest 永远不调用真实模型。真实实验范围、用量与证据见实施计划；未消费额度不会自动用于后续任务，也不复用历史授权。

## 输入与工具视图

工作台默认显示对话。 顶栏标出模型、思考档位和工作区；`›` 是用户输入，`•` 是助手回答，`→` 是工具提议，`✓`／`!` 标出结果或需要审阅的内容，`↳` 是尚未发送的待办。底部输入区随内容增至四行，按键提示随状态切换。`/help` 查看完整命令和快捷键，`NO_COLOR=1 mu` 关闭样式。见[布局与离线验收](implementation-plan.md#29-工作台视觉改版)。

- Enter 提交；Ctrl-J 换行；左右按基字符和附着标记移动，上下按逻辑行移动并保留显示列；Home/End 到逻辑行首尾，Ctrl-Home/End 到全文首尾。Ctrl-Left/Right 按空白分词移动，Ctrl-W 删前词，Ctrl-K 删至行尾／下一换行，Ctrl-U 清空。软折行不是导航单位；PgUp/PgDn 滚动会话，空输入时 End 跟随最新。
- Ctrl-P/N 回忆最近 16 次已启动 worker 的输入／返回原草稿（含光标），不自动提交；切换回忆项会放弃对副本的修改，原项不变。命令、审批和未被接受的提交不记录；审批时禁用回忆。仅内存保存，`/new` 清空，`/clear` 不清。
- Codex 的 [Live preview](tui.md#23-codex-公开文本预览) 仅临时显示公开文本。中断时显示 `Preview incomplete`，以最终记录及任务状态为准。
- `/tools compact|full|raw` 只切换显示：默认 compact 显示操作、路径、结果和有标记的折叠预览（至多 480 标量／6 逻辑行）。full 展开已存文本和已应用变更的[预览差异](tui.md#21-原文与变更预览)，raw 显示安全转义的原始载荷和 Markdown 源文，二者均保留关联编号。退出／截断／持久化／清理等元数据始终保留；未知观察不折叠。工具自身的捕获／预览上限不会因展开而消失，审批始终另行显示完整原始参数。

### 给问题附一张 PNG

在空闲的普通草稿中按 **Ctrl-V**。如果终端截获了这个快捷键，可在空白输入框输入 **`/image`** 后按 Enter。等状态栏显示来源、尺寸和字节数，核对服务和型号，再输入问题并单独按 Enter。已有问题时 Ctrl-V 保留原文。**Esc** 移除待发图片并保留文字，Ctrl-U 清空整个草稿。`--demo` 只报告收到的 PNG 字节数。

| 剪贴板所在位置 | 入口和前提 |
| --- | --- |
| Linux Wayland 桌面 | 安装 `wl-clipboard`，使用 `/usr/bin/wl-paste` |
| Linux X11 桌面 | 安装 `xclip`，使用 `/usr/bin/xclip` |
| 直接使用 kitty，包括 SSH 到 Linux | `TERM=xterm-kitty` 且终端支持 [OSC 5522](https://sw.kovidgoyal.net/kitty/clipboard/)。按终端提示决定是否允许这次读取 |
| 其他 macOS 终端、SSH、tmux 或 screen 环境 | 在运行 mu 的工作区放好图片，输入 `/image 文件名.png`。路径相对工作区，允许空格，无需引号。不自动上传本地文件或转发终端协议 |

`/image PATH` 在上述环境均可用，沿用工作区文件检查。macOS 仅通过直接连接的 kitty 读取剪贴板，未接入系统粘贴板 API。每轮最多一张静态 PNG，每边不超过 4096 像素，原文件及重新编码后各不超过 2 MiB。需开启读取／发送权限并选择[可附图的型号](providers.md#会话图片输入)。普通粘贴、拖入的路径、Data URL 和 `@` 补全只产生文字。读取失败不会把剪贴板文字填入草稿。

**图片会随同一模型实例的工具反馈和后续问题重发。** 每个实例最多四张。`/clear` 只隐藏正文，`/new` 结束当前实例。启用会话保存时，日志只记录附图的字节数。`/resume send` 用新实例接续，不重发旧图。取消不能撤回已经发出的请求。回忆只取回问题原文。等待审批、运行中、排队、交接和待发送 Shell 报告都不能附图。

### 粘贴与审批

- bracketed paste 只插入文本，不能提交或批准。输入上限 16384 UTF-8 字节，超限／不支持字符的粘贴整次拒绝，不保留半截。常用[组合音标](tui.md#24-组合字符编辑)随基字符一起移动、折行和删除。暂不支持孤立音标、零宽连接或完整 emoji 字素编辑。
- 模型动作批准需输入屏幕上本次完整的 `yes RUN:REQUEST NONCE`；Enter 默认拒绝。参数完整保留、可滚动审阅；旧响应无效，终端故障不能变成批准。

### 本地命令与补全

- **`!!命令` 只在本地展示，`!命令` 将报告附到下一条手动任务**。两种[用户 Shell](tui.md#22-用户-shell)均需执行权限及本次 `run shell NONCE` 确认。使用实际系统权限，命令输出可能含有敏感信息。运行不触发推理。`/shell` 查看，`/shell clear` 取消待发送报告并清理本地命令记录。
- 在普通草稿末尾输入 **`@目录/前缀`** 后按 Tab，启用读取权限时[补全工作区路径](tui.md#20-本地路径补全)。候选可见时按 ↑/↓ 选择，Tab 或 Enter 只填入文字。文件内容不会随路径附加。
- 在空输入框键入 **`/`** 显示命令列表，继续输入筛选。↑/↓ 选择，Tab 补全；`/tools `、`/permissions `、`/queue `、`/steer `、`/settings `（含空格）显示子命令。候选可见时 Enter 只填入，完整命令再按 Enter 执行。Esc 收起列表并保留草稿。

### 取消与结束会话

- Ctrl-C 或菜单关闭时的 Escape 取消当前任务；Ctrl-D 或 `/quit` 取消并回收后退出。外部 SIGINT/SIGTERM/SIGHUP/SIGTSTP 请求取消并退出；不支持挂起／恢复。绘制写入限时 500 ms，退出模式恢复限时 250 ms，失败仍尝试恢复 termios／fd flags。SIGKILL、背压或断连可能使屏幕模式无法恢复，不能保证撤销已写出的字节。
- `/help` 显示帮助，`/clear` 只清显示，`/new` 在回收后开始空会话。正常 `COMPLETED` 后可直接追问；Run 被拒绝、取消或失败后原实例停止，可用 `/new` 开始新会话，或用 `/resume` 预览已保存的记录。忙时普通 Enter 只保留草稿，不自动排队；未知命令不送模型。
- 同一实例的公共历史限 128 条／512 KiB，原生历史另有协议上限。每个新回合重新读取根规则。已保存任务用 `/resume ID`，未保存且仍在同一进程内用 `/continue`。新实例继承剩余额度。需要追加时，分别用 `/resume add N` 或 `/continue N` 预览，再明确提交。原 Run 和私有协议状态不会恢复。
- UI 正常退出 0 不等于任务成功；结束原因、Host 故障、未提交诊断分别展示。取消不撤销副作用，模型完成也不替代实际目标验证。工具权限和[项目规则](task-usage.md#项目规则)继续适用。

## 交接与追问

### 选择一条结果交给新任务

从 `/activity` 选一条已提交的观察，例如 `/handoff 1 2` 表示第 1 回合第 2 个请求。预览后用 `/new`，重新核对工作区和模型，用 `/permissions read` 授权，再用 `/handoff` 预览、`/handoff send 重新核对当前文件` 发送。普通任务不会自动带上选择。保存为本地笔记需要单独操作，见[工作台交接](tui.md#19-一条公开结果的交接)。

### 在当前回合补充指令

任务运行期间可用 **`/steer add TEXT`** 补充一条指令，例如 `/steer add 请先核对失败原因`。仅在整批工具结果提交后，下一次模型请求前采纳。它不能中止本批动作、替代审批或触发新的请求。界面中的 `Instruction for request #N` 表示本地采纳，不能证明服务已收到。

没有下一次决策、上一批已用尽服务请求额度，或采纳前就取消时，[未采纳的原文](tui.md#25-在当前回合补充指令)保留在本地。等回合结束后用 `/steer take` 取回草稿，或 `/steer clear` 丢弃。若会话已冻结或请求额度已用尽，先 `/new` 再取回。它不会自动发给模型。退出后不保存。

### 提前安排追问

有正在运行或正常完成的回合时，输入 **`/queue add TEXT` 并按 Enter 就是明确安排稍后自动发送**，例如 `/queue add read value.txt`（离线 demo）。最多 4 项，整行含命令前缀受同一 16384 字节输入上限约束；不接受空白、slash 命令或 Shell。只有上回合正常完成、编辑区空闲且没有未完成的粘贴／按键时才按顺序启动，不插入当前回合。**生产服务会消耗同一会话的剩余请求额度**，仍逐次审批写入和执行。回合结束时查看 `HTTP 已用/上限` 或 `/status`。用尽后仍可检查本轮结果，发送新消息会保留草稿，自动发送暂停。待办可在 `/new` 后用 `/queue take` 取回。普通草稿只留在当前编辑区，`/new` 会清空编辑区和回忆。

| 命令 | 行为 |
| --- | --- |
| `/queue` | 列出完整待办；`armed` 可自动发送，`held-draft` 被草稿或回忆挡住，`paused` 已暂停 |
| `/queue pause` | 只暂停后续发送，不取消当前任务。按 Ctrl-C 或菜单关闭时的 Esc 也可暂停并保留草稿；若任务仍在运行，同时请求取消 |
| `/queue take` | 最早一项移到编辑区，剩余项暂停。会话冻结或额度用尽时保留队首，须先 `/new`。检查后另按 Enter 提交 |
| `/queue clear` | 丢弃所有未启动项，不取消已接受的任务，也不回滚文件 |

清空草稿会解除 `held-draft`；浏览回忆时，仅删除回忆副本内容仍会保护原草稿，Ctrl-N 可返回原草稿。取消、工具拒绝、非正常结束、启动失败或 `/new` 会暂停现有待办；不会自动重试，也不会因手动提交成功而恢复。`/new` 不自动发送或丢弃待办，`/clear` 不清队列；退出不保存。暂停后只能逐项取回或明确清空，队列空后可重新添加。

## 检查更新

运行 `mu --version` 查看当前版本和来源。普通源码构建不会检查 GitHub。官方受管版的 `mu` 和 `mu tui` 在首帧绘制后检查，发现匹配的新版时在空闲界面提示。`/status` 可查看结果。成功记录使用 24 小时，失败通常等待 1 小时，限流时遵循更长的重试期限。`--demo` 全程离线。

设置非空的 `MU_NO_UPDATE_CHECK` 可关闭自动检查和提示，例如 `MU_NO_UPDATE_CHECK=1 mu`。需升级时另开终端执行 [`mu update`](cli.md#版本与升级)。工作台不会自动安装、退出或重启。当前会话继续使用旧版本。

## 安装后核对与故障定位

先用 `"$HOME/.local/bin/mu" --help` 检查刚安装的文件，再用 `command -v mu` 核对路径。帮助写到标准错误，最后一行 `Compiled model providers` 来自实际编译的注册表，不读取凭证、设置或工作区。默认和仅内核构建不安装 CLI。各项实测见[Linux 支持矩阵](providers.md#6-linux-支持矩阵)。

| 现象 | 核对方法 |
| --- | --- |
| 缺少 `bin/mu`、动态库载入失败 | 检查是否启用了 TUI、认证、存储或模型服务。对自己构建的文件运行 `ldd "$HOME/.local/bin/mu"`，在目标环境核对所需运行库。安装只复制程序 |
| `Compiled model providers: none` 或 `provider not enabled` | 只编入认证时也会显示 none。按[七服务构建命令](cli.md#构建全部模型服务)启用目标服务，重建和安装。没有 Codex 时要明确选择已编入的服务 |
| 缺凭证、过期、HTTP 拒绝 | Codex 用 `mu auth status` 检查本地状态。其他服务核对[变量名和端点](providers.md#2-当前装配)，不要打印密钥。服务权限和配额另行核对，无自动刷新或重试 |
| TUI 启动失败或过小 | 检查前台同一 TTY、UTF-8 locale、受支持的 TERM 和窗口大小。至少 40×10；上限见[运行环境](#运行环境)。用[离线演示](#离线演示)排除模型因素 |
| 任务停止或命令返回非零 | 对照终止原因、`model_http_attempts`、Host 阶段和 `--activity`。有 `unresolved_effect` 时先[人工核验](memory-usage.md#可选文本记录与交接)。不重放未知结果的命令 |

进程拥有当前用户真实的系统权限。工作目录、过滤后的子进程环境和工具可见性都不提供安全隔离。不要将评测容器中的自动授权用于不可信工作区或无人值守任务。

## 终端验证与已知限制

已有 tmux 时，可以单独运行真实终端复用器测试。默认 CTest 不包含此项，也不自动安装依赖。

```sh
python3 tests/tui_tmux.py /absolute/path/to/mu /tmp/mu-tmux-evidence.json
```

在 Debian 12 arm64 上，tmux 3.5a 的工作台测试 26 次均正常退出。3.2a、3.3a 仍有未回收进程，在不链接 mu 的双线程程序也能复现。这两个版本的完整退出验收未通过。见[实测与限制](implementation-plan.md#d2终端回收和竞态验证)。

Debian arm64 的 [TSan、xterm 自动交互与 tmux 3.5a 验收](implementation-plan.md#39-harness-优化实施与回顾)已通过。tmux 3.2a、3.3a 的退出回收仍有失败，人工终端体验待验。文件补全、用户 Shell、Markdown 子集、Diff、组合音标、Codex 公开增量和单条回合内补充指令已通过离线测试。多轮持久化和其他服务的增量展示仍未开放。分阶段证据：[单任务](implementation-plan.md#23-重新授权的真实修复验收)、[有界多轮](implementation-plan.md#25-有界多轮会话与交互验收)、[编辑与工具视图](implementation-plan.md#26-日常编辑与可逆工具视图)、[追问队列](implementation-plan.md#27-有界追问队列)。

**改版前的 T4 二进制已完成一次真实修复和两次自动排队追问。** 该次验收使用 Codex `gpt-6-astra`，共 **9/12 次请求**。模型复现 3 个失败用例、修复一处比较条件并自行复测，6 个项目用例全部通过。两次追问均未调用工具，准确区分初测和复测的运行标记。独立 GCC、Clang 14、ASan+UBSan 检查各通过 29,523 个用例。[验收记录及限制](implementation-plan.md#28-真实模型修复与两次排队追问)中的请求上限仅为实验参数，不是产品默认值。
