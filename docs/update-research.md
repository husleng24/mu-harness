# mu-harness 升级调研

2026-12-14，mu 基线 `db2cbc0`。对照 Codex CLI `rust-v0.177.3` 和 Pi coding agent `v1.10.0` 的官方文档与源码。Codex [下一补丁版的差异](https://github.com/openai/codex/compare/rust-v0.177.3...rust-v0.177.4)未涉及下文引用的升级文件。本文记录静态调研，未安装、运行或升级这两个产品。

**建议让工作台在本次会话内提示，把安装交给用户显式执行的 `mu update`。** Codex 展示了如何避免每次启动都查网络，Pi 展示了如何让首次启动的用户也看到结果。两者都需要识别安装来源，才能决定谁有权改动当前安装。具体提案见[版本提示与命令行升级](update-design.md)。

## Codex CLI

**启动时先看本地记录。** [版本检查](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/updates.rs#L27-L58)受 [`check_for_update_on_startup`](https://developers.openai.com/codex/config-reference/) 控制，也会跳过[版本号为 0.0.0 的源码构建](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/update_versions.rs#L17-L20)。[`version.json`](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/updates_cache.rs#L9-L42) 保存在 Codex 主目录，记录最新版本、上次检查时间和用户忽略的版本。缓存缺失、不可读或距上次检查超过 20 小时才触发后台刷新。本次调用仍返回已有记录，首次无缓存时本次启动弹窗看不到新结果。

**各渠道可安装的版本可能不同。** [版本来源](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/updates.rs#L84-L131)按安装方式选择。Homebrew 查 cask，独立安装查 GitHub 最新发行版，npm 等渠道还要[确认 npm 的 latest 标签与发行版一致且分发元数据齐备](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/npm_registry.rs#L25-L70)。例如 GitHub 已发布而包仓库尚未同步时，本轮不会把该版本写成可升级版本。

**提示和执行分开。** [启动入口](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/lib.rs#L1279-L1298)在带非空初始提示词时跳过弹窗。能确定升级动作时，[选择器](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/update_prompt.rs#L53-L105)允许立即升级、此次跳过或[忽略这一版](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/updates.rs#L150-L166)。选择升级后先恢复终端，再由 CLI 执行。[`codex update`](https://developers.openai.com/codex/cli/reference/#codex-update) 直接选择[原安装渠道的动作](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/tui/src/update_action.rs#L29-L69)，例如调用包管理器或重新运行独立安装器。[命令实现](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/cli/src/main.rs#L783-L893)在调试构建或来源未知时报告错误。它以子进程退出状态判断命令结果并提示重启，没有将缓存中的版本号作为锁定的安装目标。

## Pi coding agent

**后台检查可在本次会话内返回。** [交互入口](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/modes/interactive/interactive-mode.ts#L1326-L1343)分别发起自身和扩展包检查。[自身版本查询](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/utils/version-check.ts#L51-L108)访问 `pi.dev/api/latest-version`，请求带含当前版本的 [User-Agent](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/utils/pi-user-agent.ts)。这一调用路径未见跨启动的版本缓存或检查间隔。查到新版后[在当前界面显示新版本、`pi update` 和变更记录链接](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/modes/interactive/interactive-mode.ts#L4971-L4999)，异常时不弹升级提示。

**关闭自动查询仍可手动更新。** [`PI_SKIP_VERSION_CHECK`](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/utils/version-check.ts#L97-L108) 仅拦截这一自动检查入口。显式命令[重新查询并确定具体版本](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/package-manager-cli.ts#L730-L757)，查不到就报错。[`PI_OFFLINE`](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/utils/version-check.ts#L51-L58) 在二者共用的查询处生效。

**注意命令随版本变化。** [0.79.7 的变更记录](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/CHANGELOG.md#L2285-L2303)明确无参数 `pi update` 改为只更新自身，[0.79.10](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/CHANGELOG.md#L2218-L2223)明确安装查询所得的具体版本。[现行命令说明](https://docs.pi.dev/latest/cli#update-pi-or-packages)将 `--extensions` 或指定包、`--models` 和 `--all` 分别用于扩展、模型目录和自身加扩展。

**安装方式决定切换方式。** Pi [优先使用用户显式配置的升级命令](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/package-manager-cli.ts#L1242-L1300)。全局包管理器路径会[检查安装归属及可写性](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/config.ts#L302-L381)，不符合时给出人工处理指引。托管安装则[核对当前包所在目录及安装标记](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/package-manager-cli.ts#L60-L95)，[加锁、暂存并校验候选版本](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/package-manager-cli.ts#L222-L275)，通过后才[用重命名切换 `current-version` 并保留上一个运行版本](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/package-manager-cli.ts#L135-L185)。这里的 `--version` 是能启动并报告预期版本的证据，不能单独证明下载物来源可信。

## 对 mu 的取舍

- **首次和重复启动分别验收。** 借鉴 Pi 的当次提示与 Codex 的缓存。无缓存时不等网络才显示输入框，结果到达也不打断输入或审批。自动检查可以关闭，显式检查失败应明确报告。用[现有入口 PTY](../tests/tui_entry.py)覆盖冷启动、再次启动、离线、非 TTY 和 demo。
- **先确定谁维护当前安装。** mu [按构建选项装配并安装 `bin/mu`](../CMakeLists.txt)，[安装测试](../tests/install.cmake)还会移动安装前缀。路径可写或文件名相同均不足以推断可替换。建议仅对能识别来源、平台和构建内容的安装开放直接升级，保留源码、自定义构建及外部包管理器的原有工作流。
- **升级命令独立于任务。** 在[应用入口](../app/main.c)处理，保持[内核边界](design.md#4-mukernel-职责)。手动执行时重新核对目标并固定版本。现阶段没有引入任意升级脚本、多个包管理器或扩展升级的需求。验收要能区分发现新版、候选可用、安装已切换和新进程已运行。
