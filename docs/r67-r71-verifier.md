# R67–R71 的独立验收

按[目标第 6 节](r67-r71-goal.md)在仓库根运行。检查器只读本轮公开记录，复用旧检查器的严格 JSON、时间窗、代币和定点费用计算函数。出现本地 R70 回执后还需保留 B、C 两个本地 Git 提交及受信执行器文件，供检查器复算源码差异与执行器摘要。它不访问旧账本、账户、模型、试题仓库或网络。

```sh
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
(cd benchmarks && python3 -BS -m unittest r67_r71.test_verify r67_r71.test_ledger)
```

退出 1（`WAITING`）表示存在缺口，`missing` 给出尚待完成的步骤。退出 2（`INVALID`）表示现有证据错误或不可读，须先核对原件。退出 0（`PASS`）只表示工程和研究记录齐备且通过一致性校验。产品指标单看 `summary.product_met`，未测齐时为 null。完整的负结果也可以退出 0。合成测试在自动删除的临时目录中构造两组 60 位置数据，不能移入验收目录。测试中的价格、费率、用量、指纹和时间均为虚构输入。

## 从空清单开始

[清单](acceptance/r67-r71/manifest.json)的初始模板保留位置、顺序、判据与控制名。模板不授权任何操作。先运行离线工程验收，再由受信准备者生成 36 个公开承诺。试题、封存随机量、判据、参考解与私有账本留在受信范围内。公开文件采用 UTF-8。文件摘要按原始字节 SHA-256，结构摘要用 `verify_goal.object_digest`，对应排序键、无多余空格、ASCII 转义的 JSON。时间均为 UTC 毫秒，金额单位为 10⁻⁸ 元，所有金额和计数为整数。公开单件上限 16 MiB，超限时保留原件，重新准备脱敏投影，不能截断。

- `tasks` 由 [题目准备器](../benchmarks/r67_r71/cases.py)生成。每题承诺包含 `level` 和 `case_sha256`。D 只开放 B，V 逐题交替 B、C 先后，T 轮换 F、Pi、Codex。
- `policy` 使用[本轮限制](../benchmarks/r67_r71/verify_plan.py)中的 `SERVICE`、`LIMITS` 字段、`unit_cny` 字符串、`window`（若干互不重叠的 `start_ms` 含至 `end_ms` 不含区间）、`scope_sha256`、`rates` 和 `reserve_rates`（每代币的 hit、miss、output 整数单价）、`max_input`、`max_output`、`hold_units`。范围摘要绑定实际客户端、资源、收件方、传输、审批与清理方案。预留按最大输入及最高输入单价，加最大输出及输出单价。必须核实真实价格及上限，不能沿用旧轮费率。
- 校对上限为 2026-12-29 15:46 UTC 起 30 天，60 个首试、全轮合计最多 3 个同条件替代（每位置最多 1 个）、另最多 12 个真实计费的合成协议请求。每个试次最多 70 请求、3 小时、¥10，全部费用合计最多 ¥100。每请求预留最多 ¥5.24288，折合每百万代币价格上限按命中输入、未命中输入、输出分别为 ¥0.04、¥2、¥8。更窄的授权按窄者执行。上述上限及源代码常量都不能替代当期批准、计量或价格核对。
- `plan_sha256` 由 `r67_r71.verify.plan_digest(m)` 算出，绑定轮次、起点、承诺、顺序、控制、判据与费用策略。`evidence/authorization.json` 只公开 `round`、`plan_sha256`、`grant_sha256`（[consent.json](acceptance/r67-r71/consent.json) 的文件摘要）、`approved_ms`。`authorization_sha256` 为该文件摘要。撤回时立即停止，记录 `revoked_ms` 并保留历史。
- `revisions` 按 D、V、T 依次追加。每项包含 `stage, at_ms, records, prefix_sha256, previous_sha256, versions, sha256`。记录数和前缀摘要分别为当时全部已核对行数与该行列表的结构摘要，上一项摘要从计划摘要开始。当前项摘要计算时排除自身 `sha256` 字段。V 还要包含 `prediction` 的 `hypothesis_sha256, metric, direction`。指标从 [freeze](../benchmarks/r67_r71/verify_plan.py) 允许的可复算字段中选一项，方向为 increase 或 decrease。V 各 8 份按同分母比较总量。
- D 登记 B，V 只新增 C，T 登记 F、Pi、Codex。每个版本有 `entry, source_sha256, binary_sha256, config_sha256, executor_sha256`，μ 加 `commit` 和原始生产二进制的 `product_sha256`，其他客户端加 `release`。F 必须与选中的版本相同。实际交付树另核对默认产品身份、有效配置和干净构建结果。

