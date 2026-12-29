# R71 官方客户端接线

本目录提供官方 Pi 1.12.0 和 Codex CLI 0.180.0 在一次性 x86_64 Linux 客机内的实验入口。两端分别从仓库的 npm 锁表验包，核对 SHA-256、SHA-512 和文件集合。只安装所选客户端，保留其原始二进制。合成控制从不使用账户，不能证明实际服务身份、真实试次成绩或 R71 验收通过。

## 复现

在开发机上只运行无特权测试。测试以生产会话解析代码处理合成报文，对命令执行、编辑和远端响应使用测试替身。

```sh
python3 -IBS -m unittest discover -s benchmarks/r67_r71 -p test_native.py -v
```

在获准的 GitHub 托管 Linux 非 root runner 上使用 KVM。输入目录包含已锁定的 inputs/vmlinuz-virt、Debian 包和 runtime 下的 APK。缓存目录包含 clients/packages*.json 对应的 x86_64 npm 包。入口没有下载逻辑。需要当前仓库的 app/runtime、tests/guest 和 benchmarks 公共代码。镜像的具体源码由 native_runner.sources 和 native_image.assets 给出。构建器还使用 clients/preflight.py、tests/guest/launch.py、init、worker.py、amd64 下的 matrix.py、boot.py、repository_setup.py、系统锁表和 runner 的 patchelf。任何一项不匹配都停止。

```sh
python3 -IBS benchmarks/r67_r71/native_runner.py pi "$CLIENT_INPUTS" "$NPM_CACHE"
python3 -IBS benchmarks/r67_r71/native_runner.py codex "$CLIENT_INPUTS" "$NPM_CACHE"
```

每个客户端使用自己的客机。第一轮从检查的非零退出中提取新生成的随机值，交给官方客户端持久修改，再从同版复测输出确认结果，单独批准导出并重建。第二轮显式拒绝命令，检查下一个真实请求里的拒绝观察和未变副本。独立限额探针只允许一次模型交换，再次请求由本地 HTTP 端拒绝。每次调用使用新的独占目录、用户配置、CLI、HTTP 服务和会话。仅完整退出、无遗留进程且三份受限字段记录都齐备，才输出 R71 SYNTHETIC。失败只发固定阶段、源码行号或错误类型。

## 正式接线约束

受信客机入口是 `/src/benchmarks/r67_r71/native_trial.py`。构建时在 `trial_console.SOURCES` 和运行时文件中加入该入口，其他客户端代码使用 `native_image.install` 装入 `/r71`。运行时包括 `check_execution, check_collect, check_channel, check_delivery, check_launch, supervisor, client` 七个 Python 模块。单题文件 `/trial` 属于 root，权限 0600，采用 μ 相同的公开材料包。入口复用 `trial_guest.unpack`、独立任务副本、串口、增量快照和单独交付，清理后才返回私有回执。漂移、断线或清理不明都停止。判题器、隐藏规则和参考解只进另一台客机。

回执保留 `launch, exit, trace, observations, changes, delivery`。原生轨迹的 schema 是 `mu-native-1`，仅含客户端原有模型、投票和动作回执。不能用它声称采集到了 R68 Store 记录。观察记录是已经过会话核对、实际进入下一次请求的原生文本。变更按一次原生写操作记录，基于相同的初始树独立复算。判题复用 `trial_runner.grade` 的 `changes` 和 `delivery`。其中 `launch.version.executor_sha256` 是由源文件清单摘要和适配器摘要构成的有序二元组的规范 JSON 摘要。调用方还须核对整个镜像、该次运行和最终清理。

- 在现有 matrix.base_image(..., install=True) 后用 native_image.install(tail, cache, client) 加入包和适配器。入口使用 /suite 内容 r71 加换行和受信 /job，Python 隔离模式，模块搜索仅加 /r71 和 /src/app/runtime。由受信调用方冻结内核、公共运行时、镜像及版本中的 executor_sha256。启动回调还要核对本地测量的 release、source_sha256、binary_sha256、adapter_sha256、config_sha256 以及 Pi 的 node_sha256。
- 用独立授权开封的任务字节和 trial_console.open_peer 返回的会话构造 native_console.Console(client, task, session.exchange, session.authorize, max_tokens=N, requests=R)。client 取 pi 或 codex。Pi 走 Chat，Codex 走 Responses。协议转换后才交给 Mac 上的独立审核和本轮计量，回复须为已核销的 (200, bytes)。每次原生回调与已结算回复逐项核对名称、调用 ID 和参数。authorize(item, digest) 的 digest 是当时副本摘要，item 带 request、model、action、tool 和 args。只有明确布尔批准和本地能力检查同时通过才运行。apply_patch 的 args 为单个 input 字段，其他工具保留原生对象。
- 用 native_guest.run(client, work, task, console, deadline, admit=admit, timeout_ms=120000) 执行一次。work 必须是 /src 之外、root 独占 0700 目录下的新副本，入口会变更副本所有者。deadline 是绝对 monotonic 秒。admit(launch) 在首个模型请求前核对客户端版本、任务、初态及限额，结合试次标识、受信执行器摘要等字段通过 session.admit 送往 Mac，只有 True 允许继续。返回值包含 launch、models、votes、actions 的字段表和紧凑数组、计数、终态及冻结摘要。调用方持有初态，核对授权、计量、原始操作、同版目标复测和关闭状态后，单独通过 check_delivery.export 与 session.export 交付，再在新的独立副本用原判题器验收。入口不会代交。异常时停止并先核对未决效果。

