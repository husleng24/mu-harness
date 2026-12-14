# mu-harness (μ)

**A minimal agent harness in C99.**

English · [简体中文](README_zh.md) · [Quick start](#quick-start) · [Architecture](#architecture) · [Documentation](#documentation)

Embed an agent in a C program or try `mu`, the Linux terminal coding assistant built with this library.
Your application chooses the model, supplies the tools and decides which actions may run.

![The mu offline demo creates hello.txt after approval and reads back Hello from mu!](docs/assets/workbench.png)

*The offline demo uses a scripted model and real file tools. You can reproduce this session without an API key.*

## Why μ?

- **Bounded execution.** Limit steps, actions per decision and the bytes used by tool names and arguments. The kernel uses caller-provided storage and has no third-party dependencies.
- **Explicit permissions.** The host checks each proposed tool call against your authorization policy. You can offer file search and reading without allowing writes or commands.
- **Test offline.** A deterministic model and a live provider use the same host loop. In both cases, the model sees the tool result before it decides what to do next.

## Quick start

### Run the C example

From the repository root, use a C99 compiler and CMake 3.16 or newer. The default build runs offline.

```sh
cmake -S . -B build
cmake --build build -j4
(cd build && ctest --output-on-failure)
./build/mu-minimal
```

The [example](examples/minimal.c) runs the same instruction twice. It looks up a number and adds one, so the answer changes with the tool result.

```text
fixture=7 answer=8
fixture=9 answer=10
```

### Try the terminal demo on Linux

The workbench lets you review changes, interrupt a task and queue follow-ups. It requires a UTF-8 terminal and POSIX threads. Tests also require Python 3.

```sh
cmake -S . -B build-demo -DMU_BUILD_TUI=ON
cmake --build build-demo -j4
workspace=$(mktemp -d)
./build-demo/mu --demo -C "$workspace"
```

1. Enter `write hello.txt Hello from mu!`. Review the proposed write and type the exact confirmation shown on screen.
2. Enter `read hello.txt` to see the contents. The file stays in `$workspace`.
3. Type `/quit` to exit.

### Connect a model

For Codex, install the development files for libcurl and OpenSSL. In the same shell, build the Codex adapter and reopen the demo workspace.

```sh
cmake -S . -B build-codex -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON
cmake --build build-codex -j4
./build-codex/mu -C "$workspace"
```

Use `/model` to choose a model, `/login` to sign in and `/permissions` to review access. Then try asking *What does hello.txt say?*

> Submitting a task can send your prompt, the workspace's root `AGENTS.md` and tool results to the provider and may incur charges.
> Each write or command requires approval. Commands run with your OS permissions. Use a trusted workspace.

## Architecture

```mermaid
flowchart LR
    app["Your application or mu"] --> host["Host"]
    host <--> kernel["mukernel"]
    host <--> model["Model adapter"]
    host <--> tools["Tool adapter"]
    style host fill:#123549,stroke:#58bdd5,color:#ffffff
    style kernel fill:#144337,stroke:#5fcba1,color:#ffffff
```

The [kernel](include/mu.h) tracks requests, matches results and enforces step limits. It performs no I/O, starts no threads and allocates no heap memory.
The [host](include/mu_host.h) drives the loop, checks authorization and records observations.
[Adapters](include/mu_adapter.h) handle provider protocols and tool execution.

To embed μ, start with [`mu_host_run` in the example](examples/minimal.c) and replace the two test adapters with your own.

## Model providers

| Adapters | Verification in this repository |
| --- | --- |
| Codex, DeepSeek | Offline tests and live file reading and code repair tasks |
| Anthropic, Kimi, GLM, Doubao, Gemini | Offline protocol and tool tests |

Choose which adapters to compile, then select a provider at runtime. See the [provider matrix](docs/providers.md#6-linux-支持矩阵) for tested configurations.

## Documentation

The detailed guides are in Chinese. The [public C headers](include/) document the API in English.

- [Build options, embedding and tests](docs/build.md) · [Design](docs/design.md)
- [Terminal workbench](docs/workbench.md) · [CLI and provider setup](docs/cli.md) · [Tools and permissions](docs/tools.md)
- [Memory and task handoff](docs/memory-usage.md) · [Benchmarks](benchmarks/README.md) · [Implementation history](docs/implementation-plan.md)

## License

[MIT](LICENSE). The bundled [yyjson](third_party/yyjson/LICENSE) retains its own MIT notice.
