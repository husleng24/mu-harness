# mu-harness（μ）

**用 C99 编写的极简 Agent 框架。**

[English](README.md) · 简体中文 · [快速上手](#快速上手) · [架构](#架构) · [文档](#文档)

你可以在 C 程序中嵌入 Agent，也可以直接体验用这个框架构建的 Linux 终端编码助手 `mu`。
用哪个模型、提供哪些工具、允许哪些操作，都由应用决定。

![mu 离线演示在批准后创建 hello.txt，再读回 Hello from mu!](docs/assets/workbench.png)

*离线演示用预设的决策逻辑调用真实文件工具，无需 API 密钥就能复现上图。*

## 为什么用 μ？

- **资源有界。** 应用提供内核存储，自行设定步数、每批动作数以及工具名与参数的总字节数上限。内核没有第三方依赖。
- **权限明确。** 宿主逐次核对工具调用与授权策略。做代码审阅时，可以只开放检索和读取，关闭写入和命令执行。
- **离线测试与真实模型共用执行流程。** 先用确定性输入验证工具结果如何影响下一次决策，接入真实模型时复用同一个宿主。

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

### 在 Linux 终端体验离线工作台

工作台支持审阅改动、中断任务和安排追问。运行时需要 UTF-8 终端和 POSIX 线程，测试另需 Python 3。

```sh
cmake -S . -B build-demo -DMU_BUILD_TUI=ON
cmake --build build-demo -j4
workspace=$(mktemp -d)
./build-demo/mu --demo -C "$workspace"
```

1. 输入 `write hello.txt Hello from mu!`，核对写入内容，按屏幕提示逐字输入本次确认口令。
2. 输入 `read hello.txt` 读回文件内容。文件保存在 `$workspace` 目录中。
3. 输入 `/quit` 退出。

### 接入真实模型

以 Codex 为例，先安装 libcurl 和 OpenSSL 开发文件。在同一个 Shell 中编译并打开刚才的演示工作区。

```sh
cmake -S . -B build-codex -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON
cmake --build build-codex -j4
./build-codex/mu -C "$workspace"
```

用 `/model` 选择模型，`/login` 登录，`/permissions` 核对权限。然后试着问 *hello.txt 里写了什么？*

> 提交任务后，问题、工作区根目录的 `AGENTS.md` 和工具结果可能发送给模型服务，并产生费用。
> 每次写文件或执行命令都需要单独批准。命令拥有当前用户的系统权限，请使用可信工作区。

## 架构

```mermaid
flowchart LR
    app["你的应用或 mu"] --> host["宿主 Host"]
    host <--> kernel["微内核 mukernel"]
    host <--> model["模型适配器"]
    host <--> tools["工具适配器"]
    style host fill:#123549,stroke:#58bdd5,color:#ffffff
    style kernel fill:#144337,stroke:#5fcba1,color:#ffffff
```

[微内核](include/mu.h)跟踪请求、匹配结果并限制步数，不执行 I/O、不创建线程、不分配堆内存。
[宿主](include/mu_host.h)推进执行流程，检查权限并记录工具返回的结果。
[适配器](include/mu_adapter.h)负责模型协议和具体工具的执行。

要把 μ 嵌入自己的程序，可以从[示例里的 `mu_host_run` 调用](examples/minimal.c)开始，将两个测试适配器替换为自己的实现。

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

## 许可证

项目采用 [MIT 许可证](LICENSE)。随附的 [yyjson](third_party/yyjson/LICENSE) 保留其原有的 MIT 许可声明。