## 等条件边界

Pi 使用官方扩展中的 read、edit、write 和 bash 工具工厂。Codex 保留标准 workspace-write sandbox 和 PreToolUse、PostToolUse，所有命令只在共同的 check_execution.isolated 中运行。受信控制器的临时挂载命名空间把 /src 映射到任务副本，默认只读。Codex 的命令入口只消费与获准脚本、客户端进程和执行结果逐一匹配的观察，不解释脚本。检查进入保留真实 Bash 的独立命名空间，以 /workspace 为只读当前目录。每次新建 /scratch 和 /tmp，合并输出上限 65536 字节。Pi 文件操作通过独占目录描述符降权后执行。Codex 只有单项补丁获准且无待决命令时才允许写入，回调后封回只读，核对新增和更新路径。两者均无持久 Git 命令途径。

必须披露各端消息和工具差异。两端原生工具只收相对字面路径，不支持隐藏路径、删除或改名。Pi 保留本身的行读取和编辑语义。Codex 必须真实提供原生 custom apply_patch，停留在后台、被单独截断、回调不完整或格式无法核对的命令都不能继续。前台检查统一收集 stdout 再接 stderr，客户端各自呈现。每次最多 8 个工具提议、70 次交换、3 小时，具体冻结值可更小。真实客户端工具集、内核 fanotify、命名空间切换、原生退出和真实模型兼容性均以客机实测为准。任何缺项记 WAITING，禁止借用旧报告、替代客户端、改成可写 shell 或转到宿主执行。

## 已观察到的能力缺口

首次托管 Linux 合成联调中，Pi 1.12.0 在原始任务以外的合成副本完成修复、拒绝与请求限额三项。Codex CLI 0.180.0 的首轮修复提前终止。第二次受限诊断记录了 `R71 STEP _upstream`、`R71 ERROR NoPatch 0` 和 `GUEST_EXIT=1`。原始 DeepSeek 配置在首个 Responses 请求中未提供原生 custom apply_patch，拒绝发生在模型交换之前。这个结果仅描述该版本和该配置。任何新配置须重新核对来源、能力、合成控制和真实身份。合成控制不能折算为盲测失败或通过。

### Codex 模型目录

0.180.0 的[默认模型元数据](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/models-manager/src/model_info.rs#L90-L155)对未收录的模型省略补丁类型。[工具注册](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/tools/spec_plan.rs#L1713-L1716)因此跳过补丁处理器，旧的 [apply_patch_freeform 开关](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/features/src/lib.rs#L1759-L1764)也已移除。R71 使用[官方 model_catalog_json 配置](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/config.schema.json#L9635-L9642)，仅为 `deepseek-flash` 登记 `apply_patch_tool_type = "freeform"`，其余能力按该版本默认元数据保留。模型身份仍由账本和实际上游确认。

装包时在已验原文件中核对 [Codex 内置默认指令](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/models-manager/prompt.md) 的 20903 个字节和 SHA-256，再生成只读 `/r71/catalog.json`。目录摘要纳入 `adapter_sha256`，设置文件摘要纳入 `config_sha256`。指令缺失、摘要不同或真实请求仍无原生工具均停止。没有新增联网下载、修改官方二进制、虚构工具或向模型追加业务指令。

官方[补丁处理器](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/tools/handlers/apply_patch.rs#L411-L522)还会解析某些命令内的补丁。这类请求在模型侧仍以 `exec_command` 提议，回调可能变为 `apply_patch`。R71 保持原始提议与审批工具一致，不把命令授权转成写入授权。合成测试与正式入口都要求专用原生补丁工具及完整回调。

### 启动命令时的只读挂载

第三次合成运行在新目录配置下完成首个模型交换和审批。随后 `codex_session._complete` 收到后置回调，却没有观察到对应前台命令的认证读取或退出码，立即终止。第四次同条件诊断记录了 `R71 SHELL bwrap` 和 `R71 SHELL readonly`。该版本的[默认保护规则](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/protocol/src/permissions.rs#L997-L1001)涉及四个顶层路径，[沙箱启动代码](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/linux-sandbox/src/linux_run_main.rs#L1229-L1284)会尝试准备缺失的挂载点。原任务副本必须保持只读，不能授予命令写权限。

获准命令等待认证读取期间，监督者在独占临时目录中重建同一版内容，逐项比对，再为缺失的 `.agents`、`.aws`、`.codex`、`.git` 建空挂载目录。已有目录保留，冲突即停。先在私有目录封为只读，再把挂载移动到客户端 `/src`。同批并发命令可共享该只读视图，每次仍按单项授权和命令原文独立核销。最后一次匹配读取撤回视图，未决期间禁止开始补丁或下一次模型交换。真实检查始终使用原始精确快照，挂载点不进入检查、工作树、模型反馈或交付。该步骤最多增加一个临时副本，耗时计入试次。

第五次托管合成控制中，Codex 0.180.0 的修复、拒绝和限额三项均通过。模型交换、执行、拒绝计数依次为 `[4,3,0]`、`[2,0,1]`、`[1,1,0]`。首项从退出 9 到同版复测退出 0，单独交付及独立重建成功。后两项均未改变最终版本，限额项阻断了第二次交换，客机已清理。该次 `adapter_sha256` 为 `5d1424f598af37200b9f482084fed5d24d444119a7749ff27b3b1912755deb84`，`log_sha256` 为 `7c4eebef27c86fd9750ae2700d6e85d187ffed0b52d0332791d0faa74c68f51c`。并发等待和封装中断的回收目前只有离线测试证据。
