# 仓库执行边界

可嵌入的仓库执行接口不为普通 `mu run` 增加权限，与 Darwin 单文件候选区互斥。分别判定执行、观察、核验和交付。验收记录见[第二轮 R12–R16](environment-boundaries.md)及[第三轮](environment-completion.md)。

## 适用环境与信任

面向**专用、无凭据的 Linux 构建机**。管理员提供可信内核、非 setuid 的 `/usr/bin/bwrap`、无私有数据或额外挂载的工具链 `/bin`、`/lib`、`/usr`，一个专用非 root 身份（无附加组或特权），以及本任务独占的资源。工具链及动态加载器须在所列挂载内自足，例如本后端不另挂 `/lib64`。受信应用、配置和审批者在候选进程外；候选源码、构建、测试、临时程序和输出不可信。必须隔开其他同 UID 写者；不防恶意内核、特权管理员、被替换的工具链、侧信道或内核漏洞。不能从普通用户目录、开发者主机或 Git worktree 猜测这些条件。

| 资源 | 访问与生存期 |
|---|---|
| 原仓库 | 仅应用按显式清单读当前字节，包含获准的未提交内容，不读 Git 历史推断基线。只接受有限的 UTF-8 普通单链接文件和安全相对名；子目录用逐级无链接访问。清单外不复制、不导出、不声称已检查 |
| `/workspace` | 本任务的独立副本。原生操作仅在固定根内。获准命令可改整个副本，**不是**只改允许交付的文件；验收另拒绝额外路径和未经允许的差异。编译产物放临时区 |
| `/scratch` | 临时程序、构建输出，跨该任务命令复用，不交付。与工作区均在专用 nodev/nosuid tmpfs，上限 32 MiB、2048 个 inode；不同运行阶段不共享临时区 |
| `/runtime` | 只读工具链（`/usr` 指向 `/runtime`，另有 `/bin`、`/lib`）。只给 `/dev/null`，无宿主 `/proc`、家目录、Git 元数据或外部网络；独立网络命名空间不承诺禁用本机回环 |
| `/evidence` | 可选，只给本次命令明确授权的日志 ID、流及半开区间的一份只读副本。宿主持有原件，记录保留起点、采样终点及缺口。拒绝越界、未完成、丢失或过期，不重跑。授权披露的字节可能被程序复制，卸载不是撤回 |
| 验收 | 应用冻结候选字节，在另一只读副本和全新临时区运行同样受限的检查。检查参数由受信调用者给定，在外部比对完整结果；私有预期绝不挂载。不以工作区脚本输出 PASS、命令退出或模型声明替代核验 |
| 补丁 | 应用提供完整相对基线的文本差异，操作员可拒绝。确认后重查源、候选和目标，独占创建、同步并读回。既有目标决不覆盖。导出不表示应用、提交或推送 |

## 授权、限制与退出

- 以独立任务 API 调用，不开第二个 Agent 循环。沿用 Host 校验和逐项确认。普通动作与历史格式不变；受限仓库的命令可显式选择一段证据。禁止后台服务、委派、MCP、跨轮会话和额外技能目录；命令和文件授权不同。批准修改副本不授权发布。
- 启动前核验工作区身份、临时盘和空闲专属 cgroup v2 叶节点。子进程先加入该组再执行隔离器；内存最多 256 MiB、swap 0、64 个任务、每 100 ms 最多 100 ms CPU，单命令墙钟最多 30 s。CPU 是带宽，不是任务累计用量；日志仍按环境原有容量留存。由 Host 步数和调用方限定命令次数。没有总 I/O 计费或实时中断保证。
- 强制独立用户、挂载、PID、IPC、网络等命名空间，禁止再开用户命名空间。无可写宿主根、继承的凭据或任意文件描述符。隔离器启动不表示项目命令已运行；安装失败不得尝试普通执行。退出、取消、超时均清理整组并确认空闲，不能确认时停止使用，仅可清理。进程异常退出由部署方杀组后销毁专用临时盘，禁止复用遗留状态。
- 每次检查只对所选字节版本有效，不承诺多文件原子快照。发布返回值区分生效、持久性、清理和读回；取消或丢失回执不能推断未写入。恢复只能对照受保护的已批准补丁和当前目标，不重放操作、不从目标反推原批准。

## 实施与复核范围