## 记录与顺序

`results.jsonl` 每行仅含 `id` 与 `sha256`。指向 `evidence/<id>.json`。每份文件有同名 `id`、`started_ms, ended_ms, pending, source, units`。只有本轮实际未决操作核清后才能把记录计入已核对序列。每次冻结后的记录还要有 `phase_sha256`。先保留未完成原件和进度，不得用空列表掩盖未决项。

1. R66 Linux 回归先于 R67 专用 Linux 客机实测。R68 可独立先完成。每一组控制须有 `command, commit, passed, exit, log_sha256`，保留 `evidence/<id>.log` 脱敏输出。控制名称由清单规定，不能删去失败项。阶段专有回执见 [controls](../benchmarks/r67_r71/verify_evidence.py)。R67 的两份缺陷输入必须使同一策略选取不同文件，普通失败、断线和清理故障的 Store 未决标记必须保留，另验客机销毁和没有重放或外部效果。R68 比较开关采集后模型输入、动作和净差的整体摘要。
2. D 冻结后，每题先交 `cal-D01` 等校准记录。核对 `slot, case_sha256, input_sha256, verifier_sha256, target_total, preserved_total`。空操作 nop 和参考解 oracle 均登记 `target_passed` 与 `preserved_passed`。旧测试均须全过，目标测试前者全失败后者全通过。用 `next_calibration(root,slot)` 和 `next_position(root,position,trial=1)` 校对当前可开放的单项。这些函数只检查公开历史和次序，实际派发前仍需独立授权与持久预留。
3. 正式标识如 `D01-B-1` 对应 `position=D01/B, trial=1`。首个已派发请求占用首试。每项都要有匹配版本与环境、独立工作区、题目和输入、回收回执。μ 另需 Store、新通道、采集器与 `<id>-trace.json`。检查器调用 R68 复算，核对每一条前台命令及末改后测试的请求、修订和输出。评分依据原生动作、交付批准、冻结净差、新副本重建、目标与旧测试、用户改动和授权范围。未交付时不虚构已执行的独立测试。精确字段和构造示例见 [score](../benchmarks/r67_r71/verify_evidence.py) 和[测试中的 Fixture](../benchmarks/r67_r71/test_verify.py)。
4. 外部中断使用 `status=external_fault`、`success=null` 和 `<id>-fault.json`，独立复核并绑定原身份、计量摘要、外部原因、效果核清及原件摘要。`replacements` 只在复核、核账、修复、预检和明确授权后追加 `position, trial, prior_sha256, plan_sha256, at_ms, grant_sha256, repair_sha256, preflight_sha256`。保留原费用和缺口。常规超时、模型拒绝和无交付按 `status=valid` 计失败。
5. D 后提交 R69、R70 诊断与单因素控制。V 的选择由 [choose](../benchmarks/r67_r71/verify_evidence.py) 复算。T 冻结后三端依次提交 `R71-mu`、`R71-Pi`、`R71-Codex`。控制有客户端来源摘要、实际模型与推理强度、此前实际服务请求 ID、两轮合成反馈、拒绝和限额实测。真实计费的协议检查可用 `protocol-01` 起的连续编号，标记 `payload=synthetic, task_inputs=false`，不得替代正式试验或身份核验。
6. 全部计费记录附 `plan_sha256, meter, meter_sha256`。每项 meter 事件由私有账本导出，摘要使用 `verify_goal.meter_digest`。总检逐请求核对批准、预留、实际派发、核销时间、用量和余额。合成的客户端工具操作可以离线控制，任何调用真实服务的合成报文都按实际收费登记。
7. `final` 核对交付版本与默认配置、必跑测试清单、独立账本和未决效果。执行 `accounting(root)` 返回清单及公开计费顺序，其结构摘要用于 `history_sha256`。独立复核须在获准环境核对私有原件。根目录还需 `progress.md`、`report.md` 和与复算结果完全一致的 `summary.json`。摘要分别列首试和含替代的有效分母、四种配对结果、失败分布、实际总费用与控制费用。每成功成本以分子分母两整数表示，无成功时为 null。

