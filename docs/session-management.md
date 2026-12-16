# 工作台会话管理

退出后可以查看过去的公开交互，选定其中一段，再发一条新指令。保存和再次发送需要分别确认。**默认只保留内存会话。** 只有同时启用 `MU_BUILD_TUI` 和 `MU_BUILD_STORE` 的构建提供以下入口。系统 SQLite 需要 3.37 或更高版本及 JSON 函数。

## 离线试用

在源码根目录执行。演示使用真实的本地读文件工具，历史保存在独立的演示目录。

```sh
cmake -S . -B build-sessions -DMU_BUILD_TUI=ON -DMU_BUILD_STORE=ON
cmake --build build-sessions -j4
ctest --test-dir build-sessions --output-on-failure -R '^(history|resume|tui_history)$'
workspace=$(mktemp -d)
printf 'first result\n' > "$workspace/result.txt"
./build-sessions/mu --demo -C "$workspace"
```

在工作台逐条输入。先检查保存位置、明文内容和期限，愿意保存时才输入 `/sessions on`。

```text
/sessions enable
/sessions on
read result.txt
/status
/quit
```

回到同一个 Shell，改变文件内容，再打开最近一次会话。

```sh
printf 'changed on disk\n' > "$workspace/result.txt"
./build-sessions/mu --demo -C "$workspace" -c
```

预览应包含 `first result`。输入 `/resume send recall`，演示模型从所选历史的最后一条工具观察中回答 `first result`。再输入 `read result.txt` 才会读到 `changed on disk`。这两条输入分别验证历史证据和当前现场。`recall` 是演示模型的测试指令。接入真实模型时去掉 `--demo`，发送你要继续做的事。

## 命令与授权

| 入口 | 行为 |
| --- | --- |
| `mu` | 在当前工作区打开空会话。已有保存许可时显示状态，首个获准保存的 USER 建立新会话。 |
| `mu -c`、`mu --continue` | 预览最近接受 USER 的会话。按提交顺序选择，最近一条过期或不可用时提示原因，不回退到其他会话。 |
| `mu --resume`、`/resume`、`/sessions` | 查看本地列表。上下选中，左右翻页，空输入按 Enter 打开预览，Esc 返回。`/sessions list OFFSET` 跳过指定条数。 |
| `mu --resume ID`、`/resume ID` | 查看指定会话的目标、回合、最后停止原因、最近的工具状态、目标模型、额度和完整历史附件。可用 PgUp/PgDn 滚动。 |
| `/resume ID FIRST [LAST]` | 选择从 FIRST 到 LAST 的完整回合，包含两端，从 1 开始。省略 LAST 选至末尾。始终保留最初的任务文本。 |
| `/resume ID goal` | 仅带入原始任务及来源和结束信息，排除其余交互。 |
| `/resume send 新指令` | 接受当前预览，以新模型实例继续同一持久会话。预览中空输入按 Enter 只填入命令前缀。 |
| `/sessions show ID [RECORD [PART]]` | 只在本地查看一条已发布记录。记录号、分段号从 1 开始，JSON 的 `record` 索引从 0 开始。长记录分段显示。 |
| `/status` | 对照本实例内存条数、字节和请求余额，以及该会话已确认的保存位置、修订、已报告的 token 合计与缺测次数。 |
| `/clear`、`/new` | 清屏，或在回收旧实例后开始空会话。两者都保留磁盘记录。 |

列表和预览不需要登录，不触发推理、工具执行或额度重置。打开管理面板会暂停待办。普通输入按原工作台规则提交，排队追问也不会隐式带上预览。当前 Run 和用户 Shell 结束后才能切换。待发送的 Shell 报告与历史共用一个附件位置，先单独发送报告或用 `/shell clear` 丢弃。需要更换模型或调整额度时，先 `/new`，设置好再重新预览。

## 保存范围与成本

在空工作台执行 `/sessions enable` 可查看建议设置。`/sessions enable 50 20000 64 30` 显式给出相同的默认值。依次为会话数、记录与尝试的合计条数、SQLite 主库的 MiB 数、从首回合起算的保留天数。前两项为正整数，主库为 1 至 256 MiB，0 天表示不设截止时间。首次 `/sessions on` 接受显示的设置，集合建立后配额固定。`/sessions off` 停止记录新会话，已有记录仍可本地浏览。再次接续前须重新启用。保存设置独立于 `/settings save`，不补录此前未授权的操作。