- 调用者选择互不嵌套、无别名的原仓库和交付根，以及另一文件系统上的私有任务目录。四个新鲜的 `0700` 子目录为 `workspace`、`scratch`、`frozen`、`check`。后两者只在核验阶段作为 `/workspace`、`/scratch` 使用。候选命令与核验命令串行借用同一专属资源组；前一个启动者尚未回收时，即使组暂时为空也不能释放租约。部署方保持挂载、身份和配额不变。
- 清单只接受 1..64 个已有的无 NUL UTF-8 文本文件。单文件上限 256 KiB。`version_bytes` 为 0 时每版最多 65,536 字节，显式配置范围为 1..524,288 字节。原始版和候选版分别计各文件字节之和，不含终止符。路径少于 256 字节、最多 12 层，各分量仅用 ASCII 字母、数字、`_`、`.`、`-`，不能以 `.` 或 `-` 开头。私有副本文件为 `0600`。不复制 Git 元数据或权限，不交付增删、改名或模式变化。每个有差异的文件给出覆盖全文件的 unified diff：共同首尾行作上下文，中间整段替换，不求最小编辑。超过 256 KiB 的补丁拒绝，不节选。
- Linux 调用者须设置 `no_new_privs`，无有效、许可或可继承的 capabilities。组必须是未冻结的空 `domain` 叶节点，控制文件按 [`runtime.h`](../environment/runtime.h) 的值配置，应用能写 `cgroup.kill`、`cgroup.procs` 并有从当前组迁入的权限。不能只凭 `populated 0` 推断没有子组。要求内核、隔离器支持实际使用的命名空间、禁止后续用户命名空间、只读挂载及描述符操作。准入通过不表示安装成功；`started` 和退出码描述启动进程，不证明项目程序运行过。

## 接入方式

### 由一次性提交管理仓库

链接 [`mu_submission`](../app/coding/submission.h)，从 `mu_run_options_defaults()` 开始。受信部署方填入 `repository` 清单，保持 `task.workspace`、`workspace_id`、`runtime` 为空。设置 `task.require_runtime` 可在漏填清单或租约时直接拒绝。提供任务、步数、请求额度、`allow_read`、1..30000 毫秒的命令期限、取消及授权策略。纯读取不授予 `scope.exec` 和 `scope.write`，环境也禁用命令。需要执行时同时授予两项。禁止注入外部证据读取器、进程或额外服务。默认 Decision 的历史来自本次提交。查阅过去的公开观察与向程序披露日志分开批准。

`mu_submission_open` 校验配置、准备副本并固定身份。即使准备失败仍须关闭非空所有者。`mu_submission_run` 至多运行一次。在下一次操作前检查 `mu_submission_result`。不交付就直接 `mu_submission_close`。需要交付时，先确认 `ready`，另行批准检查程序，再调用 `mu_submission_review_repository`。该调用结束任务和账本的借用，再执行独立检查。`ready` 不保证存在可交付差异，空差异在启动检查前即被拒绝。成功时提交指针置空，交回封存的仓库与完整补丁，按下文审阅并处理发布。配置和字符串须保持到仓库关闭。失败时检查执行事实，仅可关闭剩余提交。开始审阅或关闭后结果视图失效，清理失败保留的所有者只能再次关闭。

### 调用者管理仓库

1. 独立应用链接 [`mu_repository`](../app/coding/repository.h)。把受信配置和显式清单传给 `mu_repository_open`，出错仍须关闭非空 owner。`mu_repository_candidate` 只借出工作区、身份和租约。**获取失败就停止**，不能把 NULL 当普通环境继续执行。
2. 无模型调用可直接用 [`mu_environment_open`](../environment/environment.h) 和原生操作。原生只读配置须令 `timeout_ms=0`、`write=0`、`logs=NULL`。原生接口单独关闭写入并不禁用执行。需要 Agent 时，把上述三项分别传给 [`mu_task_options_t`](../app/coding/task.h) 的 `workspace`、`workspace_id`、`runtime`。设置 `require_runtime`，沿用上面的读取、执行、期限和授权要求。通过 `mu_task_open`、`mu_task_run`、`mu_task_settlement`、`mu_task_close` 执行一次。保留每次错误，清理未确认时不再工作。
3. 结束所有借用后，单独授权 `mu_repository_review` 的检查 argv。检查可见候选，不得在命令中传凭据或私有预期。应用要求退出 0、完整 stdout 与私有期望逐字节一致（至多 2048 字节）、无 stderr。检查的有效性取决于调用者设计的判据。审阅补丁时按不可信文本安全展示，另存完整批准字节、目标目录身份和文件名。
4. 拒绝时直接关闭；确认后才能调用一次 `mu_repository_publish`。检查诊断和 `mu_replacement_t`：`applied=1/0/-1` 分别表示已生效、未替换、未知，`durable` 表示两次同步均获确认，不代表存储介质永久可靠。失败时不得自动重试。`mu_repository_reconcile` 不依赖原进程或 owner，只核对当前目标，不证明原作者、原回执或持久性。`mu_repository_close` 失败保留 owner 仅供清理。最后由部署方销毁资源。

