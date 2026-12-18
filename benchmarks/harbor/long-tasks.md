# 长任务实验

2026-12-18，以 `9dc96f3` 为对照，分别检查长任务执行能力、模型对早期证据的使用、独立判题结果。前半部分记录本地实验，后半部分是 [GitHub Actions](#github-actions) 复核和[真实 DeepSeek 试跑](#deepseek-flash-试跑)。

**目前结论。** 原本在第 35 到 47 次请求后停下的 200 文件任务，现有 6 个确定性正例全部交付。真实模型仍未证明解题率提升。DeepSeek 在 HTTPX 的第 75 轮因工具参数无效停止，未启动另外两题。无密钥 Qwen 的两组提示均为 0/3。

## 规模依据

[Harness Leaderboard 方法](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/README.md)和[任务清单](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/hlb/data/benchmarks.json)固定为 v0.1.18 快照。从[逐次结果](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results)提取 Claude Code、Codex、Pi 在 DeepSeek-V4.1-Flash / high 下的计分记录。每个框架每题 3 次，只计 pass 和 fail。排除缺失调用数的记录后计算分位数，P90 取升序的第 ⌈0.9 × N⌉ 项。

| 题集 | 计分 | 有调用数 | 调用中位数 / P90 | 有调用数的成功试次 | 成功且超过 20 次 | 成功且超过 256 次 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Terminal-Bench 2.1 | 783 | 777 | 20 / 59 | 588 | 249 | 0 |
| DeepSWE v1.1 | 972 | 972 | 114.5 / 184 | 620 | 620 | 20 |

这组数据支持在 20 次的历史配对之外，增加 200 次以上的单独压力测试。榜单记录的调用数与 μ 的派发次数口径不同。不能据此估算把某一框架限制在 20 次时的通过率。

再按清单中的 DeepSWE `smoke` 题名过滤上述六份数据。下表每个框架每题三次，调用统计合并同题的九次试验。三列分别对应 Claude Code 2.1.300、Codex 0.162.1、Pi 1.2.0。

| 题目 | Claude Code | Codex | Pi | 调用最少 / 中位数 / 最多 |
| --- | ---: | ---: | ---: | ---: |
| HTTPX | 2/3 | 1/3 | 3/3 | 52 / 87 / 115 |
| Tengo | 3/3 | 2/3 | 1/3 | 98 / 140 / 244 |
| Eicrud | 1/3 | 1/3 | 1/3 | 103 / 128 / 169 |

这 27 行的后端为 DeepInfra，只有 Pi 的 HTTPX 三次使用 Novita。官方 API 别名、快照、环境、单题次数和预算均可能影响结论。此表用于标定任务长度，不将本仓库的单次试跑插入榜单。

```sh
python3 -B benchmarks/harbor/call_budget.py build-stats --fetch
python3 -B benchmarks/harbor/call_budget.py build-stats
```

首条命令只下载缺少的清单和 6 份公开 CSV。两条命令都校验 SHA-256、模型、档位、题目和试次的唯一性。上游文件更新后会拒绝混用快照。

## 单任务 CLI

文件名由序号散列生成。首文件总为 4096 字节，此后每个文件只给出下一个路径和自己的 CODE。下一次读取由当前请求中的实际结果决定。读完首文件即从目录删除它。到达 END 后，必须凭最新视图中的修订号和记录号回查第一次观察，再交付首尾两个 CODE。第 200 次读取后检查所有键、历史记录号、适用性和窗口位置。

```sh
cmake -S . -B build-decision -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_STORE=ON
cmake --build build-decision --parallel 4
ctest --test-dir build-decision -R '^decision_long_' --no-tests=error --output-on-failure
python3 -B benchmarks/decision/long_tasks.py build-decision/decision_peer
python3 -B benchmarks/decision/long_tasks.py build-decision/decision_peer --store
```

`decision_peer run` 调用实际 `mu_run_command`，使用本地 Codex 编解码器与模拟传输。首轮比较仅为旧版补同一测试入口。两端均指定 403 步、202 次请求，无辅助模型。下表记录已发出的主模型请求数。

| 历史 | 后续文件 | 旧版停止位置 | 当前版 |
| --- | ---: | --- | --- |
| 内存 | 64 或 4096 字节 | 40，Host 记录容量不足 | 202，答案正确 |
| SQLite | 64 字节 | 47，必需视图超过 8 KiB | 202，答案正确 |
| SQLite | 4096 字节 | 35，冷历史载荷超过 128 KiB | 202，答案正确 |

每种存储 3 个正例，覆盖短内容和两种不同的首文件长内容。6 个正例全部按要求通过。两个负例各少给一次请求，均在第 201 次完成回查后以 `budget` 结束，无最终答案。SQLite 正例归档 597 条记录，负例 594 条。8 文件对照前后均通过。

[单任务容量](../../docs/memory-usage.md#单任务容量)将记录空间、冷历史、必需索引和可选内容分开。用同一生成器再给 600 个文件，两个后端均在 64 字节组派发 373 次、4096 字节组派发 558 次后报 `resource`。短内容可能直接进入紧凑值，长内容只占引用，文件越短未必能走越多步。极限随路径、输出和任务变化，不能把单组观测当作保证。

### 让点名的配置行留在视图中

另加一组 `named`。用户只点名 `CONFIG_VALUE`，首文件中仅一行匹配，其他文件均为 4096 字节。指定 201 次请求，刚好允许读取 200 次和回答一次。答案由实际摘录和最后一次观察生成。若摘录缺失，选择器只能发起回查。

先单独增加历史和索引容量，允许包含可选内容的视图最多 8 KiB。8 文件时有摘录，200 文件时索引本身已大于 8 KiB，摘录消失。两种存储各交换两次首文件内容，4 次全部在回查后耗尽额度。改为按转义后摘录字段实际新增的字节计量，仍限制整组摘录最多 8 KiB、整份视图最多 64 KiB。相同 4 次全部在第 201 次交付。每次累计请求从 5,745,064 增至 5,751,352 字节。未命中标识符时继续按原规则显式回查，不能拼出或猜测缺失的值。

## 容器内修复

只在一次性环境中构建与运行。需本地 Docker、带 `cmp` 和 `head` 的镜像、C99 工具链、CMake 和静态 OpenSSL 开发库。

```sh
bash benchmarks/harbor/build-worker.sh
python3 -B benchmarks/harbor/check_long.py build/mu-worker
```

使用新容器和 `--network=none`，按次复制程序与文件，不挂宿主目录。外部程序只根据收到的 Chat 请求选择动作，模拟模型响应。`--long` 使用 Decision、两组原文、搜索和回查，256 次派发、768 步，允许平均每次模型调用另做两次动作。对 `deepseek-ai/DeepSeek-V4.1-Flash` 声明 high 和 16384 个输出 token。测试不访问该模型。旧 `--search` 和日常 CLI 的授权与派发规则不变。

| 输入 | 观察到的行为 | 派发 / 步数 |
| --- | --- | ---: |
| 原限额，200 个文件 | 达到请求上限，文件保持原状 | 20 / 41 |
| 独立长任务，两组各 200 个文件 | `cmp` 非零，回查、编辑、再校验，在容器外比对结果 | 各 205 / 409 |
| 改用 200 次 `run_process` 运行 `head` | 由独立命令事件定位首条观察，回查并完成同样的修复和验证 | 205 / 409 |
| 独立长任务，252 个文件 | 文件已修正且复核成功，最终派发被拒，任务未完成 | 256 / 513 |

两种配置有多处差异。这里检查的是执行路径和停止原因。不能把两行当成某一项改动对模型解题率的贡献。

## 相邻请求的公共前缀

在容量相同的两次构建间，只把变化的 `source_revision` 和 `first_record` 移到证据之后。每对相邻请求从首字节起比较，累加完全相同的字节数，分母为全部请求字节数，首个请求贡献零。

| 输入 | 前后总字节均为 | 调整前 | 调整后 |
| --- | ---: | ---: | ---: |
| Codex，200 个文件，64 字节组 | 5,576,120 | 9.14% | 91.06% |
| Codex，200 个文件，4096 字节组 | 5,789,203 | 8.80% | 64.04% |
| Chat，200 个文件，left 组 | 6,443,432 | 6.16% | 57.27% |

逐条解析 Codex 请求和其中的嵌套 JSON，核对了 8 文件的 40 个位置及 200 文件的 808 个位置。字段值和每次长度均相同。

再用 Qwen3-4B 的模板与分词器测量前两组的 202 次输入。4096 字节组的公共前缀从 150,341 / 1,212,041 提高至 1,101,805 / 1,212,439 token（12.40% → 90.88%）。64 字节组从 150,341 / 1,680,729 提高至 1,589,855 / 1,681,127 token。两组总输入都增加了 398 token。分词结果取决于模型和模板，未测服务端缓存命中率、端到端延迟或费用。

## 本地模型

选用[固定权重和解码设置](../decision/reader.py)的 Qwen3-4B-Q4_K_M，llama-cpp-python 0.3.16，Jinja2 3.1.6，CPU 四线程，上下文 32768 token，种子 31，温度 0，不启用思考模式。模型文件需由操作者提供，脚本先核对摘要。

```sh
python3 -B benchmarks/decision/long_tasks.py build-decision/decision_peer --tokenizer "$MU_LOCAL_GGUF"
python3 -B benchmarks/decision/long_tasks.py build-decision/decision_peer --model "$MU_LOCAL_GGUF"
```

首条命令只计量脚本的请求。第二条命令让模型接管 200 次读取之后的决策，每次最多生成 192 token。回查题给两次生成，要求找回已删除文件的历史观察，点名题给一次生成，核实摘录是否确实在输入里。两种题都要求答案完全匹配且协议正常结束，分别记录 `recovered` 或 `selected`、`answer` 和 `expected`。结果按 JSON 行报告，答错不触发重试。

| 内存路径，最后一至两次由模型接管 | 观察到的行为 | 严格通过 |
| --- | --- | ---: |
| 回查，交换首文件 | 两次均取了倒数第二个文件的值，未回查 | 0/2 |
| 点名，扩大索引后、摘录按整份视图计量 | 两次输入相同，均猜成相同的近期值 | 0/2 |
| 点名，摘录按增量计量 | 两次都包含正确的首尾值，一次添加解释，一次输出 JSON | 0/2 |

另试了三种把历史引用放到任务文本附近的格式，每种交换两次首文件。6 次均发起了正确回查，随后又要求回查或打开已删除文件，0 次交付。此探索改变了模型看到的排布，未纳入正式序列化。后续评估应同时检查能否取回证据、收到证据后能否完成交付，保留精确答案判据。

## 本地 Harbor 判题与自主任务

从上述清单取两个题集各自的全部三道 `smoke` 题，固定 [Terminal-Bench 2.1](https://github.com/harbor-framework/terminal-bench-2-1/tree/d49e28f1e4ddd13d289e85a5f312a66750951932/tasks) 和 [DeepSWE v1.1](https://github.com/datacurve-ai/deep-swe/tree/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks)。本轮使用一次性 Linux 虚拟机、Docker 29.1.3、Compose 2.40.3、Python 3.12 和 Harbor 0.24.0。每次从同一任务镜像启动新容器，核对镜像配置摘要和任务校验和。每个参与者每题一次，自动重试为零。DeepSWE 保持执行与判题断网、独立判题容器及原始资源限制。判题采集的是已提交的更改，工作区里只改文件还不够。

| 题目 | 空操作 / 参考解 | μ + Qwen3-4B 首轮 | 新增用例通过 | 原有用例通过 |
| --- | ---: | --- | ---: | ---: |
| configure-git-webserver | 0 / 1 | 未跑 | — | — |
| portfolio-optimization | 0 / 1 | 未跑 | — | — |
| rstan-to-pystan | 0 / 1 | 未跑 | — | — |
| httpx-streaming-json-iteration | 0 / 1 | 只输出计划，0 分 | 0/108 | 1404/1404 |
| tengo-destructuring-bindings | 0 / 1 | 单次生成达到 1024 token，0 分 | 0/91 | 132/132 |
| eicrud-keyset-pagination-cursor | 0 / 1 | 工具调用格式无效，0 分 | 0/14 | 168/168 |

以上三次自主任务从第一轮起都由模型选择动作，无脚本代做。使用同一份 `--long` 程序（SHA-256 `42a77b3c368b222a30f078cf79985ad69c31adc3ffd65184efc45ea1c4a8ee0e`，早于最后的摘录计量调整）。`MuLocal` 用原系统提示。`MuInspect` 仅在系统提示末尾要求先检查仓库、实施、验证和交付。两者都使用上述固定模型和 32768 token 上下文，每轮最多生成 1024 token。不能把这些试次同榜单的 DeepSeek 成绩作横向排名。

在 HTTPX 上，`MuInspect` 从 1 次模型调用、0 个动作变为 5 次调用、4 次 `search_text`，四次结果均为 `partial`。随后结束，无编辑、无验证，仍为 0 分。后续应先查清搜索为何只给出部分结果，以及模型为什么没有继续读取具体文件。以有可判题的提交、新增用例通过且原有用例无回退作为改进依据。

**无效试次单列。** portfolio 首次参考解因下载依赖时 TLS 失败得 0。eicrud 首次空操作和参考解的原有用例都只通过 161/168，MongoDB 遇到文件描述符上限。将一次性 Docker 守护进程的 `nofile` 从 1024 调为 65536 后两者均为 168/168，参考解新增用例 14/14。另一次 Tengo 环境未能提供断网约束，启动被拒。上述结果不计入有效对照。首次 `MuInspect` 的三个试次均在首个工具调用后因模板无法处理空文本而中断，无判题结果。现将只有工具调用的 Chat 消息的 `null` 文本映射为空串，参数和工具结果不变。已用模板回归测试和上述 HTTPX 复测验证。另两题没有修复后的本地分数。

## GitHub Actions

[Harbor 工作流](../../.github/workflows/harbor-smoke.yml)使用一次性 `ubuntu-24.04`，仅授予仓库读取权限。无需在开发机启动 Docker 或模型。保留原有反馈测试的 Harbor 0.28.0，正式题目按[榜单依赖](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/pyproject.toml)使用 0.24.0。手动派发时选择包含本次改动的分支和一个 `suite`。

| suite | 执行内容 |
| --- | --- |
| `regression` | 原反馈集成、内存和 SQLite 长任务、断网容器修复及预算负例，无模型推理 |
| `controls` | 六道题分别校验空操作和参考解 |
| `mu-local` | 三道 DeepSWE 各在通过两项对照后运行一次原提示 |
| `mu-inspect` | 同样的任务和对照，每题一次检查仓库提示 |
| `continuity` | 三道 DeepSWE，一题一台运行器。两项对照通过后分别在新容器中用相同提示测试 Decision 和 Checkpoint |
| `execution` | 同样的题目和对照，固定 Checkpoint 和工具。只改变无人值守任务的执行说明 |
| `resume` | 在 6 轮和 75 轮真实工具交互后交给 Qwen，自主编辑和验证，各自一台运行器 |

创建 `bench/long-tasks-01` 分支时触发一次配对。包括回归、三道 Terminal-Bench 对照、两组三道 DeepSWE，每个模型试次独占一台运行器并重新校验对照。单题无自动重试，正式题目最多三台并行。无模型服务密钥、计费 API 或对外提交成绩的步骤。

`continuity` 固定 `MuInspect` 的任务提示、Qwen 权重、模板、工具、上下文与推理额度。`--long` 每次超过两组就重建，`--checkpoint` 超过八组才重建，两者保留最近两组原文。以独立判题的 reward 为主，另记交付差异、工具状态和拒绝类别。无效响应停止，不提取并执行残缺调用。首轮无密钥配对绑定 `83fa393` 后的单次推送。

`execution` 的两组都使用可跨行的建议读取范围，`mu-execute` 在说明中强调纯文本会结束执行，以及定位后如何编辑、验证和交付。`repeated` 统计任务内同工具名、同参数的重复提议，忽略 JSON 对象键顺序，保留数组次序。它可能包括必要的复查，不用于跳过调用。单次成功的 `read_file` 记录实际字节数与是否还有后文。工具调用中的 JSON 语法错误单独计为 `json_syntax`。只公开计数和分类，不公开命令、路径、回复或参数摘要。

公开仓库[标准运行器](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)标称 4 vCPU、16 GB 内存、14 GB SSD，[单作业最长六小时](https://docs.github.com/en/actions/reference/limits)。[DeepSWE 样例](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/httpx-streaming-json-iteration/task.toml)要求 20480 MiB 存储。拉取镜像后按 Docker 所用文件系统实测剩余空间，达不到任务要求即报环境失败。保持原任务配置和判题约束。对照失败、模型桥接异常和实际得分为零分开记录。工作流成功表示评测有效，是否解题以 `trials.jsonl` 中的 `rewards.reward` 为准。

### 云端验收

[Linux 六种配置](https://github.com/husleng24/mu-harness/actions/runs/50231211722)合计 485 次执行，零失败、零跳过。GCC Debug、Release、ASan/UBSan 和 Clang Debug 各 91 项，关闭 Store 为 67 项，关闭 TUI 为 54 项。同名用例跨配置重复执行。

[首次云端运行](https://github.com/husleng24/mu-harness/actions/runs/50229421070)的 CLI 长任务均通过，容器修复未通过。[增加诊断](https://github.com/husleng24/mu-harness/actions/runs/50229796292)后，发现第 609 条记录中的 `edit_file` 返回 `target_type_or_permissions`。改由工作进程的有效用户在容器内创建待修复文件，保留原有的目标文件权限检查。[修复后](https://github.com/husleng24/mu-harness/actions/runs/50230078104)和[再次复核](https://github.com/husleng24/mu-harness/actions/runs/50230943348)均通过。后一次的 12 条 CLI 输出与 5 条容器输出分别同本地记录逐字段相等。

### 云端 Qwen 配对

[首次云端运行](https://github.com/husleng24/mu-harness/actions/runs/50229421070)的九个正式题目作业全部完成。三个 Terminal-Bench 作业与六个 DeepSWE 作业各自先跑空操作和参考解，18 条对照均为预期的 0、1。容器修复失败属于另一个作业，已在上文列出。下表只计云端每个配置的一次采样，每次都从零开始。

| 题目 | 原提示的调用 / 工具提议 | 检查仓库提示的调用 / 工具提议 | 新增通过（两组各自） | 原有通过（两组各自） |
| --- | ---: | ---: | ---: | ---: |
| HTTPX | 1 / 0 | 5 / 4 | 0/108 | 1404/1404 |
| Tengo | 4 / 3 | 6 / 5 | 0/91 | 132/132 |
| Eicrud | 1 / 0 | 18 / 17 | 0/14 | 168/168 |

原提示的 HTTPX 正常结束，其余五次均因工具响应格式无效停止，六次都有独立评分。追加提示的调用数更高，新增测试通过数相同。HTTPX 的四次搜索各跳过 10 个文件，首个缺口均为 `file_limit`，命中数分别为 0、0、8、0。Tengo 两组都完整扫描过 139 个文件，零匹配。Eicrud 的一次搜索报告 `entry_limit`，此后提出一次文件读取、连续 14 次历史回查。工具名无法说明回查是否命中。所有六次都没提出专用写入、编辑或进程调用。

### DeepSeek Flash 试跑

[无密钥分支](../../.github/workflows/deep-swe.yml)仅做预检。[首次预检](https://github.com/husleng24/mu-harness/actions/runs/50230943383)在 HTTPX 对照通过后、第一次模型派发前失败。Harbor 0.24.0 在智能体运行阶段才应用任务的网络约束。安装阶段检查容器隔离与挂载，进入运行阶段再检查断网策略，确认后才打开模型通道并启动工作进程。[三题复核](https://github.com/husleng24/mu-harness/actions/runs/50231717769)通过。每题包含空操作、参考解及两次模拟响应，模拟响应要求中间实际执行 `pwd`，最后独立判题为 0。

[一次性分支](https://github.com/husleng24/mu-harness/blob/dd9956aeded7417c4054588e2c248612bac5cc4b/.github/workflows/deep-swe.yml)只接受指定仓库、操作者、分支首次创建的第一次运行。按 HTTPX、Tengo、Eicrud 串行，每题最多一次。每台运行器重新校验任务摘要、测试总数和三个对照。只有正式步骤中的父进程接收密钥，Harbor 子进程与任务容器不继承。产物只记录白名单计数、类别和试次内组号。无对话、原生推理、工具参数或密钥。试验没有向榜单提交成绩。

[实际运行](https://github.com/husleng24/mu-harness/actions/runs/50232388788)使用 `deepseek-flash` 和 [high](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)，当天[官方说明](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)将别名映射到 V4.1-Flash-1214。每题 256 个 HTTP 请求、768 步，每请求最多输出 16384 token，不自动重试。每次按完整计量和高峰价累计估算，达到 10 元就不发下一笔，最后一笔可能跨过阈值。三题总上限 768 次。

| 题目 | 实际 HTTP / 步数 | 已执行动作 | 新增通过 | 原有通过 | 判题及计入方式 |
| --- | ---: | ---: | ---: | ---: | --- |
| HTTPX | 75 / 296 | 220 | 0/108 | 1404/1404 | 0 分，工具参数解析中断，`valid=false` |
| Tengo | 0 / 0 | 0 | — | — | 上游作业失败，跳过 |
| Eicrud | 0 / 0 | 0 | — | — | 上游作业失败，跳过 |

HTTPX 的 75 个请求均返回 200，响应均带完整计量。前 74 轮的 221 个提议进入 Host，1 个未通过校验，220 个获得授权并执行。第 75 轮提出 `run_process`、`read_file`、`read_file`，Chat 适配器以 `arguments` 拒绝整批，三项都没有执行。原流程将此类终止视为无效试次，串行任务随之停止。保留这笔费用和判题结果，没有重新启动。可比较试次为零，不能给出三题通过率。

| 请求区间 | 提议 | 其中重复 | 已执行 | 输入 token | 缓存命中 | 输出 token | 时段估算 / 元 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1–25 | 67 | 5 | 66 | 228528 | 91520 | 7785 | 0.16997840 |
| 26–50 | 75 | 26 | 75 | 361856 | 153344 | 9528 | 0.24969088 |
| 51–74 | 79 | 32 | 79 | 547110 | 198784 | 9117 | 0.38876968 |
| 75 | 3 | 1 | 0 | 27270 | 2560 | 378 | 0.02627320 |
| 合计 | 224 | 64 | 220 | 1164764 | 446208 | 26808 | 0.83471216 |

请求始于北京时间 13:32:11 至 13:34:34。命中、未命中、输出三类 token 按每百万 0.02、1、4 元计，未命中 718556。按高峰费率复算为 1.66942432 元，实际结算以服务商账单为准。143.385 秒是 HTTP 等待合计，144.556 秒是智能体阶段，191.25 秒是本次 Harbor 试次，三者不能相加。

前 74 轮有 105 个读取提议，46 个重复。107 个进程提议中有 16 个重复，7 个文本搜索中有 1 个重复，还有两次路径搜索。进程输出有 56 次截断。进程以目录与有序参数相等判断重复，其余以函数对象相等判断。相同提议可能是在必要地复测。未提出 `edit_file`、`write_file` 或 `read_evidence`，进程命令的实际用途无法从组号推断。

### 工具参数中断的无密钥复现

原试次没有记录哪一项不合法，也不能推断具体语法。将原有的首个参数问题分类和下标诊断扩展到 `mu-long`，只给能识别的提议添加固定标签。最终协议判定仍由 Chat 适配器作出。不会补写参数、部分执行或自动追加请求。[三题无密钥回归](https://github.com/husleng24/mu-harness/actions/runs/50233940882)重新检查了所有对照、工具回传和用量校验。

[成对的容器用例](https://github.com/husleng24/mu-harness/actions/runs/50233940992)用同样长的合成历史测试末批。前 74 轮均成功执行 221 项。合法对照多执行 3 项并正常结束，共 76 轮、300 步。将末项替换为带非法转义的 JSON 后，在第 75 轮第 296 步停止，第 3 项记为 `escape`，其余两项也未执行。这里验证的是一条明确的失败路径，不能还原原试次的具体错误。

### 混合工具的公共前缀

同一范围多次读取时，`states` 的首项也可能改写。窗口向前移动时，已经确定的独立事件在 `events` 中只会被追加。[对照实验](https://github.com/husleng24/mu-harness/actions/runs/50234630990)复用了 HTTPX 前 74 轮的[工具名和试次内组号](httpx-shape.jsonl)。每行代表一轮，每项为工具名与组号。实际路径、命令、输出和最后一批无效提议均未保留。以这些组号生成无害命令、查询和合成文件中的读取偏移。各组都实际执行 221 个动作，第 75 轮正常结束。

- 不同范围组给每次读取不同偏移，重复范围组给相同提议相同偏移，其余工具按相同顺序执行。
- 读取为主组只沿用批次大小。每五轮执行一条命令，其余动作读取不同偏移，检验新事件是否打断稳定的文件状态。
- 解析同一请求，交换两个数组字段的位置，保留数组中元素顺序。逐次断言解析值和长度相等。分子为相邻请求相同的开头字节数之和，分母为全部 75 次紧凑 JSON 编码总字节数。

| 组合 | 总字节 | 先写状态 | 先写事件 | 变化 |
| --- | ---: | ---: | ---: | ---: |
| 不同范围 | 3431116 | 1191197（34.72%） | 1508015（43.95%） | +9.23 个百分点 |
| 重复范围 | 3243473 | 955627（29.46%） | 1490396（45.95%） | +16.49 个百分点 |
| 读取为主 | 3674271 | 1267709（34.50%） | 1210348（32.94%） | −1.56 个百分点 |

[实际 C 实现复核](https://github.com/husleng24/mu-harness/actions/runs/50235030583)采用事件在前的固定次序。理由是混合任务中即使第一个文件状态变化，仍能保留已有独立事件的前缀。新增的事件可能打断后面未变的文件状态，这一取舍在读取为主的对照中可见。原 12 条 CLI 和 5 条容器记录除 `shared_prefix_bytes` 外逐字段相同。[变更后的 Linux 矩阵](https://github.com/husleng24/mu-harness/actions/runs/50235030572)再次通过 485 项，零跳过。上述变化发生在付费试跑之后，尚未测量改动后的服务端命中率、时延、费用或解题率。

在全新的一次性 Linux 运行器上，用以下命令复查末批拒绝和混合工具实验。无需模型或密钥。

```sh
bash benchmarks/harbor/build-worker.sh
docker pull ubuntu:24.04
python3 -B benchmarks/live/check_worker.py long
```

将 `83fa393` 的独立 worker 路径作为 `long` 的第二个参数，还会在同一段源代码上对比跨行读取和历史检索结果。两个程序都按建议的 `path,offset,length` 去重，完整性由同一个超大文件造成的缺口检验。

长度对照同时统计 `native`（有原生工具后缀的请求数）和 `raw`（各次输入中原始工具组数之和，包含视图内最近的组）。`--long` 每次保留两组，`--checkpoint=3,1` 在一、二、三组之间循环。75 次输入恰好都包含 147 组原始记录。`--checkpoint=2,1` 进一步减少原始组数。`--checkpoint=4,2` 和 `--checkpoint`（8、2）用于测量保留更多历史的代价。数字依次为触发上限与重建后保留组数。以上简写仅用于隔离评测程序。

### 工作区与提交差异

三题的官方收集步骤比较任务基准与 `HEAD`，见 [HTTPX](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/httpx-streaming-json-iteration/task.toml)、[Tengo](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/tengo-destructuring-bindings/task.toml) 和 [Eicrud](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/eicrud-keyset-pagination-cursor/task.toml)。工作进程退出后，[只读检查](delivery.sh)在同一容器中比较两棵提交树，并用 Git 状态检测待提交变化，包括已暂存和未忽略的新文件。它不做提交、不刷新索引，也不导出路径、提交号或补丁。仅用来定位交付阶段，最终得分由独立判题器确定。

| `delivery` | 基准与 HEAD 有文件差异 | 工作区有待提交变化 |
| --- | --- | --- |
| `clean` | 否 | 否 |
| `pending` | 否 | 是 |
| `committed` | 是 | 否 |
| `both` | 是 | 是 |
| `unknown` | 无法判定 | 无法判定 |

空提交没有改变文件。工作区状态包含环境自身可能产生的文件，不代表模型确实写入。探测失败不会被记为干净，原有的评分和停止原因仍单独记录。此前试跑缺少这一项，不推断历史提交状态。

[无密钥验收](https://github.com/husleng24/mu-harness/actions/runs/50236248337)在临时 Git 仓库中分别验证空提交、未跟踪文件、已暂存、已提交、提交后另有修改和无效基准。每次有效探测前后比较 HEAD 和索引原始字节。参数及交付相关的 91 项脚本测试通过。[断网容器复核](https://github.com/husleng24/mu-harness/actions/runs/50236248291)的 12 条 CLI、5 条容器记录、两种末批结果和三组前缀对照与上次复核相同。

### 固定历史后的模型接手

[接手实验](resume.py) 在断网新容器中执行指定的前半段。先用 `cat` 读取一次性发布号，删除来源，读取状态文件，最后读待修改的配置。确认每步都成功、原文件已删除。此后最多四次 Qwen 生成，模型自行决定回查、编辑、验证和结束。与自主完成整道题分开计量。

每种长度各两组发布号，先按下列顺序运行，再倒序轮换。对照为 `83fa393` 编译的 Decision，只保留命令标志。其余三组共用当前程序、任务、提示、工具、模型和额度，分别选用短报告的 Decision、4/2 和 8/2 Checkpoint。判断历史上下文的作用时只比较后三组。

每次均检查初始文件与目标不同，结束时由外部程序逐字节比较配置。单列文件正确、最后一个动作确为指定的 `grep -Fx` 且成功、正常结束三项，同时满足才计完整交付。等价检查不计入该条精确命令指标，普通文本声称通过也不计。四次生成后若仍需继续，按接手实验额度停止。日志不含原始提议、文件正文或回复。

### 下一轮如何判断改进

1. 优先区分重复探索、改了未提交、提交后验证未通过。若有待提交变化且没有交付差异，单独测试交付提示。若两者皆无，先查模型能否从已经取得的证据推进到实施。
2. 在相同请求上限与权限下，单独验证能否利用最近的读取和回查结果继续编辑，保留必要的复测。按首个可判题提交、通过的新增测试和原有测试回退衡量，辅以重复提议和输出截断。不要根据重复提议直接跳过工具执行。
3. 观察具体参数错误类型后再评估工具说明。保留整批校验，既不猜测修复参数，也不隐式重试。真实模型复测需要独立的次数与费用授权，旧试次保留原判定。