- 默认生产路径为 `~/.mu/sessions/<设备号>-<inode>/sessions.sqlite3`，演示使用 `demo-sessions`。`MU_CONFIG_DIR` 可替换 `~/.mu`，需选择工作区及 Git 检出树之外的绝对路径。使用当前用户的 0700 私有目录和 0600 单链接文件，拒绝符号链接。工作区根路径、设备和 inode、UID、数据库随机身份共同限定集合。不同 worktree 各自独立。
- **数据是本地明文。** 保存已提交的任务和根规则快照、显式附入的历史或 Shell 报告、已采纳的补充指令、公开决策与答复、工具参数和结果，以及尝试和停止信息。正文可能包含代码、路径、个人数据或密钥，没有自动脱敏。不会从登录配置复制凭证，不记录模型私有推理、签名、审批口令、未发草稿、未派发的队列或仅供本地查看的 Shell 历史。
- 截止时间按 UTC 秒和每昼夜 86,400 秒计算，依赖本机时钟。到期后不能重新读取、接续或派生正文，列表保留删除及核对所需的标识。过期数据仍占配额。达到上限时停止并报告，不自动逐出。主库预算包含索引、未发布行和附件。单个日志文本字段最多 262,144 字节。SQLite 回滚日志和文件系统开销另需空间。写入前保留终态及核对余量，可能在文件达到名义上限前拒绝新请求。
- 空工作台中输入 `/sessions delete ID`，检查会话号和修订，随后 `/sessions delete ID confirm` 才逻辑删除。删除须取得集合独占锁，其他读写操作尚未释放锁时会明确失败。它不会撤回已显示的副本、外部备份或已发送给服务的内容，也不保证物理擦除。已经打开的其他窗口需重新校验才能接续。

## 中断与核对

工具提议、实际尝试、观察和持久发布是四个不同的事实。`interrupted` 表示缺少已确认的终态。即使模型报告 `completed`，也要验证实际任务结果。执行现场可能已改变。

| 提议状态 | 能从日志确认的事实 |
| --- | --- |
| `not_attempted`、`local_denied`、`local_error` | 没有这次外部工具尝试。后两项有本地拒绝或错误观察。 |
| `outcome_unknown` | 已登记尝试，无法确定是否执行或产生影响。 |
| `unpublished` | 收到结果但未确认发布，正文不能作为已提交的证据。 |
| `ok`、`error` 等已发布状态 | 记录了工具报告。失败也可能已经修改工作区。`reviewed` 仅表示用户已核对。 |

写入或执行缺少持久成功观察时，同一集合后续的写入、执行和用户 `!`、`!!` 命令会被阻止。已授权的只读检查仍可用。`/new`、过期、删除和关闭保存都不能解除未决影响。此限制覆盖当前集合，无法控制其他程序或外部终端。

1. 用 `/sessions` 确认最早的未决会话、回合和请求号。通过只读操作或外部检查核实工作区。
2. 在空工作台输入例如 `/sessions review 2 1 4`。根据提示用 `/sessions show` 核对原提议。查看其他内容后需重新打开核对页。
3. 仅在已查明可能影响后输入 `/sessions review 2 1 4 confirm`。修订、回合、请求都必须匹配。该操作只解除这一条阻断，不会撤销或再次执行操作。下一次修改仍需重新审批。

## 实现边界

[通用 Host](../include/mu_host.h) 用 `mu_host_session_init_logged` 绑定一个同步的 `mu_turn_journal_t`。旧的 `mu_host_session_init` 仍可直接使用。`mu_host_session_t` 布局变化，嵌入方需要重新编译。单任务 `mu_host_config_t.journal` 仍不能挂到多轮实例。`mukernel` 不接触存储、模型协议或授权策略。

[多轮存储](../adapters/store/history.h) 使用独立的 SQLite 格式 v1。`sessions` 保存修订和已发布位置，`turns.id` 为共享尝试表及记录表提供不重复的 `run` 键。请求按集合、会话、持久回合、流和请求号关联，工具另核对模型请求、批内动作和提议。当前只用主流 0。实例内下标从零开始，由日志换算为会话绝对位置。`memory.sqlite3` v1/v2、`mu run --store` 与用户笔记沿用原有格式，无自动导入或迁移。关闭 Store 的构建和旧版程序不读取新集合。

每回合由同一条 Host 路径执行。持久发布 USER 的事务同时建立回合并核对修订。`ATTEMPT` 在外部调用前提交，工具还须先验证和授权。提交后再次检查取消。`OBSERVED` 暂存关联结果，`PUBLISHED` 核对整批内容并推进位置。USER、STEERING 及本地拒绝直接发布。回合清理后另存停止信息。同一集合运行期间独占，空闲时释放。其他终端已提交的修改会使旧预览失效。写入或同步结果不确定时停止该实例和待办，重开后按实际记录核对，不自动重试。

[范围选择](../app/resume.h) 先尝试全部已发布记录。超过 98,304 字节时，默认预览改为原任务加最后一个回合，明确显示省略范围。仍超限则要求手动缩小范围或选择 `goal`。指定区间不会被静默缩短。缺少观察的动作组标为 `incomplete`，保留已知影响和缺口。新实例的首条 USER 附有一份带来源和修订的 `mu_session_history`，历史使用不可信资料的语义。只从旧 USER 和 STEERING 取任务文本，移除旧规则和旧附件，避免递归嵌套。提交时重新读取当前根 `AGENTS.md`。历史不能恢复原生私有上下文、授权或待执行调用。

同一实例继续使用 128 条记录和 512 KiB 的内存预算，普通追问共享实际请求额度。明确确认接续后使用新实例的请求额度，各 Run 仍单独计算步数。没有自动压缩、分支、导出或跨工作区同步。验证入口与环境见[实施计划第 59 节](implementation-plan.md#59-2026-12-16-工作台会话管理)。
