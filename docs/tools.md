# 本地工具

所有本地工具共用 [`mu_tool_adapter_t`](../include/mu_adapter.h) 和同一个 Host。`mukernel`、Host 和模型协议没有新增工具分支。内建工具按应用选项选取。显式启动一个本地 MCP 服务后，可在 Run 开始前加入已校验的工具，此后本轮清单固定。进程、规则、Skills、委派、工作树和任务报告的入口见[任务操作说明](task-usage.md)。

文件操作的契约由 C 代码实现，使用 Linux 或 macOS 文件接口；进程工具负责有界生命周期，实际编译、测试、Git 和 shell 能力复用已有程序。不是通过拼接 `cat/sed/patch` 实现文件契约，也不重新实现编译器或 shell。

## 构建与装配

只构建本地工具及离线测试，不需要 libcurl、OpenSSL、账号或网络：

```sh
cmake -S . -B build-tools -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_TOOLS=ON
cmake --build build-tools -j2
ctest --test-dir build-tools --output-on-failure

cmake -S . -B build-tools-sanitize -DCMAKE_BUILD_TYPE=Debug \
  -DMU_BUILD_TOOLS=ON -DMU_ENABLE_SANITIZERS=ON
cmake --build build-tools-sanitize -j2
ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build-tools-sanitize --output-on-failure
```

工具使用仓库内已有的 yyjson；默认构建仍不包含它。CMake 库目标为 `mu_tools`，保留 `mu_read_file` 链接别名。模型构建自动包含工具，无须额外开启 `MU_BUILD_TOOLS`。

- [`local_tools.h`](../adapters/tools/local_tools.h)：完整 C 契约与本地工具构造器。
- [`read_file.h`](../adapters/tools/read_file.h)：既有只读构造器，仍只注册 `read_file`。
- [`workspace.h`](../adapters/tools/workspace.h)：应用复用的完整文本快照与有界路径补全。快照不分配堆内存，两者均不调度工具或保留句柄。
- `local_tools.c`：不可变元数据和静态分派，工具名称只有一个路由来源。
- `file_ops.c`：共享工作区目录、读取、精确编辑和文件提交。
- `discovery.c`：按目录描述符遍历和字面文本检索，共用文件模块的稳定读取。
- `process.c`：argv、输出、信号、期限和进程回收。
- [`app/approval.h`](../app/approval.h)：参考 CLI 的逐次确认策略，不是工具或内核授权。

已有模型、Host 配置与存储的调用方可这样装配：

```c
#include "tools/local_tools.h"

mu_local_tools_config_t local = { workspace, 120000 };
mu_tool_adapter_t tools = mu_local_tools(&local);
mu_host_run(&host_config, &model, &tools, &storage, task, &result);
```

构造器不分配、不执行 I/O；配置与工作区字符串保持有效至成功关闭。Host 仍须授权每次动作。集合只打开一个文件上下文，进程资源在获准执行后创建；不把多个任意适配器的 `open/close` 简单拼接。增加工具需要实现及静态装配，并评审其资源生命周期，不修改内核或通用 Host。

## 工作区身份

工作台在选择工作区时记录目录的设备号和 inode。后台线程打开目录时，路径可能已经指向别处。读取根规则、装配每回合的工具、执行用户 Shell 和路径补全都在访问子项前对实际打开的目录描述符做同一检查。身份不符或检查失败会中止本次打开。已成功打开的工具继续使用同一个目录描述符。无法由此保证文件内容不变，调用方仍须协调并发改名和写入。

使用 `mu_local_select` 时先将 `mu_local_selection_t` 清零，再设置 `config` 和可选的 `expected`。身份和路径需保持有效到关闭成功。`mu_shell_config_t.identity` 将设备号和 inode 放在同一结构中。`mu_workspace_read_text` 与 `mu_workspace_complete` 的第二个参数现在是可空的 `const mu_workspace_id_t *`。仅指定路径时传 `NULL`。`mu_workspace_read_text` 还在倒数第二个参数返回实际目录身份，可传 `NULL` 放弃该输出。单任务 CLI 从根规则读取取得身份，即使规则不存在也保留，后续工具、日志和召回使用同一身份。原有 `mu_local_tools`、`mu_read_file_tools` 构造器保持路径契约。更新调用方后需重新编译。

