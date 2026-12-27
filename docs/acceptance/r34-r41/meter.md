# R34–R41 单次模型请求的计量与放行

[计量模块](../../../benchmarks/goal/meter.py)只连接受信驱动提供的两个回调与[本地账本](../../../benchmarks/goal/journal.py)。它没有网络客户端、付款操作、登录或环境变量读取逻辑。[固定 HTTPS 传输](../../../benchmarks/goal/transport.py)在计量模块之外提供。验证只用了临时 SQLite 数据库、合成报文、本地进程间通信和模拟 HTTPS 套接字。此结果不能证明真实模型、判题器、账户或平台已准入。

## 离线复验

从仓库根目录运行，无需外部材料、账户或凭据。

```sh
python3 -B benchmarks/goal/test_meter.py
python3 -B benchmarks/goal/test_mu_chat.py
python3 -B -W error::ResourceWarning benchmarks/goal/test_transport.py
python3 -B benchmarks/test_verify_goal.py
```

覆盖两种协议的缓存计量、响应原样放行、身份或权限不符、发送前额度不足、跨时段、实际用量超限、传输中断、核销写入失败、重复键、重启时旧预留和不可用的已计费响应。预留已持久化才调用传输。不会自动重试或切换协议。

## 驱动接入

下例仅说明受信驱动的函数边界。book 是已按[证据契约](schema.md)冻结并打开的唯一账本。每次试次或计费控制只使用一个 Meter，位置来自清单。只有受信驱动持有 book、preflight 和 send_once，客户端与项目进程无法自行签发准入结果。

```python
from benchmarks.goal.transport import deepseek_meter

gate = deepseek_meter(book, position, protocol, preflight, key)
reply_bytes = gate.exchange(request_id, body_bytes)
```

1. 使用[本轮授权记录](approval.json)原始字节的 SHA-256 作为 policy.authorization_sha256。policy.model 记录冻结的实际版本，policy.effort、rates、reserve_rates 与获准条件一致，window 为已核验的一个连续服务时段，或预先冻结的多个互不重叠时段。API 请求使用记录中的 api_model。仅看到服务别名不能证明实际版本。
2. protocol 取 chat 或 responses。body_bytes 是已由适配器准备好的单条非流式上游 JSON 请求，只含协议数据。传输层的认证与请求头不进入这个接口。Chat 须明确 reasoning_effort 和 max_tokens，Responses 须给出 reasoning.effort 与 max_output_tokens。客户端如需流式界面，只能在完整响应核销并放行后重新封装。
3. preflight(position, protocol, request_id, body) 接收客户端协议转换完成后的不可变请求字节，在受信端复核实际内容及来源。只看摘要无法核对披露范围。审核本身不得外发请求。返回映射中的 position、protocol、id 与实参相同，body_sha256 为原字节的 SHA-256，plan_sha256、model、effort、service 与冻结条件相同。authorized、isolated、grader_ready、price_current 须均为真。input_bound 是可靠的输入 token 上界。deadline_ms 为从试次原始起点计算的 UTC Unix 毫秒截止，不能晚于服务时段结束。未验证数据披露范围、真实模型版本、单价、隔离、独立判题或计量上界时不得给出肯定标记。身份与权限的核实由受信驱动完成，计量模块只核对绑定关系。
4. 按本轮批准的输入、输出最坏上界和高档单价持久预留 524288000 个单位，即 ¥5.24288。任何一个上界无法强制时不得派发。send_once(protocol, body_bytes, deadline_ms) 只允许对已指定服务发送一次，负责强制超时、报文容量和传输权限，禁用重试和重定向。HTTP 200 时返回状态整数和未改写的响应体 bytes，其他状态返回原状态和空字节串。只有受信进程持有传输能力。
5. Chat 使用 prompt_tokens、completion_tokens、prompt_cache_hit_tokens 和 prompt_cache_miss_tokens。Responses 使用 input_tokens、output_tokens 和 input_tokens_details.cached_tokens，未命中量由输入减命中得到。若有 total_tokens 则须等于输入加输出。输出含推理消耗，不叠加明细。按已冻结的低档单价和响应计量计算费用并核销。账本仅保留核对所需的计量字段，试次材料使用 verify_goal.meter_digest 复算对应摘要。服务端账单仍需独立核对。
6. 只有响应完整、模型一致、核销成功且仍在期限内才返回原始响应体。调用方继续做完整的协议、动作和授权检查。响应因长度中断等原因不可用，但计量明确时仍先核销。HTTP 错误、未知用量、身份变化、超过预留硬上界或跨窗会阻止放行。收到 Stopped 或进程中断后停止该试次，先从 book.status() 核对未决请求和余额。禁止以新账本、重复发送或把未知费用记零来继续。