**信任边界。** 公开摘要能发现记录之间的不一致。它不能证明私下发生了某次真实调用、客机实际隔离、审阅者身份或未公开的判据正确。必须独立核对受信原件、批准、历史提交和唯一账本。不能仅根据重新生成的一致 JSON 宣称实测通过。

### 本地候选和三端控制

正式 μ 位置的启动摘要由校准后的初态与依赖、R68 题面摘要、冻结的运行配置、源码清单、两份程序和该次工作区及通道重算。缺少有效轨迹的外部故障仍按无效尝试单列。

R70 归档时一同提交 `R70-build.json`，以文件摘要绑定 `R70.build_sha256`。候选提交、两份程序和执行器摘要须与基线可区分，配置、判题和校准输入保持一致。复算实际变动文件，排除共享执行器变化。C 的完整身份还要与 V 冻结项一致。构建回执只证明记录间的一致性。复现、反例、回归和单因素代码审查仍需独立提供。

T 冻结后按[本地入口](r67-local.md#冻结后执行控制)操作。每端的 `R71-*.log` 是规范 JSON，绑定计划、T 版本、部署、最近一次已核实的协议观察和两轮起止时间。两轮不能重叠或跨服务时窗。μ 逐次复算三条 R68 轨迹、审批、交付和独立判分，核对启动版本。Pi 和 Codex 核对版本、执行器、运行时、镜像以及修复、拒绝和限额三个场景的输入、变更与请求计数。排除已归档的本地兼容性预检、重复工作区、通道、轨迹或原生控制输入。正式成绩仍需 24 个真实有效位置。

## 私有计量与重启

[本轮账本](../benchmarks/r67_r71/ledger.py)复用旧轮 SQLite 的文件权属检查、事务、余额查询和 Chat/Responses 的请求用量验证。本轮自行核对新授权、持久派发意图、关闭顺序与时间窗。调用端必须在同一受信主机、同一系统账号、固定主目录中操作，受试客户端不能访问该目录。没有跨主机同步。验证脚本与账本均不提供 HTTP 客户端，不读密钥，不自动申请权限或发送材料。

1. 只有全部授权和冻结材料通过核对、从未派发、唯一受信账户的私有目录不存在时，才调用一次 `ledger.create(root)`。这里的 `root` 是本轮验收目录。独占建立 `~/.mu-r67-r71/`（0700）和 `requests.sqlite3`（0600）。日常重启只用 `book = ledger.Ledger(root)` 打开现有文件。缺失、权限错误、创建中断或换机时先人工核实，不能复制、删除重建或切换工作目录另开额度。
2. 先查 `book.status()` 的 `pending, reserved, open, charged, remaining`。同一时间只允许一个试次和一笔在途请求。只有一名持有原试次身份的调度者能继续同一试次。程序中断后不能通过新建 Meter 续发原试次。
3. 每试次单独构造 `ledger.Meter(book, position, protocol, preflight, send, trial=1, revoked=revoked)`。正式位置如 `D01/B`。控制位置如 `protocol-01` 和 `R71-mu`。仅支持 `chat` 或 `responses`。调用 `exchange(request_id, body)` 时提供全轮唯一、无敏感信息的请求 ID 和最终不可变报文字节。正常返回原始答复字节。异常 `goal.meter.Stopped` 关闭该 Meter，禁止重放。
4. 受信调用端提供 `preflight(position, protocol, request_id, body)`，逐次审核确切内容。返回 `id, position, trial, protocol, plan_sha256, body_sha256, scope_sha256, service, model, effort, started_ms, deadline_ms, input_bound`。开始时间是整个试次固定的 UTC 毫秒，截止时间是这次请求的绝对 UTC 毫秒。仅控制报文标 `synthetic=true`。正式题必须逐项确认 `authorized, isolated, grader_ready, price_current, model_verified`。只有首个完整字节匹配[固定身份探针](r67-r71-service.md)的请求可标记 `identity_probe=true` 并将隔离、判题器、已知实际版本标为 False。该探针仍须独立授权、实时费率和完整计量。凭据存在、收到服务别名或收到一条成功答复均不能证明这些事实。
5. `revoked()` 按实际授权实时核对，必须明确返回 False 才放行。先持久预留，再检查当前清单、撤回、截止时间和余额。受信运输回调 `send(protocol, body, deadline_ms)` 必须只做一次有界交换、在截止前停止并返回 HTTP 状态与原始字节。持久意图不证明对方收到了请求。回复缺失、扣费不明、上限不符或计量异常会保留预留。已经查明用量但内容不完整的回复计费后仍拒绝交给客户端。
6. `book.events(position, trial=1)` 只输出全部已核销的计量元数据。写入脱敏回执和对应索引行后，立即用 `book.close_reviewed()` 复核全部历史、当前收费、固定时间和回执。关闭前不要登记下一项或追加替代。用 `book.audit()` 再核对所有关闭记录、实际余额与历史摘要。公开检查器不能代替这一步。
7. `pending` 非空时即使没有 `dispatch_intent_ms` 也要先核对。持久意图可能先于断连或撤销。不得从没有响应推断未扣费。当前实现没有清除未决预留的自动路径，须由独立审阅者核实执行和计费原件后再决定处置。任何未决状态均不能宣布整轮验收通过。

## 单试次离线归档

[close_trial](../benchmarks/r67_r71/close_trial.py) 只办理一次已经停止派发、调用全部核销、客机与托管作业均已回收的正式试次。它只从当前试次的四份私有原件、公开校准和本轮唯一账本复算。不会重发模型请求、审批、客机作业或补丁，不会在宿主运行项目。先在仓库根验证离线流程。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_close_trial r67_r71.test_trial_record r67_r71.test_native_record)
```

受信端将试次保存在公开验收目录之外的 `vault/<id>/`。私有目录用 0700，四个文件用 0600 或 0400，均为 `cases._encode` 原始字节，无结尾换行。保存后不要重新格式化。

| 文件 | 必须保留的内容 |
| --- | --- |
| `job.json` | `admission.client_body` 发给受试客户端的单题包。归档在内存中还原初始文件和依赖，逐次核对已批准的版本变化及最终净差文件数 |
| `client.json` | 经确认、送独立判题前的原始客户端回执，含实际启动、退出、轨迹、观察、差异和交付 |
| `grade.json` | 独立判题客机回执及其实测耗时。核对同一校准的 `bundle_sha256`、输入、依赖、判题器、测试数与实际提交摘要 |
| `closure.json` | 受信端最终确认。保留位置、试次、起止 UTC 毫秒、计划、上述三文件的原始摘要、判题包和执行器摘要、服务身份、按发生顺序的 `[kind,data]`、两端相同的 TLS 关闭回执、清理确认及未决项。确切字段见 `_CLOSURE`。仅在核对托管作业与清理后生成 |

受信端单独保留的事件备份可用于调查断连，不能替代关闭回执。两端回执、工作流状态、费用或效果有一项未明，就保留 `WAITING` 和原始资料。不得把偶然中断登记为客户端失败。

在受信端取出 `observations(vault, trial)` 交给独立审阅者，禁止打印或上传原文。审阅者按请求整数编号提供 `relevance`。每项包含原样复制的 `observation_sha256`、审阅依据的 `proof_sha256` 和 `facts` 列表。列表只可含 `relevant`、`failure`、`test`，明确审核后均不符合时写空列表。无须审核的观察才可传空字典。缺一项就停止。μ 使用原始观察字节摘要，Pi 和 Codex 使用客户端呈现文本的 JSON 结构摘要。

下列 Python 调用在 `benchmarks/` 下运行，变量由本次已核实的记录提供。调用者明确给出停止原因和人工干预次数，不从最后一段自然语言猜测。

```python
from r67_r71 import close_trial, ledger

