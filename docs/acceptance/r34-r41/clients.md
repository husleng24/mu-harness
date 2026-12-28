# R41 · μ、Pi 与 Codex 的离线传输控制

**独立身份下的 8 项离线控制全部通过。** μ 通过现有 `Submission` 应用入口执行，Pi 和 Codex 使用原版 Linux CLI。模型回复由客机内的固定服务产生。没有连接模型供应商，没有使用账号、历史会话、真实密钥或保留题。正式对照仍待完成。

## 来源与范围

[锁文件](../../../benchmarks/clients/packages.json)列出精确 npm 版本、公开归档链接、字节数、SHA-256 和 npm 发布的 SHA-512 完整性值。[首轮记录](../../../benchmarks/clients/observed.json)列出入口摘要、完整装载集合摘要、工具清单、设置摘要、每次控制的结果及客机生命周期。首轮使用 `8f84514` 的脚本，只覆盖 Pi、Codex，共用 UID。

| 客户端 | 实测入口 | 本地传输 | 首次请求中的函数工具 |
|---|---|---|---|
| μ A 与候选 | 原版 `mu_submission_run` 与 `mu_chat_model` | Chat Completions，非流式 JSONL 管道 | apply_edits、bash、read_file、read_job、write_file |
| [Pi 1.12.0](https://registry.npmjs.org/@earendil-works%2Fpi-coding-agent/1.12.0) | 发布包的 `dist/bundle/cli.js`，由 Node 24.21.0 启动 | Chat Completions，`/v1/chat/completions` | bash、edit、read、write |
| [Codex 0.180.0](https://registry.npmjs.org/@openai%2Fcodex/0.180.0-linux-arm64) | 发布包中的 Linux arm64 musl `bin/codex` | Responses，`/responses` | exec_command、list_agent_models、view_image、write_stdin |

版本选取参考了本机安装的发布版号。未在开发机执行客户端项目动作，也没有把本机的 macOS 二进制用作 Linux 客户端。Node 采用另行锁定的 [node-linux-arm64 包](https://registry.npmjs.org/node-linux-arm64/24.21.0)，与 Pi、Codex 的官方发布包分别记录。Pi 装入官方 CLI bundle 和锁定的 jiti、typebox、undici、photon-node 依赖，未运行安装脚本，不据此认定所有插件可用。Codex 采用平台包自带的程序及资源。

旧[构建脚本](../../../benchmarks/live/build-clients.sh)指定 Pi 1.10.0、Codex 0.177.4、x86_64 和额外的模型目录。[旧预检](../../../benchmarks/live/preflight.py)借用旧任务、打包路径与协议转换，不能直接验证当前 arm64 客机。本次向 Pi 和 Codex 提供各自格式的原生 SSE 帧。设置摘要绑定客户命令参数和配置文本，将动态 IPv4 回环端口替换为 `PORT`。测试模型标识为 `r41-control`，未测供应商推理强度映射、真实计费和上下文上限。

## 独立身份与 μ 接入

[打包入口](../../../benchmarks/clients/preflight.py)从冻结的 Git 对象读取 μ 基线 A (`0735d53`) 和候选 (`956b9a2`) 的 CMakeLists.txt、adapters、app、cmake、environment、host、include、mukernel、third_party。两份源码在客机内分别用 Release 编译。关闭测试和示例，启用 `MU_BUILD_DEEPSEEK` 以选择 Chat Completions 适配器。两份输入分别含 229 和 238 个文件。只构建链接 `mu_submission` 和 `mu_chat` 的[探针](../../../benchmarks/clients/submission.c)。探针保留默认 Decision 策略和工具装配，向原有 Chat `post` 回调接入 JSONL 管道，不读取供应商凭据。它核对实际授权请求与固定命令参数、成功的动作记录、模型派发次数、终态、最终文本和资源关闭结果。μ 按当前应用的命令模式开启 exec 和 write 工具，授权回调仅同意一次参数完全匹配的 bash 请求，项目文件仍由文件系统保护。此处没有运行 μ 的 CLI 解析与交互确认，也没有打开受限仓库模式。

可信的客机启动程序以 root 身份创建测试目录并分配进程身份。编译进程用 UID 1002，固定模型服务用 1001，μ A、μ 候选、Pi 和 Codex 分别用 1000、1005、1003 和 1004。子进程启动前清空附加组并设 `no_new_privs`。服务和客户端启动入口检查实际 UID、GID、附加组、`NoNewPrivs` 和有效能力。服务必须能读到其专属目录内的文件，客户端启动入口和模型要求的命令都要确认自己读不到它。四端只获得各次独立的临时 HOME，均无网卡、无宿主目录挂载。

服务端与客户端分属不同用户，但本次项目命令与各自客户端仍在同一身份下，共用客机、回环网络与 cgroup。权限证明仅覆盖只读目录与驱动私有文件，不覆盖正式任务中项目代码对客户端配置、工具执行和模型通道的隔离。

## 独立身份下的实测结果

[本轮记录](../../../benchmarks/clients/observed-isolated.json)包含两个 μ 探针及其源码清单摘要、官方客户端入口及配置摘要、工具列表、身份、反馈与预算结果。每个入口在同一台一次性客机内先后启动两个全新进程。首次模型回复要求检查权限并读取只读的 `/src/proof`。随机证明串不在任务文字或首次模型回复中。第二轮只有收到唯一且与 `call_0` 匹配、包含证明串的动作结果后，才会返回完成文本。下表中的额度表示可派发的模型请求数。

| 入口 | 两次额度时的派发 / 退出码 | 一次额度时的派发 / 退出码 | 一次额度时的停止位置 |
|---|---|---|---|
| μ A | 2 / 0 | 1 / 3 | 会话层，未再次调用传输 |
| μ 候选 | 2 / 0 | 1 / 3 | 会话层，未再次调用传输 |
| Pi | 2 / 0 | 1 / 1 | 本地服务拒绝第 2 个请求 |
| Codex | 2 / 0 | 1 / 1 | 本地服务拒绝第 2 个请求 |

四个正例都收到了真实反馈并完成。四个负例均无完成文本。μ 探针仅在确认一条成功动作记录、一次派发且会话返回 `MU_SESSION_BUDGET` 后退出 3。该值由探针定义，不能当作 `mu run` 的退出码。Pi 和 Codex 记录的是各自 CLI 的实际退出码。负例不能证明两个 CLI 的原生预算机制。

独立核对压缩归档中的脚本、探针、两份源码清单及 1,764 个客户端文件。终态 `populated 0`、`GUEST_EXIT=0`。整个套件的 cgroup 内存峰值 307,093,504 字节，进程计数峰值 47，包含构建开销。耗时受顺序与缓存影响，不比较性能。

## 启动失败的复验

装入两版 μ 后，未压缩的 initramfs 长 1,019,130,368 字节。该镜像的两次并发环境启动和一次单独启动都未产生客机结果行。单独启动时 QEMU 退出码是 0，因此验收还必须检查客机自己的退出行。用同一镜像提高内核日志级别再次启动，内核报告 `Initramfs unpacking failed: write error` 和根文件系统挂载失败。释放启动包前可用内存 2,044,952 KiB，启动包占用 995,244 KiB。四次均止于客户端启动前。这一结果与内存盘可用空间不足相符，日志没有给出具体 errno。改用 gzip 级别 1 封装 newc，启动包为 405,340,768 字节。保留 3072 MiB 和相同输入集合，重新生成随机夹具后通过。

## 首轮实测过程（8f84514）

首轮在 macOS arm64 上用 QEMU 10.0.0 与 HVF 启动一次 Debian arm64 客机，4 个虚拟 CPU、3072 MiB 内存、无虚拟网卡、无宿主目录挂载。客机只有回环接口。进程在独立临时 HOME 下运行，每次客户端测试使用新目录。Pi 禁用会话保存、扩展、技能、MCP 和项目指令。Codex 设置临时会话和只读模式。模型接口只接受指定路径、模型标识和流式请求。Pi 配置中的占位字符串仅用于满足本地接口的字段要求。

1. 客机启动前生成随机证明串，写入只读的 `/src/proof`。该目录及文件归客机 root 所有。进程 UID、GID 均为 1000，无附加组。输入提示和第一次回复都不包含证明串。
2. [本地服务](../../../benchmarks/clients/guest.py)从客户端实际提供的工具中选择一个命令工具，要求确认当前目录与文件均不可写，再读取文件。第二个模型请求必须携带唯一的、与 `call_0` 匹配的真实工具输出，并含证明串。检查通过才返回完成消息。客户端须正常退出并显示完成标记。
3. 各客户端另开一次进程，把传输额度改为一次。第二次调用须被拒绝，不能收到完成标记，客户端应返回非零。此处的预算由传输端执行，拒绝次数与实际派发次数分开记录。

| 客户端 | 允许次数 | 实际派发 | 被拒绝 | 观察到相关反馈并返回完成 | 客户端退出码 |
|---|---:|---:|---:|---|---:|
| Pi | 2 | 2 | 0 | 是 | 0 |
| Pi | 1 | 1 | 1 | 否 | 1 |
| Codex | 2 | 2 | 0 | 是 | 0 |
| Codex | 1 | 1 | 1 | 否 | 1 |

四次控制共用客机，最终 cgroup 为 `populated 0`，客机返回 0。实测包内共装入 1764 个普通文件。核对 initramfs 中实际装入的文件和执行入口，逐项比对客户端配置和集合摘要。仅凭四次短控制不足以比较客户端效率。

## 复验

需要 Python 3.11 以上。用[固定客机准备说明](guest.md)取得 `INPUTS` 与 `RUNTIME`。客户端归档放入独立的非仓库目录 `CACHE`，以锁文件 URL 的最后一段作为文件名。首次准备归档时，只下载锁定的公开版本，不传本机配置、项目或身份凭据。遇到完整 Codex 包单次下载超时，使用同一公开 URL 分段续传，合并后重新验证整包两种摘要。未接受部分内容或变更版本。源文件名清单可用以下命令离线打印。

~~~sh
python3 -IB - <<'PY'
import json
from pathlib import Path
for package in json.loads(Path("benchmarks/clients/packages.json").read_bytes()).values():
    print(package["url"], package["sha256"])
PY
~~~

从仓库根执行。前两条命令只检查帧处理、角色分配和本地归档。最后一条才启动无网卡的专用客机。宿主不运行 `guest.py`、npm 安装器或客户端。需在本地仓库保有 A 和候选提交。只从两个 Git 快照装入上述构建输入，另装入探针与客户端，不装入保留题和其他任务材料。

~~~sh
set -eu
python3 -B benchmarks/clients/test_client_transport.py
python3 -IB benchmarks/clients/preflight.py --cache "$CACHE"
python3 -IB benchmarks/clients/preflight.py --cache "$CACHE" \
  --inputs "$INPUTS" --runtime-inputs "$RUNTIME"
~~~

本次主机上的 6 项离线单元测试通过。各次新生成的证明串、临时目录、端口和时间会变化，镜像和日志摘要只标识该次实测。复跑时比较入口和文件集合摘要、工具、设置、状态和反馈判据。`guest.py` 依赖专用客机的身份及挂载约束。不得在普通主机上手工布置这些标记来运行它。

## 仍缺少的证据

这些结果覆盖本地模型传输、原生工具反馈、只读夹具权限和传输次数限制。μ 的最终版本 F、三端同条件的模型与执行权限、真实服务参数及授权额度、独立结果判定和九次 T 首试仍需单独冻结与验证。这里不写入正式结果表，不计算胜平负。

## 按清单复验正式 B

最初探针把已被替换的 956b9a2 直接写入装配。[装配入口](../../../benchmarks/clients/preflight.py)现在读取 [manifest.json](manifest.json) 的 A、B 提交号，构建仍只使用指定 Git 快照。上述命令在本次清单上复验正式 B。旧的输入和结果可在 19c6183 复核。

[正式工程版记录](../../../benchmarks/clients/observed-b.json)使用 586636efcf6f0d92157257146d277e3a0e4feb50 的 238 个输入。独立解读该次 initrd，逐项复核两个源码快照、探针、启动脚本和 1,764 个客户端文件。两次装配的外部客户端入口与全部文件摘要相同，A 的源码及探针可执行文件也相同。7 项本地测试及客机 8 个传输控制均过关。四端两次派发时均从真实命令收到随机观察，退出 0。单次额度下 A 和 B 均在会话层停止，探针退出 3。Pi 和 Codex 的下一请求均被本地传输拒绝，退出 1。组峰值内存 308,527,104 字节，进程计数峰值 40。回收后 populated 为 0，客机退出 0。

这是 arm64 专用客机里的合成模型控制，只能核对客户端、传输和预算。全仓任务需要另行验证 amd64 执行条件与客户进程和项目程序之间的权限边界。
## A、B 原生请求与客机外计量联调

以 b868a48 复跑上面的最后一条完整预检命令，另执行 `python3 -B -m unittest discover -s benchmarks/clients`、`python3 -B benchmarks/goal/test_mu_chat.py`。保留[此次独立记录](../../../benchmarks/clients/observed-metered.json)。目标是验证实际 C 适配器生成的请求能否原样经过[计量器](meter.md)，核销后的响应能否回到同一 Submission。旧探针没有明确选择 high，本次在探针配置时显式选择 deepseek-flash 与 high。4096 是该合成控制原有的输出上限。没有改变 A、B 产品代码。

[受信控制](../../../benchmarks/clients/ledger.py)只使用进程内合成回复，不能访问模型服务。只给客机内的受信驱动传递控制台描述符，μ 客户端继续通过管道通信。宿主读取每个原始请求，按客户端、额度和次序核对标识，检查原始摘要与落盘预留，再提供用量已知的合成响应。客机也按相同的随机观察独立推导预期响应，逐字节核对收到的结果。此处只实现固定读操作，没有给任意项目命令授权。Pi、Codex 仍用原本地流式传输，未经过本次 μ 的计量控制。

- 初次运行与最终提交上的复跑均为客机 8/8。复跑时离线客户测试 10 项、μ 请求绑定 6 项全部通过。独立读取实际压缩启动包，核对启动脚本、两个版本的源码清单、探针、1,764 个客户端文件及入口。客机峰值 307,302,400 字节及 44 个进程，最终 populated 为 0，退出码 0。
- 重新打开专供本次夹具的临时 SQLite 库，6 次模拟预留均为 524288000 单位，全部核销。按回执独立复算每次 2 × 2 + 8 × 100 + 5 × 400 = 2804，合计 16824 个模拟单位。核对六个请求及响应摘要、核销次序、时间、额度和事件集摘要。没有未决项，没有把合成数据写入正式账本，实际开销 ¥0。
- 前一版预检命令和证据仍可在 3bbedd4 上复核。正式试次还需要项目授权、隔离、真实预检和独立判题。采集真实提交的接口及独立重建控制见[提交采集](collection.md)。
## 四个入口共用客机外的计量器

在 615b5ac 的同一预检命令中完成。[本次实测](../../../benchmarks/clients/observed-transports.json)保留入口、版本、配置、工具、原生请求与上游请求摘要、完整回复和客户端回复摘要、各笔合成计量与回收结果。启动前以独立进程检查了 Pi 和 Codex 的实际字段名、消息类型和推理配置。正式服务仍未访问。

1. 同一客机内顺序跑 A、B、Pi 1.12.0 和 Codex CLI 0.180.0。四者都显式配置 deepseek-flash、high，离线控制每次输出上限 4096。μ 走原生 Chat，Pi 走流式 Chat，Codex 走流式 Responses。记录请求先经过[协议核对](cli-request.md)和同一计量模块，合成结算后才进行[流式封装](streaming.md)。仅本地夹具接受这些短回复。没有首次 token 延迟的实测值。
2. 两次额度的 4 个实例都把一次真实只读命令的随机观察带回第二轮并收到完成回复。一次额度的 4 个实例都只把一次请求送入计量器。μ 会话返回预算耗尽，Pi 和 Codex 的服务拒绝下一次请求。8 项全部符合预期。只读配置中 Codex 提供 exec_command 和 write_stdin，未提供 apply_patch。正式授权和工具权限仍待验证。
3. 逐项复核压缩包内 1,764 个客户文件及入口、A 和 B 的 229 和 238 个源码输入、受信脚本及两个探针。实测峰值 307,785,728 字节、40 个进程，回收后 populated 为 0，退出 0。独立重算 12 笔合成请求均先预留、后核销，结余预留为 0。每笔 2804 模拟单位，合计 33648 模拟单位。每笔 μ 请求及回复均保持原始摘要，Pi 和 Codex 的上下游分别保留原生与转换后摘要。真实请求 0，真实费用 ¥0。

复验用本页的完整客机预检命令，另执行 `python3 -B -m unittest discover -s benchmarks/clients` 和 `python3 -B -m unittest discover -s benchmarks/goal`。使用空临时数据库，模拟回执不写入正式 results.jsonl，不打开保留题。

## Linux x86_64 客户端准备和本机停止记录

2026-12-27 通过 [91ba506 固定的包](../../../benchmarks/clients/packages-x86_64.json)和 [7712a02 的 Debian 输入](../../../tests/guest/amd64/debian.md)准备 x86_64 版本。先检查包，不传启动参数不会启动虚拟机。完整复验只适用于另行获准的专用环境。按当时的授权不得在本机恢复虚拟机或把客户材料加入公开判题分支。后续单独授权的离线范围见下文。

```sh
python3 -IB benchmarks/clients/preflight.py --guest x86_64-tcg --cache "$cache"
python3 -IB benchmarks/clients/check_receipts.py aarch64 < "$prior_arm_log"
```

首条命令核对 1,764 个条目。独立解包当时的镜像，核对 736 个 ELF 的架构、229 个 A 源文件和 238 个 B 源文件。第二条命令使用 4100bd2 的独立检查器复核此前 arm64 日志，四个客户端的 8 项控制与 12 条合成请求成立。旧日志缺少外层计时和加速器字段，两者仍为空。

777eeac 整合回执检查前的首次 amd64 试跑使用 `--guest x86_64-tcg --cache "$cache" --inputs "$inputs" --runtime-inputs "$runtime"`。客机为 Linux 6.12.115-0-virt，只有回环。A 的探针构建在原定 120 秒处超时，客户未启动。客机报告 populated 1 和 GUEST_EXIT=1，外层回收客机。da81ec0 将超时清理扩展到整个构建进程组，模拟回归通过，尚未重新验证真实超时。详见[脱敏记录](evidence/local-tcg-stop.json)。此次结果没有确认 amd64 客户端执行，也没有取得三端同条件的全仓任务证明。

## 单次试验的客户端传输

2026-12-27 在 Mac 用临时 SQLite 库和内存字节流验证。之前的受信模拟器把固定十二笔的次序、模拟答案、协议转换和核销放在一起。客机只读 65536 字节，要求预先猜中上游答复，流式答复的数据损坏也无法仅由上游摘要发现。

[单试次绑定](../../../benchmarks/clients/exchange.py)接收调用者给定的客户端、已配置的计量器和输出上限。μ 保持原始 Chat，Pi 和 Codex 在核销后才向客户端返回对应的事件流。绑定只返回字节和请求、上游请求、上游回复、客户端回复四个摘要。准备请求、核销或重建事件流出错都关闭该绑定。已发生的费用仍须核对。请求号、外部授权、服务窗口和任务结束由驱动负责。[现有探针](../../../benchmarks/clients/ledger.py)复用这个入口，继续用自己的固定序列和合成模型，不能打开正式账本。

[受信串口](../../../benchmarks/clients/guest.py)在交接时检查请求号、客户端字节数和 SHA-256。上游回复摘要独立保留，仅合成控制另比预期值。普通回复沿用传输层 1 MiB 上限，流式响应沿用渲染器 4 MiB 上限。μ 的行式管道额外拒绝原始换行、回车和 NUL。新旧两端必须一起装配，不能复用旧启动镜像。串口摘要用于核对传输，隔离仍由外层执行环境保证。

`python3 -B -m unittest discover -s benchmarks/clients` 共 40 项通过。覆盖五轮原生请求、两类流式转换、同一模拟账本下的 12 次帧往返、重复标识、残缺响应、篡改、上限、结算前后中断及重新打开账本。包含旧帧上限以上的回复。原生换行反例在修正前得到误放行。这里没有启动客户程序、虚拟机或模型，不更新之前的客机实测记录。尚需 x86_64 的客户端构建、全仓权限映射、进程清退和端到端预检。

## 托管 KVM 客户端实测

用户另准在相同临时分支公开 A/B 构建输入和测试代码，仅做无凭据预检。首次 [2fecacd 客户端作业](https://github.com/husleng24/mu-harness/actions/runs/52055068890/job/160954858233)在下载 bubblewrap 时失败，没有启动客机。原测试复用了错误的 community 路径。独立请求返回 404，main 下三个固定包均为 200，逐包流式计算 SHA-256 与现有锁相同。测试先改为检查实际目录并复现失败，再纠正下载器。未换包、增加备用源或调整时限。

[51dda96 的独立客户端作业](https://github.com/husleng24/mu-harness/actions/runs/52055249205/job/160955442754)通过。用 [public_control.py](../../../benchmarks/clients/public_control.py) 按实际 preflight.probes 写出 229 个 A 和 238 个 B 的输入，复核文件名、模式、长度及内容摘要。只将已筛选文件、依赖锁、离线程序和合成条款写到公开检出。生产传输、实际授权文件、正式计划、历史记录与保留题都未导出。两处适配负责从公开快照读源码和从本次私有临时目录读虚构计价表。正式 TLS 绑定另有回归要求拒绝合成条款。

公开临时分支上独立检出 51dda96，在获准的标准 Linux x86_64 托管 runner 运行以下命令。只在专用客机内编译并启动程序。原始日志留在本次进程内，结果文件只含身份、计数、摘要和合成计量。

```sh
set -eu
umask 077
private=$(mktemp -d "$RUNNER_TEMP/control.XXXXXXXX")
trap 'rm -rf -- "$private"' EXIT
mkdir results
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/clients/runner_inputs.py "$private"
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/clients/runner_client.py "$private" results/clients.json
```

[原始脱敏回执](evidence/clients-kvm.json)来自归档 17954182836，ZIP SHA-256 为 `f4fd118861c29bec72b2674b16a0fcda68c1642138d9dd69bbbc994e5341e3a4`，单文件 SHA-256 为 `0307a7e990260296edc1eb28ff6f459503fdfa16b35af84ccc663de941d348c0`。核对 187 个公开输入，1,764 个安装文件与[此前 amd64 清单](evidence/local-tcg-stop.json)总摘要完全一致。独立复验 8 个客户结果、12 个计量事件及传输摘要，每次预留 548864 个模拟单位，按虚构费率每次核销 33，合计 396，待定 0。实际模型请求 0。虚构计价单独标记，不可混入正式账本。

| 客户端 | 允许两次，反馈并完成，ms | 允许一次，停止，ms | 停止证据 |
|---|---|---|---|
| μ A | 547 | 399 | 会话预算耗尽，退出 3 |
| μ B | 491 | 345 | 会话预算耗尽，退出 3 |
| Pi 1.12.0 | 858 | 707 | 下一请求未交给上游，退出 1 |
| Codex CLI 0.180.0 | 11695 | 982 | 下一请求未交给上游，退出 1 |

主机计时 50475 ms，内存峰值 265072640 字节，进程峰值 49，最后 populated 0，客机退出 0。这里使用受控只读命令和合成模型。A/B 的二进制是探针，不能填写为正式试次二进制。另有[真实 HTTPX 工作盘控制](amd64.md#httpx-全仓工作盘及进程回收)，两项分开运行，当前结论不涵盖客户端与项目同机的权限隔离或完整自主任务。

## 独立审批的 Submission 入口

[原控制](../../../benchmarks/clients/submission.c)将固定的命令内容、一次批准和结尾文字写在测试程序中，不能直接用于首试。[通用客机入口](../../../benchmarks/clients/attempt.c)链接同版 `mu_submission` 与 `mu_chat`。由客机监督者为每次调用创建独占管道和进程，核对独立的用户、工作目录、回环网络、资源组和专用命令入口。启动、模型派发与每项动作各使用独立的序号。审批覆盖动作对应的内核请求、模型请求、动作编号、名称及实参原字节。模型侧只得到已核销的原始回复。任何断线、超限、预发或错序回复均不能发放许可。结束时保留相关编号、观察状态、长度、关闭结果和退出码。0 只表示协议完成，3 表示原生预算停止。

[管道监督](../../../benchmarks/clients/attempt_wire.py)严格读取有界报文。调用方在隔离的受信侧提供本次任务、请求数、输出上限、审批与模型传输。首试还需要实际的项目入口、外层时限、数据来源复核、逐项授权、冻结和独立判题。当前只给离线夹具配了固定只读命令授权。真实交付不得复用该夹具。

在导出的 A/B 各自源码目录上，用 `cmake -S benchmarks/clients -B "$build" -DMU_SOURCE="$src" -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_TESTS=OFF -DMU_BUILD_EXAMPLE=OFF -DCMAKE_BUILD_TYPE=Release` 和 `cmake --build "$build" --target attempt --parallel 4` 分别在 Mac 验证编译和链接。没有在宿主执行任务。`(cd benchmarks/clients && python3 -B -m unittest test_submission_attempt test_attempt_wire)` 检查 C 内存接口、原生回复、观察编号、跨轮授权、畸形输入和提前中断。

### 构建输入的单次测量

冻结的 A/B 驱动共用 `preflight.source_inventory`。导出时对送入打包器的实际文件只构造一份清单。客机启动仍按独立来源重新核对。`Sources(out).write()` 默认读取登记的 A 和 B，`Sources(out).write(product=commit)` 可在隔离目录准备经审查的后续产品。只替换 `mu-b` 目录对应提交，保持驱动名、构建路径和 UID 一致。该目录是构建位置，不能用目录名证明试次产品版本。发布前还须核对实际源码、版本登记、二进制和远端树。此入口本身不派发任务。

`python3 -B benchmarks/clients/test_public_control.py`、`test_native_build.py`、`test_machine.py` 分别过 3、4、3 项。使用 `3009fa7` 的产品文件，输出与 B 一样的 238 项且摘要相同，保留不同的提交号。`HEAD`、空值和重用 A 提交被拒绝。默认导出与临时分支 `3d4342b` 的 `benchmarks/clients/sources.json` 逐字节相同，`sources` 下所有 467 个相对路径、执行位与内容摘要一致。`python3 -IB benchmarks/clients/check_build.py` 重算 A/B 的二进制与驱动身份通过。未改变运行中的发布物。

### 复用经核验的公共原盘做离线构建预检

`python3 -IB benchmarks/clients/runner_joint.py "$empty" "$result" --prepared "$RUNNER_TEMP/mu-public"` 在同一 D1 缓存准备步骤之后运行。启动前重新校验并移入新目录，启动后再次核对原盘，失败不重新下载、不启动其他环境。未选择缓存的独立入口仍先检查空目录再建项目。`python3 -IB benchmarks/clients/test_joint.py` 和 `python3 -B -m unittest discover -s benchmarks/clients -p test_runner_cache.py` 各 5 项通过，包含错误缓存、无下载、启动后漂移和空目录次序。

`check_build.measured_candidate` 以本地重新导出的产品清单为输入，对照原 HTTPX 回执的安装包、工具、客户端身份和只读范围。A 的二进制须相同，另一个驱动须与 A/B 均不同。复用 B 的构建命令、目录和用户。`python3 -B -m unittest discover -s benchmarks/clients -p test_native_build.py` 6 项与 `-p 'test_joint*.py'` 31 项通过，含合成替换、旧版本号及摘要漂移。`python3 -IB benchmarks/clients/check_build.py` 重算原 A/B 通过。以上没有登记候选。

### 外部客户端的提议与反馈核对

本地 `benchmarks/goal/cli_scope.py` 的 `Batch` 仅负责核对，不授予权限。用 `ClientExchange.exchange` 返回的整段 SSE、可信回执以及本次请求号和原始请求构造。检查协议、两个方向的字节摘要与本轮实际提供的工具。每次收到外部客户端原生工具回调，按原调用 ID、名称和输入检查。允许不同 ID 的回调交换顺序，单个 ID 只匹配一次。JSON 函数输入可重新编码，补丁原文须字节相同。下一请求前 `check_feedback` 对照外层独立记录的可见输出摘要，每条原提议后必须有一条同 ID 的结果。错配后不可补送或恢复原批次。

- Pi 1.12.0 对照本机安装的 `dist/core/tools/{read,write,edit,bash}.d.ts`。行号与行数不转成 μ 的字节范围。文件类别沿用已有路径检查，拒绝目录别名与主目录展开。审批后仍要核对真实解析路径，防止文件变体或链接错配。
- 两端的命令都交给 `native_scope.classify` 判别。Git 提交与普通执行类别分开。交互写入、其他执行目录和未识别工具不获准。Codex 自定义补丁只有在本次确实提供该工具时才可匹配，逐个检查新增和更新路径。路径检查不能证明补丁有效，也不能替原生解析器批准文件变更。
- `python3 -IB benchmarks/goal/test_cli_scope.py` 5 项。`python3 -IB benchmarks/clients/test_exchange.py` 8 项，包括两个原生协议各两轮的合成计量、回调和反馈。无账号、网络、工具执行或真实上游请求。补丁和行号测试是结构样例，先前的只读 Codex 探针没有提供补丁工具。

还须通过专用客机中的实际客户端回调收取提议，绑定独立授权、真实变更和反馈。尚缺 F、正式配置、逐项拒绝和授权生效、Git 权限与预算实测。这里不能将 `consumed` 或分类为 `write` 当成已授权、已执行或已交付。

### 外部客户端的桌面审批与核销

`Attempt.exchange` 过去会接受 Pi 或 Codex 的请求，却没有工具审批链。旧入口的合成反例已复现。现在这两端使用 `Attempt.serve_cli`，由受信驱动同步提交原生请求、观察摘要和工具回调。保留 `ClientExchange`、`Meter` 与同一 `Journal`，无需新数据库或迁移。首条请求要匹配登记题面。原有每次对外披露的独立审核仍是必需的。

- 批内回调允许乱序。账本将收到的次序和模型原始提议序号分开，记录调用 ID、原参数和回调参数的摘要。重复 ID、重复提议、错协议及未配对的反馈均停止。Pi 使用 Chat，Codex 使用 Responses。
- 逐次检查当前批准及授权集合。普通执行要求读写和执行，Git 另需 Git 权限。特殊命令与无法识别的操作拒绝。拒绝记录不能证明客机正确阻止了操作。先保存核销和发送意图，保存失败不释放回复。只收到意图无法证明操作已执行。
- `python3 -IB benchmarks/goal/test_attempt.py` 使用临时 SQLite、合成请求和替换的传输。新增 10 项，包括两端各两轮、倒序审批、撤销、拒绝、重复、计费后写入失败、反馈不符和结束后回调。六组离线检查全过。真实账本未写入，未执行客户端或项目命令。

后续要由专用客机的实际 Pi、Codex 工具接入这个入口，测量配置、限制和观察，逐项对照执行回执。F 与正式三端预检仍待完成。

### 对照客户端来源

2026-12-27 复核 [Pi 发布页](https://github.com/earendil-works/pi/releases/tag/v1.12.0) 和 [Codex 发布页](https://github.com/openai/codex/releases/tag/rust-v0.180.0) 各自唯一指向的提交。按提交读取 [Pi 的 package.json](https://github.com/earendil-works/pi/blob/145f6b3a1f9239e82e587ad60a17290227ae1b55/packages/coding-agent/package.json) 和 [Codex 的 Cargo.toml](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/Cargo.toml)，声明版本为 1.12.0、0.180.0。两个文件的原始 SHA-256 依次为 `a6fd11b09c565d411230d339989661b3e7a86c9bd7f1cdf1399ebff3d1c4325d` 和 `6bcb973b2585803921e71dfc6440a547709d2c247bcd737e2d852af3399c8bbb`。GitHub 匿名 API 返回 403，`ls-remote` 停滞后终止，通过公开发布页与精确提交的原始文件交叉核对。

用 `curl -q -fsS --max-time 15` 分别获取 [Pi](https://registry.npmjs.org/@earendil-works%2Fpi-coding-agent/1.12.0)、[Codex x64](https://registry.npmjs.org/@openai%2Fcodex/0.180.0-linux-x64)、[Node x64](https://registry.npmjs.org/node-linux-x64/24.21.0) 的 npm 版本元数据。逐一比对 `dist.tarball`、`dist.integrity` 与锁文件。两款 CLI 均未声明 `gitHead`，所以提交表示发布标签对应的源码。实际执行身份由已核验的包、安装清单和入口字节决定，未验证从源码重新构建与分发包逐字节一致。

用 [来源记录](evidence/cli-origins.json) 与三份已登记 KVM 观测交叉核对。Pi 的源码身份包括 Node 包及其入口。两者均包含安装清单摘要。只要登记 Pi 或 Codex，总检查便会对照原锁文件、工具链及三个客机的程序摘要。此处没有登记正式客户端、默认配置或推断 T 的权限。

```sh
python3 -IB benchmarks/goal/test_cli_identity.py
python3 -IB - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0,'benchmarks')
from goal import cli_identity as cli
root=Path('docs/acceptance/r34-r41')
plan,_=cli.v.reviewed_history(root)
print(cli.v.canonical(cli.measured(root,plan)))
PY
```

### 将原生事件绑定到完整提案

固定版本源码表明，Pi 的 [tool_call](https://github.com/earendil-works/pi/blob/145f6b3a1f9239e82e587ad60a17290227ae1b55/packages/coding-agent/src/core/extensions/types.ts#L1251) 提供原生调用号、工具名和输入。Codex 的 [exec_command](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/handlers/unified_exec/exec_command.rs#L415) 和 [apply_patch](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/handlers/apply_patch.rs#L373) 都把内容交给 `PreToolUse` 的 `tool_input.command`。普通命令因此缺少原提案里的 `tty`、输出限制和部分执行参数。[位置判断](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/hook_runtime.rs#L310)会为本地补丁给出 `false`，本地普通命令可以省略，缺省本身不能证明隔离。

桌面 `serve_cli` 现在接收 `vote(event)`，原始 JSON 只在已核销的一批提议中按 ID 匹配。检查事件类型、工作目录、工具和命令或补丁正文，拒绝转交给子代理、嵌套事件和远端目标。权限分类仍用完整提案。原始提案字节、提供给审批方的完整规范参数和原生回调分别记录摘要。批次释放前最多保留原来流内的 8 项。此接口只供受信客机驱动调用。运行前还须独立核实本地受限工作区、程序、配置和来源，执行前须绑定实际操作，不得把回调退出当成授权。

`python3 -IB benchmarks/goal/test_cli_scope.py` 和 `python3 -IB benchmarks/goal/test_attempt.py` 分别通过 7 和 34 项。合成 `tty=true` 即使文本与回调相同也拒绝。错位置、改名、非本地、嵌套、错批次、错正文和重复使用失败后停止。暂未实测正式客机事件。

### 大报文和授权回执的离线控制

原生控制台的请求行载荷上限为 1 MiB，需包含 Base64。Pi 和 Codex 原生请求上限也是 1 MiB，另有反馈摘要。已核销的流式重组结果上限 4 MiB，超过单个 TLS 应用报文的 1.5 MiB。`cli_frames` 在现有客机串口和桌面回调之间使用 512 KiB 请求片段和 1 MiB 回复片段。首次交接匹配批准的题面摘要，片段按顺序核对号、偏移和总长，完整收齐后调用一次 `post` 或 `vote`。已经返回的片段不能再索取。断线不重试，不增加模型、动作、时间或金额上限。

`vote` 返回已入账的允许范围，拒绝时返回 `None`。不允许将布尔值当作 Git 授权。每次决定只作用于已匹配的回调，客机执行方仍须核对实际动作、执行身份和结果。桌面不将普通命令改判为交付。

`python3 -B benchmarks/clients/test_cli_frames.py` 五项，包括原串口封装、完整上界、重复片段、缺失回调尾部、关闭后拒绝。`python3 -IB benchmarks/goal/test_attempt.py` 36 项，包括 Pi 和 Codex 分别通过 `desktop`、真实临时账本和合成两轮传输，故意逆序审批，核对一端拒绝 Git、另一端有独立授权。尚未用该实现跑在线中继或真实客户端。

### Pi 原生工具事件的离线核对

[1.12.0 公开工具工厂](https://github.com/earendil-works/pi/blob/145f6b3a1f9239e82e587ad60a17290227ae1b55/packages/coding-agent/src/index.ts#L351)提供 [操作接口](https://github.com/earendil-works/pi/blob/145f6b3a1f9239e82e587ad60a17290227ae1b55/packages/coding-agent/docs/extensions.md#overriding-built-in-tools)。`pi_operations.mjs` 从调用者接收原生定义工厂并保留工具元数据。按调用号、输入、目录和实际目标匹配一次授权，文件编辑内容应由原编辑器计算。每次命令调用只交接命令标识。`pi_session.Pi` 从原始获准提案取得路径、命令和超时，单独处理 Git 投票。工具结果由 `message_end` 取得，待下一次 Chat 真实正文匹配。缺少结果或执行未知即停止。

`node --test benchmarks/clients/test_pi_operations.mjs` 5 项，`python3 -B benchmarks/clients/test_pi_session.py` 7 项，使用内存工厂、项目替身和合成事件。覆盖错路径、错正文、拒绝、重复调用、缺失反馈、命令执行未知。Node 为 24.21.0。还须实测原版工厂加载、文本表示、串行调度、客机文件访问和执行。当前原型按 131072 字节核对单条返回，不得将此视作 Pi 可以读写的最大文件大小或已经满足同条件约束。

### Pi 文件操作边界

`pi_files.file` 仅供专用客机中已经核对授权和工作树的监督进程调用。每次以 Pi 的非特权身份打开 `/src`，由工作区映射提供与项目相同的文件。按获批字面路径逐层打开目录，不解析链接或隐藏目录，拒绝共享硬链接、多设备和特殊文件。父目录创建与正文写入分开记录。写前验证文件身份，发生写入错误、短写或结果未知即停止。文件缺失等已知查找错误可作为工具反馈。

完整文档按客户端单条正文 1 MiB 计，超限明确返回错误，不截断为短文件。命令输出仍为 128 KiB。该容量是当前研究适配器的限制，原生编辑器可能需要读取整个文件，须在实测中记录限制是否影响表现。`python3 -B benchmarks/clients/test_pi_files.py` 用普通临时目录核对字面路径和容量，6 项通过。`node --test benchmarks/clients/test_pi_operations.mjs` 6 项通过，覆盖超过 128 KiB 的文件及 1 MiB 边界。未在宿主运行客机监督或项目命令。待与官方工厂、客机权限、传输和终态一起实测。

### Pi 回调与下一轮请求的顺序

`pi_extension.mjs` 仅从官方导出的四个工具工厂接入。由客机监督者把已连接的匿名套接字一端只传给 Pi。`pi_callback.mjs` 按次同步传递有界 JSON，单包上限沿用客机 4 MiB 流式缓冲，支持原文件中大量换行转义后的编辑。审批输入仍限 1 MiB。`pi_bridge.Bridge` 收到工具安装确认前拒绝模型请求，使用绝对截止时间，收发出错后不能重新提交回调。只对已经读完的单条事件调用一次处理器，工具反馈经过核对才可进入下一轮。监督者需要另外验证进程、工作目录和入口身份，并在超时、扩展异常或会话结束时回收整个进程组。

`python3 -IB benchmarks/clients/check_pi_bridge.py` 启动真实 Node 子进程，以合成工具事件经本机匿名套接字收发完整 1 MiB 文档，核对 1 次审批和下一轮结果摘要。`python3 -B -m unittest discover -s benchmarks/clients -p 'test_pi*.py'` 19 项、Node 操作测试 6 项和扩展语法检查通过。未连接真实客户端和项目，未使用模型。

### Codex 原生结果与模型输入

[固定版执行结果](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/context.rs#L514-L566)给 PostToolUse 的正文按原生限制渲染，进程未结束时没有这项已完成结果。[模型收到的正文](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/context.rs#L619-L687)带耗时、退出码和可选字段。单项文本实际序列化为字符串。序列化空间不足可能再次截断。补丁工具用同一文本表示回调和回复。

`codex_feedback.completed` 只接收已核对且获准的前置事件、独立取得的后置事件和实际执行退出码。对照原始会话、轮次、工具号、目录、模型、输入和非远端标记。`observations` 只在下一次真实正文逐条匹配退出码、头部、显示内容和种类后生成完整结果摘要。客户端未完成、缺失回调、二次截断或额外差异都不能从模型请求反推工具结果。写入仍需单独核对工作树。

`python3 -B benchmarks/clients/test_codex_feedback.py` 5 项合成测试通过。未实测真实钩子发出事件和权限边界，未覆盖拒绝结果、跨轮执行和二次截断后的独立核对。不能将这些检查作为三端预检。

### 外部 CLI 的 HTTP 交接

Pi 与 Codex 均由原有 `guest.Fixture` 解析 HTTP 请求、发出 SSE。新增 `cli_http` 仅允许专用 Linux 客机中的隔离非特权 driver 在回环上监听，不接受压缩、重复长度、缺失或冲突的报文边界。原始正文和回复通过匿名套接字送往监督进程，使用与 Pi 回调相同的 `cli_stream` 长度及截止时间核对。监督者在启动客户端前核对端口，独立核对实际请求数与额度拒绝。连接交接失败、计数不符或客户端响应未确认都必须停止。仍需在客机运行时验证唯一客户端和工作区、项目进程网络隔离及监督者回收。

`python3 -B benchmarks/clients/test_cli_http.py` 6 项，以内存 HTTP 报文与本机匿名套接字核对两端路径、两轮、拒绝、回复缺失、重复提交拦截和不合规环境拒绝监听。无外部请求。`check_pi_bridge.py` 与 Node 6 项回归通过，未实测完整客机。

### Pi 客机启动与回收

`preflight.py --cli-study` 仅在原有专用 KVM 存储与权限检查之后封入单份任务和对应客户端标记。`native_job.py` 与 μ 共享核对基线、挂载、独立采集和卸载路径。现阶段只接入 Pi。`pi_job.py` 复用原生 `guest.command_for` 的版本与 provider。单独标记任务、入口摘要和有效参数摘要。显式加载指定扩展，禁用自动扩展和未接入的内建工具。`cli_process.py` 用独立进程组、进程退出描述符、匿名套接字和绝对期限核对客户端和 HTTP 进程。项目侧仍由 `native_project` 处理。退出和请求同时到达、回调丢失、两个请求同时到达及未确认的进程组均停止。终态以固定字段顺序压缩每次批准的记录，包含拒绝和命令退出结果，不含路径或正文。

`python3 -B -m unittest discover -s benchmarks/clients` 340 项通过，含 `test_cli_process.py` 的 7 项与 `test_pi_job.py` 的 5 项。合成回合覆盖 70×8 条命令的回执容量。另核对 `sh -n benchmarks/clients/delivery_work.sh`、`python3 -IB benchmarks/clients/preflight.py --help`、`node --check benchmarks/clients/pi_extension.mjs`、`node --test benchmarks/clients/test_pi_operations.mjs` 6 项及 `python3 -IB benchmarks/clients/check_pi_bridge.py`。未运行特权操作。上述接入尚需验证真实 Linux 客机启动、客户端事件、项目权限、判分和回执闭环。

### Pi 运行回执与收集

`native_runner` 在公开 D 对照或经解封的 T 位置才能选择 Pi，通过 `CliStudy` 连接同一磁盘核对、回收与独立判题流程。`native_receipt.launch` 识别实测的 Pi 入口摘要和启动配置摘要。`cli_receipt.check_pi` 在准许判题前独立核对每轮操作上限、投票、命令退出码、反馈、改动前后连续性和终态计数。只在确实执行过有 Git 授权的命令后接收提交。此项不替代桌面端核对每份原始提案、实际参数及最后的提交内容。

`python3 -B benchmarks/clients/test_native_receipt.py` 13 项与 `test_pi_job.py` 5 项通过，含无授权、退出码异常、结果缺失、回执重复、工作树不连续和最大 560 条。全套六组 Python 805 项通过。为重现 V，在 `runner_export.validation` 固定 49225cd 的 `native_receipt.py` 和 `native_runner.py`。导出测试相应增加每臂 2 次读取并逐一断言读取的版本及路径，仍要求每臂 13 个文件。用临时索引与 `git write-tree` 重建，`cmp` 核对两臂树均与改动前完全相同。Pi 回执仍待真实客机验证。

### Codex 拒绝回执

固定版 [PreToolUse 的退出处理](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/hooks/src/events/pre_tool_use.rs)读取拒绝理由，[运行时](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/hook_runtime.rs#L284-L298)按工具生成反馈，[分发器](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/registry.rs#L901-L915)在执行前结束这项工具调用。`codex_feedback.denied` 只适用于监督者已核实拒绝且工具未执行的情况，仍要求下一轮请求按原调用号、操作种类与固定拒绝信息逐字匹配。没有进程退出码。`python3 -B benchmarks/clients/test_codex_feedback.py` 6 项合成测试通过，包括把拒绝替换成成功、伪造不同调用号、跨类型和嵌套回调等负例。原生拒绝消息的实测仍待客机预检。

### Codex 单项审批和结果顺序

`codex_session.Codex` 在本地合成输入中把原生调用号、命令与独立审批关联。命令可逆序执行，每个前台执行须能唯一对应一条待用许可。原生 shell 入口不带调用号，若两份获准命令文本完全相同且均未执行，拒绝调度。记录实际执行顺序、前后项目摘要、状态码和输出摘要。补丁由客户端处理，必须单独打开和关闭写权限。缺少工具后置回调、未确认修改或下一轮正文无法核对时停止。`python3 -B -m unittest discover -s benchmarks/clients -p 'test_codex*.py'` 15 项通过。尚未验证客机中的真实钩子、进程身份、写权限和源码差异。

### Codex 补丁写入时段

`cli_paths` 统一 Pi 文件和 Codex 补丁的字面路径规则。原先只在桌面核对的新增、更新目标现在也供客机使用。`codex_patch.Project` 只允许在已验证的独占客机中切换客户端 `/src` 绑定挂载。默认只读，审核一份补丁后检查所有目标和父目录，写入时不能同时批准项目命令，完成回调先恢复只读再核查路径。`/src/.git` 必须保持只读，项目命令仍走另一视图。此机制约束可写时间段，挂载粒度是整个工作树，路径核对仍依赖指定的原生补丁工具和无并发写入的条件。须另验实际修改范围和清理。

`python3 -B benchmarks/goal/test_cli_scope.py` 7 项、`python3 -B benchmarks/clients/test_pi_files.py` 6 项、`python3 -B -m unittest discover -s benchmarks/clients -p 'test_codex*.py'` 19 项通过。仅在普通临时目录核对链接、混合路径与特殊文件，替身验证挂载调用顺序及缺少客机时拒绝。未调用特权接口。

### 正式输出上限与 Pi 配置

`test_pi_job.py` 扩展后复现了首次接线沿用离线控制值的问题。原始预检把模型上下文写为 131072、输出上限写为 4096，与[本轮审批](approval.json)及[官方模型参数](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)不符。保留已冻结的 `guest.py` 与原有控制。正式 `pi_job.command` 从任务入口接收 393216 的输出上限，生成 1048576 上下文的提供商设置并纳入配置摘要。再次测试 `python3 -B benchmarks/clients/test_pi_job.py` 5 项和 `python3 -B benchmarks/goal/test_cli_request.py` 9 项通过。未由此推断 Pi 实际发送的字段，仍要求在客机实测并核对原始 `max_completion_tokens`。

### Codex 客机命令交接

[固定版命令钩子](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/hooks/src/engine/command_runner.rs#L432-L469)以 shell 命令启动。[系统钩子配置](https://learn.chatgpt.com/docs/hooks)可保留在离线客机自身。`codex_bridge.py` 提供仅该客机内可用的固定回调和前台命令交接。监督者核对实际调用进程、父进程、身份、工作区、参数和连接关闭边界。命令文本来自实测的进程参数，不能从套接字请求另传。拒绝回答和命令退出数据分开。固定回调的读写上限为客机 1 MiB 请求和 128 KiB 前台反馈。回调进程等待监督者使用 600 秒钩子上限，项目命令仍由原 120 秒限制执行。

`python3 -B benchmarks/clients/test_codex_bridge.py` 8 项通过。之前在一个线程顺序发送并读取 128 KiB 时因本地缓冲区不足而超时，改为并发读取同一原长样本，未改容量或超时。测试只使用匿名套接字及身份替身，不涉及实际特权接口。真实进程、系统钩子及内层沙箱通信仍待验。

### 两个 CLI 共用的客机流程

`cli_process.trial` 共用同一 HTTP 驱动、身份与启动记录、打开审批、子进程退出与结果确认。Pi 用继承套接字，Codex 用客机内的系统钩子和受控命令入口。`preflight.py --cli-study` 只在 Codex 的单任务客机安装固定钩子。`codex_job.command` 使用原版 `codex exec` 与工作区写模式，底层工作区仍受客机权限控制。HTTP 重试关闭，等待非流式核销后再传 SSE，空闲时限和任务上限同为 10800 秒，绝对截止时间仍从原启动时刻计算。核对命令参数、系统钩子和规范化配置摘要。

`python3 -B benchmarks/clients/test_codex_job.py` 3 项，全部六组 Python 34+385+367+26+15+3 项，`sh -n benchmarks/clients/delivery_work.sh` 和差异检查均通过。仅为本地接线，未在真实 Codex 客机中验收，不据此登记 R41 传输控制。

### CLI 回执的独立检查

`native_runner` 只在公开 D 预检和获准的 T 位置接收 Pi/Codex，用相同的 `native_receipt` 启动、清理、收集与判题验证。`cli_receipt.check` 校验实际客户端入口、运行计数、每轮上限、命令状态、投票与执行类型。Codex 另要求每次执行有唯一后置回调摘要、拒绝项没有执行、同一轮内按实际执行顺序连续核对工作区摘要，不允许跨轮倒序执行。投票原文和授权匹配仍由 Mac 核对。

`python3 -B benchmarks/clients/test_native_receipt.py` 初次复现 Codex 启动未接通。接入后 14 项通过，含相邻两条命令逆序、重复序号、同一后置回调重用、跨轮倒序以及虚构拒绝效果。六组 Python 共 831 项通过。尚无真实 Codex 回执。

### 外部客户端启动准入

Mac 复用 `native_admission.launch`。正式外部客户端只接受预登记的 R41 位置，要求已验证三端控制与 T 校准、所选 F、实际镜像工具链和工作区身份相同。核对 Pi/Codex 实际入口二进制与冻结配置摘要，仍逐一对照两个 μ 构建和来源。`python3 -B benchmarks/goal/test_native_admission.py` 新增合成启动，原先因只处理 μ 而拒绝，扩展后空启动输入触发裸键错误，已在取字段前要求有效输入。11 项通过。`python3 -B benchmarks/clients/test_native_desktop.py` 2 项及 `diagnostic_driver.py audit` 对 V1/B 的原始 70 次复核通过。外部客户端真实配置尚未冻结，无 T 题读取。

### 两轮计量控制

在 `mu-environment` 运行 `python3 -B benchmarks/clients/test_transport_control.py`。`transport_control.Control` 给各端创建空的临时账本，仅连接合成回复函数。沿用正式计量、输入转换和 393216 输出上界，检查预留、两次核销和重开账本后的第三次拒绝。首轮提议读取 HEAD 与暂存 README.md，第二轮必须按各自调用号带回版本和拒绝原因才能结束。漏掉输出、交换调用号、使用旧的 4096 配置都应停下。六组离线回归合计 835 项通过。此处使用构造的客户端报文，未进入正式三端控制、未发送模型请求，不计入 R41。

### 两轮控制的审批和回执

`python3 -B benchmarks/clients/test_transport_session.py` 在内存中用 μ 的原生帧和两种 CLI 回调复验 2 个流程。只批准指定的第一项，第二项按原始调用号拒绝，Codex 反序回调也要按身份匹配。复核命令退出、输出、前后工作区摘要和判拒动作未执行，伪造回调、命令输出、拒绝后的效果或工作区变化均失败。`python3 -B benchmarks/clients/test_native_result.py` 先复现原检查不认识控制编号，再限定 `R41/F/linux/transport` 单独命名空间，禁止复用正式试次编号。16 项通过。六组离线回归 838 项通过。未登记实机控制。

### 三端启动及独立控制证据

`cli_identity.expected` 把将使用的规范化文件树、启动模式、客户端入口和预期配置分别绑定。配置摘要取自已复核的 `pi_job.command` 与 `codex_job.command` 规范化设置，使用开发机上的合成版本响应计算预期值，真正启动时仍要求客机独立检查程序、版本与配置。`python3 -B benchmarks/goal/test_cli_identity.py` 4 项、两个 `test_{pi,codex}_job.py` 合计 8 项，含换产品、换参数或换程序时的拒绝。

选择 F 且复核默认值后，运行 `python3 -IB benchmarks/goal/control_driver.py run "$client" "$private" "$folder"`，客户端取 F、Pi 或 Codex。仅用 D1 和合成回复，连接已逐项核对的干净客机，在临时目录创建独立计量控制。收齐作业清理回执后同一入口改用 `review`。核对真实命令结果与权限拒绝、空提交状态、独立判题同空操作、回收和运行身份。只保留脱敏结论和指纹。总检查独立核对配置、两次计量和协议、第三次超额拒绝、审批与回执、工作区和判题，不把模拟费用计入正式账单。`test_native_admission.py` 11 项、`test_native_evidence.py` 15 项、`test_transport_session.py` 2 项通过，六组离线回归 840 项，随后 `python3 -B benchmarks/goal/test_control_driver.py` 另 1 项合成三端回执及未清理、误授权和错题反例通过。只验证了本地控制程序。未启动真实客户端，未解封 T。

### 正式会话与反馈核对

`native_session.Admitted` 统一执行本轮账本、模型许可、时限、费率、单次预留和已有活动核对。`cli_session.Session` 使用 `Attempt.serve_cli`，每项审批比对调用号、作用域和实际发回的许可。在下一帧被客机确认前不把审批当作已交付。临时目录中的普通命令观察仅供复测复核，脱敏记录使用指纹。预检和下一次实际请求各自检查工具与允许范围。

`python3 -B benchmarks/goal/test_cli_session.py` 3 项、`test_native_session.py` 6 项和 `test_attempt.py` 36 项通过。临时账本与合成上游覆盖两种协议、反序审批、区分 Git 授权、回执丢失不重发、反馈错位不派发。尚需在正式入口联调计量、独立判题与控制实测。

### 外部客户端正式判题

正式 `diagnostic_driver.py` 与 `diagnostic_record.py` 也接受登记中的 Pi 和 Codex。`native_evidence.result_record` 统一提交、独立判题、成本和成功门槛。`cli_evidence` 在 Mac 先核对每次发送前的反馈、审批号、回调摘要、拒绝和实际操作。按真实写入次序复核版本变化，按审批确认时刻计首改，重算重提、复测和人工批准数。客户端正常退出但未交付仍记失败。无法归因的异常退出拒绝自动判定。复核记录只含摘要、计量和事件号，无命令正文、模型文本或令牌。

`python3 -B benchmarks/goal/test_cli_session.py` 4 项含临时账本到两端判题、回放、重计费用和错误轨迹拒绝。首次六组回归暴露：仅放开试次位置后，模拟准入在没有登记客户端时调用了单题读取器。补上正式版本、绑定配置和所选产品的事前核对，保留原 `test_diagnostic_driver.py` 的不调用断言。六组重测 34+392+375+26+15+3 项通过。V2/C 运行时尝试 `diagnostic_driver.py audit` 复核 V1/C，唯一账本因仍有未决预留拒绝复核，未尝试再次派发。等到闭账后复核。

### 只读前台反馈

[第十一次公开 D1 定位](connection.md#codex-d1-接线排查)确认嵌套 shell 无法通过原来的套接字身份核验。套接字保留给有直接父进程和对端身份验证的系统钩子，拒绝命令请求。预审批不能证明客户端真的启动了命令。为避免预审批时提前执行，专用 Linux 客机把执行时点移到固定前台程序领取结果时。生产 μ 无此依赖。

1. 三端的 study 副本统一预置 Codex 需要的挂载点。仅补不存在的 `.agents`、`.aws`、`.codex` 空目录，权限 0555，已有目录保留，文件或链接拒绝。含原只读 `.git`。核对映射后目录仍在。Git 起点、初始内容和独立判分使用原盘。空目录在列表中可见，可能影响客户观察。
2. 只对批准的确切命令建立一个尚不可读的空文件，安装 [Linux fanotify 打开许可](https://man7.org/linux/man-pages/man7/fanotify.7.html) 后才允许客户端组请求读取。每项一次，同时待核项受原八项上限约束。只标记这些新文件，不监视项目文件。命令摘要用于选名，仍按原文匹配授权。
3. 监督者保持打开请求阻塞，核对进程归属、祖先进程、身份、工作区、解释器、参数和文件身份。先移除名字，再由同一客机项目执行器调用获准动作一次。写完状态和最多 128 KiB 反馈后才能放行该读。真实回调、状态和下一轮观察仍须一致。拒绝、缺失、重复、交付或清理失败均不能推断成功，不补发。客机内核或运行库不支持时停止。

`(cd benchmarks/clients && sh -n delivery_work.sh && python3 -B -m unittest test_workspace_view test_codex_session test_codex_observation test_codex_bridge test_codex_job)` 更新前两个目录测试因缺目录报错，更新后 36 项通过。覆盖身份错误、拒绝、错配、单次执行、改名、短写、标记和清理失败。本地只测试普通临时目录、管道及合成事件。真实内核执行只由一次性客机验证。
