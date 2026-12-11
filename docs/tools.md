# Linux 本地工具

四个工具共用 [`mu_tool_adapter_t`](../include/mu_adapter.h) 和同一个 Host。`mukernel`、Host 和模型协议没有新增工具分支。当前提供静态集合，不提供动态插件、热注册或继承框架。

文件操作的契约由 C 代码实现，复用 Linux 文件接口；进程工具负责有界生命周期，实际编译、测试、Git、搜索和 shell 能力复用已有程序。不是通过拼接 `cat/sed/patch` 实现文件契约，也不重新实现编译器或 shell。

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

- [`local_tools.h`](../adapters/tools/local_tools.h)：完整 C 契约与四工具构造器。
- [`read_file.h`](../adapters/tools/read_file.h)：既有只读构造器，仍只注册 `read_file`。
- [`workspace.h`](../adapters/tools/workspace.h)：应用复用的完整文本快照；不调度工具、分配堆内存或保留句柄。
- `local_tools.c`：不可变元数据和静态分派，工具名称只有一个路由来源。
- `file_ops.c`：共享工作区目录、读取、精确编辑和文件提交。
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

## CLI 权限

只传 `--allow-read` 时，入口仍为原只读工具集。

新增 `--allow-write`／`--allow-exec` 会装配四工具集合，但这两个开关**仅允许出现确认提示，不自动批准动作**。未开启对应开关的动作即使已注册也被拒绝。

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

