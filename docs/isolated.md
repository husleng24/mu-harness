# 在独立副本里开发

在 Mac 上，用启用了 DeepSeek 的 μ 启动一个任务。Linux 客机需要预先部署，使用方法见下文。启动即同意 μ 在副本里读取、搜索、修改和运行命令。任务文本、初始选区中的相对路径、选中的规则、模型提出的操作和工具结果可能发往 DeepSeek 官方服务。只有 Mac 上的 μ 进程使用本机环境变量 `MU_DEEPSEEK_API_KEY`。请先排除包含敏感内容的文件。

```sh
export MU_ISOLATED_DEPLOYMENT=/absolute/path/to/control
mu run --runtime isolated --workspace . \
  --provider deepseek --model deepseek-flash --reasoning-effort high \
  --budget-cny 5 --work-seconds 600 --output /tmp/fix.patch \
  -- '修复上传进度的最终确认值，并验证结果'
```

这个入口固定使用 DeepSeek Flash / high。客机内由现有 Host 使用 Native 上下文处理单个任务。也可以紧跟在 `isolated` 后给出 `--deployment` 绝对目录。原工作区不被修改，不自动应用、提交或推送。中断后临时客机和任务日志不提供跨进程恢复。普通本地执行及手工清单模式见[命令行](cli.md)。

## 选择任务输入

使用配套版本的 CLI 和控制器时，可在同一条命令的 `--` 之前加入 `--preview-inputs`，保留任务文本和部署目录。

```sh
mu run --runtime isolated --workspace . --path app/runtime --path docs/design.md --preview-inputs -- '检查控制器'
```

μ 只在本机读取所选文件，向标准错误写出一行 `preview` 和 JSON。`files` 和 `inputs` 与相同输入下正式启动的 `start` 对应字段一致。预览无需密钥，不启动客机、调用模型、执行验收或写入补丁。选区无效时退出非零。CLI 为预览使用独立的控制器入口，旧版控制器会拒绝该调用。

预览和正式启动分别采集输入。两次清单一致也无法证明内容相同。例如，已修改的文件从 `abc` 变为 `def`，文件名、大小和修改状态都不变。预览不会锁定这些字节。正式启动时才确定上传和交付所用的基线。请在运行前核对选区和预算，避免并发写入。

- 工作区须为 Git 工作树根目录，默认是当前目录。使用当前文件内容，包括本地修改。启动摘要标出本地变化、已删除文件、依赖、作为普通数据读入的可执行文件和被排除的名字。每份文件的修改状态、可编辑性、字节数和可执行标记与发给客机的内容来自同一次读取。采集期间不锁定整棵工作区，后续复查不会替换初始版本。Git 历史、索引和未选文件不会进入副本。
- 重复 `--path` 选择跟踪的相对文件或目录，自动携带已跟踪的根 AGENTS.md。用 `--add` 显式加入单个未跟踪文件。没有逐项写入许可配置。新增、删除和改名从最终树计算，改名以删除和新增表示。
- 使用[完整构建配置](repository-runtime.md)。原路径和新增路径合计最多 1024 个，每版 16 MiB，单份补丁 256 KiB。路径限制为普通 ASCII 名称，最多 12 层，不含隐藏路径。只交付可重建的文本变更，二进制和超出 256 KiB 的依赖最多 1 MiB，须保持原样。文件权限不随副本迁移。超限、类型异常或不能重建时给出诊断。
- 当前 μ 仓库全选会超出路径上限。下面的选区用于配置构建、编译 `mu` 和 `test_mukernel` 并运行 `mukernel`。若新增源码尚未跟踪，请用 `--add` 单独带入。其他测试可能还需要额外文档、评测脚本或数据。

