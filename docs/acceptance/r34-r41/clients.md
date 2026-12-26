# R41 · Pi 与 Codex 的离线传输控制

**两个真实 Linux 客户端均通过两轮反馈和一次额度拒绝。** 两轮的模型回复由客机内的固定 HTTP 服务产生。没有连接模型供应商，没有使用账号、历史会话、真实密钥或保留题。正式对照仍待完成。

## 来源与范围

[锁文件](../../../benchmarks/clients/packages.json)列出精确 npm 版本、公开归档链接、字节数、SHA-256 和 npm 发布的 SHA-512 完整性值。[实测记录](../../../benchmarks/clients/observed.json)列出入口摘要、完整装载集合摘要、工具清单、设置摘要、每次控制的结果及客机生命周期。

| 客户端 | 实测入口 | 本地传输 | 首次请求中的函数工具 |
|---|---|---|---|
| [Pi 1.12.0](https://registry.npmjs.org/@earendil-works%2Fpi-coding-agent/1.12.0) | 发布包的 `dist/bundle/cli.js`，由 Node 24.21.0 启动 | Chat Completions，`/v1/chat/completions` | bash、edit、read、write |
| [Codex 0.180.0](https://registry.npmjs.org/@openai%2Fcodex/0.180.0-linux-arm64) | 发布包中的 Linux arm64 musl `bin/codex` | Responses，`/responses` | exec_command、list_agent_models、view_image、write_stdin |

版本选取参考了本机安装的发布版号。未在开发机执行客户端项目动作，也没有把本机的 macOS 二进制用作 Linux 客户端。Node 采用另行锁定的 [node-linux-arm64 包](https://registry.npmjs.org/node-linux-arm64/24.21.0)，与 Pi、Codex 的官方发布包分别记录。Pi 装入官方 CLI bundle 和锁定的 jiti、typebox、undici、photon-node 依赖，未运行安装脚本，不据此认定所有插件可用。Codex 采用平台包自带的程序及资源。

旧[构建脚本](../../../benchmarks/live/build-clients.sh)指定 Pi 1.10.0、Codex 0.177.4、x86_64 和额外的模型目录。[旧预检](../../../benchmarks/live/preflight.py)借用旧任务、打包路径与协议转换，不能直接验证当前 arm64 客机。新控制分别向客户端提供原生 SSE 帧。设置摘要绑定客户命令参数和配置文本，将动态 IPv4 回环端口替换为 `PORT`。测试模型标识为 `r41-control`，未测供应商推理强度映射、真实计费和上下文上限。

## 实测过程

本次在 macOS arm64 上用 QEMU 10.0.0 与 HVF 启动一次 Debian arm64 客机，4 个虚拟 CPU、3072 MiB 内存、无虚拟网卡、无宿主目录挂载。客机只有回环接口。进程在独立临时 HOME 下运行，每次客户端测试使用新目录。Pi 禁用会话保存、扩展、技能、MCP 和项目指令。Codex 设置临时会话和只读模式。模型接口只接受指定路径、模型标识和流式请求。Pi 配置中的占位字符串仅用于满足本地接口的字段要求。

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

从仓库根执行。前两条命令只检查帧处理和本地归档。最后一条才启动无网卡的专用客机。宿主不运行 `guest.py`、npm 安装器或客户端。客机无需导入当前仓库、保留题和其他任务材料。

~~~sh
set -eu
python3 -B benchmarks/clients/test_transport.py
python3 -IB benchmarks/clients/preflight.py --cache "$CACHE"
python3 -IB benchmarks/clients/preflight.py --cache "$CACHE" \
  --inputs "$INPUTS" --runtime-inputs "$RUNTIME"
~~~

各次新生成的证明串、临时目录、端口和时间会变化，镜像和日志摘要只标识该次实测。复跑时比较入口和文件集合摘要、工具、设置、状态和反馈判据。`guest.py` 依赖专用客机的身份及挂载约束。不得在普通主机上手工布置这些标记来运行它。

## 仍缺少的证据

这些结果覆盖本地模型传输、原生工具反馈、只读夹具权限和传输次数限制。交互驱动与客户端在本次无秘密的控制中共用 UID，不能据此认定正式任务中受信驱动和项目进程已经隔离。μ 的最终版本 F、三端同条件的模型与执行权限、真实服务参数及授权额度、独立结果判定和九次 T 首试仍需单独冻结与验证。这里不写入正式结果表，不计算胜平负。
