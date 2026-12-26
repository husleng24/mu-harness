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
python3 -B benchmarks/clients/test_transport.py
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
