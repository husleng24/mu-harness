# 命令行与模型配置

`mu run` 在指定工作区执行一次任务。需要多轮对话时使用[终端工作台](workbench.md)。构建和 CTest 可以离线完成，登录与真实任务需要访问相应服务。

[本地权限](#本地工具) · [根目录规则](#工作区根规则) · [Codex 登录](#codex-登录) · [Codex 任务](#codex-只读任务) · [Anthropic](#多提供方与-anthropic) · [其他服务](#其他模型服务)

以下命令从仓库根目录执行。未安装时，将 `mu` 替换为对应构建目录下的可执行文件路径。参阅[全部构建选项](build.md#构建选项)和[模型支持矩阵](providers.md#6-linux-支持矩阵)。

## 受限仓库任务

`mu run --runtime restricted` 需要受信部署目录、显式清单与独立模型传输。`--full-build` 选择完整构建配额。配额不足或客机不可用时任务停止。参阅[准备环境、选择文件和单独导出补丁](restricted.md)。

`mu run --runtime isolated` 使用[独立副本](isolated.md)和专用 DeepSeek Flash 通道。启动即授权在选定副本内开发。可先用 `--preview-inputs` 检查选区，实际启动会重新采集。核验结果、任务是否完成、补丁是否导出分别报告，导出需另行批准。

## 继续工作台会话

同时启用 `MU_BUILD_TUI` 和 `MU_BUILD_STORE` 时，在空工作台用 `/sessions enable` 预览保存范围和期限，确认后执行 `/sessions on`。`mu -c` 或 `mu --continue` 在本地打开当前工作区最近的记录。`mu --resume` 显示列表，`mu --resume ID` 预览指定会话。只有 `/resume send 新指令` 会提交选定历史。以上参数仅用于工作台。详见[会话管理](session-management.md)。

## 版本与升级

- `mu --version` 在本地显示版本、来源和发行目标。源码版显示 `source`，两条更新命令都会给出按原参数重建的指引并返回 1。
- `mu update --check` 向 GitHub 重新查询稳定版，绕过启动缓存，只下载并验证签名清单。结果为 `available`、`current`、`ahead` 或 `incompatible`，分别表示可用新版、同版、本地较新或缺少当前平台资产。查询成功返回 0。`unmanaged` 表示此副本不能直接替换。
- `mu update` 只更新当前用户的受管发行版 `$HOME/.local/share/mu/bin/mu`。核对版本和路径后，在前台终端单独输入 `y` 确认。程序校验候选文件并原子替换，新启动的会话使用新版本。拒绝或切换前取消返回 130，参数错误返回 2，其他失败返回 1。若提示已经切换或结果不明，用绝对路径执行 `--version` 核对。

[官方发行渠道](update-design.md)尚待首次签名发布。现有安装继续按原源码、构建选项和前缀维护。工作台自动检查的开关和缓存行为见[检查更新](workbench.md#检查更新)。

## 本地工具

只验证本地工具时，使用下面的离线构建。运行后续 `mu run` 示例还需编入相应模型服务。

```sh
cmake -S . -B build-tools -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_TOOLS=ON
cmake --build build-tools -j2
ctest --test-dir build-tools --output-on-failure
```

[编码工具](coding-tools.md)按授权提供 `read_file / read_evidence / write_file / apply_edits / bash / read_job` 和可选的 `find_paths / search_text`，通过既有工具接口与同一个 Host 调度。`--plan` 只读规划，`--diff` 和 `--check` 生成本地报告。进程、项目规则、Skills、MCP、委派和接收改动的选项见[任务操作说明](task-usage.md)。文件语义用 C 实现，底层使用 Linux 或 macOS 文件接口，进程管理使用对应的平台接口，编译、测试、Git 与 shell 使用现成程序。

`mu run --allow-read` 默认使用 [Decision Memory](memory-usage.md#使用-decision)，提供 `read_file` 和同一任务内的 `read_evidence`。保留最近两组原始交互，较早的细节可按已列出的引用回查。用 `--memory keep` 恢复完整历史并关闭回查工具。默认无持久化或辅助模型请求。

单任务 Chat 可以显式选择 [`--memory capacity`](memory-usage.md#按请求容量重建)。请求能放下时保留原生对话，超过本地字节上限时尝试一次历史重建。

要让 Flash 同时按本地字节与模型窗口选择上下文，给普通单任务加 `--provider deepseek --model deepseek-flash --memory native`。该选项会改变上下文及执行回执处理，不新增读写权限或自动创建任务日志。不能指定保留组数或触发组数。具体边界见[原生会话](native-chat.md)与[记忆选项](memory-usage.md)。

用 `--store DIR --handoff RUN` 显式继续时，Native 会对上次已记录的文件替换报告当前字节状态。即使内容相同，历史检查也可能依赖已改变的其他文件。要确认当前结果，仍需独立复验。

加 `--allow-search` 授权列举路径、扫描工作区文件内容并发送匹配片段及路径。需要只读审阅时只开这两项。`--allow-write` 添加写入和精确编辑，`--allow-exec` 添加进程。两个开关均**需要逐次终端确认**。每次显示完整参数并要求新输入 `yes`，非交互默认拒绝。进程超时可通过 `--command-timeout-ms` 指定（默认 120000，1..3600000 ms，须同时开启 `--allow-exec`）。

Linux 的 Store 构建支持 [`--check-fd N`](check-supervisor.md)。受信启动器可将本轮全部前台 Bash 交给独占的隔离检查执行方。确认无持久效果的失败可以继续指导修复。缺少确认仍阻断后续副作用。交接后要重新绑定，单独授权 `--allow-exec` 会运行本机 Bash。

只读审阅示例会使用真实模型和额度。只在已授权的服务与工作区执行。扫描忽略隐藏项、链接和特殊文件，未读取忽略文件规则。结果含路径、行号、可精读的字节区间和完整性标记，见 [search_text](tools.md#search_text)。

```sh
mu run --provider "$MU_PROVIDER" --model "$MU_MODEL" \
  --workspace /absolute/authorized-workspace --allow-read --allow-search \
  --requests 4 --steps 8 -- 'Locate the definition and callers of mu_host_run. Cite paths and lines. Report any gaps.'
```

修改结果区分目标未替换、已替换与结果不确定；不会因替换后的同步失败或未知结果自动重试。进程初始环境不继承 API key，双流输出和清理有界。默认执行不是沙箱，不限制任意子进程的内存、网络或文件访问。

用 `mu run --activity`（另需原任务参数）或在工作台完成后输入 `/activity`，按回合核对动作号、已替换路径、持久化和命令退出。CLI 显式开启后会在 stderr 显示变更路径，请妥善处理日志。审批提示和操作清单使用相同的请求号。命令可能间接改动其他文件，程序无法凭退出码判定是否执行了有关测试。见[操作清单](tools.md#操作清单)。

完整参数、结果、容量、平台条件与使用入口见 [Linux 本地工具](tools.md)。离线修复测试以 Fake 和 Codex＋假传输分别装配同一个 Host：先观察真实 C 测试失败，再修改、复测，最后用工作区外固定 oracle 独立核验；不把它当作真实模型编码成功。

`mu run --check ACTUAL REFERENCE` 默认只在本地终验。若参照可公开，可同时传入 `--allow-write --check-feedback`，让模型在获批的目标文件操作后看到当次比较结论。审批、终验和预算保持独立。见[公开检查反馈](task-usage.md#公开检查反馈)。

### 受限单文件任务

macOS 实验模式。先准备一个独占的 `0700` 平坦候选目录，例如只有 `numbers`，内容为两行 `14` 和 `28`。另在交付目录准备 `sum.expected`，内容为 `42` 加一个换行。两个目录都不能已有 `answer`。不要放入密钥、整个仓库或任何未授权材料。详见[可用程序、配额和并发约束](tools.md#受限候选区与交付)。

下面是**会调用真实模型的模板**，须事先授权；不调用模型的[离线回归](../benchmarks/decision/README.md#受限执行和交付离线回归)使用临时数据。

```sh
mu run --provider "$MU_PROVIDER" --model "$MU_MODEL" \
  --workspace /absolute/private-stage --allow-read --allow-exec --allow-write \
  --isolated-output answer --deliver-new /absolute/delivery sum.expected \
  --requests 6 --steps 16 -- 'Sum the lines in numbers. Write the decimal sum and newline to answer.'
```

`--isolated-output` 只允许改候选区的指定新文件，仍须逐次确认。省略 `--deliver-new` 时止于候选区。指定后，应用独立核对内容，再请你确认一次**交付**。通过后排他创建同名文件并复核；不替换已有文件。候选文件留给你检查。此模式不支持后台服务和多进程构建，不提供内存总量上限，不会退回普通执行。

## 工作区根规则

文本 CLI 的 `--allow-read` 和 TUI 默认开启的读取／发送权限都包括在任务开始时读取并发送工作区根 `AGENTS.md`，包括只读任务。初始快照来自工作区根。`read_file` 还会读取目标沿途的 `AGENTS.md`，以 `directory_rules` 传达新增、变更和移除的规则，参见[项目规则](task-usage.md#项目规则)。不查找工作区以外的父级规则，不展开文件引用，不自动加载其他源码或 `.env`。

- 上限 **16384 字节**，完整 NUL-free UTF-8；空文件有效，文件缺失正常继续。
- 链接、非普通文件、无权限、超限、非法文本或读取／清理失败均在推理前报错，不截断或静默忽略。
- 初始 user 输入统一封装 `task` 和 `workspace_rules`；来源为 `workspace-root/AGENTS.md`，缺失时为 `null`。原始任务保存在 `task` 字符串值中，规则不进入 system/developer。
- 规则不能扩大权限、替代逐次确认或授权读取密钥。启动诊断显示存在性、来源和字节数。若启用历史保存，用户输入与工具观察中的规则正文也会保存。发送前请检查所选工作区规则中的敏感信息。

契约与并发／非沙箱边界见[设计第 9.3 节](design.md#93-根工作区规则与初始上下文)。直接使用内核、Host 或工具构造器不会隐式加载规则。

## Codex 登录

需要 Linux、libcurl ≥ 7.61 和 OpenSSL Crypto ≥ 1.1.1 的开发文件；yyjson 0.12.0 已固定纳入仓库，见[依赖记录](../third_party/yyjson/README.md)。认证不依赖 Pi、Node、Python 或 Codex CLI，不读取其他应用的凭证。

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

`MU_BUILD_AUTH` 只构建认证命令。登录成功后，还需要启用 `MU_BUILD_CODEX` 才能运行 Codex 任务。

## Codex 只读任务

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
- `--requests` **必填**，限制本次 CLI 主任务、摘要和子任务合计的模型调度许可。调度后发生的本地初始化／容量／取消失败也可能消耗许可，每次调度至多一次 HTTP。实际 HTTP 尝试另报，不重试、不退回额度。`--steps` 是主内核领取的模型／动作请求总数，默认 8；两者允许本机 `size_t` 可表示的正整数，不再任意限制为 128。提高次数不扩大事实存储容量，也不是费用上限；对 `--store` 任务链用 `--handoff` 时，本次明确提供的 `--requests N` 同时是追加量和本次上限，已用额度仍随链保存。
- `read_file` 的参数为 `path`、`offset`、`length`，后两项以字节计，采用无符号 JSON 整数字面量，不接受小数或指数写法。`offset` 不超过 INT64_MAX。`length` 是返回上限，末尾放不下的 UTF-8 字符留到下一次。按 `bytes` 计实际长度，有后文时用 `next_offset` 续读。拒绝绝对路径、点分量、符号链接、多硬链接、非普通文件、NUL、非法编码和无法返回首个完整字符的非空范围。见[文件读取](tools.md#read_file)。
- 仅传输完整终止 SSE 响应产生的决策。非最终 commentary、空／纯 ASCII 空白答案、截断、重复 ID 或未知执行项不会触发工具／伪装成完成。
- 凭证只从 mu 私有存储加载。过期时先由用户显式运行 `mu auth refresh`；不自动刷新、重试、换模型或切换服务。不会把 token 传给工具。
- stdout 为最终回答或有界模型失败说明，转义 ASCII 控制字节但保留换行／TAB；stderr 日志为请求关联、HTTP 状态和结束元数据，不记录原生推理、完整观察或原始响应。启用写入／执行后，逐次确认会另外向交互终端显示动作参数；非交互拒绝不显示正文。退出码 0 要求模型声明完成且运行、报告与清理正常。指定 `--check` 时还要求逐字节检查通过，`--deliver-new` 要求单独批准、创建和最终核验成功，`--plan` 要求计划格式有效。这些条件不能证明整个用户目标已经实现。内核取消或模型完成后取消必需的终验为 130，参数语法错误为 2，服务配置拒绝、授权拒绝、预算耗尽和运行失败为 1。

### 模型中断后核对进度

使用前先选好是否保存。若允许明文记录并可能跨进程交接，在首次 `mu run` 指定工作区外的私有 `--store DIR`，用 `--activity` 查看操作结果。未保存时仍需核对当前文件，无法从该次运行恢复历史。见[保存范围与交接示例](memory-usage.md#可选文本记录与交接)。

主模型提交失败记录后，stderr 的 `model_interruption` 关联 Store 的 Run 号（0 表示未保存）、当前 Run 的请求号和第几次主模型调度。`decision=failure actions=none` 只描述这一次失败，之前获批的命令或修改可能已经生效。`http=attempted` 表示已尝试传输，不能证明服务已收到或计费。`status` 只取本次可关联的状态码。即使看到 500，仍要区分完整的 `stage=http` 与中途断开的 `stage=incomplete`。缺失事实记为 `unknown`，用量也不能从状态码推算。

- `next=stop` 时先处理停止原因。不要重发请求或重复写入。若出现 `unresolved_effect`，按回执只读核查。日志出错、版本冲突、活资源未核清时停止更改。
- 同批检查失败时，下一条命令可能已经获批，随后被 Store 阻断。核对 `blocked_request` 和 `--activity` 的实际观察。即使早期记录已归档，受阻尝试回滚且任务停止后仍可只读展示已发布记录。审批或提案不能证明命令已执行。
- `next=review` 提醒先执行 `mu memory inspect DIR`，核对最新运行、实际文件、当前规则、已有动作和可能费用。若能确认原操作的效果且仍获授权，才可在同一工作区的下一次 `mu run` 使用 `--store DIR --handoff RUN --requests N`。RUN 取最新运行的数字编号，N 是获准追加的调度数。重新核验当前版本，逐次审批必要的操作，末次修改后重做检查。

提示不自动启动接续，不核销未决费用，也不保证历史能装入下一次请求。交接材料超过 98,304 字节时在发起推理前停止。客户端没有跨任意独立调用的货币上限或命令去重保证，调用方仍须管理总额、期限和是否允许新的操作。

### 请求与工具预算

| 只读参考应用边界 | 当前值／依据 |
| --- | --- |
| 单请求网络时间 | 120 秒总时限、最多 10 秒连接时间；本地等待预算，不是计费硬上限 |
| HTTP 传输 | 独立 easy handle、固定 HTTPS 端点、HTTP/1.1、校验证书、不重定向；避免 HTTP/2 流错误内部重发绕过尝试计数 |
| SSE 总量 | 1 MiB，包含增量事件及终止结果；完整接收后解析，不提前动作 |
| 请求／私有历史／单事件 JSON | 各最多 256 KiB；超限失败，不裁剪历史 |
| 解析／构造内存 | 读取按有界输入计算 yyjson pool；每次 prepare 的 writer 固定 8 MiB，无隐式增长 |
| 单决策 | 最多 8 个动作；文本、名称、参数合计 64 KiB；原生 ID 最多 127 字节 |
| 工作区与文件路径 | 1023 字节；逐组件打开且不跟随符号链接 |
| 单次文件范围 | 请求 1 至 24,576 字节，额外探测至多 1 字节。转义、目录规则或 UTF-8 边界会缩短页面。以 `next_offset` 续读，观察总量最多 32 KiB |
| 公共历史 | 基础容量为 128 条记录和 512 KiB。单任务 Decision 根据 `--steps` 一次分配 1 至 16 倍基础容量，见[记忆容量](memory-usage.md#单任务容量)。原始任务与根规则各最多 16 KiB，JSON 封套占同一历史预算。预留失败时不派发 |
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

## 多提供方与 Anthropic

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

当前已验证同一文件反馈、原生历史／签名回传、schema 保留、提交／丢弃、关联、拒绝、截断、容量与取消。HTTPS 测试在 libcurl 边界拦截；CLI 二进制测试运行本地拒绝路径，另用 Fake 装配验证真实 `mu_run_command` 的上下文与授权，不链接 HTTP 库。没有实际连接 Anthropic，也未追加 Codex 请求。具体支持范围、扩展调用方式及尚未实现项见 [模型提供方扩展](providers.md)。

## 其他模型服务

使用与认证组件相同的系统依赖，默认构建不受影响。五家均可独立启用；例如仅 Gemini：

```sh
cmake -S . -B build-gemini -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_GEMINI=ON
cmake --build build-gemini -j2
ctest --test-dir build-gemini --output-on-failure
```

### 构建全部模型服务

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

Memory 之前的基线：全量 GCC Debug／Release／sanitizer 及 Clang Debug 各 **16/16**；五家单独构建各 **13/13**。工具含 Host 为 **9/9**，关闭 Host 为 **6/6**。MEM-1 新增 `host_boundary` 测试后的实际矩阵另记于 [Memory 计划](memory-plan.md)，不沿用旧计数作为新修改证据。故障注入测试使用 GNU 兼容链接器及本机 glibc 符号（如大文件 ABI 的 `fcntl64`）；尚未验证其他 libc。完整矩阵和证据分层见计划第 18 节。测试使用合成协议／key 和真实临时文件，不访问模型网络。Chat 四家共用一份协议实现；Gemini 单独处理原生 contents/parts 和签名，但仍走同一 Host／文件工具。

### Kimi、GLM、DeepSeek、豆包、Gemini 的凭证与调用

| `--provider` | 只读取该 API key 环境变量 |
| --- | --- |
| `kimi` | `MU_KIMI_API_KEY` |
| `glm` | `MU_GLM_API_KEY` |
| `deepseek` | `MU_DEEPSEEK_API_KEY` |
| `doubao` | `MU_DOUBAO_API_KEY` |
| `gemini` | `MU_GEMINI_API_KEY` |

key 由操作者通过受控环境提供，不放在命令行、聊天、仓库或日志；环境变量不隔离同 UID 进程。这里的 key 对应具体开发者服务，不是网页会员或其他产品的订阅凭证。端点固定，不接受任意 base URL；详细服务／区域和协议边界见 [提供方文档](providers.md)。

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

DeepSeek V4.1 Flash 当前官方 ID 为 `deepseek-flash`，例如在上述真实命令中使用 `--provider deepseek --model deepseek-flash --reasoning-effort max`。`max` 是推理强度，不是 `--max-tokens`；本地默认输出上限仍为 4096，达到限制而截断会失败，不自动放宽重试。实际验证范围记录于[实现计划](implementation-plan.md)第 16 节。

如需调整上下文、保存执行记录或交接任务，请参阅[记忆与任务交接](memory-usage.md)。