```sh
mu run --runtime isolated --workspace . --path CMakeLists.txt \
  --path app --path adapters --path env --path cmake --path host \
  --path include --path mukernel --path third_party --path tests \
  --path examples --path scripts --path docs/design.md \
  --path benchmarks/decision/peer.c --path benchmarks/decision/replay.c \
  --path benchmarks/decision/wire.c --output /tmp/mu-change.patch \
  -- '检查指定的行为，修复问题并复测'
```

### 模型如何得知副本的范围

宿主从实际带入的文件和本次选择生成 `input_selection`。首次运行和续做时，模型都能在首条 USER 消息中看到它。副本后续的增删不会改写初始选择。

| 字段 | 说明 |
|---|---|
| `tracked_directories` | 至少带入了一个跟踪文件的目录选择器。重叠时只保留最外层。默认全选或选根目录时用 `.` |
| `tracked_files` | 未被上述目录覆盖的已选跟踪文件，包括自动带入的根规则文件 |
| `added_files` | 用 `--add` 显式加入的未跟踪文件，即使位于所选目录内也单列 |

例如，逐份选入三个文档时，当前副本里看到的三个文件不能说明在宿主上选 `--path docs` 也只会得到这三份。目录选择本身也不能证明宿主和副本内容相同。该字段不列出被排除、已删除或未选入的路径，不携带验收命令，不改变执行权限。

选区对象超过现有附件上限 98,304 字节，或在保留任务、规则和续做证据后放不进 262,144 字节的日志记录时，`input_selection` 只含 `unavailable` 及原因。若连该说明也放不下，准备阶段停止。升级时须同步更新宿主脚本和客机 worker，旧部署可能没有此字段。

## 模型失败后保留工作

默认情况下，一次模型生成失败就停止开发。若已有工作能安全冻结，μ 仍会对当前 `/workspace` 执行指定验收并展示可重建差异。即使验收通过，`delivery` 仍为 `incomplete`，`stop` 为 `model_failure`，退出码非零。临时目录中的实验不会自动成为补丁。

若希望模型失败后在同一客机再做一次，可以在启动时提供独立的续做指令。以下示例适用于满足输入上限的小项目。

```sh
mu run --runtime isolated --workspace . --requests 20 \
  --on-model-failure '核对已完成的修改和临时构建结果，继续原任务并复测。' \
  -- '修复上传进度的最终确认值，并验证结果'
```

指令与原任务各自最多 16384 个 UTF-8 字节。只有首次运行收到模型回复并提交失败决策，日志和动作已结算，剩余费用、请求、步骤及时间都允许时，才使用这条指令。续做在原租期内重新读取规则，带入原始目标、最近的动作和结果、终止记录及可取得的文件版本证据。交接受[提交层](../app/coding/submission.c)的 98,304 字节附件上限约束，超限时可用记录号和原文长度代替可选正文。必要证据仍放不下时停止。工作区、`/scratch` 和 `/tmp` 保留，先前的模型私有历史、进程和批准不继承。没有自动重放命令或采用截断回复中的操作。新运行的每个动作仍须经过原有授权检查。

`model_failure` 记录 `run`、该次运行内的 `request`、累计派发次数 `dispatches`、[适配器分类](providers.md) `code` 和是否已允许续做 `continuing`。例如 `length` 表示模型明确报告生成达到长度上限，`protocol` 表示回复结构不符合协议。仅凭 token 用量无法区分。续做会单独报告后续派发和结果，`observation` 用 `run` 和 `request` 共同定位。第二次失败不再续做。取消、连接中断、未决操作或清理失败都不能触发续做。准备交接或重新核对版本失败时，任务停止，可能没有可审阅的差异。

模型传输失败时，Mac 入口输出 `transport_failure`。其中 `code` 区分 HTTP 拒绝、超时、回复中断、空回复等原因，`status` 是已取得的 HTTP 状态码，`attempts` 是本进程累计的 HTTP 尝试数。状态码为 0 表示未取得状态，不能据此断言请求未发出。`status=200` 也可能伴随不完整的正文。入口不转发错误正文，停止推理和开发。若传输失败已确认且控制通道仍可用，客机仍可冻结此前的修改，独立验收并供你决定是否导出。没有 `cleanup` 时仍须标明缺少客机内清理回执。

