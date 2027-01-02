# 记忆与任务交接

[任务内策略](#任务内记忆策略) · [文本记录与交接](#可选文本记录与交接) · [显式召回](#跨任务文本知识) · [本地评测](#离线策略对照与资源测量)

`mu run` 默认只保留当前任务的易失历史。必须显式指定 `--requests`，主任务与摘要共享这份额度，不继承工作台的限额。以下命令从仓库根目录执行，模型和权限配置见[命令行指南](cli.md)。

TUI 默认保留内存历史，拒绝单任务参数 `--memory`、`--store`、`--handoff` 和 `--recall`。同时编译 TUI 和 Store 后，可通过 `/sessions` 单独启用[工作台会话记录与接续](session-management.md)。两种数据库各自独立。

## 任务内记忆策略

`mu run` 默认使用 **Decision Memory**，保留最近两组原文。省略记忆参数、只写 `--memory decision` 和写 `--memory decision --memory-keep-groups 2` 效果相同。完成第三组后，下一轮请求会带上近期两组原文和从已提交观察重建的状态。默认仍不写盘，不调用摘要模型。

显式 `--memory keep` 可恢复完整历史，关闭 `read_evidence`。`--memory window` 保留原任务及最近完整交互组，可能丢失旧证据；`--memory summary` 先用独立、无工具、单决策的 Host 从原始记录生成摘要，再整体重建模型输入。四种协议均把派生记忆作为 USER 级历史数据，不回放旧原生工具调用／签名，不承诺原生推理连续性。

`--memory adaptive` 在换代时保留最近至少一组原始交互，把更早的公开记录（含提案、观察状态和全文）按顺序编码为带来源的 `mu_progress` 文本。编码结果 **不超过 8192 字节** 时不调辅助模型；超过才用同一服务和型号生成有损摘要。选择此模式即明确允许这类辅助请求，仍从 `--requests` 扣除。编码、读回或摘要失败都停止，不丢弃证据继续。重编码可能增加输入字节，并不保证节约 token 或阻止模型重复读取。

用 `--memory-keep-groups N` 调整 Decision 的保留组数。N 须为正整数，**不传** `--memory-trigger-groups`。满 N 组后再产生一组观察，就重建一次视图，保留原任务和最近 N 个完整组。它不调用摘要模型。长文件较多时可能缩短输入，短任务会多出说明和工具定义。一次回查还需要后续主模型请求。请同时看[完整请求测量](../benchmarks/decision/README.md#完整请求的代价)和[自主读文件实验](../benchmarks/decision/README.md#自主读文件)。本地小模型有过反复回查而未完成任务的情况。

`--memory checkpoint --memory-trigger-groups 8 --memory-keep-groups 2` 适用于需要连续使用多个工具的单任务。第 9 组结束后生成首份历史索引，保留最近两组原文。随后六组按原生协议追加，第 16 组结束后再次重建。回查用最近的 `mu_decision` 所列修订号与记录号。后续工具输出可能更新了文件。此模式与 Decision 共享下文容量，不调用辅助模型。较长的段会增加峰值输入，组数上限不能保证字节数或模型上下文不超限。

使用 Chat 时还可按[请求容量](#按请求容量重建)决定何时重建。DeepSeek Flash 另可显式选用 [Native](#flash-原生上下文)，同时考虑本地字节和模型窗口。

**如何选择**

先试默认 Decision。若希望在历史快照之间保留原生工具交互，可试 Checkpoint。下文用 2/1 表示超过两组后重建、保留一组。在[三类合成输入](../benchmarks/harbor/long-tasks.md#历史窗口)中，2/1 减少累计字节，3/1 保留与默认相同的累计原文组数，单次峰值更高。8/2 在[固定历史接手](../benchmarks/harbor/long-tasks.md#固定历史后的模型接手)中完成了更多编辑与验证，也明显增加了输入，尚未在三个自主任务上提高通过数。选择时需给模型上下文和协议请求大小留余量。

需要完整原文或发现模型反复查询历史时可显式改用 `keep`。希望尽量保留原文、必要时才用模型摘要，可显式选 `adaptive`。需要跨多轮合并旧证据时，可在允许辅助调用的情况下使用 `summary`，核对关键结论及来源。只有最近几组足以继续任务时才选 `window`。持久化不会自动把归档内容放回模型视图。两组真实 DeepSeek 库存核对中，`keep` 和 `summary` 都答对所有日期；`window` 仅保留最近一组时两次都重复读取，耗尽请求额度。发现类似情况，先检查记录，不要仅增加额度。另一次真实验收中，`adaptive` 完成同两组原始报告及其加长版，均无重复读取；原始版不调辅助模型，加长版各调一次。样本有限，不代表其他任务或模型。

`window`、`summary`、`adaptive` 和 `checkpoint` 必须显式给出 `--memory-trigger-groups` 和 `--memory-keep-groups`，满足 `trigger > keep >= 0`。其中 `adaptive` 和 `checkpoint` 要求 `keep >= 1`。当前投影的完整组数 **超过** trigger 才重建。一次决策及其全部动作和观察为一组，错误和拒绝也属于该组，不按任意记录数截断。以下为命令模板，真实调用须另行授权。

```sh
mu run --provider "${PROVIDER:?}" --model "${MODEL:?}" \
  --workspace "${WORKSPACE:?}" --allow-read \
  --requests "${MODEL_REQUEST_LIMIT:?}" --steps "${MODEL_STEP_LIMIT:?}" \
  --memory adaptive --memory-trigger-groups "${MEMORY_TRIGGER_GROUPS:?}" \
  --memory-keep-groups "${MEMORY_KEEP_GROUPS:?}" -- 'Answer using the authorized workspace evidence.'
```

摘要使用显式选定的同一服务／模型、独立模型状态和摘要 instructions；这会再次发送当前任务及已获准的历史证据。它不授予写入／执行／永久保存／跨任务召回权限。模型输出必须满足来源修订、覆盖范围和引用格式；格式正确不证明摘要准确。失败停止，不暗换策略、修复 JSON、放宽容量或重试。

### 按请求容量重建

普通 `mu run` 使用 DeepSeek、Kimi、GLM 或 Doubao 的 Chat 适配器时，可以试用 `--memory capacity`。工作台和受限入口不支持此选项。默认保留两组，可用 `--memory-keep-groups N` 指定正整数，不能同时传入 `--memory-trigger-groups`。例如在已有的 DeepSeek 命令中加入 `--memory capacity` 即可，模型与权限选项保持不变。

每次决策前，本地先编码当前完整请求，计入系统说明、可见工具定义、原生历史、最新反馈及 JSON 转义。**等于 262,144 字节时仍按原样发送。** 只有超过此值且有更多完整组可移出时，才按 [Checkpoint 的约束](memory.md#13-checkpoint-分段保留原生交互)重建一次。首份索引出现时才展示 `read_evidence`。预检增加一次本地编码，不发送请求，不调用辅助模型，不消耗额外的派发额度。

该限制以请求字节计，不预测服务端 token 窗口。没有合法切点或重建后仍超限时，最终编码器报告 `stage=request_capacity http=not_sent`。预检自身无法完成编码时报告 `memory_error=resource`。两种情况都不会重发，也不会缩小指定的保留组数。可用 `memory=capacity`、`generation` 和派发计数核对实际运行。见[日常任务离线复核](acceptance/daily/diagnosis.md#容量策略的离线复核)。

### Flash 原生上下文

普通单任务显式指定 `--provider deepseek --model deepseek-flash --memory native`。不传两项组数参数。不支持工作台、手动受限入口、只读计划、并行委派、隔离输出、知识召回和检查监督通道。[隔离开发](isolated.md)有独立的任务入口。普通任务默认仍使用 Decision，选择 Native 也不会自动保存历史。

Native 在本地编码完整请求，检查 8 MiB 字节上限和估计输入加输出预留的窗口上限。恰好能容纳时继续追加。超限时先换代保留当前全部公开交互，再按需逐组移出最早的原文，至少保留最新一组。不会发起辅助请求。若仍无法容纳则在派发前停止。详见[估算方法与适用范围](native-chat.md)。

- 诊断 `native_fit` 为 `fits`、`local`、`window` 或 `unmeasured`。分别表示可容纳、本地字节超限、模型窗口估计超限或没有有效测量。`request_bytes` 对应最后一次测量，`peak_request_bytes` 只计选中的请求。估计值不能用于结算费用。
- 同一文件范围先后读到不同版本时，索引中的 `prior_records` 列出仍可按编号[回查的历史观察](memory.md#15-native-按实测请求选择最长可用后缀)。使用这份索引的 `source_revision`。要核对当前内容，仍需重新读取。

### 单任务容量

`--requests` 控制模型派发和 HTTP 尝试，`--steps` 控制模型与动作的总步数。两者均不会自动追加。单任务 Decision、Checkpoint 和 Capacity 以 128 条记录和 512 KiB 载荷为一块，按 `ceil((1 + 2 × steps + 8) / 128)` 一次分配，最多 16 块。一条 USER、每步最多两条已配对记录和一个待执行批次决定了估算式。默认 8 步用一块。记录数、字节数和单次最坏输出的预留独立检查，大输出可能先用尽字节池。

| 单任务应用 | 热历史 | 冷载荷回读 | 衍生视图 |
| --- | --- | --- | --- |
| Decision、Checkpoint、Capacity | 1 至 16 块 | 与热历史字节上限相同 | 整份视图最多 64 KiB。展开完整正文时整份最多 8 KiB。只加标识符摘录时增量最多 8 KiB |
| Native | 记录槽按同一公式分配，载荷单独为 8 MiB | 8 MiB | 与 Decision 相同，历史记录号计入索引上限 |
| Summary、Adaptive | 1 块 | 128 KiB | 8 KiB，辅助 USER 输入最多 128 KiB |
| Keep、Window | 1 块 | 无需重建冷前缀 | 无衍生摘要 |

视图大小含来源 JSON，提供方请求的外层转义另计。Session 构造索引的临时 JSON 写入池最多 8 MiB，模型和工具私有内存另计。库调用者通过 `mu_session_config_t` 设置上限。未启用 `--store` 时压缩不回收事实存储。必需证据或原始历史超限会明确停止。

必需索引装不下时，重复事件可以用 `key_from_record` 指向同一视图中同工具的相同键。每次的状态与输出按它自己的 `record` 区分。若仍因索引超限停止，`memory_error=resource` 后会报告 `rejected_index_bytes` 和 `summary_limit_bytes`。缺少这两个值时，单凭资源错误无法确定超限的是索引。

诊断中 `main_dispatches`／`summary_dispatches` 是保守许可计数，`model_http_attempts` 是主辅实际 HTTP 合计，主辅 HTTP 状态分开报告。`memory_error` 为 `none|resource|policy|budget|summary|archive`；`none` 仍须检查主任务是否 COMPLETE，更不能代替外部目标核验。清理失败交还 owner；CLI 只做既有的最后一次显式 close，不恢复任务。

仅构建离线会话测试，不链接网络传输：

```sh
cmake -S . -B build-memory -DMU_BUILD_MEMORY=ON
cmake --build build-memory
ctest --test-dir build-memory --output-on-failure
```

默认构建仍无第三方依赖；可选会话模块使用仓库已有 yyjson，不下载新依赖。正式模型构建自动包含会话模块。`mu_memory_policy()` 提供无分配的选择；`mu_summary_policy()` 加入有界 JSON `finish` 验证；`mu_session_run()` 只编排 Host 边界，不复制模型／动作执行循环。显式跨任务知识使用可选 Store。离线资源测量、三策略真实对照及 Adaptive 离线与真实结果见 [Memory 计划](memory-plan.md) 第 12～15 节。

### 使用 Decision

下面的命令会向所选模型发送任务、工作区规则和获准读取的证据。也可先按[评测说明](../benchmarks/decision/README.md)在无凭证环境中离线重放。

```sh
mu run --provider "${PROVIDER:?}" --model "${MODEL:?}" \
  --workspace "${WORKSPACE:?}" --allow-read --requests 12 --steps 24 \
  -- '依次查看 f0 至 f8，报告第一次读取 f0 时的代码。证据不足请说明。'
```

此例使用默认的两组原文，预留了 9 次读取、1 次历史回查和最终回答的空间。模型决定如何使用额度。工具没有权力重放命令或写入文件。

- 同一路径、偏移和请求长度只展示最新成功读到的内容。实际读取不超过 192 字节时保留整个片段。更长时保留字节数和出处。在[同一预算](memory.md#122-证据寿命与边界)内能完整展示时，离开原文窗口的长范围也会带上正文。若看到 `see record`，可回查当时的输出。按 `next_offset` 续读。`more=no` 表示当时已到末尾。请求末尾若落在一个 UTF-8 字符中，实际读取长度可能更短。需要当前文件就重新读取。
- 在任务中点名时，可以写 `` 检查 `maxWorkers` 与 MAX_JOBS 的定义 ``。长范围无法一并完整显示时，DM 会尝试在旧观察旁加上 `excerpt`。它收集原任务反引号里的 ASCII 标识符及带下划线的多字符标识符，按大小写匹配，显示命中的完整行。没有命中、整组摘录超限或行在范围边界被截断时，仍可按记录回查。摘录可能跳过其他行。涉及条件分支、上下文或当前状态时请核对原文或重新读取。
- 目录规则随读取独立更新。重读相同文件不再消除规则。摘要的 `sources` 按完整路径标明最近观察，`null` 表示删除，`omitted:true` 表示正文放不下，可重新读取该路径。`observed_at` 只标明出处。更晚的原文更新优先，详见[证据寿命与边界](memory.md#122-证据寿命与边界)。
- `find_paths` 和 `search_text` 的历史事件区分完整性和返回条数。例如 `complete=no matches=2 first_gap=entry_limit` 表示已找到两条结果，目录项上限使扫描不完整。可回查原始命中，不能据此排除其他匹配。
- 在 `mu run --allow-exec` 中，拒绝过的短命令离开最近两组原文后，模型仍可从 `denied` 事件辨认命令和目录。看到 [`arguments_omitted=yes`](memory.md#123-本地进程的短报告) 时，无法仅凭该事件确认具体命令。每次执行仍须单独批准。
- 旧命令标明 `stdout=empty stderr=empty` 时可以确认那次检查没有输出。`stdout_text=` 或 `stderr_text=` 之后直到末尾是那一路的完整短报告。失败的检查也可能有短报告，仍须看 `status`、退出码和错误类型。其他情况可回查对应观察。只有修改之后的匹配检查才能说明这次修改的验证情况。
- 工具列表从首份 Decision 摘要出现的那次请求开始声明 `read_evidence`。任务说明仍可能提到这个名字。没有公开的修订号和记录号时，主动提出的回查会失败。它接收最新 `mu_decision` 里的 `source_revision` 和一条已列出的观察 `record`。例如 `{"source_revision":7,"record":3}` 只有在本次视图列出这条引用时才可用。它返回当时的工具输出。回查成功不能证明原操作成功。遇到早期失败或拒绝，保留该状态。
- 旧代、未展示、被更新取代或被撤销的引用无法回查。移除原始文件不会改写历史。换代、交接和撤销视图关联均不等于删除原始记录。当前 CLI 没有完整的测试输入指纹，不能从旧退出码或文件名推断当前验收通过。

嵌入 C 会话时，若应用掌握准确的检查范围、输入版本和修改记录，可通过 [`mu_decision_query`](memory.md#125-修改后的复测) 区分“这版以前测过”和“最后一次修改后又测过”。前者用 `MU_EVIDENCE_CURRENT`，后者用 `MU_EVIDENCE_AFTER_INPUT`。通用 CLI 没有新增开关。

## 可选文本记录与交接

启用 Store 需支持 JSON 的 SQLite 3.37 及以上版本和 zlib 1.2.9 及以上版本的开发文件。zlib 用于[工作台的会话库](session-management.md#保存范围与成本)，下述单任务数据库格式保持不变。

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
- 继续已有任务链必须用 `--handoff` 显式选择最新 run。它授权将原目标、上一任务目标、最后一批动作相关证据、终态、已激活的摘要或进度文本（可能包含更早的完整工具输出）及未解决尝试等选定材料发送给本次指定的模型。最多 98304 字节历史条目（含分隔开销），超限拒绝，不静默截断。交接会重新创建 Host 并读取当前规则。任务链保留已用额度，`--requests N` 明确追加 N 次并限制本次最多分派 N 次。旧批准失效，旧请求不重放。失败时先重新 `inspect`，不要假定 run 没创建或工具没执行。
- `--save-snapshots` 单独允许保存选取文件的明文。使用 `mu report DIR --workspace /absolute/path --allow-read` 在本地复核当前文件和先前检查。未确认的进程资源需要先行核对，见[预算、恢复和本地报告](task-usage.md#预算恢复和本地报告)。
- 用 `--memory native --store DIR --handoff RUN` 交接时，首次模型请求还会附上原生文件替换的版本复核。每个路径只比较最后一次已发布的替换。`current_bytes` 为 `match`、`changed`、`missing` 或 `unknown`，旧日志缺少摘要时为 `unknown`。`verification` 仍为 `unknown`。整条任务链最多复核 64 个不同路径，超限时在推理前停止。此前的写入可能已生效，需在工作区核对。
- 普通 `mu run --store` 中，测试命令非零退出后默认需要核对。Native 可凭[本次正常退出与完整清理的回执](memory.md#91-执行顺序)结算该次失败，后续写入仍需独立审批。若效果未明，CLI 会列出原 `run`、动作 `request`、`state` 和本轮受阻的 `blocked_request`（若有）。`no_observation` 表示没有已记录结果，`unpublished` 表示结果尚未确认提交，`published_error` 表示已发布失败。仍可使用只读工具核对。先执行 `mu memory inspect "$STORE"`，检查实际文件和命令影响。仅核实后，按原始编号执行 `mu memory review "$STORE" "$RUN" "$REQUEST" --reconciled`。该命令只解除这一条阻断，不能撤销影响。后续任务仍要重新批准修改和执行。
- `inspect` 只输出元数据。`finish:null` 表示未确认终态；`observed` 表示有关联输出；`published:0` 表示未确认提交，不是可重放请求。`artifact` 的两个编号是 run 和主历史观察下标，不是请求 ID；只返回当时采集的文本，保留工具本来的截断标记。`export` 包括未提交证据，`stream=0` 是主任务，正数是独立辅助任务。
- `unresolved:1` 表示可能有副作用但没有已提交的成功观察。即使有失败输出，也保守冻结后续写入和命令，仍允许授权的只读核对。人工核实后才可执行 `mu memory review DIR RUN REQUEST --reconciled`；这只记录已核对，不代表旧动作成功，不授权或重试动作。`mu memory delete DIR LATEST_RUN --confirm` 逻辑删除**整条任务链**（包括工件、摘要及未解决记录），不清除导出、备份或远端数据，不等于物理擦除。
- 只有成功换代后才回收已持久化的旧组。诊断标记 `archived_records`，详细历史用 `export`。`keep` 不回收，`checkpoint`、`capacity` 和 `native` 在两次换代之间只追加。摘要和决策视图从原始记录重建。超过冷读或编码上限会停止。数据库主文件最多 16 MiB。回滚日志、文件系统空间、SQLite 内存和外部导出另计。文件权限和锁无法隔离同 UID 的写入者。

## 跨任务文本知识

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

## 离线策略对照与资源测量

不在本机下载任务或镜像时，可用[云端验收与评测](../benchmarks/README.md)。Linux 回归、固定决策器、Harbor 接线和评分器检查用于离线验证。真实模型结果见 [Terminal-Bench 2.0 同模型对照](../benchmarks/README.md#4-真实同模型实验)，共 10 题、三种装配、每题三次，附[逐次成绩与用量](../benchmarks/live/trials.csv)。[单变量实验](../benchmarks/live/experiments.md)单独列出每轮对照、成本、停因和未完成位置。运行 `bash benchmarks/live/verify.sh` 可以离线重建并核对成绩表和中断清单。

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

## 验证范围

2026-12-12 首次 DeepSeek 摘要验收失败；明确 CLI 续接说明后，未插桩的 Release 版通过两组真实只读任务。两组都移除了全部旧交互组，最终答案与外部预期完全一致。另一次 DeepSeek 实验在移走源文件后通过了跨进程交接验证；对同一问题，不召回时回答 `UNKNOWN`，显式召回和更新后分别给出正确的新旧结果及校验串。这些合成任务不代表长任务或其他模型的总体表现。详见 [Memory 计划](memory-plan.md) 第 7、8、11、13 节及[功能蓝图](memory.md)。