`--allow-read` 还授权应用在任务开始时读取并发送工作区根 `AGENTS.md`，最多 16384 字节。文件缺失正常继续，其他错误在推理前失败；不加载父目录／嵌套规则。`app/context.c` 将任务与规则封装为 user 输入，不将规则作为执行授权。工具集合本身不加载规则，具体策略见[设计第 9.3 节](design.md#93-根工作区规则与初始上下文)。这些能力已离线验证，且已在 DeepSeek 指定模式的真实 C 修复中使用（计划第 19 节）；不能推及其他模型或任意任务。

## 工具语义

### read_file

```json
{"path":"src/main.c","offset":0,"length":4096}
```

沿用已有范围读取契约：偏移与长度是字节，结果提供 `path/offset/bytes/more/content`；不隐式扩大 UTF-8 范围或把部分内容冒充全文。详见头文件。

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

### 文件提交及失败

- 参数为严格 UTF-8 JSON，拒绝重复键与嵌入 NUL。文本判定为无 NUL 的合法 UTF-8，不做 MIME 检测。
- 相对路径最长 1023 字节，无绝对／点／空分量或符号链接；目录描述符锚定遍历，最终文件先以 `O_PATH` 检查，再通过 proc 重开同 inode。
- 修改仅接受普通、单链接、有效 UID 所有且所有者可写的文件。首版拒绝扩展属性／ACL、set-ID／sticky 位，不默默丢失这些属性。临时文件若继承了目录默认 ACL，也在写入内容或扩大权限前拒绝，不把继承 ACL 带到替换后的目标。保留普通权限位和组；新文件显式设为 0600。
- 同目录临时文件完整写入并同步后替换，成功替换后同步目录。创建使用 `renameat2(RENAME_NOREPLACE)`；不支持时失败，不降级为会覆盖既有文件的实现。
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
| `change` | 准备的前／后内容字节数与前缀预览；可能为 null。只有结合 `applied` 才能判断是否提交 |

预览每侧最多 2048 个完整 UTF-8 字节，`preview_truncated` 明示省略，不截断实际写入数据。它不是可应用 patch，也不是任务累计差异。`applied=true` 后的同步／关闭／取消错误不能伪装成未修改；`applied=null` 不自动重试，须先核验实际文件。工具不会回滚已经发生的替换。

### run_process

```json
{"argv":["ctest","--test-dir","build","--output-on-failure"],"cwd":"."}
```

两个字段都必需。argv 为 1..64 个字符串，程序名非空且最长 1023 字节；其他参数允许空字符串。cwd 为 `.` 或工作区内相对目录，无符号链接／点路径穿越。不隐式解释 shell、环境变量或重定向。确有 shell 需求时显式调用 `bash --noprofile --norc -c ...`，使用同一进程生命周期实现。

- 无斜杠程序只在 `/usr/bin`、`/bin` 查找；可以明确指定其他程序路径。
- 初始环境只有 `PATH=/usr/bin:/bin`、`LANG=C`、`LC_ALL=C`；不复制父进程环境或 API key。程序仍可自行加载配置、访问文件或派生其他环境。
- stdin 来自 `/dev/null`；stdout/stderr 同时消费。每流捕获前 2048 字节，超限仍排空并分别标记截断，不死锁或无限增长。
- 输出采用可逆 `escaped-bytes`：保留 ASCII 可打印字节及 LF/CR/TAB，反斜杠加倍，其他字节为 `\xHH`。二进制或被截断的 UTF-8 片段不会变成非法 JSON。
- 子进程建立专属进程组。超时／取消先 TERM，200 ms 后 KILL；额外清理预算 1000 ms。直接子进程正常退出后也终止仍在组内的后代，不支持后台服务。
- 先向组发送终止信号，再回收组长，避免回收后继续用可能复用的数字 PGID 发信号。只对直接子进程执行 wait；不承诺任意提权后代都可被当前权限终止。外部代码不能代替适配器回收这些子进程。
- 主动脱离进程组的后代不受控制。它们持有管道时有界关闭，并标记 `output_incomplete`，不无限等待 EOF。该标志描述管道是否完整读至 EOF，不保证被终止程序原本打算产生的全部输出都存在。
- 回收失败保留实例；Host 失败且不恢复执行，调用方须保留配置并显式关闭。CLI 最多再尝试一次清理，不因此重放命令。

正常结果包含 `started`（已 fork，不证明 exec）、`launch_errno`、直接子进程的 `exit_code`／`signal`、超时／取消、输出／截断／不完整标志及 `error`。启动失败、非零退出或信号退出形成 ERROR 观察；早期参数、取消或结果内存失败可能是有界纯文本诊断。退出 0 仍不是用户任务成功证明。

**平台要求**：文件工具依赖 Linux `O_PATH` 与 `/proc/self/fd`，创建要求 `renameat2(RENAME_NOREPLACE)`；进程要求允许 `close_range(2)`（Linux 5.9+）以关闭其他继承描述符。缺失／被阻止时明确失败，不用软 fd 上限循环冒充“已关闭全部描述符”。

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

审阅复杂差异、搜索、编译和测试复用已有程序，不新增专用 diff 引擎。`git diff` 默认比较工作区与 index，不包括未跟踪文件，也不能区分用户原有修改和本轮修改；审阅时必须明确基准与未跟踪文件范围。通用执行仍须逐次授权，不凭命令名称自动判为只读。

离线证据包括真实临时文件、故障注入、真实子进程、伪终端确认，以及同一个 `mu_host_run` 中的 Fake 模型闭环。模型必须先从读取结果取得数值、观察真实 C 测试失败，再修改并复测；最终由工作区外固定 oracle 独立编译和执行。详见[实施计划第 17 节](implementation-plan.md)。第 17 节实施当时没有真实模型调用，历史只读成功不追溯为新工具的真实编码验收。随后第 19 节记录了独立授权的 DeepSeek 真实任务：读取、失败测试、精确编辑、复测、报告创建，四次写入／执行申请逐一审阅后才输入新的 yes；测试、头文件、Makefile 和根规则不变，外部 oracle 各通过 1007 个案例。另有 CLI 在途 HTTPS Ctrl-C 的退出 130／无工具动作证据。工作区外 oracle、受审查命令和模型总结均不构成沙箱；模型关于“未访问网络／未触及工作区外”的过宽表述不作为验收事实。