控制器读取一行数据时，会区分模型通道（`model`）和客机通道（`guest`），分别报告通道关闭、消息过长或不完整。传输失败和通道错误都不会启动续做。

## 执行环境

候选树在 `/workspace`，`/scratch` 和 `/tmp` 跨命令保留，核验用另一份临时目录。构建产物应放在临时目录。每条命令执行后，执行端回收启动进程、清空独占控制组，确认可再次使用工作区。只有与发布的失败观察相关联的回执可以结束一次未决操作。超时仍是失败，可能已经写入了部分内容。模型决定下一步做什么。取消、回收失败或丢失回执不会自动重试。

自主开发与独立验收均能运行需要伪终端或进程信息的程序。每条命令使用独立的进程视图和伪终端。部署者须按[开发环境的信任边界](repository-runtime.md#m7--自主开发副本)准备一次性客机并重新构建镜像。手工受限入口保持原来的设备范围。

## 任务预算

`--budget-cny` 限制本机按用量计算的金额，`--work-seconds` 限制自主开发时间。两个选项可以单独使用，也可与请求、步骤限制同时使用。任一生效就停止相应工作。启动时查看 `start` 中的实际限额。续做使用同一份余额。

### 费用

金额为正数，以元为单位，最多八位小数。控制器使用整数记账，单位为一亿分之一元。按 [DeepSeek Flash 公开高峰价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)固定计价，每百万 token 缓存命中 0.04 元、未命中 2 元、输出 8 元。此费率与本地对照账本一致，未计入折扣。服务端调价后应先复查费率，实际扣费以账单为准。对照实验仍由外层独立计量。

- 每次发送前须预留 1,048,576 个未命中输入 token 的费用（2.09715200 元）及本次输出上限对应的费用。模型规格以 1M 表述，费用采用较大解释，输入准入则采用[较小解释](native-chat.md#模型窗口与估算)。预留不直接计入累计费用。
- 省略 `--max-tokens` 时固定预留 65536 个输出 token，每次共需 2.62144000 元。指定数字时按该数字固定预留。余额不足就停止。
- 如需按余额调整，可同时使用 `--budget-cny 3 --max-tokens auto`。每次从余额中扣除上述输入预留，再按每个输出 token 0.000008 元向下取整，最多 65536 个。例如还剩 2.50 元时可预留 50356 个。至少需要 2.09716000 元才能派发，此时仅够 1 个输出 token。较小的额度仍可能导致截断和实际扣费。只想接受固定输出容量时请指定数字。
- 收到回复即按 `usage` 结算，包括被截断或之后不被采纳的回复。缺少整个缓存拆分时按全未命中计。首次预留不足时在读取项目内容前拒绝。此后不足则以 `cost_budget` 停止新推理，已获准的动作还须满足时间和步骤限制。
- `cost` 列出 `spent_cny`、`remaining_cny`、`reservation_cny` 和 `unresolved_cny`。用量缺失、字段重复、计数越界或矛盾时，标记 `usage_unresolved`，保留未结算金额，丢弃本次回复中的动作。传输失败且无法证明未发送时同样保留预留额。只有明确在 HTTP 前过期才释放这次预留。两种失败均禁止自动续做。

### 请求与模型容量

- `--requests N` 限制整个任务的模型派发次数，允许超过 70。仅在费用和请求数都未指定时，保留原默认 70 次，避免旧命令隐式扩大授权。模型派发、HTTP 尝试和实际 token 用量分别记录。
- `--steps N` 计入已提交的决策与动作结果。未指定时，按每次决策至多 8 个动作计算可达上界。只有费用预算时，内部计数以日志可表示的最大正整数为界，模型不显示这两个工程上限。内存、原生历史、磁盘及客机租期仍各自有界。
- `start.task.tokens` 是任务的输出上限，`dispatch.max_tokens` 是本次派发的实际额度。`auto` 模式下，`start` 和已结算的 `cost` 中的 `max_tokens` 与 `reservation_cny` 表示下一次所需额度和金额，余额不足时列出最低要求。未结算时显示被占用的额度和金额。Flash 公布的最大输出为 384K。μ 还受 8 MiB 原生请求、1 MiB 回复、64 KiB 归一化输出等独立字节容量约束。token 上限不能保证任意回复都能容纳。

### 时间

控制器在启动客机前按本机单调时钟计算有效开发时间。`start.work_seconds` 是用户指定的秒数，`work_ms` 是当时有效的剩余毫秒数，`work_limit` 标出最早生效的边界。

- `user` 从启动客机前计时。独立验收、清理和人工审阅另计。
- `lease` 来自独立执行的客机硬租期 900 秒。控制器还把启动时间算在内，为 relay 等待 worker 退出留 5 秒，指定 `--verify` 时再留 180 秒。完整构建配置为 4 个 CPU、768 MiB 内存和 160 MiB 临时盘。用户给出更长时间不会延长租期或自动启动另一台客机。
- `outer_deadline` 来自外层评测的整项截止时间。除客机内预留，另扣清空控制组、回收进程、卸载和发送回执各 5 秒，退出虚拟机 15 秒，以及每次 Git 重建的 30 秒。预览重建一次，指定输出时再留一次导出复查。对照实验沿用完整 120 秒模型窗口与完整命令窗口的准入规则。

日常入口在每次发送前取剩余开发时间和 HTTP 超时 120 秒中的较短者，Mac 在读完请求后再次检查。单条 Bash 默认上限 120000 毫秒，`--command-timeout-ms` 至多 180000。每条命令分别取该上限与剩余时间的较短者，客机从请求授权前开始计时。启动前超时没有进程，启动后超时仍可能有修改。两者都须确认环境已清理。时间不足拒绝动作后，同批余下动作停止，被拒绝的自测不覆盖已有结果。通信、回收和正进行中的文件操作可能越过工作截止点。硬中断仍可能丢失尚未冻结的副本。

### 模型收到的事实

原生请求仅在最后一条任务、证据或工具消息中附带 `budget`。其中 `requests_after_this` 与 `steps_after_this` 已扣除本次决策，未扣除尚未提出的动作。`work_ms` 是准备该次决策时的快照。若启用金额限制，`remaining_cny` 是本次预留前的余额，`reservation_cny` 是单次预留。`auto` 还提供本次 `max_tokens`。模型可以自行决定如何使用这些资源，实际执行仍由宿主控制。

## 观察和交付

开发时可在 `/scratch` 或 `/tmp` 保留跨命令和续做使用的构建产物。指定 `--verify` 后，μ 在候选封存、差异检查通过后回收这些临时文件，再准备验收副本。验收命令从空临时区开始，需要的输入应在候选源码或工具链中。若回收或准备副本失败，会报告 `review_failed`，验收没有运行。

`observation` 输出命令、退出事实、耗时、输出和变更路径。`version` 是整棵文件树的内容摘要。`revision` 随观察到的文件变化增加。即使恢复为旧内容，也不会把过去的测试当作复测。命令执行中临时修改再还原的状态无法通过两次采样识别。保留终端记录时注意其中可能有项目原文。

隔离入口给 Bash、写文件和精确编辑的结构化结果附上 `workspace`。客机在执行停止后、Host 发布前对同一请求采样一次。模型在工具结果中看到 `request`、`revision`、`version` 和 `before_equals_after`。终端只在观察发布后收到相同的采样及路径清单。两端的检验范围都是文件名和内容，排除临时目录。回查历史观察不会重新采样或执行命令。

采样无法确定版本时，`version` 为 `null`，`version_error` 给出相对路径和原因。可能的原因包括超出清单限制、文件或子目录不可读、路径不符合交付规则（例如 `.pytest_cache`）或普通文件模式超出 `0600` 和 `0644`。两次采样只要有一次未知，`before_equals_after` 就为 `null`，包括清理后第一次恢复已知版本时。模型可以利用这份诊断清理产物，恢复后需要重新测试。已知版本仍须通过最终的差异与交付检查。根目录不可访问、内部 I/O 错误或隔离与回收失败仍会停止任务。

| 最终状态 | 含义 |
|---|---|
| `verified` | 指定的独立检查在冻结副本通过 |
| `self_tested` | 当前修订上的显式自测通过，没有独立验收 |
| `unverified` | 当前修订没有适用的自测或验收 |
| `failed` | 独立验收失败，或未独立验收且有未解决的当前自测失败 |
| `incomplete` | 任务、回收或交付未完成，核对已输出的回执 |

独立验收只证明指定命令和期望输出匹配。预算耗尽后，`exhausted` 标出 `request_budget`、`step_budget`、`cost_budget` 或 `time_budget`。时间拒绝发生在首次模型派发前时直接停止。已派发过模型、没有未决操作且记录完整时，仍可冻结当前版本并核验。只有客机正常退出、[清理回执](restricted.md#清理回执)确认成功、补丁在本地重建一致后才可确认导出。即使核验一项为 `passed`，整个任务仍为 `incomplete`，退出非零。取消或无法安全收尾时不提供该路径。

Bash 的可选 `test=true` 表示模型把这条命令作为自测。仅记录前后文件相同的检查。工作目录、命令和输入日志范围（`evidence` 的 `job`、`stream`、`offset`、`length`）都相同时，复测才覆盖前次判定。未指定输入日志的命令单独计。指定日志时，`disclosure` 必须确认已完整采样且已准备对应范围。披露回执缺失、范围不符、未确认或意外出现时，该项自测判为失败。回执只证明输入已准备，不证明命令实际读取了它。输出截断和超时详情见各次观察。自测范围由模型选择，不能据此推断需求覆盖率。

用 `--verify '命令'` 指定在独立只读副本上通过 `/bin/sh -ec` 运行的验收，默认要求退出码 0 且两个输出流为空。用 `--expected` 给出精确的预期标准输出。CLI 在启动客机前拒绝空命令、单独的 `--expected` 和超过 [2048 字节](repository-runtime.md)的预期输出。客机在首次模型调用前检查命令参数和输出上限。

验收结果同时列出实际输出、缺失量、退出情况和核验阶段耗时。未指定验收或验收失败仍可审阅和导出可重建的修改。验收失败时 CLI 返回非零。若无法冻结或完成候选审阅，`stop=review_failed`，交付状态为 `incomplete`。只有独立验收实际得出失败结论时才报告 `verification=failed`。

`review` 展示操作和逐行转义的补丁。`--output` 须指向项目和部署目录之外的新文件。导出须确认本次差异和目标。主机会在干净副本重建补丁，比较整棵树，重新检查本地输入和新增路径后创建文件。没有 `--output` 时只预览。选中的输入发生变化或新路径已被占用时停止。若输出 `publication_uncertain`，先检查目标文件。导出后可在原输入状态运行 `git apply --check` 检查适用性。

### 历史差异

如果一次编辑完成后，下一条命令在项目中留下不可交付的构建产物，最终树仍可能被拒绝。此时查看 `cleanup` 和 `delivery` 之间是否有 `previous`。这是上一次树变化前已有观察记录的完整差异，基线是本次实际带入的文件。`run`、`request`、`revision` 和 `version` 对应变化前最后一条观察。`patch` 是 JSON 转义的 UTF-8 补丁，`sha256` 对应解码后的补丁字节。保留终端记录时注意它可能包含项目源码。

历史版本没有经过本次独立验收，`verification` 为 `not_run`。最终任务仍以 `review_failed` 和 `incomplete` 停止。不会自动忽略文件、回滚、启动验收或通过 `--output` 导出历史版本。

客机复用动作前的整树采样，只有观察发布并确认修订变化后才替换上一版记录。若同一条命令既写入源码又产生二进制文件，中间状态没有独立观察，无法提供这次源码修改的历史差异。撤销到输入版本后再产生构建产物，也不会恢复已撤销的修改。

变更文件的新内容合计最多 256 KiB，沿用仓库整文件补丁的容量。删除只记录路径。宿主确认候选在验收前被拒绝、清理成功、原始输入未漂移后，在临时目录生成差异并用 Git 独立重建，核对整树版本。两步共用一次 30 秒的重建额度。历史差异本身也必须符合路径、依赖、文本和 256 KiB 补丁限制。容量不足或重建失败时报告 `previous_unavailable`，不会显示部分补丁。没有已确认的较早修改、取消、连接或清理失败时不提供历史补丁。

## 部署与离线复验

在主机上，可以先通过[完整构建](build.md)运行下列非特权检查。它们使用临时 Git 工作区、合成的控制器消息和真实的 CLI，覆盖输入选择、操作回执、费用和时间限制、清理以及补丁重建。无需启动客机或连接模型服务。

```sh
ctest --test-dir build-full -R '^(env|repository_guard|isolated_entry|isolated_git)$' --output-on-failure --no-tests=error
```

使用[受信部署](restricted.md#安装受信部署与离线自检)的同版本源码构建 CLI 和 Linux 镜像。客机的 `boot.py` 启用 Store。将 app/runtime 下的 `client.py`、`isolated.py` 和 `isolated_git.py` 放在同一个受信部署目录。默认 Mac 部署使用 arm64 HVF。`x86_64` TCG 部署须明确写入 image/architecture，内容为一行 `x86_64`，提供 `qemu-system-x86_64` 和已适配 /lib 加载器的工具链。不会在两种后端间自动回退。

离线复验仅在测试部署中安装指定的本机 Fake 程序。该程序按真实工具输出决定下一步。`--offline` 使用部署中的 `model` 程序，不读取模型凭据。须保证该程序自身离线。

```sh
cp app/runtime/client.py app/runtime/isolated.py app/runtime/isolated_git.py "$d/control/"
install -m 700 tests/restricted/isolated_model.py "$d/control/model"
for mode in pass fail self selection selection_capacity request_budget step_budget review_failed prior_timeout no_prior invalid_verification development scratch_release \
            model_continue model_funded model_auto model_stop model_twice model_limit model_steps model_requests \
            cost_budget cost_unresolved; do
  python3 -IB tests/restricted/isolated_run.py "$b/mu" "$d/control" "$mode"
done
```

已备有 M6 固定 x86_64 工具链的 Mac 可使用[离线镜像构建器](../benchmarks/delivery/m7_image.py)，需要 Python 3.11 或更高版本。它检查既有本机缓存，在断网客机内编译 worker 并封装到新目录。命令在受信源码根目录运行。缺少该缓存时使用上面的 arm64 部署方法。客机中各项检查的条件见[隔离测试入口](../tests/restricted/isolated_run.py)。

```sh
d=$(mktemp -d)
d=$(cd "$d" && pwd -P)
python3 -IB benchmarks/delivery/m7_image.py "$d/control"
export MU_ISOLATED_DEPLOYMENT="$d/control"
```

上面的 `scratch_release` 用例让开发和验收先后用尽临时盘的可用空间和 inode，检查交接后能否复用这两项额度。工作区、验收副本及验收命令自身仍须放得进同一块临时盘。`model_auto` 用例通过一次授权的续做检查请求和额度是否继续累计。`prior_timeout` 和 `no_prior` 区分最终审阅失败时能否保留上一次已观察的差异。更新部署时须同时更新控制器、relay 和 worker。
