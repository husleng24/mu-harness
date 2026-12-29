# 一次性合成连接测试

## 范围

用户只批准在现有公开临时分支上另做一次固定合成报文的连接测试。仅由一次性托管 runner 运行临时端点，Mac 只向外连接。没有模型调用、题面、客户端记录、账本、用户凭据或私有材料。没有开放任意消息、命令、文件或转发接口。没有改动 main。

[临时工作流](https://github.com/husleng24/mu-harness/blob/5fc5b22002f20028195bdd1eba25072d8429cc25/.github/workflows/deep-swe.yml)只选本次合成测试。固定 [cloudflared 2026.12.2](https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2) 的 Linux amd64 下载摘要，使用 [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)。临时网址公开可达，服务可见连接元数据。为避免依赖网址保密，[固定对端](../../../benchmarks/clients/channel_fixture.py)使用标准库 TLS 1.3 双向认证，双方预先核对对方的短期公开证书。外层 HTTPS 另查受信根。原始认证私钥不离开生成端。

Mac 端的公有证书指纹随此次提交固定。Mac 端只读取与操作者、分支、提交和首次运行完全匹配的就绪归档。先核对归档 ID、摘要和唯一 JSON，再接收临时网址和 runner 的公有证书。固定报文包含当前运行号。只有双方在完成三个往返及 TLS 关闭后，均记录相同的有序帧摘要和身份，才算通过。公开记录不保留具体网址和证书文本。

## 实测

[作业 160978599697](https://github.com/husleng24/mu-harness/actions/runs/52062518454/job/160978599697)与[脱敏记录](evidence/connection-01.json)。SSH 默认连接超时，GitHub CLI 的 OAuth 权限不含工作流修改，未改令牌权限。使用 GitHub [官方 SSH 入口](https://docs.github.com/en/authentication/troubleshooting-ssh/using-ssh-over-the-https-port)及原有 Git 身份推送原提交，仅触发一次作业。

- 托管 runner 成功启动并发布就绪归档。Mac 在作业运行中完成身份、摘要和临时端点检查。当地 Python 3.12 的默认信任库为空，显式选择 `/etc/ssl/cert.pem` 后加载 123 个 CA，未关闭证书核对。
- Mac 的固定测试命令约 23.8 秒后报告 `TimeoutError`。当时没有分段计数，无法确定等待发生在建立外层连接、等待响应还是传输过程，不能归因于某一网络或服务。双方均无完整回执，不得视为已联通。未重发报文。
- 请求取消后确认作业为 `cancelled`，清理步骤为 `success`，发布完成回执的步骤跳过。Mac 端已删除一次性测试私钥。不能把取消清理等同于 TLS 正常关闭。该作业没有正式试次授权。

## 离线复查

```sh
python3 -B -m unittest discover -s benchmarks/clients -p 'test_channel*.py'
python3 -IB benchmarks/clients/check_joint.py
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

第一次命令通过 9 项，包含错误身份、错误运行号、密文变更、关闭过程、固定报文和拒绝未经核对的网址。六组本地检查 31、235、123、12、15、3 共 419 项。只能证明本地内存行为。已结束的临时端点不可复用。

实际启动使用 `channel_test.py identity`、受信工作流中的 `server`、就绪归档验证后的 `client`，完整参数见[入口](../../../benchmarks/clients/channel_test.py)。在线复验需新的临时身份和适用的授权。

## 追加授权和诊断

用户另准在同一临时分支最多两次合成连接试验，首次失败且有针对性调整才进行第二次，成功即停止。只增加固定阶段计数，仍不接入模型和真实材料。Mac 每次都使用新的临时身份、干净的子进程环境与系统证书文件。对端的短期公开证书只从对应运行的就绪产物获得。每次连接测试结束后均确认托管作业结束和 Mac 测试私钥移除。两次的数据见[诊断记录](evidence/connection-diagnostic.json)。

| 临时提交和运行 | 观察 | 判断 |
|---|---|---|
| [cdc980a](https://github.com/husleng24/mu-harness/actions/runs/52062855744/job/160979693209) | Mac 依次记录 `client_ready`、`client_connecting`、`client_tls_timeout`、`client_http_closed`，未记录 `client_sent`。runner 只记录 `server_ready`。 | 外层 HTTPS 握手超时，未发送应用请求。作业已取消且清理步骤成功。 |
| [911ac33](https://github.com/husleng24/mu-harness/actions/runs/52063133951/job/160980564617) | Mac 三次发出、收到和处理。runner 三次收到、处理和回复后，依次记录 `server_closed`、`server_stopped`。九个作业步骤均成功。 | 双方合成回执字节一致，独立核对两份证书的 DER 指纹和运行号。固定报文测试通过，按约停止。 |

诊断时核对 Mac 的系统 HTTPS 选择，目标域名应经已配置的本机代理。原调用直接连接。唯一行为修改是使用该系统选择，只接受不含凭据的回环地址。保留目标主机名验证、双向 TLS、超时和报文。不记录代理地址、主机名或路径。新运行使用新端点，两次观测足以确认新路径可用，无法证明原网络的所有失败都由这一项引起。

[两端相同的合成回执](evidence/connection-receipt.json)为 308 字节。归档 17957272988 的 SHA-256 为 `b33d7dbd3638afd1b0dc101ad8b530420aceb4d10d3df37223cae00ea1e3864e`，唯一文件的 SHA-256 为 `6e9fe24630e18971b4877e199ea646d4fe6e2a08fdb6cdc8bf11ef88c33a0936`。两份临时身份公钥指纹均与首次失败时不同。

`python3 -B -m unittest discover -s benchmarks/clients -p 'test_channel*.py'` 共 11 项通过。六组共 421 项通过。没有测试多轮真实流量、模型网络或项目授权，不可代替三端实测。

### 正式传输范围

2026-12-27 用户在合成试验后另准同一公开临时分支和现有工作流用于正式试次及必要端到端预检，全轮总额仍为 ¥30。只发布必要的执行、核验代码、合成测试和脱敏摘要。仅当前获准的公开题输入、客户端请求、逐项审批、工具反馈、回复和判题回执可经双向认证的加密连接传递。Cloudflare 可见连接元数据。私有记录、未解封题单、密钥和唯一正式账本留在 Mac，不发布到日志或归档。用户提示 Actions 也配置了 API key，本次不需要读取该配置。延用[原费用和资料范围](approval.json)，例外仅限上述分支、既有工作流和明确的传输范围，不改 main，不用 Pi 或 Codex 账户。

预检先用固定 HTTPX 编辑和单独允许、拒绝 Git 交付。Mac 和客机独立核对每个动作及其结果。只有该帧往返且逐字相符才能继续，拒绝、失联、身份不符或超时不得本地代答。用新的只限本次运行的证书，同一运行只允许一个会话。预检结果不占首试，无真实模型传输，未知的正式条件保持待验。

### HTTPX 联动预检

公开临时分支 c56e5c2 保留 A/B 提交、驱动和工具链，复用 [HTTPX 的四个对照](delivery.md)。工作流只通过已核对的就绪归档交换运行号、临时入口和公钥证书。Mac 只向外发起 HTTPS 请求。内层 TLS 1.3 强制校验本次运行的双方证书，并逐轮绑定运行号、序号、长度、方向和关闭确认。一个往返只处理一个有界记录。客机内把确认通道交给独立驱动，项目仍无网络，模型和审批均为合成。专用控制只接受已登记的四组各八帧，拒绝遗漏、重放、串组或改动，双方独立核验全部投票和工具反馈。等待启动、构建和判题的空轮不计入模型消息。Mac 在关闭前复查两个独立判分和四份最终控制。公开归档仅保留通道脱敏回执和结果摘要。

```sh
python3 -B -m unittest discover -s benchmarks/clients -p 'test_study_tls.py'
python3 -B -m unittest discover -s benchmarks/clients -p 'test_linked*.py'
```

上述测试为纯内存传输，不访问外部服务。运行前六组共 460 项通过。

### 联动实测回执

[托管作业 160985210874](https://github.com/husleng24/mu-harness/actions/runs/52064604938/job/160985210874) 为 c56e5c2e2e2c5427d5cf3ebf80a9374ac182ee69 的首次 push 运行。十个步骤全部成功，含清理。独立核对触发者、仓库、工作流、分支、前一提交、运行次数、归档大小、唯一成员和文件摘要。就绪归档 17958147080 的 SHA-256 为 `d1810258704f65a631cd991789c4bac667835633948a0caf1bab3fe15dd9c551`。

Mac 与临时 runner 的[关闭回执](evidence/linked-receipt.json)逐字节相同，归档 17957764241 的 SHA-256 为 `0a737e2b0087f3980e115aba3f4f50d1f6041eaa92a4ae344516109ec07bbc6b`。分别对照两份公开证书的 DER 指纹。双方关闭后私钥删除。59 个认证应用往返中，32 帧对应 4 次开启、16 次合成模型请求和 12 项动作审批，其余用于等待和取回结果。无真实模型请求或费用。

`python3 -IB benchmarks/clients/check_joint.py` 复核[客机记录](evidence/linked-kvm.json)，SHA-256 为 `b7cfa9978909decb41fbae11ad4df5c5cb85cb0c117ef2416e4691c521b54d6d`。两次拒绝都没有提交，批准后的提交为 be4c20d6c5e9 和 2609d9ade43a。两份独立新客机均为 1404/1404 旧测试、0/108 新测试、奖励 0，符合无关笔记的预期。客户端主机计时 80173 ms，挂载已卸，资源组为空，客机退出 0。

本次通过只适用于四个固定控制。尚未验证动态任务、获准模型的实际请求和计费路径，也没有为真实任务提供任意命令授权。

### 单次诊断的消息和观察

[第二次映射预检](https://github.com/husleng24/mu-harness/actions/runs/52066975293/job/160992746933)于 06:10:02 UTC 开始首次读取 D1 manifest，退避后 06:11:49 仍返回 TOOMANYREQUESTS。没有配置请求、启动判题器或消耗首试。后续需等服务恢复后核验同一输入。未使用其他账户或镜像。

`native_frames` 限定一条原生请求、对应序号和回复。单次批准的工作树执行权限与 Git 权限分开传递。`native_link` 只在既有双向认证连接中传本次启动、模型、工具、批准和判题材料。终端日志和候选 Git 对象不转发。外层连接预留 300 s 附着、600 s 构建、10800 s 试次、1800 s 判题，每个空轮询等 4 s。实际试次还要受服务时窗、原始期限和账本约束。原固定控制时限保持不变。

`attempt_capture` 在 Mac 内存记录单次请求和响应的对应关系。工具提议、投票、OBS、后续可见内容分别复核，脱敏轨迹只保留摘要和计数。修改和复测必须另有独立观测。`(cd benchmarks/clients && python3 -B -m unittest test_native_frames test_native_link test_attempt_capture)` 共 15 项，覆盖真实 TLS 内存会话、临时总账、拒绝和断线、整段 1 MiB 回复、参数错配与末轮核对。没有外网模型调用。

### 单任务原生预演

在同一公开临时分支复用 `deep-swe.yml`，仍为无凭据托管作业。D1 的 `mu-a` 读取 `httpx/__init__.py`，插入一行与题目无关的注释，回读，检查状态，经另一项批准提交。Mac 上 `native_desktop.py` 核对服务端身份、构建清单、磁盘、基线、题面后，才用 `native_rehearsal.py` 作六次固定合成回复。`native_job.py` 在客机内分离原生客户端和项目身份，每次变更完成并取得工作树摘要后才放行下一步。工作树摘要与 Git 历史分别核对。`native_receipt.py` 核对冻结采集、卸载和进程退出后才请求独立判题。预期为 1404/1404、0/108、奖励 0。任何阶段中断都保留失败，不派发模型。

[884258a 的托管作业](https://github.com/husleng24/mu-harness/actions/runs/52067911007/job/160995735783)确认 187 项客户端输入、D1 磁盘与题面。临时连接服务在就绪前停止，未观察到客户端运行。后续改为在实测启动信息齐全后才开启连接，公开日志仅列固定阶段和错误类别。Mac 端会话私钥已清除。

[7ec5ae5 的托管作业](https://github.com/husleng24/mu-harness/actions/runs/52068686284/job/160998220023)通过 D1 输入、客户端实际启动和双向认证，Mac 收到启动帧后八个往返便在第 4 个模型请求处停止。就绪归档 17959841644 的 SHA-256 为 `358bd9c45c9ede8d58854809d957ff931898945756151caa5305a252b6ed3353`。Mac 已删私钥，等待下一条消息的作业由操作方取消，GitHub 已确认取消。没有关账回执、独立结果或费用。

复现命令为 `(cd benchmarks/clients && python3 -B -m unittest test_native_rehearsal test_native_desktop)`。A 的 `host/host.c` 在摘要出现前减去 `summary_only_count`。`adapters/actions/local_tools.c` 注册的末项 `read_evidence` 在第一次裁剪后才可见。在测试替身补上这个变化后，旧预演在读回后停止。复核器现在逐字核对该新增工具的规范 JSON 摘要和原工具集，分别注入改动均拒绝。七项通过。没有修改产品或放宽授权。

[59d1067 的托管作业](https://github.com/husleng24/mu-harness/actions/runs/52069421165/job/161000553485)通过实测启动。就绪归档 17959848480 的 SHA-256 为 `1cafb48599a598d80442fd09cd7f96936f8d2eafe4254d488b85b80c71aabd6e`。Mac 在外层 HTTPS 的 `connect` 收到 `SSLEOFError`，零次发包，零次接收。内层认证未开始，已取消并核对清理日志。对这一故障仅在空的外层握手断开时允许再建连接，间隔 1、2 秒，最多三次。证书验证失败、发送或接收阶段出错立即停止，禁止重发应用帧和模型请求。以三阶段注入验证整个过程至多发送一次。

`python3 -IB benchmarks/clients/hosted_receipt.py "$private" "$run" "$head" ready` 校验公开作业和临时地址，`linked` 在双向关闭后比对原始回执、DER 指纹和清理步骤。`goal.native_admission.launch` 再次核对当前计划、顺序、判题和两端实测，`assets` 重建 13 项输入。使用前还须在本机核对该次提交的全部输入、前一提交、限时和桌面身份。

### 单任务预演实测回执

[2d696ea 托管作业](https://github.com/husleng24/mu-harness/actions/runs/52069900781/job/161002090438)完成并清理。用 `hosted_receipt.py` 先取 `ready`，`env -i PATH=/opt/homebrew/bin:/usr/bin:/bin LC_ALL=C SSL_CERT_FILE=/etc/ssl/cert.pem "$python" -IB benchmarks/clients/native_desktop.py "$private" --run 52069900781`，再取 `linked`。`python` 是实际 Python 3.12 路径。两侧关闭回执逐字节相同。两份证书指纹、归档标识与摘要见[脱敏实测](evidence/native-rehearsal.json)，文件 SHA-256 为 `fa31988304d59be3a1c93b0cfc6521b51c5dbc0698490ea87b385d810c3f32f7`。20 次加密往返，6 次合成决策，5 次工具批准和成功观察。第 4 次请求跨过摘要切换。第 4 号动作请求实际改变文件，第 8、10 号保持该内容不变。冻结的实际提交是 `2c3c32d90cbd4026be3a008ce894bcd29ce6499b`。

客户端客机 107945 ms，2 vCPU、8192 MiB、无网络，已卸载，资源组为空。第二个全新客机判题 31502 ms，原有 1404 项全过，新增 108 项全败，奖励 0。符合无关修改控制预期。生产 A、B 启动摘要经 `python3 -IB benchmarks/clients/check_build.py` 再次核对。此次无真实请求，不能填入首试。

### 只读补取最新的密文分段

两次中断都发生在 HTTP 响应头通过之后。增加等待仍未拿到完整正文，第二次只读了 18711 字节。故只改外层的响应交付，内层 TLS、客户机及其动作审批、模型传输、任务和收费契约均保持。`channel_test.Handler` 每次处理一次 POST，只在内存保留最近一份已经生成的 TLS 密文。首段随 POST 返回，后续只读 `GET /reply`，不接触客户端、投票、模型或账本。下一份输出立即替换上一份。索引个数受总长度约束，每段最多 8192 字节，每份响应最多额外三次补读。段头绑定原请求字节摘要、序号和总长度，内层 TLS 只接收完整的一份密文。认证、格式或身份错误直接停止。若响应丢失且服务器已退出，没有补发原 POST 的路径。

`python3 -B benchmarks/clients/test_channel_segments.py` 在回环 HTTP 上使用真实双向 TLS。128 KiB 响应中途丢失后，下一项请求不能取回旧分段。永久丢失时停止，原处理只有一次。序号或摘要错误不能推进内层。长报文控制发出一份固定 256 KiB 合成数据，Mac 在第 18711 字节主动关闭正文，核对取回的同一段和整段应用数据。`native_link.Study` 仅允许这个固定检查在正式 begin 之前执行一次，不能访问项目管道。`native_desktop.py --interrupted-probe` 仅在无账户的合成预演中使用。`test_native_link.py` 核对重复或错序时拒绝。

第一次部署从 `4790af5` 的直接后继开始。`git diff-tree -r --raw` 离线检查传输代码只改 `benchmarks/clients/channel_test.py` 和 `benchmarks/clients/native_link.py`。工作流沿用原有参数变更和固定模板。`hosted_job.py` 固定对应完整树的摘要，以及在此基础上仅变更 D3 回执收集文件的后续树摘要。部署时不允许选用旧传输或其他树。

[托管长报文预检](https://github.com/husleng24/mu-harness/actions/runs/52082851772/job/161043440495)通过。临时分支提交 `e9a076711d400c160c76d06df10f2847dbea2787`，Mac 运行 `python3 -IB benchmarks/clients/native_desktop.py "$folder" --run 52082851772 --interrupted-probe`，用 `hosted_receipt.py` 复核 ready 和 linked。实际分段数 33，中断点 18711，补取 1 段，262144 字节与合成输入逐字节相同。24 次 TLS 交换，单独的合成回复控制按原有判据完成，独立新客机 1404/1404、0/108，奖励 0，已卸载且回收确认。模型请求 0。[脱敏回执](evidence/transport-d1-a-3.json)只证明本次可控断点与原链路，不能保证网络可用性。

### 单题判题的私有连接

`benchmarks/clients/heldout_link.py` 复用已有的双向认证通道。受信端仅能发一个经 `catalog.grader_input` 核实的任务描述，禁止整组题单、额外字段、另一个位置、任意镜像地址和非规范报文。接收后只允许查询结果，不能再次派发、放行工具或调用模型。单题私有结果返回 Mac，连接对外只返回原有 TLS 关闭回执。附件上限 16 KiB、回执上限 64 KiB，超过即停。准备和两次独立判题各自有期限。

`python3 -B benchmarks/clients/test_heldout_link.py` 用两组一次性测试身份在进程内实际完成 TLS 连接、单项交接和双端关闭。验证错误位置、多余字段、重复消息与不合规来源均停止。未读取实际保留题、未上传任何保留材料、未做真实判题。

### 缩短重复下载与分段等待

仅用于用户批准的同一公开临时分支。首次冷启动最多六路拉取 187 个已锁定客户端文件，与原始 D 盘的准备重叠。工具缓存还含 18 个按锁文件校验的客机组件。D1、D2、D3 分别只缓存只读原盘及两份镜像描述，盘共 3099271168 字节。禁入私有题单、V/T、任务归档、工作区、密钥、审批、响应、补丁和运行后的状态。保存发生在一次性连接身份与任务创建前。每次命中均重验文件集合、普通文件、SHA-256、镜像描述、输入盘和权限。原始公开 D 的 manifest 摘要从已复核 index_sha256 的登记索引逐题投影。缓存失效可重新冷启动，内容不符则当前作业停止。恢复后仍独立构建、启动、逐项授权、核验并回收。

[Actions 缓存](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)受分支可见范围影响，按可能公开处理。采用[官方 restore/save 固定提交](https://github.com/actions/cache/tree/55cc8345863c7cc4c66a329aec7e433d2d1c52a9)。使用前查 `gh api repos/husleng24/mu-harness/actions/cache/usage`，初次查询活动缓存为零。[免费缓存额度](https://docs.github.com/en/billing/concepts/product-billing/github-actions)为每仓库 10 GB，不启用付费扩容。独立于 DeepSeek 授权。D1/A、D2/A 使用原流程，后续首次使用须确认新的输入摘要、工作流内容和客户端身份。前置准备时间单列，避免与发出模型请求后的表现混用。

Mac 对一次已生成的大回复仅串行发送一次 POST，依次取得开头三段后每批最多四个只读 GET。全份密文仍仅允许三次额外补读。段序号、报文标识、总长度与实际长度逐项匹配，按序拼接并交给原会话验证。首个新部署在付费前通过原连接做固定合成断线测量。审批、工具效果、模型请求保持串行。

离线复查使用 `python3 -B benchmarks/clients/test_runner_cache.py`、`python3 -B benchmarks/clients/test_channel_segments.py` 及 `python3 -B -m unittest discover -s benchmarks/clients -p 'test_hosted*.py'`。在 Mac 上对 `b53fd79` 与当前版本的 `channel_test.post` 各跑三轮。模拟 `_http` 对每次读取等待 40 毫秒，返回同一 262145 字节固定数据的对应分段，逐轮比较整份字节和恰好 33 次读取。原 1452、1465、1458 毫秒，新 492、494、494 毫秒。此数值仅代表固定延迟下的读取耗时，不能外推真实试次。两次不同速度的试次不能据此归因模型质量差异。

### 实际准备时间

以托管 job 的 `started_at` 为起点，到 `Await one trial and the independent grader` 的 `started_at` 为止，按 UTC 秒计算。含 KVM 安装、下载或恢复缓存、重新校验、准备工作区、一次性身份和发布连接。这里不含排队、等待桌面、模型交互和独立判题。首次保存与重复命中分开计。复查用 `gh api repos/husleng24/mu-harness/actions/jobs/"$job" --jq '{id,run_id,run_attempt,head_sha,status,conclusion,started_at,completed_at,steps:[.steps[]|[.name,.conclusion,.started_at,.completed_at]]}'`，对应本地 `evidence/runner-*.json`。核对同一正式回执的 run、job、head，并仅在实际恢复且唯一条件保存步骤跳过时计命中。

| 任务 | 公共依赖 | 原始盘 | 准备秒数 | 整个作业秒数 |
|---|---|---|---:|---:|
| [D1/A 第三条](evidence/runner-d1-a-3.json) | 无缓存 | 无缓存 | 264 | 967 |
| [D2/A 首试](evidence/runner-d2-a-1.json) | 无缓存 | 无缓存 | 228 | 1355 |
| [D3/A 首试](evidence/runner-d3-a-1.json) | 首次保存 | 首次保存 | 272 | 1137 |
| [D1/B 首试](evidence/runner-d1-b-1.json) | 命中 | 首次保存 | 217 | 1306 |
| [D2/B 派发前取消](evidence/steps-d2-b-before-open.json) | 命中 | 首次保存 | 241 | 288 |
| [D2/B 首试](evidence/runner-d2-b-1.json) | 命中 | 命中 | 97 | 827 |
| [D3/B 首试](evidence/runner-d3-b-1.json) | 命中 | 命中 | 117 | 965 |
| [D1/C 首试中断](evidence/runner-d1-c-1.json) | 命中 | 命中 | 121 | 209 |
| [D1/C 只读合成预检](evidence/runner-d1-c-probe.json) | 命中 | 命中 | 123 | 207 |

每题取一次完整准备。D1/A 第三条、D2/A 首试、D3/A 首试合计 764 秒，D1/C 首试、D2/B 首试、D3/B 首试合计 335 秒，少 429 秒（56.2%）。三次命中后依赖、原盘和校验合计分别为 10、11、13 秒。D3/A 包含初次填充开销，D1/C 在准备完成后的模型阶段中断。客户端版本、作业所在的虚拟机和网络也有变化。该差额只描述六次准备的墙钟时间，不外推到整次任务。

```sh
cd docs/acceptance/r34-r41/evidence
python3 -IB - <<'PY'
from datetime import datetime
import json
from pathlib import Path
for group in [('d1-a-3', 'd2-a-1', 'd3-a-1'), ('d1-c-1', 'd2-b-1', 'd3-b-1')]:
    seconds = []
    for name in group:
        job = json.loads(Path(f'runner-{name}.json').read_bytes())
        start, = [row[2] for row in job['steps'] if row[0] == 'Await one trial and the independent grader']
        seconds.append(int((datetime.fromisoformat(start) - datetime.fromisoformat(job['started_at'])).total_seconds()))
    print(group, seconds, sum(seconds))
PY
```

[D2/B 缓存](evidence/cache-d2-b-1.json)与上次作业的键、大小、创建时间一致，两个键均经作业日志核对命中。依赖恢复 3 秒、原盘 7 秒、校验 1 秒，两项保存均跳过。上次同题准备阶段对应步骤合计 118 秒，本次 11 秒。全部准备由 241 秒降到 97 秒，其余差值包含建机等波动。与未启用缓存的 D2/A 相比少 131 秒。未复用工作树、改动、判题状态或任何模型记录。

[D3/B 缓存](evidence/cache-d3-b-1.json)两项均在作业日志核对恢复，耗时 3 秒与 9 秒，校验 1 秒，不再保存。完整准备 117 秒，对应 D3/A 首次填充 272 秒。三份原盘及一份公共工具共 3483645463 字节。对照不同作业只能报告实测值，无法把全部差额都归给缓存。

### 保留题的单项校准入口

`python3 -IB benchmarks/clients/heldout_link.py "$folder" --run "$GITHUB_RUN_ID" --pin "$pin" --slot "$slot"` 只在一次性 KVM runner 中使用。入口先检查客机条件，再连接和接收本次唯一位置的材料。`runner_holdout.measure` 共用一份已核对的只读原盘，空操作、参考解分别新启动客机。工作目录回收后才传回私有判题结果。双端关闭、字段和摘要核验后，公开文件仅含 TLS 回执，临时私钥先行销毁。

`python3 -B benchmarks/clients/test_heldout_link.py` 五项通过。合成题用内存 TLS 交换，覆盖没有客机时零连接、结果与关闭回执分离、拒绝附带额外数据的回执和失败清理。未在公开分支启用该入口，未读取实际 V/T。

### D3 首次填充与分段预检

[99de4e9](https://github.com/husleng24/mu-harness/actions/runs/52102502007/job/161106485238) 的[缓存元数据](evidence/cache-d3-a-1.json)通过 `gh api 'repos/husleng24/mu-harness/actions/caches?ref=refs%2Fheads%2Fbench%2Fr34-controls-01&per_page=50'` 对照。两项分别为 417890886、1280129528 字节。以该次临时分支为根，顺序取每个模式的匹配路径并在模式内按名称排序，将各文件 SHA-256 的 32 字节原始值拼接，再取 SHA-256，得到后缀 `6826e22816aa` 和 `56dcbc7289d4` 开头的两个完整键。分别对应七个构建输入文件和两个 D 盘来源文件。全局按路径重排会得到另一个工具键。内容校验仍逐文件进行。首次下载及校验共 139 秒，保存依赖 3 秒，保存 D3 盘 5 秒，准备客机与临时连接 90 秒。加上初始设置等，从作业开始至等待桌面为 272 秒。

[分段预检](evidence/transport-d3-a-1.json)在从客机收到和放行正式任务之前完成，用 `native_link.synthetic_flight()` 复算固定 262144 字节 SHA-256。33 个分段，切断于第 18711 字节，补读 1 个分段，逐字节一致。该预检没有模型请求、审批或工具执行，正式试次与其分开计量。

### 保留题仅复用公共依赖

在接收任何题目之前运行 `python3 -IB benchmarks/clients/runner_cache.py "$public" tools`。只恢复或保存 `"$public/tools"`，使用与 D 相同的依赖键。不得设置保留题盘恢复或保存步骤。给校准入口加 `--prepared "$public"`，消费前再核对全目录，校准只取 Alpine 启动输入。完整客户端还取额外启动文件和客户端依赖。缓存目录不接收题目、修改、判题器材料、身份或结果。校准两次启动继续共用本次独立验证的原始盘，关闭前清理。恢复不完整时停止，不重新拉取掩盖问题。

`python3 -B benchmarks/clients/test_runner_cache.py`、`python3 -B benchmarks/clients/test_heldout_link.py`、`python3 -B benchmarks/goal/test_heldout_grade.py` 分别过 5、7、4 项。合成两次准备，客户端和启动文件各取一次，选题和题目盘下载均为零。改动内核或多带一个文件均在使用前停止。修复隔离模式入口缺少模块目录，原先 `python3 -IB benchmarks/clients/heldout_link.py --help` 报 `ModuleNotFoundError: linked_host`。

离线导出 `3d4342b` 的 `benchmarks/{clients,goal,verify_goal.py,harbor,live}` 和 `tests/guest`，用 `runner_export.export` 的 `catalog.py` 与当前 `clients/{heldout_link,runner_cache}.py`、`goal/{runner_holdout,heldout_grade,grade}.py` 覆盖临时副本对应文件。空环境保留 PATH，隔离模式导入及帮助通过，`runner_inputs.plan()` 有 187 项，`boot_files()` 有 18 项。该副本不含 Mac 题单选择入口。仅离线测量，未启动 V/T，也未测量保留题节省的秒数。

校准的工作流模板只允许 `[VT][123]` 单个位置。`hosted_job.render` 生成字节不等于解封或派发。只有客户端和原始盘均完成缓存切换的历史之后才识别该模板。缓存动作仅限依赖的一次恢复及一次条件保存，使用 `heldout_link.py`，无客户选择参数。`hosted_receipt` 以 `calibration` 标记两个回执，诊断入口仍要求 `trial`。真实发布还需要复核新源码树、客户版本与解封次序。

`python3 -B -m unittest discover -s benchmarks/clients -p 'test_hosted*.py'` 共 22 项通过。离线核对至 `3d4342b` 的命令用 `hosted_job.verify(head,pin,'D1','mu-b')`，原工作流摘要 `f581a68deae2919d0bc01ce940a746d17f314e0cfab733fc4e20e2ce2119fdfb`。同一前序提交的 `hosted_job.render(head,'1'*64,'V1','calibration')` 只在内存生成，摘要 `c06931c51b6d310c33eaf899598438173c63e6afc3c3ef989b8bd81a8a309946`。未向远端发送合成模板。

### D1 首次命中公共依赖

[3d4342b](https://github.com/husleng24/mu-harness/actions/runs/52104726309/job/161113685088) 在 [GitHub 的缓存记录](evidence/cache-d1-b-1.json) 中对应依赖 417890886 字节，D1 原始盘 960021691 字节。`gh api repos/husleng24/mu-harness/actions/jobs/161113685088/logs` 的固定字段 `Cache hit for` 和 `Cache restored from key` 对应依赖键，`Cache saved with key` 对应首次保存 D1 盘。前者与 D3/A 写入的键和创建时间相同，本次有新的访问时间。依赖恢复 2 秒，D1 盘首次准备及共同校验 95 秒，保存盘 3 秒。新鲜客机和连接 83 秒。从托管作业开始到可连接 217 秒，比 D1/A 无缓存时少 47 秒。包括试验和判题的作业总时长多了 339 秒，不能将不同模型响应和网络条件归因于缓存。

### D2 派发前连接失败

[第一次准备](https://github.com/husleng24/mu-harness/actions/runs/52107368118/job/161122159364)的[缓存](evidence/cache-d2-b-before-open.json)显示公共依赖恢复 3 秒，首次准备与核验 111 秒，保存原盘 4 秒。Mac 上 `r39-d2-b-01` 共有 3 次 `client_connecting`，其中 2 次明确记录 `client_tls_eof`，最后一次连接没有成功，旧日志没有末次底层异常类型。不能从这些记录区分代理、服务端或中间网络原因。无 `client_connected`、`client_sent`、客机启动授权、模型请求、账本预留或本地执行意图。核对 `events('R39/D2/B')`、`native_intents('R39/D2/B')` 均空，`closed_history()` 与 6 条归档一致。本机临时私钥已销毁。取消该次未附着的作业，[回收完成](evidence/runner-d2-b-before-open.json)。不是付费试次，无须替代或修改登记。

此前外层连接在首次握手 EOF 时只等 1 和 2 秒。给初次连接使用现有 300 秒附着时限内的 1、2、4、8、16 秒间隔，最多 6 次连接，仅限尚未开始发送请求的 TLS EOF。证书错误、超时、已经提交的 POST 不重试，后续握手和密文分段补读上限保持不变。未在原首试外发模型请求。`python3 -B -m unittest discover -s benchmarks/clients -p 'test_channel*.py'`、`python3 -B benchmarks/clients/test_linked_host.py`、`python3 -B benchmarks/clients/test_heldout_link.py` 分别过 24、3、7 项。合成连续三次握手 EOF 后只有一次发送，连续六次 EOF 零发送。完整 32 帧内存连接只有第一帧享有附着等待。

### Mac 单题校准与复核

`python3 -IB benchmarks/goal/calibration_driver.py --help`。仅在该组已经满足 `holdout_ready`、公开提交和工作流身份独立核对、取得 `hosted-ready.json` 后，使用 `run "$slot" "$private" "$folder" "$locked" "$store" "$archive"`，参数依次为位置、唯一账本目录、该次 0700 子目录、封存目录、原始探测材料目录和摘要锁定的任务归档。先对账，校验登记和单题摘要，再写一次性起始记录并接通。密钥只参与一次性身份认证，校准没有模型请求。传输中断不可重入同目录。保留原始回执与两项本地摘要，独立审批前不改结果文件。

本机 Python 的默认根证书库为空。校准与正式试次需要同样的系统证书与隔离环境。先在离线模式确认根证书、证书验证与主机名验证，再用下面的方式执行一次已准入校准。

```sh
python="$(command -v python3)"
env -i PATH=/opt/homebrew/bin:/usr/bin:/bin LC_ALL=C SSL_CERT_FILE=/etc/ssl/cert.pem "$python" -IB -c 'import ssl; c=ssl.create_default_context(); assert c.check_hostname and c.verify_mode==ssl.CERT_REQUIRED and c.cert_store_stats()["x509_ca"]>0'
env -i PATH=/opt/homebrew/bin:/usr/bin:/bin LC_ALL=C SSL_CERT_FILE=/etc/ssl/cert.pem "$python" -IB benchmarks/goal/calibration_driver.py run "$slot" "$private" "$folder" "$locked" "$store" "$archive"
```

双方关闭且取得 `hosted-linked.json` 后才改用 `review` 及同一组参数，只读取已保存的结果并生成私有 `proposal.json`。复查任务、作业、前序控制和判题结果，重新对照接收时的摘要。公开给总检查器的内容为去标识的两条结果以及对应公开作业的 `calibration` 模式回执。它检查位置、原始规范结果摘要、关闭、回收、作业唯一性以及空操作和参考解每项计数。不能用付费试次或另一份校准替代。

`python3 -B -m unittest discover -s benchmarks/goal -p 'test_calibration*.py'` 18 项，`test_heldout_grade.py` 4 项，`test_hosted_proof.py` 5 项，`test_diagnostic_driver.py` 2 项，`benchmarks/test_verify_goal.py` 34 项通过。补入读取后替换结果的反例，原版无摘要关联，现已拒绝。原合成判题桩将发送字节和返回对象设为不同值，改为同一规范 JSON 以满足真实判题契约。没有读取真实封存题目。

### 单题交付与校准共用独立核验

`runner_holdout.launch_input` 核对已获准的单题来源、原盘、基线和指令。仅指令文本进入客户端输入，镜像描述及判题材料留在外层。`native_receipt` 在同一启动、收集、卸载及清理检查后选择判题器，拒绝位置不同的返回值。校准和正式任务都在 `runner_holdout._grade` 重新量出启动输入并单独核对启动、磁盘、进程退出和判题回执。核对交付时必须同时提供提交记录与匹配的 bundle，只有收集器确认未交付才传两个空值。

`python3 -B benchmarks/goal/test_heldout_grade.py` 5 项、`python3 -B benchmarks/clients/test_native_receipt.py` 11 项、`python3 -B benchmarks/goal/test_runner_commit.py` 20 项通过。虚构的校准回执补入真实判题脚本要求的 `PREPARE`、`UNPACKED` 和 `COLLECTED`，脚本放在同一次项目目录下的独立临时子目录内，逐次清理。模拟提交、无交付、材料不完整、启动身份不同、卸载记录缺失和判题出错。后两类分别测得零启动和仅启动一次。保留题的启动接线及真实 KVM 验收仍待完成。

### 单题客户端的交接时序

D 的启动仍先量出客机输入，再开放连接。V/T 的题单不得随工作流发布，需要先在同一条认证连接的开始报文交接一个已解封的位置。`heldout_link.assigned` 检查规范格式、位置、字段和来源。校准与做题分别使用 `calibrate`、`begin`，不得混用。收到题目只允许在受信端准备本次原盘。后续仍走 `native_link.Study` 的启动测量、逐项审批、关闭、确认和独立判分。保留题仅在连接寿命内另计原有的 1300 秒材料准备上限，不能延长客户端三小时或判题 30 分钟。`hosted_job` 将这段时间放进正式保留题的等待循环（13600 → 14900），仍用同一个 255 分钟作业上限。校准和保留题做题只恢复、校验和保存公共工具，`python3 -IB benchmarks/clients/test_hosted_job.py` 9 项通过，覆盖意外恢复题目盘和缩短等待的拒绝。

`python3 -B -m unittest discover -s benchmarks/clients -p 'test_native*.py'`、`test_heldout_link.py`、`test_runner_cache.py` 及 `benchmarks/goal` 下的 `test_heldout_grade.py`、`test_runner_commit.py`、`test_calibration_driver.py`、`test_diagnostic_driver.py` 分别过 76、8、5、5、20、3、2 项。两种输入在进程内各走一次真实 TLS 和合成两轮客户端，均收到一次拒绝并正常收尾。未解封实题。

在临时公开目录再覆盖 `native_link.py`、`native_runner.py`、`native_receipt.py`。初次误将仅校准入口的导入清单用于完整客户端，发现原客户端本就加载合成夹具使用的计量模块。重新对照 `3d4342b`，两版完整客户端导入的七项 `goal` 模块相同，夹具和计量模块逐字节不变。单独校准仍只导入 `goal.inventory` 和 `goal.seal`。临时副本不含题单、私有账本、密钥、审批文件、供应商传输或桌面驱动。隔离导入与 `--help` 通过。

### 桌面交接与二次核对

`diagnostic_driver.py run` 的保留题须额外给 `--assignment "$locked" "$store" "$archive"`，均为本机已有材料。公开 D 题拒收此参数。V 先核对唯一账本与注册历史，再按 `next_position` 核对顺序、前置校准和冻结状态，`catalog.grader_input` 复核当前唯一位置的承诺、原盘与工作树，和已校准的原盘、起点一致后才发出。交接不授予执行权限。真实启动测量回来后，按 `next_trial` 再次核对顺序、平台与可执行文件。校准回执、客户端轨迹和关闭证明必须属于各自作业，原有 D 配对只取 D 轨迹。

合成 V1 在修改前止于 `invalid diagnostic admission`。修改后测试了正常启动、欠缺第三项校准、提前 V2、起点漂移、交错身份、少交或多交材料。六组 `python3 -B` 测试分别为 `benchmarks/test_verify_goal.py` 34 项、`-m unittest discover -s` 依次指定 `benchmarks/goal` 342、`benchmarks/clients` 283、`benchmarks/diagnosis` 21、`tests/guest` 15、`tests/restricted` 3，共 698 项通过。真实 V 尚未解封。

### D1 C 缓存复核

[首试](evidence/cache-d1-c-1.json)和[合成预检](evidence/cache-d1-c-probe.json)使用相同的两组精确键。预检[作业明细](evidence/runner-d1-c-probe.json)中公共工具恢复 4 秒、原盘恢复 7 秒、核验 1 秒，两次保存均跳过。恢复对象分别为 417890886 和 960021691 字节。已逐项核对 GitHub 日志里的命中和恢复键。到等待阶段仍用 123 秒，含 21 秒客机准备和 86 秒临时身份与端点准备。缓存没有跳过原盘检查、重建隔离环境或独立判题。

### V 的公开构建输入核对

B、C 使用同一 `mu-b` 构建路径和 UID。仅凭这个名字无法判断任务是否装入了预定版本。现从两个已测量的公开快照复用相同的源文件。`hosted_job` 排除工作流后核对整树，工作流仍逐字节核对。正式 V 必须把登记版本交给 `verify(..., version=...)`，在桌面提供单题材料前核对。收到客机启动测量后仍核对实际二进制、输入和判题身份。V 开始后不再接受 D 快照。T 的正式树另待 F 和两端控制。

```sh
out=$(mktemp -d)
python3 -IB benchmarks/goal/runner_export.py validation B "$out/B"
python3 -IB benchmarks/goal/runner_export.py validation C "$out/C"
diff -qr "$out/B" "$out/C"
python3 -IB benchmarks/goal/test_validation_export.py
python3 -IB benchmarks/clients/test_hosted_job.py
python3 -IB benchmarks/goal/test_hosted_proof.py
```

`diff` 预期返回 1，仅 `sources.json`、`app/options.c`、`app/coding/submission.c`、`app/coding/submission.h` 不同。导出只生成 13 个公开文件，不生成工作流，要求本地已有公开源提交 `dc0c650` 和 `a29ff24`。以 `a29ff24` 为基础用独立临时索引和 `git read-tree`、`git update-index --cacheinfo`、`git write-tree` 得到未替换工作流的 B 树 `237b446f7a64c13ee4b929ca3108ffba49b97be3`，C 树 `9d49c95e573ddc851281232dc0a02d429320f69c`。`git archive` 后在干净环境分别跑 `native_runner.py --help` 和 `heldout_link.py --help`。
在 `8f364ae` 后用不指向任何分支的本地 `git commit-tree` 依次演练 V1–V3 校准及 BC、CB、BC。9 次工具缓存配置均无题目盘，6 次反向指定产品全部拒绝。测试还覆盖清单漂移、额外文件、缺少版本、回执改版。只有本地合成验证，无真实发布、测量或解封。

### 最终 μ 版本与回执

在冻结的 B、C 构建方式下，F 复用获选的实测驱动，另核对完整 Release。`MU_SLOT` 原先缺少 F，导致 μ 终测准入拒绝且总检查不会复核对应原生轨迹。现在 F 也使用 `mu-b`，在同一份已复核清单里用提交、配置、驱动构建、架构、入口和程序摘要唯一确定 B 或 C。缺失或混合身份即停止。候选的历史窗口也按这个身份判断。仅改配置摘要的回归测试在修正前失败。

在分发材料、核准客机启动、复核校准回执和正式试次时检查选中的版本。T 开始后不能换回 V 或切到另一版本。用与上节相同的本地临时索引模拟 V3/C、T1–T3 校准、T1–T3 的 μ/B 共七个工作流，七次反向指定版本均被拒绝。另以合成清单验证两种选择，串联两轮提议、三项审批、反馈、终态和独立判分，拒绝把 T1/F 回执改作另一题或另一客户端。未生成真实 F，未打开 V 或 T。Pi、Codex 的正式执行与其专属回执尚待实现和实测。

```sh
python3 -B -m unittest discover -s benchmarks/goal -p 'test_native_*.py'
python3 -IB benchmarks/goal/test_hosted_proof.py
python3 -IB benchmarks/clients/test_hosted_job.py
python3 -B benchmarks/test_verify_goal.py
```

### 从人工复核的校准回执写入本地证据

在上述 `run` 和 `review` 完成后，逐项核对两个判分、原有测试、客机身份、计时、关闭和清理。复核人传入已检查的 `proposal.json` 原始文件 SHA-256。下列命令只写本地脱敏证据，不连接客户端、不批准动作、不改变已关闭的付费记录。

```sh
python3 -IB benchmarks/goal/calibration_driver.py record "$slot" "$private" "$folder" "$locked" "$store" "$archive" --digest "$digest"
python3 -IB benchmarks/goal/test_calibration_driver.py
python3 -IB benchmarks/goal/test_native_evidence.py
```

校准和付费记录共用同一把 `results.jsonl` 文件锁、写前副本总检和写后总检。仅当重建的规范字节、人工核对的摘要与提案一致，账本无预留、控制顺序与新记录正确时才写入。校准不调用付费关闭。发现残留文件或半行时先核对原件，禁止直接重试。合成 V2 和 T2 各自覆盖摘要不一致、判分错误且重新计算摘要、正常记录与重复提交，另复验付费记录写入和核销。真实校准仍取决于先前的实测结果。

### 外部客户端复用已认证连接

`python3 -B benchmarks/clients/test_native_link.py` 8 项通过。给 Pi、Codex 各一份虚构 T1 输入，使用临时身份和 TLS 内存连接，经过现有 `Study` 的启动、消息、关闭和判题交接。合成两轮模型请求、逆序审批和真实临时账本均核对，拒绝 Git、允许普通执行，拒绝 V 位置及交叉使用 μ 消息。不接网络、不打开真实 T、不执行工具。尚未证明真实客机内的客户端、环境权限或判分。

受信入口在启动前选择报文格式，消息本身不能更改。`runner_export.py validation` 从原提交 `944df67` 提取 V 的中继源文件，保持已审查的执行树。`python3 -IB benchmarks/goal/test_validation_export.py` 通过。分别以 `validation B` 和 `validation C` 重新导出，与此前独立保留的目录执行 `diff -qr`，每组 13 项文件均字节相同。未更改临时分支。

### Eicrud C 派发前错过附着窗口

[作业](https://github.com/husleng24/mu-harness/actions/runs/52133890604/job/161206880647) 的[缓存](evidence/cache-d3-c-before-open.json)与[步骤](evidence/runner-d3-c-before-open.json)核对两个缓存命中，至等待 138 秒。以下为北京时间。Mac `pmset -g log` 显示 2026-12-27 23:59:48 进入 Maintenance Sleep。客机 12 月 28 日 00:00:23 才发布地址，00:05:21 等待失败，清理成功。Mac 见到已失败作业，在校验 ready 时停止。期间出现多次维护唤醒，无法从轮询的本地耗时推断已附着。

本地 `r40-d3-c-01` 只有身份、公开摘要和费率文件。无 ready、started、模型请求、执行意图、预留或未结记录。逐项核实 `Journal.events`、`native_intents` 都为空，`closed_history` 对上 11 条，唯一账本 ¥10.33650288，剩余 ¥19.66349712。检查临时私钥为该次目录中的普通文件后已删除。生产首试未消耗。核对 Mac 处于接电、开盖状态。原 `caffeinate -i` 仅阻止空闲睡眠。临时使用 `caffeinate -is -t 1200` 检查系统睡眠断言，后续中继子进程使用 `caffeinate -is -w "$$"`，用 `pmset -g assertions` 核对。未更改电源设置，不保持显示器点亮。重新检查时间、服务价格、注册历史、空账及缓存容量，同一客户和工作流只替换前序提交与一次性公开身份。

### V1 初次附着

[离线校准作业](https://github.com/husleng24/mu-harness/actions/runs/52152422064/job/161266198215) 在确认 ready 后，Mac 记录 2 次 `client_connecting`、其中 1 次 `client_tls_eof`，无 `client_connected` 和 `client_sent`。最终上层仅有 `ValueError`，不能确定末次具体原因。第一次内层握手前已经停止，没有发出题目或模型请求，`r40-v1-grade-01` 无判题、无私钥。[取消与清理](evidence/runner-v1-cal-before-connect.json) 不计入判题对照。账本 12 条仍关闭，681 请求，无预留。

本地 `calibration_driver` 保留 TLS 包装前的异常类别及证书核验数值码，不收集主机名、异常正文、密钥或题面。`python3 -B benchmarks/goal/test_calibration_driver.py` 新增合成错误脱敏检查，先失败后 5 项通过。下一次准备使用新客机、新密钥。首次连接前在 300 秒附着窗口内预留 30 秒给临时路由。未改变证书校验、曝光范围、重发规则或测试时限。

[第二次准备](https://github.com/husleng24/mu-harness/actions/runs/52152625114/job/161266870541) 获取到 `SSLCertVerificationError code=20`，连接和发送计数都是零。`ssl.get_default_verify_paths()` 返回 `cafile=None, capath=None`。与 `channel_test.post` 相同的 `SSLContext(PROTOCOL_TLS_CLIENT).load_default_certs()` 在默认环境加载零张根证书。显式采用 D 组使用的系统 `/etc/ssl/cert.pem` 后加载 123 张，核对 `CERT_REQUIRED` 和主机名验证开启。只改 Mac 侧校准命令，撤去没有证据支持的额外等待，保留单次连接和停止约束。[取消、清理](evidence/runner-v1-cal-no-roots.json) 与私钥删除已确认。

### 单独定位验证题判题故障

普通回执仅保留判题计数和日志摘要。两项对照均全败时，仅凭摘要不能判断失败发生在路径、依赖、资源、测试执行还是报告生成。`runner_export.probe` 在已核对的 B 校准树上只替换 `heldout_link` 的判题入口，增加 `runner_probe.py` 和 `grade_signals.py`。`hosted_job.PROBE` 固定这棵完整公开树，仅准入 V1 的离线校准作业。公开差异不含任务、题面、判据或结果。

专用客机仅重放原空操作。原始判题输出结束后，以同一无特权用户从有限的日志文件和标准输入计数。每份至多读取 8 MiB 加一个探测字节，超限不输出不完整统计，不跟随报告链接。只允许固定的类型、计数和原空操作对应摘要经认证连接回到 Mac。`diagnostic.json` 不产生 `pair.json`，`review` 也拒绝该部署。诊断结果不得用于判分。

`python3 -B benchmarks/goal/test_runner_probe.py` 4 项，`test_calibration_driver.py` 6 项，`benchmarks/clients/test_hosted_job.py` 13 项。覆盖重复、篡改、未知字段、非预期任务、付费错用和诊断冒充校准。`python3 -IB` 从独立临时分支导出的真实文件验证导入。

### V1 回环解析对照

[非计分作业](https://github.com/husleng24/mu-harness/actions/runs/52171468049) 的[回执](evidence/probe-v1.json)与初次拒绝的空操作核对了仓库版本、判题器、输入、空补丁和计数。重新得到 0/165、0/14。证书、34 次交换、[客机回收](evidence/runner-v1-probe.json)已确认。38076 字节的判题程序输出有 10 次名称解析、4 次回环相关、2 次配置和 2 次 Node 错误特征。匹配可能重叠，不能由数量推断单独失败数。其余原始日志留在一次性客机内，销毁后不保留。

`tests/guest/amd64/boot.py` 在外层客机设置了 IPv4 和 IPv6 的 localhost。判题时 chroot 进入独立根，原 V1 装配不提供这份文件。对 V1 的空操作、参考解和正式提交统一复制这份经过摘要核对的客机文件。先拒绝目录和目标链接，移除一次性判题根的旧目录项后复制，避免写入别名。没有复制 Mac 或 runner 配置，没有修改域名服务器、联网能力、题目、交付流程或判据。只针对判题根，不改变客户端客机或其他题目的生成脚本。

`test_only_affected_grader_supplies_guest_loopback_for_all_outcomes` 首次预期复制一次实际为零，改动后六项 `test_heldout_grade.py` 通过，同时核对三种生成结果除新增片段外逐字节一致。`test_grade.py` 9 项，`test_runner_commit.py` 20 项，`test_hosted_job.py` 13 项。原 V 树和独立诊断树仍可回溯，`cdd65c4` 后要求 `hosted_job.RECHECK` 对应的完整公开树。用 `runner_export.py validation B|C OUTPUT` 分别覆盖在先前同版本快照上，仅 `grade.py`、`heldout_grade.py` 变化。B/C 之间仍仅三份产品源码与清单不同。

[V1 第四次准备](https://github.com/husleng24/mu-harness/actions/runs/52172158282/job/161329545921)使用含回环文件的公开树。Mac 收到 24 次 HTTP 正文，第 25 次止于响应头之后，未取得结果。`gh api repos/husleng24/mu-harness/actions/jobs/161329545921/logs` 的固定脱敏记录依次为 `server_ready`、`Verifying public image manifest`、公共仓库限流等待 15、30、60 秒、`server_stopped`。无 config 或正常关闭记录。不能证明两项客机判题已完成。[清理成功](evidence/runner-v1-cal-registry.json)，原私钥已删除，无模型派发和扣费。保留原门槛，后续仍按原规则匿名获取，不缓存 V 盘。

[V1 第五次准备](https://github.com/husleng24/mu-harness/actions/runs/52172629165/job/161331077183)顺利取得镜像清单并进入配置核对。`r40-v1-grade-05` 的外层 TLS 握手 15 次，成功 5 次且均完整收发，10 次收到 EOF。最后连续三次止于建立连接，未发出下一次请求。终止并[确认清理](evidence/runner-v1-cal-early-eof.json)，无私钥、无回执、无模型调用。按 `calibration.log` 的 `client_connected` 累计数，在每次 `client_tls_eof` 取样。该次分别落在第 0、1、4、5 次完整连接后。此前 V2 失败停在 3 次连接。已完成的 V1、V2、V3 及独立诊断作业中，收到 EOF 最晚在第 8 次完整连接之后。

本地 `hosted-ready.json` 到 `calibration.log` 末次写入相隔约 49、24 秒（V1 第五次准备、V2 首次准备），仅代表两次观测。下一次暂在原 300 秒内等待 75 秒再附着。既有上限、密钥、校验及后继请求的行为均不变。单点对照不足以证明原因。

### 三端同树校验

在独立临时目录执行 `python3 -IB benchmarks/goal/runner_export.py clients "$version" "$out"`，分别覆盖之前复算的 B、C 临时 Git 索引并 `git write-tree`。相对校准过的版本树各有 25 项客户端脚本或配置变化，两树仍仅差原有 3 个产品源文件和清单。规范化后 B 为 `fe6a90d2b136ec1838c8b1e755603bb3399e2d9c8e0a9ca41da09957f669886c`，C 为 `fe2e366724050316ce3d0870c3b0199915bb9cfb4e4093ed76484a051a376bab`。未加入桌面驱动、账户、题单、记录或新工作流。分别用 `git archive` 解出两树，复核 `native_runner.py --help`、`preflight.py --help`、17 个客机模块、`sh -n` 和 Node 24 的 `--check`。第一次检查脚本用同名顶层模块误读了 live 的 preflight，随后非交互 PATH 缺少 node。改为显式 `from clients import preflight` 与本机 Node 24 完整路径，两次检查均通过。

`python3 -B benchmarks/clients/test_hosted_job.py` 14 项通过。只允许 V3/C 后进入 D1 三端两轮控制，再进入最终集同树判题。拒绝提前切换、产品混用、回到 V 或从 T 重入控制。控制身份与 D 正式试次区分，非公开题无原始盘缓存。上述历史检查之外，桌面仍逐项验证真实版本、账本、完成顺序和操作授权。V2/C 在用的 36 个历史端点身份及版本重新核对通过。六组离线回归 839 项通过。仅准备本地验证材料，不代表已选 F 或实测通过。

### 公开快照预检

[首次 F 控制](https://github.com/husleng24/mu-harness/actions/runs/52189003148/job/161384006487)在 `Study inputs verified` 后停止，`Study stages none`，未建立端点，未启动模型。[作业摘要](evidence/runner-control-f-1.json)确认清理成功，Mac 只生成了一次性身份，已销毁私钥。原提交不能作为有效控制，证书指纹不能复用。

在 `1c9880a` 的无历史导出目录用空的镜像接收器调用 `preflight.probes`，稳定复现本地 `manifest.json` 不存在。`python3 -B benchmarks/goal/test_validation_export.py` 用无私有清单的合成快照复现。导出客户端时须继续使用既有 `public_sources.revisions` 和 `public_sources.snapshot`，后者检查清单中每个版本的文件数和摘要。保留镜像构造时的逐文件独立复算。重新导出后回归 2 项通过，`git archive` 解包的两个版本均可离线构造，A 为 229 文件，B、C 各为 238。与上轮导出相比只改变 `benchmarks/clients/preflight.py` 的来源绑定，未改产品、模型、预算或题目。`python3 -B benchmarks/clients/test_hosted_job.py` 14 项通过，覆盖失败提交不可采信与拒绝复用。

[保留原驱动和更新后摘要](evidence/export-control-f-1.json)。三端全部使用修正后的 B 树 `2f79e7460f40da12d2f2a08453ebcd94fcb158a2b83ad0a23b5b8d5f7e0e5e95`。未选的 C 树重算为 `2c2b12e94589b89765383ef2c80dc2e0618f8cdf797d036382f11fb424a1030d`。只有 Pi 和 Codex 的驱动身份包含整个导出树，更新这两处绑定后核对预登记摘要与既有账本不变。没有有效的 R41 接线或 T 试次引用旧树。

### Codex D1 接线排查

[第一次](https://github.com/husleng24/mu-harness/actions/runs/52190610389/job/161389196724)两端核对过启动输入和客户端身份，在 Mac `cli_frames.desktop` 交还合成回复时未得到预期 HTTP 响应。托管端标记 `built,disks,failed,prepared,source,view,work`，缺少终态和判题，不能据此认定执行过任何命令。没有模型请求或真实写入授权。[清理步骤成功](evidence/runner-control-codex-1.json)，端点私钥已销毁。

[非计分定位](https://github.com/husleng24/mu-harness/actions/runs/52191323698/job/161391483964)在相同公开 D1 作业增加固定检查点。只把列出的源码位置和预定义类别编码为小写标记，不含原文、环境变量、回调内容或临时地址。`hosted_job` 绑定该次诊断的唯一父提交和文件树，只准使用 D1 合成入口。`control_driver.review` 拒绝认证该树。`python3 -B benchmarks/clients/test_hosted_job.py` 14 项，`python3 -B benchmarks/goal/test_control_driver.py` 2 项通过。

[首次固定标记回执](evidence/runner-control-codex-probe-1.json)对应的作业记录了 `built,disks,failed,prepared,shell,source,view,work`。在失败前已收到 shell 交接，没有看到审批钩子。Mac 仍在第一份合成回复的回送处停止。标记不足以推断是哪种调用，后续仅按预先定义的命令类别、是否已有投票、检查点区分。[第二次定位](https://github.com/husleng24/mu-harness/actions/runs/52191974100/job/161393583614)不改变任何批准条件。总检查也显式拒收诊断标记，防止绕开写入时的检查。

[第二次定位的回执](evidence/runner-control-codex-probe-2.json)与作业对应。`first,empty,login,multiline,large,snapshot,shell,atshell` 表明首轮没有获批工具调用时，收到了带快照特征的多行登录脚本。与两条固定命令均不相同。监督者没有匹配的审批，停止。没有调用模型，已确认回收。对照固定版本[默认启用的 shell_snapshot](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/features/src/lib.rs#L1376-L1383)，只在一次性 Codex 配置的 `[features]` 内指定 `shell_snapshot = false`。保留系统钩子、工作区模式、模型、重试限制、逐项审批和预算。此差异限制对官方默认配置的外推。

`python3 -B benchmarks/clients/test_codex_job.py` 在修改前读到 `None`，修改后核对配置和新摘要，3 项通过。两个公开导出目录与上版各差 `codex_job.py` 一处。为使最终比较从接线起使用同一批输入，把旧 μ 和 Pi 合成记录的两行及完整回执保存在 [pre-snapshot](evidence/pre-snapshot/registration.json)，原始记录文件摘要可用 `git show 2fda74a:docs/acceptance/r34-r41/results.jsonl | shasum -a 256` 对照。原来两个报告及对应二进制身份仍可核对，不重复计作新控制。全部正式试次、已核销费用和预登记摘要未改。

[禁用快照后的同条件控制](https://github.com/husleng24/mu-harness/actions/runs/52192703689/job/161395938955)核实新配置摘要，并进入 `cli_frames.desktop` 的投票回复步骤。原失败点在第 182 行模型回复，这次在第 168 行工具审批回复，仍缺终态和独立验收。[已完成清理](evidence/runner-control-codex-2.json)。此时只授权读取公开 HEAD，暂存始终不获准。没有正式模型派发。新增[审批后分段定位](https://github.com/husleng24/mu-harness/actions/runs/52193310362/job/161397885465)沿用原有两条固定提议，核对监督者失败位置、回调和结果格式。

上一次定位包错误使用了旧导出目录。`native_admission.machine` 在启动输入检查时拒绝旧 Codex 配置，没有发出开始许可或模型请求。[托管作业已取消并完成清理](evidence/runner-control-codex-probe-3.json)，本地端点私钥已销毁。重新从 `451d8ac6` 开头的规范化 B 树生成[定位包](https://github.com/husleng24/mu-harness/actions/runs/52193859538/job/161399634655)，检查基准树的 Git 对象和导出后的 `codex_job.command` 与已登记版本逐字节一致。

[配置对齐的第四次定位](evidence/runner-control-codex-probe-4.json)固定标记 `athook,sfe,sbbg,pending`，分别对应回调、`codex_session.py:54` 的完成通知、`:116` 的命令状态断言和已批准的待核项。未收到对应命令的退出状态，不足以判定执行或成功。清理通过。下一步[核对错误类别](https://github.com/husleng24/mu-harness/actions/runs/52194488429/job/161401635770)，输出仅限合成任务的固定分类和阶段名。

[第五次定位](evidence/runner-control-codex-probe-5.json)见 `command,noexit,readonly`，没有帮助进程标记。后置回调中出现只读文件系统错误。固定版本[受保护的项目元数据](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/protocol/src/permissions.rs#L995-L1002)包含 `.agents` 与 `.codex`。据此在[第六次非计分定位](https://github.com/husleng24/mu-harness/actions/runs/52195139950/job/161403744194)仅于创建一次性公开 D1 副本时提供两个空的只读目录。如已有同名路径则终止。没有更改输入盘、允许项目写入、修改真实客户目录或在宿主运行项目。

[第六次定位](evidence/runner-control-codex-probe-6.json)仍为 `command,noexit,readonly`，空目录不足以解决问题。下一次恢复原始 D1 副本，不引入空目录。[定位失败类别](https://github.com/husleng24/mu-harness/actions/runs/52195900947/job/161406177583)只对照预定义的系统错误类别，不保留响应或路径。

[第七次定位](evidence/runner-control-codex-probe-7.json)确认 `os error 30`。固定版本[挂载注册准备](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/linux-sandbox/src/linux_run_main.rs#L1229-L1284)先登记临时挂载点，再创建缺少的目标。只在失败后核对固定错误前缀、几个预先已知的目录及只读状态，不记录原始内容或路径。[后续作业](https://github.com/husleng24/mu-harness/actions/runs/52196741872/job/161408868735)只用公开 D1 与合成回复。

[第八次定位](evidence/runner-control-codex-probe-8.json)同时出现 `plan,registry,agents,erofs,projectro,gitro`。与固定版 [构造命令错误出口](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/linux-sandbox/src/linux_run_main.rs#L902-L905)匹配。临时登记项与 `/src/.agents` 对应。第六次没有独立核实在映射后的视图中是否真的有这两个目录，不能据此排除。下次要求在源副本及客户视图分别核对，任一缺失立即停止。[后续作业](https://github.com/husleng24/mu-harness/actions/runs/52197346646/job/161410804101)只用公开 D1 与合成回复。

[第九次定位](evidence/runner-control-codex-probe-9.json)得到 `targets,view,prepared`，两端目录断言通过。启动前加入的 `CONTROL targets` 被 `check_receipts._records` 解析为正式控制行，与 `native_receipt.launch` 要求的四个启动记录不符。没有建立端点。私钥和客机已清理。只移除这一行，保留全部路径检查和回执要求。[后续作业](https://github.com/husleng24/mu-harness/actions/runs/52197660327/job/161411839598)只用公开 D1 与合成回复。

[第十次定位](evidence/runner-control-codex-probe-10.json)同时确认 `hasagents,hascodex,projectro,gitro`。预备后仍发生 `EROFS`，残留注册项变为 `different`，不再指向 `.agents`。重新核对固定版[受保护名称清单](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/protocol/src/permissions.rs#L58-L85)和[默认规则](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/protocol/src/permissions.rs#L997-L1001)，原先漏掉 `.aws`。只增加这个空只读目录及相同两处断言，保留 `.git` 原只读挂载，不读取任何宿主文件。[后续作业](https://github.com/husleng24/mu-harness/actions/runs/52198249488/job/161413775254)只用公开 D1 与合成回复。

[第十一次定位](evidence/runner-control-codex-probe-11.json)已到 `atsocket,helper,noexit`。三个挂载点都存在时，嵌套 shell 已能启动，但在检查监听端身份时停止，不能证明命令执行。清理通过。保留原有系统钩子身份验证，为前台执行单独核验一个只读结果文件的打开事件。理由、限制和测试见[客机前台反馈](clients.md#只读前台反馈)。

[新旧树校验值](evidence/export-control-codex-2.json)记录 `451d8ac6` 到 `cb01d455` 的过渡，只更新 Pi、Codex 的驱动构建摘要。固定旧作业的提交、客户端、目录树、初始 pin 和工作流，禁止用历史或诊断作业计分。使用 `python3 -IB benchmarks/goal/runner_export.py clients B "$export"` 重建，复查七个驱动文件和公开快照载入。模型授权、产品源码、判题、实测历史及预登记摘要不变。启动[新树 Codex 控制](https://github.com/husleng24/mu-harness/actions/runs/52199937054/job/161419164312)。

### T1 参考修复检查

[T1 校准](trials.md#t-判题控制)中参考修复使 4 项旧测试全部失败，新增测试有一项也失败。可能由判题根的运行条件、用例执行次序或参考修复本身引起。先复用 V1 的客机统计程序，在新鲜副本上仅重放 T1 的参考修复。保留原判题程序和时限，在结果写完后才用相同非特权用户读取有限的日志。增补 Go 的编译、运行、断言和环境等类别，不导出测试名和日志正文。没有修改模型条件、产品、验证器或正式执行树。

对临时分支的前序提交、完整诊断树、工作流和单次公有证书指纹独立核对。仅接收 T1 的 calibration，正式任务和其他题目拒绝。`calibration_driver.review` 拒绝诊断部署，不允许作为校准。`python3 -B benchmarks/goal/test_runner_probe.py`、`python3 -B benchmarks/clients/test_hosted_job.py` 的新项先报 2 和 1 个错误，改后 6、14 项通过，`python3 -B benchmarks/goal/test_calibration_driver.py` 6 项通过。复核导出树只有 `heldout_link.py` 一个引用变化和两个观察文件。启动[参考修复分类](https://github.com/husleng24/mu-harness/actions/runs/52203322834/job/161429934530)。

[首次只读定位](evidence/t1-probe-1.json)重现原测试 0/4、新测试 4/5，[作业](evidence/runner-t1-probe-1.json)已清理。`run.log` 中编译错误类匹配 3 次，实际启动并通过 4 个测试，原报告 0 字节。`verifier` 中相同计数可能与日志重复，不叠加。原校准收集的参考差异与封存参考的 SHA-256 相同。仅在隔离脚本中核对该关系，未导出补丁、原始日志或测试名。

为区分编译工具缺失和参考修复自身的不兼容，[第二次定位](https://github.com/husleng24/mu-harness/actions/runs/52204350964/job/161433275895)将编译诊断按固定错误类型分类，在客机内按文件末段名称和位置判断是否与参考差异的新增行重合。名称可能相同，计数单独不能证明因果。只读相同判题根的固定文件，原判题退出后才分类。不按日志提供的路径读取内容。禁止进入交付或校准记录。`python3 -B benchmarks/goal/test_runner_probe.py` 新项先报缺少位置分类，更新后 7 项通过，`test_hosted_job.py` 14 项通过。

[第二次定位](evidence/t1-probe-2.json)仍是 0/4、4/5。[作业](evidence/runner-t1-probe-2.json)清理通过。`run.log` 中三处匹配均为 `build failed`，没有编译位置。核对判题流水线确认写日志前已过滤构建事件，不能由此推断没有编译诊断。

[第三次非计分定位](https://github.com/husleng24/mu-harness/actions/runs/52205517169/job/161436992960)仅在专用诊断副本的两个 Go JSON 流过滤前，各加一次字节转发。在客机内每条流最多保留 8 MiB 加一个超限标志字节，原流完整转发，超限不提供部分计数。诊断可能影响时间，禁止用作正式校准或计分。去除两处转发后的脚本和已封存脚本逐字节一致，正式输入树未变。分类发生在判题后，只经双向认证连接传输计数和脱敏回执。新增的两个单测最初因缺少实现报错，修正后 `python3 -B benchmarks/goal/test_runner_probe.py` 9 项通过。

[第三次定位](evidence/runner-t1-probe-3.json)未得到诊断回执，客机已停止，临时文件已清理。重看判题结束时的报告归档发现，额外流会被移动到 `reports` 下。合成目录重放时出现 `KeyError`，旧读取程序无法在该位置找到观察文件。无客机原始日志，不能断言是当次唯一原因。观察程序现在核对原位置和已归档位置，出现两份、父目录链接或文件链接均停止。`python3 -B benchmarks/goal/test_runner_probe.py` 10 项通过。[再次定位](https://github.com/husleng24/mu-harness/actions/runs/52206477645/job/161440046006)仅改这段读数逻辑及一次性连接身份。

[第四次定位](evidence/runner-t1-probe-4.json)同样没有回执，作业已回收。增加报告目录查找不足以解决，原假设未验证。后续[仅诊断作业](https://github.com/husleng24/mu-harness/actions/runs/52208086793/job/161445209582)在临时客机内单设诊断目录，不让报告归档过程移动被检查的流，同时记录固定的准备、组装、客机结束、判题回执、读取计数和完整核验阶段名。继续拒绝链接或重复文件，要求两份流均在。`python3 -B benchmarks/goal/test_runner_probe.py` 先复现无独立目录且接口不接受新目录。调整后保留原先安装顺序，11 项通过。

[第五次定位准备](evidence/runner-t1-probe-5.json)提前在公开镜像清单读取处停止。限流，原有 15、30、60 秒退避用尽，没有客机和定位结果。核对回收后，使用两个合成 Go JSON 流在 Mac 临时目录重放读写和分类。两个 79 字节流都完整转发，统计各命中一次新增行及未定义标识符，未返回原始名称。未运行题目或权限操作。间隔后[重新准备](https://github.com/husleng24/mu-harness/actions/runs/52208782902/job/161447450707)，只变更前序和一次性公开身份。

[第六次定位](evidence/runner-t1-probe-6.json)进入 `prepared,assembled`，没有 `exited`，没有可用观测，已核清理。失败点已缩至客机启动至磁盘回检之间。仅在[另一次诊断](https://github.com/husleng24/mu-harness/actions/runs/52210012222/job/161451489808)的导出树中，在原有客机执行失败出口加入固定阶段名。保留抛错，禁止返回日志片段或失败打分。新增两项单元测试先因缺少分类及导出入口失败，补齐接口并对齐输出后 `test_runner_probe.py` 12 项和 `test_runner_grade.py` 9 项通过，含去除两行诊断后逐字节还原原执行器。

[第七次定位](evidence/runner-t1-probe-7.json)得到 `boot,unpacked,collected`，没有 `verified`、`reward` 或完整回执。没有把失败归因于归档程序，也没有据此判断目标测试。为免观察程序干扰原判题，[第八次定位](https://github.com/husleng24/mu-harness/actions/runs/52211166853/job/161455186629)改为在原判题完成并输出结果之后，才在同一无特权环境、同一份副本中执行原先的两条 Go 命令以收集分类计数。直接检查归档中的命令参数和环境，独立重建 argv，拒绝额外的命令选项。不执行日志中的指令。运行状态 0 或 1 才接收计数，若不能启动或监视不完整则停止。重放时的缓存和副本可能受首次测试影响，不能用于独立计分。

原测试针对前置转发检查脚本中插入的两个过滤步骤，这与要求保留整个原判题程序前缀不相容。替换为逐字节核对完整前缀、检查追加的两条命令并拒绝未授权参数。修改前前缀断言实际失败，修改后 `test_runner_probe.py` 12 项通过，另以封存输入核对原脚本字节及追加命令数，没有在宿主执行脚本。

### T1 收集副本的生存期

[第八次定位回执](evidence/t1-probe-8.json)与[作业记录](evidence/runner-t1-probe-8.json)核对通过。未插入观察步骤的原判题仍是原有 0/4、目标 4/5。结束后追加的第一条 Go 命令报告构建失败和空间不足各 1 次，第二条通过 5 项。这是已运行过原判题的同一副本，只能用于定位。原判题本身的日志只检出构建失败，无法由追加运行推断每一条原始错误。

原判题在 `/tmp` 留下一份收集补丁的独立克隆。只让 T1 的参考和实交路径在确认差异文件后、运行原验证器前离开并释放本次新建的临时目录。检查目录确已移除且可用块增加，不输出原始日志或具体释放字节数。空操作无需克隆。验证脚本、仓库、资源上限、三个客户端及其运行设置均未改。`runner_export.py clients B` 继续复现原树，`python3 -IB benchmarks/goal/runner_export.py clients-t1 B "$empty_overlay"` 覆盖同一基础树时仅 `grade.py`、`heldout_grade.py` 不同。归一化树摘要 `9d0d38b66fef015328b2e2a56e7badbcba42604d857e5d1e6185c7730bb91c1f` 从 `0f5e0ee` 后的 [T1 原始与参考重新校准](https://github.com/husleng24/mu-harness/actions/runs/52212920108/job/161460763997) 起仅用于 T1，T2、T3 仍逐字节绑定原树。驱动身份保持冻结，每次独立核实实际部署树及其历史。

本地先复现收集未释放、旧树导出漂移及缺失转换约束。改动后 `python3 -B benchmarks/test_verify_goal.py` 与 `python3 -B -m unittest discover -s "$suite"` 逐个执行 `benchmarks/{goal,clients,diagnosis}`、`tests/{guest,restricted}`，分别通过 34、409、389、27、19、3 项。含三端 T1 树限定、拒绝直接从诊断进入付费及拒绝跨题复用。

### Codex 同批回调

[首试中断](trials.md#t1codex-首次派发中断)保留下来的 `proposal` 是工具在模型回复中的位置，`action` 是实际收到的回调序号。前两次为 (1,1)、(3,2)，因此至少三项，不知道整批数量。旧的两项控制不能覆盖这种调度。`codex_bridge.pump` 在有两个事件同时就绪时直接停止。要验证只读结果和另一个待审批钩子同时就绪时能否到达这个出口。

[公开 D1 零费用复现](https://github.com/husleng24/mu-harness/actions/runs/52274263682/job/161658513976)恢复原 `clients B` 树，仍按发布历史、前序、角色和摘要核对，不下发 T。桌面 `python3 -IB benchmarks/goal/codex_batch.py "$private" "$folder"` 仅在受保护账本与本次中断的计量及事件摘要相符、无待核销请求时可用，不能启动付费试次。合成两轮沿用两次请求的独立仿真计量，首轮固定三个提议。只允许完整与短版 HEAD 查询，拒绝需审查的第三项。要求三项回传按 ID 对应，两个 Git 输出逐字节核对，拒绝没有执行，不改变工作区，独立判题仍为空操作结果。没有重放真实回复。

新增测试最初因缺少历史分支、控制模块而失败。漏响应时计量器把内部异常包装成 `meter.Stopped`，按其公开契约断言传输阶段中止。`(cd benchmarks/clients && python3 -B -m unittest test_transport_control test_transport_session test_hosted_job)` 20 项通过，六组共 34、409、390、27、19、3 项通过。

[未改的客机](evidence/runner-codex-batch-1.json)重现了 [1 允许、3 拒绝、未到终态](evidence/codex-batch-before.json)。阶段输出与[正式停点](evidence/t1-codex-stop.json)的公共部分逐项相同，公开 D1 特有的细分类为 `competing`。该标记唯一对应 `codex_bridge.pump` 在 `select` 一次返回多个就绪项后抛出的 `overlapping CLI requests`。正式试次未启用细分类，没有保存原始模型回复，无法确认所有字段和时间点相同。

本地构造钩子和已批准前台读取同时就绪的回归，原来在第 115 行抛出同一错误。修改后先处理一项读取，重新轮询再接收钩子。执行仍须匹配已确认的命令、前台进程与独立结果。未变化的其他并发条件包括退出、新模型请求与未完成动作重叠，测试仍要求停止。`(cd benchmarks/clients && python3 -B -m unittest test_codex_bridge test_codex_session test_codex_observation test_codex_feedback)` 36 项通过。六组回归 34、410、392、27、19、3 项通过。

`runner_export.py clients B "$out" --batch` 与 `clients-t1` 同样增加可选参数。省略参数时导出原树，逐字节复核，两条命令指定参数时都仅改变 `codex_bridge.py`。部署树摘要分别为 `0fd53c0cd4b232d206aec44c8fbddc6e7be235314d99e148169a528f4ca98965` 与 `0934a585de5261a74776a3f2c879c1c2dce9869b4fe689f593c52ccb4a0b145c`。[下一次 D1 预检](https://github.com/husleng24/mu-harness/actions/runs/52275089401/job/161661262879)只用第一份，合成三提议和原判题均不改。

[修正后 D1 合成预检](evidence/transport-t1-codex-2.json)的实际顺序为 1 允许、3 拒绝、2 允许。三项结果进入下一轮，两次只读命令的前后修订相同，退出 0，卸载成功，进程组为空。独立判题空操作原有 1404/1404、目标 0/108，符合原基线。[作业](evidence/runner-codex-batch-2.json)含准备与清理 302 秒，17 次通道交换，未调用付费模型。与原实验相比唯一可执行文件差异为监督程序的就绪分派，合成输入没有改动。已区分[三个作业](evidence/codex-batch-jobs.json)的运行号、提交、平台及清理。

### Codex 返回格式核对

[用户批准](evidence/authorization-protocol.json)只覆盖最多两次独立的合成检查和满足条件后的追加替代。`protocol_check.body` 固定 662 字节正文，只有无敏感文字和限定三个只读例子的工具定义。没有工作区、试题、工具执行或客户端账户。`transport.deepseek_meter` 在原账本预留后才可发送。检查器保留[字段类型和计量](evidence/protocol.json)，不留模型正文。

第一笔预留使用 `python3 -IB`，启动时遗漏正式驱动的系统证书路径。外层只报 `exchange stopped at transport`，没有 HTTP 状态。按原调用、相同解释器和库、未变的默认路径和请求顺序做了[无凭据的握手对照](evidence/protocol-tls.json)。原启动未设证书覆盖，默认目录时间早于本轮且无默认文件和证书目录，加载结果为零证书。`transport._post` 新建强制验链、检查主机名的上下文，在 `conn.request` 前必须完成 `conn.connect`，无可用信任根时无法完成。相同启动的握手报 19，显式 `SSL_CERT_FILE=/etc/ssl/cert.pem` 加载 123 根并完成 TLS 1.3。19 是复现值，原错误未保留底层异常。依此按未发出 HTTP 核销这笔预留，保留原行和证据摘要。第二个编号在首个预留的原期限内启动，先有一次期限校验拒绝，未产生预留。以原起点计算后通过。只有一笔实际调用，344 输入、187 输出，¥0.00109200。两编号均已关闭，不再调用。

同模型的实际响应有一个同时含非空 `reasoning_text`、非空 `encrypted_content`、空 `summary` 的项目，随后是三个工具提议。[服务输入契约](https://api-docs.deepseek.com/zh-cn/guides/responses_api/)支持明文推理内容，不支持回传该附加字段。`03181a6` 的 `cli_request` 在客户端回送双字段时拒绝整个请求。`test_cli_request.py` 新用例先报 `invalid CLI request`。修正限定到明文列表完整、至少一项非空、摘要为空且附加字段为非空字符串的组合。只在发上游的副本去掉该附加字段。保留客户端原生回包、顺序、明文、工具结果和原有授权，只有密文、结构异常或未知字段仍拒绝。相同规则适用所有后续 Codex。10 项请求测试、3 项账本专项测试通过。
