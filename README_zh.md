# mu-harness（μ）

**用 C99 编写的极简 Agent 框架。**

[English](README.md) · 简体中文 · [为什么用 μ？](#为什么用-μ) · [架构](#架构) · [快速上手](#快速上手) · [文档](#文档)

你可以在 C 程序中嵌入 Agent，也可以直接体验用这个框架构建的 终端编码助手 `mu`。支持 Linux，macOS 为实验支持。
用哪个模型、提供哪些工具、允许哪些操作，都由应用决定。

![mu 离线演示在批准后创建 hello.txt，再读回 Hello from mu!](docs/assets/workbench.png)

*离线演示用预设的决策逻辑调用真实文件工具，无需 API 密钥就能复现上图。*

## 为什么用 μ？

**内核精简，控制权明确，组件可替换。**

- **微内核架构。** [内核](include/mu.h)匹配请求与结果，处理取消。更换模型、工具或上下文策略时，无需改动内核状态机。
- **易于嵌入。** C99 内核使用调用方提供的存储，没有第三方依赖，不分配堆内存、不创建线程、不执行 I/O。
- **资源预算明确。** 应用可以限制步数、动作数和参数大小。宿主在执行工具前先为结果预留空间。
- **应用掌握执行权。** [宿主](include/mu_host.h)逐次校验工具调用并检查授权。代码审阅时可只开放检索和读取。
- **共用执行流程。** 离线测试与真实模型共用宿主和[适配器接口](include/mu_adapter.h)，可以离线验证工具反馈如何影响下一次决策。

写入权限下，`apply_edits` 一次核对同一文件的 1 至 8 处替换，匹配冲突会阻止整组修改。执行权限下，模型可以提出启用 `pipefail` 的 `bash` 脚本。逐次批准时请核对脚本是否会访问工作区外。最近两次输出截断的脚本可用 `read_job` 按字节偏移或字面量回查，每页独立批准。详见[工具契约](docs/tools.md)和[离线对照](docs/coding-tools.md)。

## 架构

**设计环境，而不是预设工作流；提供原语，而不是规定解决方法。** 宿主限定可用能力与预算，Agent 在授权范围内组合这些能力，根据实际结果调整下一步。见[架构原则与五项基本属性](docs/design.md#2-architectural-principles)。

```mermaid
flowchart TB
    app["你的应用或 mu"] -->|任务与授权策略| host["宿主 Host"]
    host <-->|事件与请求| kernel["微内核 mukernel"]
    host <-->|上下文与决策| model["模型适配器"]
    host <-->|动作与结果| actions["动作适配器"]
    actions <-->|操作与证据| env["环境"]
    app -->|授权范围与验收| env
    style host fill:#123549,stroke:#58bdd5,color:#ffffff
    style kernel fill:#144337,stroke:#5fcba1,color:#ffffff
```

[C 示例](examples/minimal.c)用三步完成任务。模型发起查询，宿主调用已获授权的工具，模型根据返回值作答。

要把 μ 嵌入自己的程序，向 [`mu_host_run`](include/mu_host.h) 传入自己的适配器、存储和授权策略即可。不需要 Agent 时，也可以[单独构建环境](docs/build.md#接口与调用方式)，通过 [C 接口](env/env.h) 读取工作区、按条件替换文件或执行程序。

## 快速上手

### 运行 C 示例

在仓库根目录执行以下命令。默认构建只需要 C99 编译器和 CMake 3.16 或更高版本，全程离线。

```sh
cmake -S . -B build
cmake --build build -j4
(cd build && ctest --output-on-failure)
./build/mu-minimal
```

[示例程序](examples/minimal.c)两次执行同一条指令，向工具取一个数并加一。工具返回的数不同，答案也随之改变。

```text
fixture=7 answer=8
fixture=9 answer=10
```

### 在 Linux 或 macOS 终端体验离线工作台

工作台支持审阅改动、中断任务和安排追问。构建需要 POSIX 线程和 libpng 1.6 开发文件（Debian／Ubuntu 的 `libpng-dev`），运行需要 UTF-8 终端，测试另需 Python 3。

Linux 和 macOS 均可用 `/image 截图.png` 附加工作区文件。Linux 桌面装有 xclip 或 wl-clipboard 时，或在任一平台直接使用 kitty 时，可按 `Ctrl-V` 或输入 `/image` 粘贴 PNG。确认附件后输入问题并按 Enter。离线演示仅报告接收的字节数。连接模型时，同一会话后续请求会再次携带该图。详见[图片输入](docs/workbench.md#给问题附一张-png)。

```sh
cmake -S . -B build-demo -DMU_BUILD_TUI=ON
cmake --build build-demo -j4
workspace=$(mktemp -d)
./build-demo/mu --demo -C "$workspace"
```

1. 输入 `write hello.txt Hello from mu!`，核对写入内容，按屏幕提示逐字输入本次确认口令。
2. 输入 `read hello.txt` 读回文件内容。文件保存在 `$workspace` 目录中。
3. 输入 `/diff hello.txt` 查看净改动，再用 `/quit` 退出。

### 执行和验证任务

用 `/plan 目标` 做只读调查。审阅方案后，`/plan accept` 选定当前版本，`/plan start` 才开始执行。写文件与命令仍逐次确认。用 `/check 实际文件 参考文件` 逐字节比较，再用 `/checks` 核对哪些结论仍适用。

可用[离线示例](docs/task-usage.md#离线走完一次任务)试跑计划、执行、双子任务和重启接续。[任务操作说明](docs/task-usage.md)介绍交互进程、目录规则、Skills、本地 stdio MCP、子任务和 Git 工作树。子任务启用后默认串行，`--parallel 2` 允许两个并发，共享同一份请求额度。工作树共享 Git 元数据，不提供沙箱隔离。

在预装后端的 Linux 客机或装有离线客机镜像的 macOS 上，可用 `mu run --runtime restricted` 或 `mu tui --runtime restricted` 启动[一次性仓库任务](docs/restricted.md)，检查核验结果并单独批准补丁导出。

单任务默认使用 Decision。DeepSeek Flash 可用 `--memory native` 启用[原生上下文](docs/native-chat.md)。需要在独立副本中开发并单独验收时，参阅[隔离执行](docs/isolated.md)。

macOS 小型单文件任务可用 `mu run --isolated-output NAME` 在私有候选区执行，只允许写指定文件。可选的 `--deliver-new` 另行确认并复核交付文件。[实验模式](docs/cli.md#受限单文件任务)禁止联网和派生进程，不提供内存总量上限。

### 继续之前的会话

在上面的 TUI 构建命令中加上 `-DMU_BUILD_STORE=ON` 并重新构建。Store 需要支持 JSON 的 SQLite 3.37 及以上版本和 zlib 1.2.9 及以上版本的开发文件（Debian 和 Ubuntu 上为 `libsqlite3-dev zlib1g-dev`）。保存默认关闭。在空工作台输入 `/sessions enable`，核对私有目录、内容和保留期限，再用 `/sessions on` 为当前工作区启用。新建会话库在能节省空间时会无损压缩较大的追问，所有保存内容仍未加密。

下次用 `mu -c` 预览最近的会话，或用 `mu --resume` 打开列表。离线演示使用 `./build-demo/mu --demo -C "$workspace" -c`。只有 `/resume send 新指令` 会带上选定的历史，接续会继承剩余额度，不重放旧工具。需要追加时，在提交前用 `/resume add N` 预览。范围选择、删除和中断核对见[会话管理](docs/session-management.md)。

### 查看版本与升级

`mu --version` 显示构建来源。源码版不联网查更新，升级时按原 CMake 选项和安装前缀重建。官方受管版会在工作台打开后检查 GitHub，设置 `MU_NO_UPDATE_CHECK=1` 可关闭自动检查。在终端运行 `mu update --check` 查询，运行 `mu update` 核对并确认安装。[发行渠道](docs/update-design.md)尚待首次正式签名发布。

### 接入真实模型

以 Codex 为例，先安装 libcurl 和 OpenSSL 开发文件。在同一个 Shell 中编译并打开刚才的演示工作区。

```sh
cmake -S . -B build-codex -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON
cmake --build build-codex -j4
./build-codex/mu -C "$workspace"
```

用 `/model` 选择模型，`/login` 登录，`/permissions` 核对权限。然后试着问 *hello.txt 里写了什么？*

> 提交任务后，问题、适用的 `AGENTS.md`、启用的技能信息和工具结果可能发送给模型服务，并产生费用。
> 每次写文件或执行命令都需要单独批准。命令拥有当前用户的系统权限，请使用可信工作区。

## 模型支持

| 适配器 | 仓库已有的验证 |
| --- | --- |
| Codex、DeepSeek | 离线测试、真实文件读取和代码修复任务 |
| Anthropic、Kimi、GLM、豆包、Gemini | 离线协议和工具测试 |

构建时选择要编入的适配器，运行时从中选择服务。各项验证范围见[模型支持矩阵](docs/providers.md#6-linux-支持矩阵)。

## 文档

- [构建、嵌入与测试](docs/build.md) · [架构设计](docs/design.md) · [公共 C 接口](include/)
- [终端工作台](docs/workbench.md) · [命令行与模型配置](docs/cli.md) · [工具与权限](docs/tools.md)
- [记忆与任务交接](docs/memory-usage.md) · [基准评测](benchmarks/README.md) · [实施记录](docs/implementation-plan.md)
- [研究进度](docs/research-progress.md) · [配对记录与复现](benchmarks/decision/evidence/128/README.md)

## 许可证

项目采用 [MIT 许可证](LICENSE)。随附的 [yyjson](third_party/yyjson/LICENSE) 保留其原有的 MIT 许可声明。