**带账本的单次提交。** 同一租约也可交给 [Submission](../app/coding/submission.h)。使用同一提交配置，可选全新私有 `directory`，须在专用盘、工具链、原仓库和交付目录之外。`mu_runtime_external` 在创建账本前检查专用盘和工具链，部署方仍须隔开其余目录和别名。不能导入父历史或笔记。外借租约需在关闭提交后进入独立审阅。[账本](../adapters/store/receipt.h)独占创建，绑定可丢弃候选的实际身份；开始记录后即使原目录仍在，也只能按管理连接打开，不能交接、恢复租约或授权。

`confined_failure` 仅表示受限启动者正常非零退出，未发生启动错误、取消、超时、信号退出、管道缺口或清理失败；不证明项目命令执行或候选未变。保留字节的截断与排空失败不同。此事实连同匹配且已持久发布的错误观察才允许[账本](memory.md#91-执行顺序)继续；披露、编辑和重测仍分别审批。未决写入和外部发布无此例外。

**按范围处理日志。** 普通 `read_job` 的[留存规则](tools.md#read_job)不变。仓库 `bash` 可另带下面的 `evidence`，原生接口为 `mu_environment_analyze`。授权必须覆盖整个程序、同任务日志、流和精确字节范围；不能从读取一页推导披露权限。

```json
{"cwd":".","command":"awk -f /scratch/filter /evidence","evidence":{"job":"0123456789abcdef","stream":"stdout","offset":2048,"length":8000}}
```

`job` 是 16 位小写十六进制句柄，`stream` 为 `stdout` 或 `stderr`。`offset` 从零开始，`length` 为 1..65536，区间终点不得溢出。`disclosure` 记录来源与申请范围。只有 `sampled=true` 时才有 `retained_from`、`end`、`incomplete`，未采样时三项为 `null` 而非空流。`prepared=true` 表示已准备精确的密封副本，不证明程序启动、消费或理解了字节。缺口与过期均不启动程序。

## 离线验收

日常只运行[非特权检查](build.md#接口与调用方式)。以下命令**仅在可丢弃、无凭据、无外网、无宿主共享目录的专用 Linux 虚拟机内**从仓库根执行，不加入默认 CTest，不在开发机运行。准备 C99、Linux 头文件、CMake、Python 3、Git、GNU Make、Bash、awk、`setpriv`、`bwrap` 等；客机需启用用户命名空间、挂载 `/proc` 与统一 cgroup v2，并向子树开放 `cpu memory pids`。最后一条仅由客机 root 配置专用组和 tmpfs，测试进程降为独占 UID/GID 1000；禁止 `python -O`。

```sh
cmake -S . -B /tmp/build -DMU_BUILD_TOOLS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/build --target test_repository --parallel 4
python3 -IB tests/coding/repository.py --disposable-vm /tmp/build/test_repository
```

要同时验证持久发布，在同一客机条件下安装 SQLite ≥3.37（含 JSON）、zlib 开发文件和 Python sqlite3，配置时另加 `-DMU_BUILD_STORE=ON` 并重新构建 `test_repository`，最后一条测试命令末尾加 `--store`。额外验证真实构建失败后继续、事务回滚、启动失败与文件替换应答丢失，检查重开后的原始状态和补丁。此参数仅供客机验收脚本选择附加测试，不是应用模式。

[夹具](../tests/coding/repository.py)把本项目十进制解析、日志范围计算和依赖头文件复制到有 Git 历史、未提交用户行和可复现回归的临时 C 项目。[Fake 策略与控制](../tests/coding/test_repository.c)使用真实进程和普通任务入口，失败行埋在长输出中，复用诊断程序定位；改变输入后修复决定必须变化。审批预期由夹具按实际基线独立生成。补丁须能在另一份基线上应用并复现冻结版本。拒绝、漂移、伪造结果、资源故障、取消和未知效果分别判断，实测与注入范围见[验收记录](environment-boundaries.md#验收记录)。

[自身构建用例](../tests/coding/test_self_build.c)另取本仓库 42 项显式清单，配置每版 512 KiB。在原始和已修复的 `tests/check.h` 上执行相同策略，检查实际构建结果并保留用户行。原始输入经修复后独立重建、检查两种临时根，导出并逐文件验证。已修复输入构建成功后核对无改动并关闭，不再审阅或导出。运行范围及环境限制见[第三轮验收](environment-completion.md)。