## 无头 μ 的 Chat 接入

[MuChat](../../../benchmarks/goal/mu_chat.py) 供受信驱动绑定一个文本编码试次。创建上文的 `gate` 时选择 `protocol="chat"`，每个试次只创建一次绑定。每次收到原生 `post` 的请求时，仅通过绑定调用计量器一次。

```python
from benchmarks.goal.mu_chat import MuChat

client = MuChat(gate, model="deepseek-flash", max_tokens=4096)
reply_bytes = client.exchange(request_id, body_bytes)
```

- [原生 Chat 适配器](../../../adapters/models/protocols/chat_completions/chat.c)须在创建时显式配置 `reasoning_effort="high"` 和同一模型及输出上限。4096 是离线控制的客户端配置。实测值须与已冻结的客户端配置一致且在批准上限内。绑定不会改写别名、补齐缺失的推理设置或调节额度。
- `body_bytes` 是不含外层帧头与分隔符的原始 UTF-8 JSON。允许的顶层字段为 `model`、`max_tokens`、`stream=false`、`messages`、`reasoning_effort`、`tools` 和 `tool_choice="auto"`。原生请求省略 `thinking`、采样和并行开关，计量器接受这一形状。绑定不代填这些字段。按 [Chat 容量](../../../adapters/models/protocols/chat_completions/chat.h)限制文本请求至 262144 字节，返回体至 1048576 字节。请求不符时在预检和预留前停止。
- 把核销后的原始响应体及其长度交还同一次 `post`。原生适配器负责继续检查响应标识、单个 `index=0` 的 choice 和工具调用。动作由原有宿主审批执行。下一次 `post` 使用新请求标识和原生适配器生成的完整历史。绑定不重建对话，不改动推理文本、函数参数字符串、调用标识或工具观察文本。任何错误即停止本试次。
- 本页的两轮测试在临时账本上用合成请求、合成响应和合成观察检查原文、预检摘要、预留、核销与失败边界。它不运行项目动作，也不证明实际模型身份、工具执行或任务完成。客户端执行证据另见[客户端控制](clients.md)。

## 受信传输的边界

- 沿用[既有基准](../../../benchmarks/live/runner.py)中的 HTTPS 主机 `api.deepseek.com`。`chat` 只发往 `/chat/completions`，`responses` 只发往 `/responses`。两者均为单个非流式 POST。每次新建 TLS 连接，用系统信任根校验证书与主机名。不读取代理配置，不跟随重定向，不重发，也不转换协议。历史路径不能证明本轮服务仍提供同一模型或当前协议可用。
- 仅供可信、支持 Python `spawn` 的 POSIX 驱动使用。驱动在受保护的主入口内构造计量器，通过 `exchange` 调用。固定的服务标识为 `DeepSeek`，别名为 `deepseek-flash`。凭据由受信驱动提供，格式遵循 [MU_HTTP_KEY_CAP](../../../adapters/shared/http.h)。该模块没有登录、环境变量取密钥或独立命令行入口。传输子进程属于同一信任域，继承驱动环境，驱动须自行隔离项目并控制环境。模块通过匿名本地套接字传递密钥和请求正文，不将这些数据写入命令行或环境变量。子进程不打印传输异常、头部或正文。
- 原始请求和解码 HTTP 分块后的响应各至多 1 MiB。HTTP 200 只接受有效的单一 Content-Length 或 chunked，拒绝压缩、歧义和长度不足。驱动预检必须先检查请求字节数，传输仍会复核。若到传输阶段才发现超限，原预留会保留，须查账。字节限制与 token 上限分别执行。
- 以给定 UTC 毫秒截止和初始剩余时长对应的单调时钟截止中较早者计时。驱动在超时时终止并回收子进程。子进程另有独立定时器，覆盖域名解析、TLS 握手和分段读取。超时停止本地等待，并不能撤销服务端已收到的请求。进程启动、调度和回收仍可能耗时，逾期不放行。
- 已离线覆盖两条路径的封包和核销、重定向与限流、单次写入失败、长度边界、半包、服务或预检不符、时钟变化、进程超时和输出隐私。未执行真实网络、证书链、令牌、费用或正式试次验证。正式接入仍要求有效的独立判题环境、受信预检、现有账户及服务时段确认。

