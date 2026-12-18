# 长任务实验

把三个问题分开计量。μ 能否把任务执行到交付，模型能否利用早期证据，独立判题能否确认产物满足要求。以下结果使用 2026-12-18 的本地工作树，对照为 `9dc96f3`。

## 规模依据

[Harness Leaderboard 方法](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/README.md)和[任务清单](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/hlb/data/benchmarks.json)固定为 v0.1.18 快照。从[逐次结果](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results)提取 Claude Code、Codex、Pi 在 DeepSeek-V4.1-Flash / high 下的计分记录。每个框架每题 3 次，只计 pass 和 fail。排除缺失调用数的记录后计算分位数，P90 取升序的第 ⌈0.9 × N⌉ 项。

| 题集 | 计分 | 有调用数 | 调用中位数 / P90 | 有调用数的成功试次 | 成功且超过 20 次 | 成功且超过 256 次 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Terminal-Bench 2.1 | 783 | 777 | 20 / 59 | 588 | 249 | 0 |
| DeepSWE v1.1 | 972 | 972 | 114.5 / 184 | 620 | 620 | 20 |

这组数据支持在 20 次的历史配对之外，增加 200 次以上的单独压力测试。榜单记录的调用数与 μ 的派发次数口径不同。不能据此估算把某一框架限制在 20 次时的通过率。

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

## Harbor 判题与自主任务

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

创建 `bench/long-tasks-01` 分支时触发一次配对。包括回归、三道 Terminal-Bench 对照、两组三道 DeepSWE，每个模型试次独占一台运行器并重新校验对照。单题无自动重试，正式题目最多三台并行。后续向此分支推送不会重复推理。无模型服务密钥、计费 API 或对外提交成绩的步骤。

公开仓库[标准运行器](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)标称 4 vCPU、16 GB 内存、14 GB SSD，[单作业最长六小时](https://docs.github.com/en/actions/reference/limits)。[DeepSWE 样例](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/httpx-streaming-json-iteration/task.toml)要求 20480 MiB 存储。拉取镜像后按 Docker 所用文件系统实测剩余空间，达不到任务要求即报环境失败。保持原任务配置和判题约束。对照失败、模型桥接异常和实际得分为零分开记录。工作流成功表示评测有效，是否解题以 `trials.jsonl` 中的 `rewards.reward` 为准。