## CLI 权限

`mu run --allow-read` 允许按路径读取并发送适用的项目规则。默认 Decision 还提供同一任务内的只读回查。`--allow-search` 另外允许 `find_paths` 枚举路径和 `search_text` 扫描文件内容，向提供方发送相对路径、片段和扫描状态。该权限默认关闭，独立于写入和执行。工作台先选好模型，用 `/permissions none`、`/permissions read`、`/permissions search on` 只开审阅。设置不会保存权限，切换已有模型后须重新开启检索。

`--allow-write` 增加 `write_file` 和 `edit_file` 两项声明，`--allow-exec` 增加 `run_process`。两个开关**仅允许出现确认提示，不自动批准动作**。单开一项时，三项变更与执行工具都保留注册，参数合法的禁用动作得到 `DENIED`。未知名称和非法参数得到 `ERROR`。写入、执行、检索均关时，原只读构造器只注册 `read_file`。

每次写入／编辑／执行均在同一个前台、规范模式终端上显示工具名和完整参数；Unicode 按 JSON 转义显示，避免控制字符或双向文本隐藏路径／命令。只有新输入的完整 `yes` 行授权当次动作。旧排队输入在显示前清除；其他回答、EOF、五分钟等待超时均拒绝。非交互 stdin/stderr 不提示、不打印动作正文、不自动放行。终端／I/O 故障使本轮停止，而不是继续调用模型。

命令形式如下；**执行它会发送真实模型请求**，需要另行确认服务、模型、数据范围和预算。它是使用示例，不是新一轮调用授权；第 19 节记录的是已经完成的受控验收：

```sh
# Use only explicitly authorized provider, model, workspace and request budgets.
mu run --provider "$MU_PROVIDER" --model "$MU_MODEL" \
  --workspace /absolute/authorized-workspace --allow-read --allow-write --allow-exec \
  --command-timeout-ms 120000 --requests 6 --steps 16 -- \
  'Inspect the project, fix the specified defect, run its tests, and report actual changes and evidence.'
```

`--command-timeout-ms` 只有开启 `--allow-exec` 时可指定，范围 1..3600000 毫秒，默认 120000。这是首版同步交互命令的本地等待预算，不是算法所需阈值、性能推荐、计费限额或安全隔离。