## 授权和预留的独立复算

2026-12-27 用临时账本和合成材料复现两处误收。既有检查只核对授权文件摘要，将计划总额改为 ¥31 再重算计划摘要仍能通过。事件还可自报较小的输入输出上界，使实际费用低于预留却没有覆盖获准的最坏费用。

[总检查](../../../benchmarks/verify_goal.py)与[计量器](../../../benchmarks/goal/meter.py)现共用 `approved_terms`。有本轮授权并冻结策略时，逐项核对账户服务、版本、推理设置、费率、次数、时限和金额。每一笔付费控制和正式事件都须出示原输入上界 1048576、输出上界 393216 和固定预留 524288000 单位，即 ¥5.24288。只看金额会漏掉更改两种上界而总额不变的记录。总检查不能证明真实账户或费率仍然可用，派发前仍须另验。

回归先复现 14 处误收。以下 89 项通过，包含改授权、缩减预留、等价金额换上界和合法收紧计划。没有正式账户访问或账本初始化。

```sh
(cd benchmarks && python3 -B -m unittest goal.test_calibration goal.test_meter goal.test_goal test_verify_goal goal.test_transport)
```

## 2026-12-27 服务复核

[公开价格表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)和[更新记录](https://api-docs.deepseek.com/zh-cn/updates/)当日列出的 deepseek-flash 版本仍为 DeepSeek-V4.1-Flash-1214，支持 Chat 和 Responses。每百万 token 按输入命中、未命中、输出计价，空闲时段 ¥0.02、¥1、¥4，高峰 ¥0.04、¥2、¥8，与授权中的核销及预留费率相符。仅根据公开材料判断，未核验账户余额和实际响应。计划只能在已核对的空闲服务窗口内派发。合成条款不提供账户授权，真实传输在创建计量器前拒绝 synthetic 标记。`python3 -B benchmarks/goal/test_transport.py` 12 项通过，含该反例。

## 试次原始时限

前置校验原先只对照当前时间和服务窗口。模拟首个请求在 1000 ms 预留，试次最长 3999 ms，窗口结束于 5000 ms。时钟走到 4998 ms 时，第二请求可以把截止时间设到 5000 ms，超出原试次 1 ms。另一个反例在等待账本时已经过期。二者在修复前都未能正确拒绝。

`Journal.reserve` 在创建预留的同一事务内读取原试次起点。派发必须满足当前时间小于请求截止，且截止不晚于首个预留时刻加试次时限和登记窗口结束两者中的较早值。账本重开、同进程重复调用均适用。事务前或事务内失败不新增待核销请求，提交后失去时效仍保留未决并停止。两项回归和原窗口内正例均通过。只使用临时合成账本。

`python3 -B -m unittest discover -s benchmarks/goal` 通过 201 项。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 返回 1，PARTIAL，24 个首试均未开始，消费 0。

## 正式首试的证据与账本

[受信端](../../../benchmarks/goal/attempt.py)没有命令行或自动找密钥的逻辑。`Attempt(root, private, position, launch, review, key=..., max_tokens=...)` 要求调用方先独立测量启动信息，准备可复核的单个本地账本和冻结后的登记目录。`verify_goal.next_trial` 重用总检查核对所有既有证据、下一位置、对应阶段的前置条件、A 的双平台控制和实际启动身份。启动测量还要包含五项题目摘要及 PLATFORM 所列的资源、工具链与权限。只接收既定 KVM 环境。无效首试需先处理，不能使用该入口自动重试。

`Journal.closed_history` 在一个事务内核对过往每次关闭的试次、证据摘要、失效标记和逐项费用摘要。计费控制须用 `group/task` 作为对应的单个账本位置。存在未核销、已核销但未关闭、证据缺失或顺序差异即停止。`exchange(body)` 按已登记的客户协议派发。请求号来自首试位置与派发顺序，客户端不指定。计量成功后再核对账本才把回复和摘要返回。出现未确认效果关闭本次调用链。`stop()` 只停止后续交换，不结清费用或声明验收完成。

独立判题和实际效果核对后先保存证据，再调用 `close_reviewed(root, private)`。它重算完整验收历史，在同一事务中关闭与最后一行匹配的试次并复算前序记录。不匹配时回滚关闭，保留已有计费记录。未确认时只核对账本与证据，不重发请求。

本地测试只使用合成任务、临时账本和替换的传输。覆盖历史不一致、错误启动身份、缺前置控制、时限、未知扣费、关闭回滚、拒绝重开和回执脱敏。无真实平台、服务和材料的独立复核时，调用方无法凭本接口取得授权。

## 跨时段共用一个账本

24 次首试及中间的诊断、改造、保留题校准可能跨越多个同价时段。原先只能登记单个连续时段。把高峰间隙算作空闲会低估费用，而重新冻结或重建账本会失去全轮约束。新计划可以在首次预留前用有序非空数组列出多个具有相同费率、同一授权范围的 `{start_ms, end_ms}`。旧的单对象形式保持原摘要。时段左闭右开，重叠、倒序、缺口内派发、跨段结算均拒绝。每次派发仍要单独核实价格与授权。

同一个试次从首次预留到最后核销必须落在同一段内，服务间隙不暂停试次时钟。只有完成并关账后，下一试次才能在后续获准时段继续。验证端及派发端共用相同检查。合成试验首段 [1000,5000) 和次段 [9000,15000) 各计 1804 单位，重启后合计 3608 单位。首试未关闭时在 5000、8000、9000 毫秒派发均拒绝。未设置实际时间表。

## Submission 接入同一试次

[Attempt.serve_submission](../../../benchmarks/goal/attempt.py)将已审核的一次 μ 试次独占交给 [原生管道](../../../benchmarks/clients/attempt_wire.py)。启动票使用冻结题面原始字节，首个 Chat 请求再核对实际任务。模型传输复用原有计量器。每个动作按已核销回复中的批次位置、对应模型请求号、工具名与完整参数核对，逐个询问外层授权。提议本身不给权限。发出决定或回复前，外层必须确认已保存这次放行意图的摘要。

`python3 -B benchmarks/goal/test_attempt.py` 使用真实临时 SQLite 库、内存流与替换的网络调用，共 10 项通过。包括原生题面漂移、替换动作、拒绝后仍收到反馈、持久化失败、撤销、核销后断线、未明费用保留和拒绝重开。EOF 只关闭这一端的权限。上游计量、记录放行意图、客户端收到字节、工具执行和用户目标达成分别取证。外层仍须提供真实身份、时限、审批、可信的持久化与通道，不得从内存测试推断已有这些条件。

## 原生反馈、撤销和放行意图

`c7bd8ab` 后复现了三个实质风险。旧通道允许重发第一轮题面而触发下一次模拟派发，也能在投票拒绝后接受成功反馈。预检等待期间或预留刚完成时撤销，原逻辑到派发后才停止。另有一个诊断问题，九动作的已核销回复会被通道截断，原生适配器丧失判断容量错误的机会。

- [反馈核对](../../../benchmarks/goal/native_feedback.py)按 A/B 的原生普通消息和重建投影分别读取上一批提案与工具观察，并始终核对原题面。拒绝票要求对应拒绝反馈。未到达逐项审批的提案只认已知的 Host 验证或守卫诊断。该检查依赖冻结版 A、B 的记录格式，产品或上下文变化时须重新实测。它不能独立证明文件与运行结果。
- 计量器在预检后、预留后分别检查撤销状态。撤销后不发请求。已落账的预留等待单独核销。超限回复仍交给原生适配器，不能在通道获取可授权动作。
- 同一受保护的 SQLite 账本增加 `native_intents`。开启、逐项批准或拒绝、已核销模型响应的摘要都要按通道顺序提交，才可向客户端写入。原始输入输出不入此表。开通道不占首试，已结算的试次按最初派发时间和服务窗口约束，记录意图不能证明收到或执行。无正式账本，未迁移旧试次。
- `python3 -B benchmarks/goal/test_attempt.py` 18 项、`python3 -B benchmarks/goal/test_native_feedback.py` 4 项通过，覆盖上述失败、存储失败、审批过期、断线和重开。六套合计 410 项。尚未在正式试次验证实际模型返回、跨机投票、计量和工具反馈的结合。

### 原生回复时限

合成时钟使账本写入从期限前一毫秒跨过截止点。旧实现会把过期的许可或模型回复交给客户端。现在 `Journal.record_native` 在事务前后复核时钟，取原服务窗口、已开始试次的原始截止及当次回复较短期限的交集。临界时刻保留已写入的意图和已核销费用，停止放行。后续动作仍须重新授权，不能继承前次许可。外层监督需另外处理写入阻塞、失联和已生效动作。`python3 -B benchmarks/goal/test_attempt.py` 覆盖开通、响应、授权和短期许可届满。

### 试次终态

`python3 -B benchmarks/clients/test_native_result.py` 的 13 项合成核对包括真实临时 SQLite 重开、最后一轮动作后的预算停止和 70 轮全部 8 个动作。`native_result.check` 将同一次启动的有界 stderr、实际退出码、管道计数和已提交的意图逐条对应，区分拒绝、完成、预算、失败与未确认效果。参数和投票不能代替 OBS。诊断文本本身没有流编号，主控仍需证明独占管道归属并确认退出和回收。终态核对不能代替交付物检查或独立判题。

### 对照的实际输出上限

本轮登记策略的 `max_tokens` 是统一的每请求最大输出 token 数。Chat 的 `max_tokens`、Responses 的 `max_output_tokens`、启动测量和最终回执须逐次相符。不同值即使都在服务容量内也会改变对照条件。曾在同一合成计划下用 1、4095、4097、393216 分别替换已登记的 4096，原实现均进入传输绑定。新实现全部在绑定前拒绝。两种协议又分别验证较小的线上请求上限会在披露回调和预算预留前停止。全额预留仍使用授权的输入、输出上界，固定控制参数不转为正式参数。

2026-12-27 再核对 [DeepSeek 定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，模型版本和空闲、高峰两套单价继续与批准文件一致。Mac 在干净环境中仅与固定 API 主机完成 TLS 1.3 握手和证书验证，未发送 HTTP 请求或凭据。实际派发前仍须复核服务条件。

### 原生请求与单次审批

`clients/native_channel.py` 在 Mac 端复用 `Attempt.serve_submission`。每次只接收一条认证消息，先核对实际长度，再交给两端共用的 `attempt_wire`。只有可信结束标志能产生 EOF，断线应抛错。客机先按提案原文落实许可，无法兑现则不向客户端交付这张票。模型请求的外发复核、计费与动作审批相互独立。

`goal/native_review.py` 提供人工逐项复核回调。完整参数以转义 JSON 呈现。每次决定绑定一次性随机值、运行、试次、原始输入、序号和截止时刻。它没有默认同意项，不能替代外发检查、执行隔离或实际交付判据。

`(cd benchmarks/clients && python3 -B -m unittest test_native_channel)` 4 项，`(cd benchmarks/goal && python3 -B -m unittest test_native_review)` 8 项。模拟收发、拒绝、核销后断开、过期和重放均按预期处理，仅用临时账本。此处未运行付费模型，也没有让任何密钥进入客机。

### 候选登记和服务时段

`goal.study_plan.candidate` 只在内存合并脱敏题单、批准原文、各题工作盘和镜像摘要、共享工具链、执行权限和给定服务日期。实际登记前须复核计划，上游模型版本和价格另查。上海时间周末全天与工作日 09–12、14–18 以外的区间按 UTC 毫秒登记，连续跨午夜合并，间隙保留。`service_deadline` 每次核对观测版本、费率、预留上限、原始起点和当前时刻。不允许别名替代实际版本或跨窗恢复。`(cd benchmarks/goal && python3 -B -m unittest test_study_plan test_meter test_attempt test_goal)` 69 项通过，未初始化正式账本。

### 诊断题的逐项授权和终态复核

`benchmarks/goal/native_scope.py` 的 `Scope` 只对一次已认证的公开题目生效。可分开授予开启、读取、检索、证据、任务日志页、编辑、前台执行和 Git。工具声明仍由原生客户端决定。普通操作仅可改一次性候选文件，独立的 Git 票仅可改候选 Git，不能发布到外部。常规命令对照显式清单，未识别脚本没有人工审批时拒绝。任务日志页原本全部拒绝，现在按 16 位小写十六进制任务号、流、偏移或查找区间和 4096 字节上限逐页授权。

`native_evidence.decisions` 核对 Mac 侧每项投票、账本和下一次已确认边界。`review` 独立核对启动事实、工具 OBS、实际变动、投票序列、任务终态、交付与全新判题、当次收费及诊断轨迹。复测须另外核实执行内容和版本一致性。没有实际回执或有未决效果时不得生成正式结果。`(cd benchmarks/goal && python3 -B -m unittest test_native_scope test_native_evidence)` 20 项通过，仅为离线测试。

`preflight.py` 在启动客机前从实际命令读取唯一的 `-smp`、`-m`、`-nic` 及 UTC 毫秒。起初篡改其中任一参数仍可通过原验证器。现在 `native_receipt.launch` 和终态重新核对两次，要求 2 vCPU、8192 MiB 和无网络。`(cd benchmarks/clients && python3 -B -m unittest test_native_receipt)` 10 项通过。

### 首次派发前登记

`diagnostic_driver.py preview "$private"` 在 Mac 仅读取原封存准备的脱敏 draft。保留 A、B 以及三个诊断任务和原判题校准，V/T 的标识为承诺摘要。经隔离目录中的 `next_trial` 和总检后冻结[条件](conditions.json)与[清单](manifest.json)。计划 SHA-256 为 `0b6691e073a6dba410d922209614985eb01aa23119efecb980d89bdef55d1295`。不变的共同策略、工具链和九个输入分别复算。选择 2026-12-27 起连续 21 个上海日历日的保守空闲时窗，覆盖跨日试次与阶段间离线工作，工作日白天高峰时段一律排除。每次启动仍核对[当前定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、服务版本和时间。自实测启动时刻计最多 10800 秒，不因连接等待延长。

真实使用时先核对 `status`、本地原始账本和所有预检。Mac 经专用父进程管道向 `run` 传一次服务凭据。工具提案逐个审批，只返回当前试次授权。在下一个已确认边界记录票据时刻，额外保留执行命令与观察在受保护的本地目录以供判明复测。`assemble` 核对回执和逐命令复测判断，生成待复核结果，不自动关账。`python3 -IB benchmarks/goal/test_diagnostic_driver.py` 和 `python3 -IB benchmarks/goal/test_native_session.py` 覆盖真实临时 SQLite、六轮受控消息和独立 Git 权限、摘要切换、计费前拒绝、未确认执行及禁止重发。

### 中断和首试关账

`native_session` 在本机写入付费派发前的脱敏检查点，记录当前已审核的请求摘要、能看见的观察及工具结果摘要、摘要窗口和上一批投票。它只证明外发复核，不证明已经派发，更不证明模型使用了某条观察。正式派发与费用仍以唯一账本为准。`meter` 在确认收到 HTTP 状态码时允许本机报告固定阶段和状态码；响应正文不会进入错误文本。模拟 HTTP 429 时保留原预留。

曾在临时目录删除首试轨迹，R39 尚未开始时仍能通过关账前复核。现在每个已登记原生 D 首试关账前读取对应轨迹，核对身份、事件、摘要和终态。R39 比较必须沿用原文件。`(cd benchmarks/goal && python3 -B -m unittest test_meter test_native_session test_native_evidence test_diagnostic_driver)` 38 项通过，`python3 -B benchmarks/test_verify_goal.py` 31 项通过。

## 已核销的外部故障与批准替代

[实测断点](trials.md#d1-a-版首试的外层传输中断)使用原始账本全部核销行，缺少终态测量的试次不能把动作数、重复数和复测填写为零。先比对故障证明、就绪归档、实际启动、独立作业状态、最后一项授权和销毁结果。账本无预留且效果可界定后，保留原记录并核对 `verify_goal` 的已核销历史，再执行 `attempt.close_reviewed`。只有从原始首试、用户批准、修订摘要、独立预检互相核对到同一个位置才可开始一次替代。

`diagnostic_driver.py` 的 run 和 assemble 默认使用首试。已批准替代必须两处显式给出 `--trial 2`。每一条批准、请求号、核销行、独立审阅和最终轨迹绑定该编号。未标记的历史意图属于首试。相同位置的旧流不能转入新试次。只有新的 `review-NN.json` 记载的授权和可见输出与最终捕获逐条相符，才可以使用其中的普通命令做本地复测判定。未返回下一次请求时保留观测缺口。公开目录只收脱敏摘要。

恢复时先运行 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"`。进行中的试次可能已结算所有请求但仍未关账，须先看 `Journal.status()`、`events(position, trial=2)` 和 `native_intents(position, trial=2)`。进程、意图、回执任一未查清时不得以重新启动恢复。永不重新初始化已有账本。

### 正常结束后的本地记录

首先核实 `hosted-ready.json`、`hosted-linked.json`、`checked.json` 和清理结果。检查私有材料中每一个普通执行的提议与观察，按 `native_evidence.decisions` 契约在受保护的 `retests.json` 中保存整数请求号对应的布尔值。所有普通命令都要有结论，只有实际运行且版本吻合的复测才可登记为真。没有命令时写空对象。Git 授权单列。

```sh
python3 -IB benchmarks/goal/diagnostic_driver.py assemble "$private" --folder "$folder" --position "$position" --trial "$trial"
shasum -a 256 "$folder/proposal.json"
```

人工独立复核原始终态、实耗、交付形态、清理、归因、脱敏和判分，再将复核的文件摘要传入，不要自动串联两个步骤。

```sh
python3 -IB benchmarks/goal/diagnostic_record.py "$private" "$folder" "$position" "$trial" "$reviewed_sha256"
python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

`diagnostic_record.py` 只处理独立判题已经完成的正式 D 样本。锁定本地结果文件，重新装配并逐字节核对，先在副本中验证整轮的历史和费用，才创建三份脱敏记录并追加一行，再复核并关闭对应的 SQLite 记录。跨文件写入和数据库提交不具备统一事务。中断后先核对原件和账本，已有文件、重复行和签名不符都不得覆盖或盲目重做。

### 追加替代的唯一范围

2026-12-27 在两个独立外部中断均已核销之后，用户另行[批准一次同条件追加替代](evidence/authorization-d1-a-3.json)，以[长报文预检](connection.md#只读补取最新的密文分段)通过为前提。仅 `R34/D1/A` 可显式使用 `--trial 3`。保留两条中断行，第二条修订同时指向首试与紧邻的第二次尝试。新记录的 `replaces_sha256` 绑定第二条原始行所指材料。任何一个先前尝试有有效结果、尚未关账、授权摘要复用、缺少长报文预检或关联不一致，都不具备放行条件。收费仍使用唯一账本，原有条件与总额不变。不得继续追加。