book = ledger.Ledger(root)
items = close_trial.observations(vault, trial)
result = close_trial.close(root, vault, trial, book=book, relevance=relevance,
                           terminal=terminal, interventions=interventions)
```

成功返回公开索引 `pin`、当次得分 `attempt` 和复核后的余额及历史 `ledger`。归档成功与交付成功分开判断。若发布期间中断且记录仍是索引末项，以同样输入再次调用 `close`。它逐字节检查已落盘的公开回执，仅补缺失文件。已有索引不会二次追加。过期的摘要必须精确对应前一前缀，才能从已核实的末项刷新。遇到冲突会保留现场。禁止通过删除账本、覆盖冲突文件或重做试次恢复。

三端的 `<id>-trace.json` 都要逐个核对请求、回复和独立成绩摘要。原生客户端另外核对提议、实批参数、工具回调和真实执行顺序，不假设存在 μ Store。末次实改或相关失败会使先前复测失效。可确认后续修改有贡献时，`effective` 为 true，即使早先某次语法错误使首次时间 `first_effective` 未知。只有部分判断缺失且没有一次确认贡献时，`effective` 为 null，分层汇总另列 `effective_unknown`。若 V 用这个指标作预测且存在未知项，无法确认改进，完整试次保留 B。

## 公开重放与私有账本的一致性

验收器从已核定的授权内容重新核对计划。仅同步修改 `consent.json` 与清单的相互引用不会产生新权限。μ 注册、启动审查、写入和重放共用 `verify_plan.launch_config`。生产二进制摘要必须与相应版本一致。Pi、Codex 的发布版本和包、适配器、配置、执行器摘要必须完整，Pi 还要有 Node 的摘要。

协议观察只有一笔已核销的固定合成请求。正例标为 `verified`，负例标为 `identity_unconfirmed`，两种都以同一函数复算脱敏日志。每个有效位置或已核实的付费中断都要核对请求顺序、端点、版本证据与末次回复。单次控制或试次的启动、预留和结算在同一费率窗口内。必须引用该端点最近一次闭合、版本确证、仍在窗口内的观察。新观察有疑问时不得复用旧阳性。μ 与 Pi 用 Chat，Codex 用 Responses。

R71 的身份控制记录 `identity`，包含 `account`、`model`、`effort`、`protocol`、`service_request`、`reply_sha256` 和 `origin_sha256`。账户只使用授权中的类别，禁止写入账号或密钥。请求与回复引用对应的版本观察，来源是该客户端冻结版本的 `source_sha256`。合成工具控制本身无费用。若另有计费协议控制，仍受同一固定请求和总次数约束。

公共重放核对内容与引用的一致性。服务原始响应、客机销毁、费用和真实来源还须与私有回执和账本独立对照。测试夹具中的二进制和服务数据为虚构样本，不能作为实际验收材料。

## 独立核对 Linux 基准

[R66 原始汇总](acceptance/r67-r71/evidence/R66.log)只列通过数量。逐项基准由[独立清单](acceptance/r67-r71/evidence/R66-inventory.json)提供，源自同一 Linux 回归提交和同一份 `linux_baseline.sh` 的四组配置。验收器固定清单的文件摘要，检查 R66 提交，并要求终验逐组提供相同基准及覆盖全部基准名称的通过列表。允许新增测试，不允许跳过基准、重命名后遗漏或在基准和终验两边同时删项。

在获准的[本地客机](r67-local.md)处于空闲状态时，可在仓库根目录重建清单。使用的是无网络 Linux 客机，配置和列出测试前降至普通用户。整个过程不读取题库或调用模型。此命令只枚举，不替代在交付版本执行四组测试和其他必测项。

```sh
(
  set -eu
  unset MU_DEEPSEEK_API_KEY
  out=$(mktemp)
  trap 'rm -f "$out"' EXIT
  python3 -IBS benchmarks/r67_r71/baseline_inventory.py > "$out"
  cmp "$out" docs/acceptance/r67-r71/evidence/R66-inventory.json
)
```