`--allow-read` 还授权应用在任务开始时读取并发送工作区根 `AGENTS.md`，最多 16384 字节。文件缺失正常继续，其他错误在推理前失败。`app/context.c` 将任务与根规则封装为 user 输入。应用启用 `directory_rules` 时，`read_file` 还会沿目标路径返回规则变化，文件写入及进程工作目录在审批前后复核。规则不授予权限，见[设计第 9.3 节](design.md#93-根工作区规则与初始上下文)。计划第 19 节的真实 C 修复只验证了当时的根规则，新增目录策略目前只有离线证据。

## 操作清单

- CLI 的 `--activity` 和工作台的 `/activity` 只读取已结束 Run 的 Host 记录。没有工作区对照扫描，不调用 Git，不认领原有修改或未跟踪文件。已归档的主记录从本次 Store 按编号分批读取，暂存的正文空间上限为一个任务正文池。读取失败会标记清单不完整，保留原有停因和取消退出码。不会混入摘要请求、任务正文、工具参数、文件内容或私有模型信息。
- 启用写入的 CLI 主任务正常完成时，默认核对本轮已提交的文件替换和进程返回。确认有 `applied=yes` 后，如果文件或命令证据不完整、最后一次替换后没有正常返回的 `run_process`、或最后一次正常返回为非零，则在 stderr 提示尚不能确认验证。核对无法完成时单独提示证据不可用。提示不含路径和参数，不向模型发送消息，不主动执行检查，不改变协议完成判定。开启清单时共用一次读取，显式清单生成失败仍按原规则返回错误。无提示不能证明执行了正确的检查。
- 通过 `turn/model/action` 对齐提议和观察，`request` 是动作请求号，CLI 单次任务的 `turn` 固定为 0。已批准的修改从结果中取路径，控制和非 ASCII 字节用 `\xHH` 表示。仅有提议不能推断已经执行。即使状态为 error，`applied=yes durable=no` 也表明已经替换，`applied=unknown` 须先核对。未提交结果单独标记 `uncommitted`，不参加已提交汇总。
- `forked` 表示子进程已创建。`child_exit` 与 `launch_errno` 分开，已知启动失败、取消、超时、信号终止或错误不明的结果不算命令正常返回。普通非零退出会保留。
- 同一回合的 `cwd` 与有序 `argv` 完全一致时，`prior_same_command` 给出上一次返回的请求号，忽略 JSON 空白和字段顺序。只在生成报告时使用一个任务池的额度记住至多 128 组、512 KiB 的不同命令。超出或无法解析时未建立的关联显示 unknown。
- `last_replacement`、`last_returned_command`、`last_rerun` 的 0 表示未见相应已提交事实。`command_after_replacement` 只比较返回命令和替换的请求顺序，`rerun_exit` 单列最后一次重复命令的结果。对照审批请求号或工作台 `/tools raw` 识别具体测试和最近结果，不能推断所有命令都是测试，进程间接写入范围未知。独立验收需要另外的检查器。显示清单不改变授权、请求次数或模型历史。

## 工具语义

### read_evidence

单任务 CLI 在 Decision 和 Checkpoint 模式下提供该只读工具。传入当前 `mu_decision` 的 `source_revision` 和一条列出的 `record`，取回那次观察的原始输出。它不读取当前文件，也不重做此前的操作。回查仍经 Host 校验和授权，成功不改变旧操作的结果。每个请求只使用自己的绑定，Checkpoint 在两次重建之间可将同一份历史快照绑定到新请求。其他模式和多轮工作台不注册该工具。详见[证据寿命](memory.md#122-证据寿命与边界)和[分段追加](memory.md#13-checkpoint-分段保留原生交互)。

### read_file

```json
{"path":"src/main.c","offset":0,"length":4096}
```

偏移与长度按字节计，`length` 是单次返回上限。成功结果提供 `path/offset/bytes/more/content`。仅当 `more=true` 时附上 `next_offset`，即 `offset + bytes`。若末尾切到 UTF-8 字符，至多留出 3 字节，下次从该字符开头续读。请用返回的偏移，按请求长度递增可能跳过字节。

只额外探测至多一个字节，不返回该字节。已知的非法字节或末尾残缺字符会使本次读取失败，未读后文的编码要在后续读取中验证。恰好从文件末尾读取得到空内容和 `more=false`。下一次读取独立执行，文件变化后应重新定位。

执行失败时，观察状态为 ERROR。输出为 JSON，`code` 标识原因，`error` 是供调用者阅读的说明，`cleanup_error` 保留独立的 `none`、`file_close` 或 `directory_close`。失败不返回路径、内容或部分结果。旧版普通错误为纯文本，关闭故障对象没有 `code`，读取旧记录时应保留原文并将分类视为未知。Host 在执行前拒绝授权或判定参数无效时仍返回原有观察。

| 分类 | 可据此判断的事实 |
|---|---|
| `read_open` | 无法按授权范围打开普通单链接文件。不能据此判定路径一定不存在 |
| `read_directory` | 已检查的路径末项是目录。只报告类型，不枚举子项，不重新解析路径或跟随链接。列出子项需要另行授权 `find_paths` |
| `read_offset` | 偏移超过观察到的文件长度。仅此类错误携带 `size_bytes`，实际打开读取后才能返回长度 |
| `read_nul` | 指定区间含 NUL。读取工具仅支持文本。其他操作仍需单独授权 |
| `read_utf8` | 起点在字符内部、非空范围放不下首个完整字符，或检测到非法 UTF-8。不能直接推断整个文件的编码 |
| `read_changed` | 读取期间文件元数据发生变化，已有偏移可能失效 |
| `read_cancelled`、`read_io`、`read_close`、`read_resource`、`read_arguments` | 分别为取消、读取或复核失败、关闭失败、结果资源不足、执行阶段解析参数失败 |

### find_paths

```json
{"directory":".","pattern":"**/*.c"}
```

- `directory` 是工作区内相对目录，原始长度 1 到 1023 字节。两个检索工具都接受重复的前导 `./` 和单个尾斜杠。`./` 和 `.` 表示根，`./src/` 与 `src` 返回相同的路径。其余组件仍禁止空名、`.`、`..` 和隐藏目录。
- 模式只匹配条目名，区分大小写。`*` 匹配任意子串，其他字符按字面。可选的 `**/` 前缀开启递归，之后为 1 到 256 字节的单段模式。只列一层时用 `*`。参数 JSON 最多 8 KiB。
- 按每层名称的字节序、先父后子的深度优先次序返回 `matches`。每项有工作区相对 `path` 与 `type`（`directory` 或 `file`）。只包括非隐藏目录及普通单链接文件。点开头的名字、符号链接、硬链接和特殊文件不命中，计入 `excluded`。不读取忽略规则，非隐藏的构建产物也可能被列出。
- `find_paths` 和 `search_text` 递归时遇到名为 `node_modules` 的目录，计入遍历额度并停止向下查找。`find_paths` 仍可列出目录本身。结果的 `node_modules_pruned` 统计未进入的这类目录数，`complete` 只适用于本次范围。要搜索依赖，请把 `directory` 指向 `node_modules` 或其中的目标包。内部嵌套的同名目录仍按相同规则处理。单层列举、显式读取、名称相似的目录和同名普通文件不受影响。
- 限制从样例和既有观察预算推导。本仓约 200 个可见文件。每次至多枚举 4,096 个候选条目（计隐藏项，不计点和双点），整个遍历共用 1 MiB 名称区，目录深度含起点至多 16。结果最多 128 条，按每项平均 256 字节估算，同时检查编码后含状态的实际 32 KiB 上限。仅输出完整条目，保留 6,656 字节给可能逐字节转义的首个缺口路径、原因和计数。遇到条目上限只能排序已见的子集，需缩小起始目录。
- 只有 `complete=true` 才可在约定范围内报告没有命中。`scanned` 计首次枚举项，`skipped` 报告过长、不可表示或不可访问的项数，跳过一个目录可能遗漏整棵子树。`first_gap` 给出首个缺口的路径与原因，无法编码名称或遇到扫描上限时指向所在目录，完整时为 null。`entry_limit`、`depth_limit` 和 `truncated` 分别表示扫描、深度和结果上限。无法打开起点、检测到并发变化、取消、读取或清理失败则丢弃该次结果，返回工具错误。Host 只把取消后的结果当作未提交诊断。
- 两个检索工具遇到关闭失败都返回 JSON 错误对象，`cleanup_error` 为 `file_close` 或 `directory_close`，不返回部分命中。其他扫描错误保留纯文本说明。
- 复用已固定的工作区目录，后续按目录描述符逐项打开，拒绝符号链接。正常遍历在返回前以原条目数为界复核可见名称和目录元数据。嵌套起点再按原路径核对目录身份。系统调用之间协作取消。并发修改无法提供整个工作区的原子快照，使用者应串行化非协作写入者。挂载点与同 UID 隔离须由部署环境处理。

### search_text

`scanned` 统计遍历到的目录项，`files_searched` 只统计已经取得可用文本并进入字面匹配的文件。空文本也算一个，多处命中仍只算一个。完整搜索未命中时，`hint` 帮助区分没有可检索文件和已有文件但未找到该字面串。前者应检查起始目录与文件名过滤条件，后者可缩短关键词或转读源码。不完整搜索保留缺口信息，不根据计数推断不存在。

```json
{"directory":".","query":"mu_host_run(","file_pattern":"*.c"}
```

- 沿用 `find_paths` 的目录、排除项、顺序、取消和预算。递归搜索区分大小写的字面串，1 到 256 个 UTF-8 字节，不允许空串、NUL、CR 和 LF。按字节位置报告重叠命中，无正则、大小写折叠或 Unicode 归一化。
- 三个参数均必填。旧调用若要维持原范围，补上 `"file_pattern":"*"`。它只匹配文件名，长度 1 到 256 个 UTF-8 字节，只识别 `*` 通配，不含斜杠。目录无论名称都参与递归和条目计费。名称不匹配的普通文件不打开、不消耗读取额度，也不算扫描缺口。`complete=true` 只证明本次目录和名称范围内的扫描完整。
- 每条命中带 `path`、`type=file`、从 1 开始的 `line`（LF 换行）、从 0 开始的绝对字节位置 `match_offset` 和同一行的 `snippet`（命中两侧各至多 64 字节）。
- 将 `path`、`offset`、`length` 原样交给 `read_file` 可读取附近代码，范围允许跨行，最长 4096 字节。新范围从命中前至多 2048 字节开始，两端向内对齐 UTF-8 字符边界。后续片段完全落在该范围内时复用同一建议，按这三个字段去重即可。读取是独立动作，文件已变时需重新取证。
- 本仓样例最大可见文件约 401 KiB，可见内容约 3 MiB。单文件暂定 512 KiB，额外堆缓冲 512 KiB 加 1 字节用来发现增长。一次调用累计按文件大小计费至多 8 MiB，先计后读，非法文本也占额度。达到总额后遇到放不下的文件停止，设 `byte_limit=true`。精确用完后没有遗漏仍可完整。超大、不可读、无效 UTF-8 或含 NUL 的文件跳过并报告缺口，检测到读取时被修改则整次失败。
- 仅 `complete=true` 且 `matches=[]` 表示范围内完整零命中。已知还有匹配但超过条数或编码容量时 `truncated=true`。所有不完整结果保留 `first_gap`，需说明覆盖范围或改用更窄目录。工作台紧凑视图折叠匹配行，保留缺口和限制，`/tools full` 可查原行。

### write_file

```json
{"path":"src/new.c","content":"int answer(void) { return 42; }\n","overwrite":false}
```

三个字段都必需。`overwrite:false` 要求目标不存在；`true` 显式允许创建或整体替换。父目录必须存在，不隐式追加、创建目录或将错误转换为其他工具执行。

### edit_file

```json
{"path":"src/main.c","old_text":"return 0;","new_text":"return 1;"}
```

三个字段都必需。旧文本不能为空，必须在现有文件中唯一精确出现；重叠位置也计数，例如 `aaa` 中的 `aa` 有两处。零／多匹配不替换，不解释正则、不做模糊匹配、不在失败后整体重写。首版每次调用只修改一个文件的一处匹配；多个动作不是跨文件事务。

出现 `multiple_matches` 时，失败回执中的 `first_match_offsets` 提供当时前两处匹配的起始字节偏移（从 0 开始），不统计后续匹配。可用 `read_file` 核对两处附近代码，加入能区分目标的上下文后再提出修改。位置来自当次读取，不代表最新版本，也不能直接指定某一处写入。没有修改、没有自动重试，旧批准不会复用。

出现 `no_match` 且解码后的旧文本含反斜杠和 n 两个相邻的字面字符时，`hint` 会指出这一点。如果原意是换行，只对它进行一次 JSON 转义。也可以缩小到同一行的唯一片段。工具不会二次解码或尝试另一种替换。源码本来就包含上述两个字符时，仍可按原字节精确匹配。

### 文件提交及失败

- 参数为严格 UTF-8 JSON，拒绝重复键与嵌入 NUL。文本判定为无 NUL 的合法 UTF-8，不做 MIME 检测。
- 相对路径最长 1023 字节，无绝对／点／空分量或符号链接；目录描述符锚定遍历，Linux 先以 `O_PATH` 检查，再通过 proc 重开同 inode。macOS 先核对文件类型，再按卷和文件 ID 打开并复核目录项。
- 修改仅接受普通、单链接、有效 UID 所有且所有者可写的文件。首版拒绝扩展属性／ACL、set-ID／sticky 位，不默默丢失这些属性。临时文件若继承了目录默认 ACL，也在写入内容或扩大权限前拒绝，不把继承 ACL 带到替换后的目标。保留普通权限位和组；新文件显式设为 0600。
- 同目录临时文件完整写入并同步后替换，成功替换后同步目录。Linux 创建使用 `renameat2(RENAME_NOREPLACE)`，macOS 使用 `renameatx_np(RENAME_EXCL)`。不支持排他创建时失败。
- 提交前复核目标身份、大小、权限和修改时间。**这不是原子 compare-and-swap**；不配合的并发写入者可能进入最后检查与 rename 之间，调用方须串行化这类写入。目录移动、恶意文件系统、同 UID 对手也不在隔离保证内。
- 内容不变时不替换 inode；取消在 syscall 之间检查，不抢占阻塞文件系统。

修改结果是 JSON：

| 字段 | 含义 |
| --- | --- |
| `applied` | `true`：目标替换确认成功；`false`：本动作未替换目标；`null`：替换遇到 I/O／中断错误，结果不确定。不是“所有文件系统都未发生副作用”的标志 |
| `durability_confirmed` | 本次替换的文件与目录同步都成功；false 不等于已经丢失数据，也不将无操作视作已同步 |
| `error` | 首个操作错误；无错误为 `none` |
| `cleanup_error` | 单独保留后续清理错误，避免覆盖原始失败 |
| `cleanup_pending` | 临时文件清理仍由实例持有，后续修改拒绝，`close` 负责显式清理 |
| `change` | 准备的前后内容字节数与预览，可能为 null。只有结合 `applied` 才能判断是否提交 |

两版都不超过 2048 字节时预览保留全文。否则先找不重叠的公共前缀和后缀，各保留靠近改动的至多 64 字节上下文。两侧预览从同一字节偏移 `preview_offset` 开始，省略该字段表示 0。每侧仍最多 2048 字节，边界向内对齐 UTF-8。任一侧省略字节时 `preview_truncated=true`，大段或分散修改可能只显示第一处。预览仅供核对本次修改，不截断实际写入数据。

`applied=true` 后的同步、关闭或取消错误仍须处理。`applied=null` 时不自动重试，须先核验实际文件。工具不会回滚已经发生的替换。

### run_process

```json
{"argv":["ctest","--test-dir","build","--output-on-failure"],"cwd":"."}
```

模型可见的 `argv` 说明建议直接检查所需结果，发现差异时简短报告并以非零状态退出。例如，核对长文件时可以用 `cmp expected actual` 比较完整内容。打印文件可能只看到相同的前缀。具体命令仍由模型提议，执行前仍须校验和授权。

两个字段都必需。argv 为 1..64 个字符串，程序名非空且最长 1023 字节；其他参数允许空字符串。cwd 为 `.` 或工作区内相对目录，无符号链接／点路径穿越。不隐式解释 shell、环境变量或重定向。确有 shell 需求时显式调用 `bash --noprofile --norc -c ...`，使用同一进程生命周期实现。

- 无斜杠程序只在 `/usr/bin`、`/bin` 查找；可以明确指定其他程序路径。
- 初始环境只有 `PATH=/usr/bin:/bin`、`LANG=C`、`LC_ALL=C`；不复制父进程环境或 API key。程序仍可自行加载配置、访问文件或派生其他环境。
- stdin 来自 `/dev/null`；stdout/stderr 同时消费。每流捕获前 2048 字节，超限仍排空并分别标记截断，不死锁或无限增长。
- 输出采用可逆 `escaped-bytes`：保留 ASCII 可打印字节及 LF/CR/TAB，反斜杠加倍，其他字节为 `\xHH`。二进制或被截断的 UTF-8 片段不会变成非法 JSON。
- 子进程建立专属进程组。超时／取消先 TERM，200 ms 后 KILL；额外清理预算 1000 ms。直接子进程正常退出后也终止仍在组内的后代，不支持后台服务。
- 先向组发送终止信号，再回收组长，避免回收后继续用可能复用的数字 PGID 发信号。只对直接子进程执行 wait；不承诺任意提权后代都可被当前权限终止。外部代码不能代替适配器回收这些子进程。
- 主动脱离进程组的后代不受控制。它们持有管道时有界关闭，并标记 `output_incomplete`，不无限等待 EOF。该标志描述管道是否完整读至 EOF，不保证被终止程序原本打算产生的全部输出都存在。读至 EOF 后关闭失败单独记在 `error` 的 `_close` 类别中，保留 `launch_errno` 等独立字段。不会再次关闭可能已复用的描述符。
- 回收失败保留实例；Host 失败且不恢复执行，调用方须保留配置并显式关闭。CLI 最多再尝试一次清理，不因此重放命令。

正常结果包含 `started`（Linux 已 fork 或 Darwin 已创建子进程）、`launch_errno`、直接子进程的 `exit_code`／`signal`、超时／取消、输出／截断／不完整标志及 `error`。启动失败、非零退出或信号退出形成 ERROR 观察；早期参数、取消或结果内存失败可能是有界纯文本诊断。退出 0 仍不是用户任务成功证明。

通过参数校验后，如果打开工作目录时确认路径不存在、非目录、指向符号链接、名称过长或访问被拒绝，`error` 为 `cwd_unavailable`。此时 `started=false`、`launch_errno=0`，不会退回工作区根目录执行。描述符耗尽或管道创建失败等准备错误保留 `process_setup`，关闭失败仍报告相应的 `_close` 错误。修改目录后的新提议仍须校验和授权。

**Linux 平台要求**包括 `O_PATH` 与 `/proc/self/fd`，创建要求 `renameat2(RENAME_NOREPLACE)`；进程要求允许 `close_range(2)`（Linux 5.9+）以关闭其他继承描述符。缺失／被阻止时明确失败，不用软 fd 上限循环冒充“已关闭全部描述符”。

**macOS 实验支持**依赖 `/.vol` 文件 ID 查询、排他重命名和 `posix_spawn` 文件动作。文件 ID 不可用时明确失败。子进程只继承指定的描述符。启动和进程组取消用例见[原生工具测试](../tests/test_darwin_tools.c)。

**不是沙箱**：cwd 只限定启动位置，argv 可以访问工作区外。环境过滤和描述符清理不阻止同 UID 程序读取其他文件、凭证缓存或进程数据，也不限制网络。输出／等待预算不限制子进程的内存、CPU、文件写入量或后代数；期限也不是对阻塞 syscall 或调度延迟的硬实时保证。对不可信代码应另设容器／独立 UID／资源控制等隔离。

## 本地容量

| 项目 | 值与依据 |
| --- | --- |
| 修改／进程参数 | 完整 JSON 最多 64 KiB，与 CLI 单批动作字节预算同量级；整批仍受 Host／内核独立限制 |
| 修改所读与所生成文件 | 各最多 256 KiB；首版通过完整有界缓冲校验与重建，不做无界读入或部分原地修改 |
| 文件预览 | 每侧最多 2048 字节；与 1023 字节路径的最坏 JSON 转义共同落在 32 KiB 观察内 |
| 进程捕获 | 每流前 2048 字节；可逆字节转义后仍落在 32 KiB 观察内，超额继续排空 |
| 观察 | 每动作最多 32 KiB；沿用只读上限，Host 在授权／执行前预留，不临时扩大历史 |
| 进程默认期限 | 120000 ms，可设 1..3600000 ms；模型参数不能自行扩大 |
| 确认期限 | 每动作 300000 ms；不接受旧排队输入，不因超时自动批准 |
| 清理 | TERM 后 200 ms 升级 KILL，随后最多 1000 ms 轮询／管道清理；失败显式保留所有权 |

这些是本实现对小型交互任务选择的局部资源上限，不是经性能测量得出的最优值，也不是对整个子进程树的内存或安全承诺。参数超限、文件超限和无法预留观察时明确失败；只有标记为预览／捕获前缀的内容允许显式截断。

## 差异与验收

审阅复杂差异、通用命令行检索、编译和测试复用已有程序，不新增专用 diff 引擎。`git diff` 默认比较工作区与 index，不包括未跟踪文件，也不能区分用户原有修改和本轮修改；审阅时必须明确基准与未跟踪文件范围。通用执行仍须逐次授权，不凭命令名称自动判为只读。

离线证据包括真实临时文件、故障注入、真实子进程、伪终端确认，以及同一个 `mu_host_run` 中的 Fake 模型闭环。模型必须先从读取结果取得数值、观察真实 C 测试失败，再修改并复测；最终由工作区外固定 oracle 独立编译和执行。详见[实施计划第 17 节](implementation-plan.md)。第 17 节实施当时没有真实模型调用，历史只读成功不追溯为新工具的真实编码验收。随后第 19 节记录了独立授权的 DeepSeek 真实任务：读取、失败测试、精确编辑、复测、报告创建，四次写入／执行申请逐一审阅后才输入新的 yes；测试、头文件、Makefile 和根规则不变，外部 oracle 各通过 1007 个案例。另有 CLI 在途 HTTPS Ctrl-C 的退出 130／无工具动作证据。工作区外 oracle、受审查命令和模型总结均不构成沙箱；模型关于“未访问网络／未触及工作区外”的过宽表述不作为验收事实。
