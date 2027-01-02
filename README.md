# mu-harness (μ)

**A minimal agent harness in C99.**

English · [简体中文](README_zh.md) · [Why μ?](#why-μ) · [Architecture](#architecture) · [Quick start](#quick-start) · [Documentation](#documentation)

Embed an agent in a C program or try `mu`, the terminal coding assistant built with this library for Linux and experimental macOS use.
Your application chooses the model, supplies the tools and decides which actions may run.

![The mu offline demo creates hello.txt after approval and reads back Hello from mu!](docs/assets/workbench.png)

*The offline demo uses a scripted model and real file tools. You can reproduce this session without an API key.*

## Why μ?

**A small kernel. Explicit control. Replaceable components.**

- **Microkernel architecture.** Change model providers, tools or context policies without changing how the [kernel](include/mu.h) matches requests to results or handles cancellation.
- **Embeddable C99.** The kernel uses storage you supply. It has no third-party dependencies, allocates no heap memory, starts no threads and performs no I/O.
- **Explicit budgets.** Set limits on steps, actions and argument size. The host reserves space for each tool result before execution.
- **Application-defined permissions.** The [host](include/mu_host.h) validates tool calls and applies your policy. Allow search and reading while denying edits and commands.
- **One execution loop.** Test tool feedback offline with a deterministic model. Switch to a live provider using the same host and [adapter interfaces](include/mu_adapter.h).

With write permission, `apply_edits` checks up to eight replacements against one original file. A conflict leaves the file unchanged. With execution permission, the model can propose a `bash` script with `pipefail`. Review each script for access outside the workspace. For the last two scripts with truncated output, `read_job` can retrieve a page by byte offset or literal match. Each page requires separate approval. See the [tool contracts](docs/tools.md) and [offline comparisons](docs/coding-tools.md).

## Architecture

**Design the environment, not the workflow. Provide primitives, not prescriptions.** The host sets permissions and budgets. The agent combines the available capabilities and uses the results to decide what to do next. See the [architecture principles and five design properties](docs/design.md#2-architectural-principles).

```mermaid
flowchart TB
    app["Your app or mu"] -->|Task and policy| host["Host"]
    host <-->|Events and requests| kernel["mukernel"]
    host <-->|Context and decisions| model["Model adapter"]
    host <-->|Actions and results| actions["Action adapter"]
    actions <-->|Operations and evidence| env["Environment"]
    app -->|Scope and verification| env
    style host fill:#123549,stroke:#58bdd5,color:#ffffff
    style kernel fill:#144337,stroke:#5fcba1,color:#ffffff
```

The [C example](examples/minimal.c) takes three steps. The model requests a lookup, the host runs the approved tool, and the model answers using the result.

To embed μ, pass your own adapters, storage and authorization policy to [`mu_host_run`](include/mu_host.h). To read a workspace, conditionally replace a file or run a program without an agent, [build the standalone environment](docs/build.md#接口与调用方式) and use [its C interface](env/env.h).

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

### Try the terminal demo on Linux or macOS

The workbench lets you review changes, interrupt a task and queue follow-ups. Build with POSIX threads and libpng 1.6 development files (`libpng-dev` on Debian and Ubuntu). Use a UTF-8 terminal. Tests also require Python 3.

Use `/image screenshot.png` to attach a workspace PNG on Linux or macOS. On a Linux desktop with xclip or wl-clipboard, or in a direct kitty session on either platform, `Ctrl-V` and `/image` read a PNG from the clipboard. Review the attachment, add a question and press Enter. The offline demo reports the byte count. Model requests resend the image until you start a new session. See [PNG input](docs/workbench.md#给问题附一张-png).

```sh
cmake -S . -B build-demo -DMU_BUILD_TUI=ON
cmake --build build-demo -j4
workspace=$(mktemp -d)
./build-demo/mu --demo -C "$workspace"
```

1. Enter `write hello.txt Hello from mu!`. Review the proposed write and type the exact confirmation shown on screen.
2. Enter `read hello.txt` to see the contents. The file stays in `$workspace`.
3. Enter `/diff hello.txt` to review the change. Type `/quit` to exit.

### Run and verify a task

Use `/plan GOAL` to investigate with read-only tools. Review the proposal, use `/plan accept` to select it, then `/plan start` to begin. Each write or command still needs approval. Use `/check ACTUAL REFERENCE` for an exact file comparison and `/checks` to see which results still apply.

Try the [offline walkthrough](docs/task-usage.md#离线走完一次任务) to plan a change, run two child tasks and resume after a restart. The [task guide](docs/task-usage.md) covers interactive processes, directory rules, Skills, a local stdio MCP server, child tasks and Git worktrees. Child tasks run serially by default when enabled. `--parallel 2` allows two at once under the same request limit. Worktrees share Git metadata and offer no sandbox.

Use [restricted repository tasks](docs/restricted.md) with `mu run --runtime restricted` or `mu tui --runtime restricted` on a provisioned Linux guest or a macOS host with the offline Linux image. Review the verified patch and approve export separately.

One-shot tasks default to Decision. DeepSeek Flash supports [opt-in Native context](docs/native-chat.md) with `--memory native`. For development in a disposable copy, see [isolated execution and independent verification](docs/isolated.md).

For a small, single-file task on macOS, `mu run --isolated-output NAME` restricts the script to a private stage and one writable file. Optional `--deliver-new` requires a separate review and checks the published bytes. This [experimental mode](docs/cli.md#受限单文件任务) blocks network access and forking but has no memory cap.

### Continue a saved session

Add `-DMU_BUILD_STORE=ON` to the TUI build above and rebuild with SQLite 3.37+ with JSON support and zlib 1.2.9+ development files (`libsqlite3-dev zlib1g-dev` on Debian and Ubuntu). Saving starts off. In an empty workbench, run `/sessions enable` to review the private directory, plaintext contents and retention limits. Use `/sessions on` to opt in for this workspace. New collections compress large follow-ups when that saves space. All saved content remains unencrypted.

Reopen with `mu -c` for the latest preview or `mu --resume` for the picker. For the offline demo, use `./build-demo/mu --demo -C "$workspace" -c`. Only `/resume send TASK` sends the selected history with a new instruction. The remaining task allowance carries over. Use `/resume add N` before sending to request more. Past tools are never replayed. See [session management](docs/session-management.md) for selection, deletion and interrupted actions.

### Check the CLI version

`mu --version` prints the build origin. Source builds stay offline for updates and keep your original CMake options and install prefix. Managed releases will check GitHub after the workbench opens. Set `MU_NO_UPDATE_CHECK=1` to disable the automatic check. Use `mu update --check` to check manually or `mu update` to review and confirm installation. The [release channel](docs/update-design.md) is pending its first signed release.

### Connect a model

For Codex, install the development files for libcurl and OpenSSL. In the same shell, build the Codex adapter and reopen the demo workspace.

```sh
cmake -S . -B build-codex -DMU_BUILD_TUI=ON -DMU_BUILD_CODEX=ON
cmake --build build-codex -j4
./build-codex/mu -C "$workspace"
```

Use `/model` to choose a model, `/login` to sign in and `/permissions` to review access. Then try asking *What does hello.txt say?*

> Submitting a task can send your prompt, applicable `AGENTS.md` files, enabled skill information and tool results to the provider and may incur charges.
> Each write or command requires approval. Commands run with your OS permissions. Use a trusted workspace.

## Model providers

| Adapters | Verification in this repository |
| --- | --- |
| Codex, DeepSeek | Offline tests and live file reading and code repair tasks |
| Anthropic, Kimi, GLM, Doubao, Gemini | Offline protocol and tool tests |

Choose which adapters to compile, then select a provider at runtime. See the [provider matrix](docs/providers.md#6-linux-支持矩阵) for tested configurations.

## Documentation

The architecture and [public C headers](include/) are in English. Most module guides are in Chinese.

- [Build options, embedding and tests](docs/build.md) · [Design](docs/design.md)
- [Terminal workbench](docs/workbench.md) · [CLI and provider setup](docs/cli.md) · [Tools and permissions](docs/tools.md)
- [Memory and task handoff](docs/memory-usage.md) · [Benchmarks](benchmarks/README.md) · [Implementation history](docs/implementation-plan.md)
- [Research progress](docs/research-progress.md) · [Paired trial records](benchmarks/decision/evidence/128/README.md)

## License

[MIT](LICENSE). The bundled [yyjson](third_party/yyjson/LICENSE) retains its own MIT notice.
