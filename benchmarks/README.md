# 云端验收与 Harness 评测

[HTTPX 自主定位](harbor/localization.md)在相同的公开测试下交换生效配置。点名与未点名两组各交付 2/2，均用 17 次请求。去掉检查入口后的七组控制、长反馈和脚本参数测试仅使用确定性输入。另见[三仓合成交付](harbor/autonomous.md)。

[六题后的分项验证](harbor/execution.md)分别核对多行脚本的参数与输出、三个真实仓库中的合成改动与提交、会话资源停止的实测字节数。含无密钥复核入口和负对照。这些结果不计入下方的自主解题分数。

**原题对照。** [Terminal-Bench 2.1 与 DeepSWE v1.1 六题](harbor/paired.md#六题正式结果)使用 DeepSeek Flash/high，各题分别运行 Decision 与 Checkpoint 8/2。两组都只通过投资组合。12 个位置中 7 个无效，只有一题的两次结果都有效。保留原默认配置。[逐次表](live/long-trials.csv)包含全部 573 笔请求的汇总，费用包含失败开销。运行 `bash benchmarks/live/verify.sh` 可离线核对所有已归档的 CSV。

[评测选型与公开参照](../docs/agent-benchmark-research.md)解释这六题的用途。[长任务实验](harbor/long-tasks.md)按公开调用分布选取压力测试规模，记录 200 文件回查、容器内修复、云端 Qwen 配对和[此前的 DeepSeek Flash 试跑](harbor/long-tasks.md#deepseek-flash-试跑)。该次试跑止于 HTTPX 参数错误，与此次六题配对分开核算。

问题是：在相同的任务、模型和预算下，哪些 Harness 设计能提高独立验收成功率或降低达成目标的成本？第 1～3 节不调用真实模型；第 4 节才测自主解题。

[前五轮单变量实验](live/experiments.md)共 330 次独立评分，评测保留 `run_process`、每流 2 KiB、原提示、20 请求和 Keep。Adaptive 输入减少 53%，每成功成本为 Keep 的 2.10 倍。后续[独立对照](live/experiments.md#10-三轮独立对照的共同条件)已完成 210 个试次，保留单次输出上限 16,384 token、每流开头 2 KiB 和显式检索开关。[四组同批复测](live/experiments.md#15-四组同批复测)中，旧 μ、当前 μ、加指导的 μ 和 Pi 分别通过 21、20、21、20 次，每组 30 次。候选每成功费用降低 13.1%，三道重点题仍通过 2/9，保留当前默认值。

[写入路径三组真实对照](live/experiments.md#17-写入路径三组真实对照)中，当前 μ、参数说明版和拒绝反馈版分别通过 22、24 和 21 次，每组 30 次。参数说明版达到独立复验门槛。三道重点题从 4/9 降至 3/9，生产默认值保持不变。

[文件工具四组筛选](live/experiments.md#19-文件工具四组真实结果)中，当前 μ、读取路径、读取范围、文件组合分别通过 19、20、21、21 次，每组 30 次。组合版按题 2 胜 7 平 1 负，每成功费用下降 14.1%，进入独立复验名单。剔除日期范围汇总题后，组合版和对照均通过 19/27。

[十道新题的五组复验](live/experiments.md#22-五组独立复验结果)中，当前 μ 通过 14/30，Pi 16/30，官方 Codex CLI 11/30，写入路径版 11/30，文件组合版 10/30。均使用 DeepSeek Flash/max。两项候选没能复现旧题收益，保留原默认值。[逐次评分](live/parity.csv)与[优化过程](../docs/optimization-log.md)可独立复核。

[压缩器单题对照](live/experiments.md#23-压缩器单题对照)只在 `run_process.argv` 增加直接验证结果的提示。提示版通过 3/3，当前 μ 通过 1/3，合计 63 次请求，估算模型费 0.6749 元。这次对照仅作定向诊断。随后[正式工具](../docs/tools.md#run_process)采用了这条说明，未改变进程行为。

历史配对使用当时的工具声明。在一次性副本里运行 `bash benchmarks/live/build-pair.sh compressor` 会重建原对照 `build/mu-worker` 与提示版 `build/mu-check`，并用 Docker 做离线回放。单独运行 `bash benchmarks/harbor/build-worker.sh` 生成的是当前默认版。仅核对历史成绩请使用上面的 `verify.sh`。

[COBOL 单题对照](live/experiments.md#24-cobol-单题额度提示)中，原版和额度提示版各通过 **1/3**。[六次试验](live/reminder.csv)共发出 108/120 次请求，估算模型费 0.9798 元。提示版唯一通过的试次在第 17 次请求结束，另外两次收到提示后都未通过。按预定规则停止该候选，生产版本不加额度提示。

在源码根目录运行 `bash benchmarks/live/build-pair.sh reminder` 可复现[剩余额度提示的离线对照](../docs/optimization-plan.md#本轮改动与验收)。两组都保留当前工具说明。脚本在临时副本构建，输出 `build/mu-worker` 和 `build/mu-reminder`。需要 Docker 和 `ubuntu:24.04` 镜像，缺少镜像时会拉取。测试容器断网，通过标准输入输出交换模拟响应，退出后独立比对文件内容。该命令不调度真实模型试次。

运行 `bash benchmarks/live/verify.sh` 可从[脱敏记录](live/evidence/)离线重建成绩表和中断清单。

所有工作流都在 GitHub 托管的临时 Linux VM 上执行。任务及 Docker 镜像只在运行器上拉取，不上传 Harbor Hub。私有仓库会消耗 Actions 额度。前三个工作流不需要 Secret，随 `bench/cloud` 上对应路径的 push 运行；进入默认分支后可手动触发。付费实验单独触发。Actions 证据保留 14 天。用 `gh run view RUN_ID` 查看状态或在对应页面查看日志和 Artifacts，不需要在本机安装 Harbor。

[Decision 记忆对照](decision/README.md)单独记录新策略的成对决策、出处、实际工具、完整请求体和公开基准。可以本地运行，无需启动线上工作流。

## 1. 生产代码回归与配对测量

[完整离线构建](../docs/build.md#双平台升级构建)后，运行 `python3 -B benchmarks/task.py build-full/mu` 可复测任务分派与重启。脚本使用工作台的 `--demo`、七次总额度和两个子任务。每轮各用一个新工作区，交换两份文件内容及串行、并行次序。检查子任务是否取到各自的内容、余额、保存的检查及外部修改后的状态。每行记录一次执行。`peak_kib` 取 Linux 工作台进程检查完成时的 `VmHWM`，其他系统为 `null`。`store_bytes` 是第一次退出后会话目录中文件的逻辑长度总和，不含中途回滚日志峰值。`user_bytes` 和 `observation_bytes` 分别是父任务的公开用户封套和已发布委派结果的 UTF-8 字节数。确认数只统计派发批准，另有一次显式开启保存。结果不代表真实模型的速度、费用或能力。

[Linux 工作流](../.github/workflows/linux.yml) · [本轮运行](https://github.com/husleng24/mu-harness/actions/runs/48990567137) · [验收与失败记录](../docs/implementation-plan.md#36-host任务存储与原生投影重构linux-离线验收)

当前工作流在对照 checkout 中先应用[初始化兼容补丁](memory-control.patch)，仅将评测器的工具描述符改为指名初始化，兼容新增的 `hidden_count` 字段。随后仍逐字节比较评测源码，任何其他差异都会中止。两版生产实现和评测预期均不由补丁修改。

候选 `e42abf8` 的生产代码与 `27c4ad7` 一致。Ubuntu 22.04、GCC 11.4 Release，同一 VM 用 `6ba1253` 对照，先检查两版 `tests/test_memory_eval.c` 逐字节一致。每题的 9 条库存观察含乱序和更正，4 道可回答题同时核对答案及绝对来源，另 1 道应拒答。不是 LLM 判断。每题调度上限 12，压缩触发值 4、保留 1 组。

| 策略 | 可答命中 | 应拒答命中 | 主＋辅调度 | 工具 | 主视图峰值槽数 | 易失 p50 / p95（µs） | SQLite p50 / p95（ms） |
|---|---:|---:|---:|---:|---:|---:|---:|
| Keep | 4/4 | 1/1 | 10＋0 | 9 | 28 | 3.2 / 24.6 | 78.7 / 85.0 |
| Window | 1/4 | 1/1 | 10＋0 | 9 | 13 | 3.6 / 18.9 | 78.2 / 87.6 |
| Summary | 4/4 | 1/1 | 10＋2 | 9 | 13 | 19.5 / 99.9 | 88.0 / 99.5 |
| Adaptive | 4/4 | 1/1 | 10＋0 | 9 | 13 | 12.9 / 83.7 | 76.4 / 84.9 |

- 质量、调用量、视图峰值对两版、两种存储都相同。耗时列为候选。Window 的 3 次漏答是预期的证据损失，不能因 CTest 绿色而计作正确。Adaptive 此处保留了进度原文，记录槽数不含进度／摘要字节，不能据此推断 token 节省。Summary 多用两次辅助调度，未比 Keep 多答对题。
- `benchmarks/memory.py` 按轮次正反排列组合，并平衡两版的先后顺序。每格 20 个进程，各执行同样 5 题，共 2 版 × 4 策略 × 2 存储 × 100 = 1,600 条；只有 **5 道不同题**。耗时按每格第 50、95 个顺序统计量，包含建库、提交及关闭，不含启动进程和重开。共享 VM 的单次结果不能证明重构有普遍性能收益。
- [Release 原始证据](https://github.com/husleng24/mu-harness/actions/runs/48990567137/artifacts/16623546681)：`results/samples.jsonl`、两版 `summary.md`、`ctest.xml`、环境及日志。剔除版本标签、会话／重开时延和进程峰值 RSS 后，逐轮逐题对照字段一致。

## 2. Terminal-Bench 2.0 评分器校验

[工作流与固定题单](../.github/workflows/harbor.yml) · [运行记录](https://github.com/husleng24/mu-harness/actions/runs/48990832833) · [上游任务快照](https://github.com/harbor-framework/terminal-bench-2/tree/2fd12b88aafdd04a52c298e3940bcb189f9766d6)

`0746bd9` 使用 Harbor 0.28.0、Ubuntu 24.04 和 Docker，按编程与数据各选 5 题。每题分别给空操作 `nop` 和官方参考解 `oracle` 新容器，禁用试次重试。逐题核对两次任务校验和、异常及 verifier 奖励；[编程](https://github.com/husleng24/mu-harness/actions/runs/48990832833/artifacts/16623024047)和[数据](https://github.com/husleng24/mu-harness/actions/runs/48990832833/artifacts/16623489477)的 `controls.jsonl` 共 20 条，空操作 **0/10**、参考解 **10/10**、异常 **0**。只说明此环境能区分这两种对照，不能排除所有评分缺陷。题单是有意选取的子集，不是官方全榜。参考解与测试不可进入参评 Agent 的上下文。

## 3. 客户端接线校验

[工作流](../.github/workflows/harbor-smoke.yml) · [独立题目及外部校验](harbor/tasks/feedback) · [mu 首次运行](https://github.com/husleng24/mu-harness/actions/runs/48991560634)

`mu-worker` 是专用静态测试程序，不安装、不链接进 `mu`。它复用 Task、Host、Chat 投影与四工具，在一次性 Docker 容器内装配测试授权器。`--isolated-harbor` 和 `/.dockerenv` 只能防止误启动，不能证明隔离。不要挂载宿主数据、Docker socket 或凭证，不要将此授权器用于生产。控制端按 Harbor 0.28 的 Compose 项目标识定位唯一 main 容器，通过标准输入输出往返合成 Chat 消息。此接线只验证了 Docker，不声称适配 Daytona 或 Modal。

[三端联合校验](https://github.com/husleng24/mu-harness/actions/runs/48992036768)（`0c47306`）的四份 [trial 结果](https://github.com/husleng24/mu-harness/actions/runs/48992036768/artifacts/16624670213) 使用同一题校验和 `fb74194c04c06eaf…`，各自使用新容器。要求读取整数、加一、改原文件、生成报告并核对，结束后独立检查两个文件的全部字节。

| 客户端 | 合成响应轮数 | 工具观察 | verifier 奖励 |
|---|---:|---:|---:|
| 空操作 | — | — | 0 |
| mu | 4 | 4 | 1 |
| Pi 1.10.0 | 4 | 3 | 1 |
| 最小循环 | 4 | 3 | 1 |

mu 走读取、精确编辑、写入、进程四个工具，后两者走同一个仅含 Bash 的回环模拟服务，单条命令同时完成修改和复制。合成决策由上一次真实工具反馈决定，但步骤是预设的，**不是自主解题**。观察次数之差来自工具粒度，不能说明谁更高效。测试程序没有线上推理后备路径；不能将真实密钥配置到回环模拟服务。

## 4. 真实同模型实验

**在这 10 道题上，mu 没有表现出比 Pi 或最小循环更高的成功率或更低的成功成本。** 这是特定模型、工具和预算下的结果，不是 Terminal-Bench 全榜，也不是对 C 微内核本身的因果判断。

2026-12-12，`09759eb`，生产代码与 `27c4ad7` 相同。[首题 3 次](https://github.com/husleng24/mu-harness/actions/runs/48996013523)和[其余 87 次](https://github.com/husleng24/mu-harness/actions/runs/48997499044)均为首次运行；11 份工件与日志逐试次核对一致，题目校验和与第 2 节一致。11 台运行器的 mu-worker、Node 可执行文件与 Pi 安装锁文件各自 SHA-256 一致。共 90 次，无删题、重跑或 Harbor 异常。1,183 次 HTTP 请求全部返回 200，型号字段均为 `deepseek-flash`。这是服务别名，不保证将来仍指向相同权重。

[逐次结果 CSV](live/trials.csv) · 下表的成本均为模型用量折算，包含失败尝试。

| 装配 | 独立通过 | 三次全过的题 | 请求 | 模型提出的工具调用 | 输入 / 输出 token | 合计（元） | 每次成功（元） | 端到端 p50 / p95（秒） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Pi 1.10.0 | 26/30（86.7%） | 8/10 | 341 | 383 | 3,795,715 / 326,072 | 1.570 | 0.0604 | 94.88 / 174.13 |
| 最小循环 | 22/30（73.3%） | 7/10 | 397 | 412 | 4,748,285 / 449,852 | 2.095 | 0.0952 | 103.41 / 312.42 |
| mu | 18/30（60.0%） | 3/10 | 445 | 589 | 7,057,352 / 576,652 | 2.712 | 0.1507 | 91.10 / 345.58 |

合计输入 15,601,352 token（缓存命中 14,933,366）、输出 1,352,576 token。按实验当日 [DeepSeek 空闲时段价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)，每百万命中输入、未命中输入、输出分别 ¥0.02、¥1、¥4，估计 **¥6.377**；不是账号账单，不含 GitHub Actions。端到端时延包含环境、执行、评分及销毁，p50 取中位数，p95 取第 29 个顺序统计量。不能由此归因于编程语言或推断框架开销。

### 逐题证据

每格从左到右是第 1、2、3 次独立 verifier 分数，`1` 为通过。重复样本不是额外独立题目。

| Terminal-Bench 2.0 任务 | mu | Pi | 最小循环 |
|---|:---:|:---:|:---:|
| cancel-async-tasks | `101` | `111` | `111` |
| fix-git | `111` | `111` | `111` |
| large-scale-text-editing | `000` | `111` | `010` |
| polyglot-c-py | `001` | `101` | `000` |
| regex-log | `101` | `111` | `111` |
| constraints-scheduling | `111` | `111` | `111` |
| financial-document-processor | `000` | `000` | `000` |
| log-summary-date-ranges | `111` | `111` | `111` |
| multi-source-data-merger | `011` | `111` | `111` |
| sqlite-db-truncate | `011` | `111` | `111` |

### 这些结果支持什么判断？

- **经济性不足。** 按每题通过次数比较，mu 对 Pi 为 0 胜 4 平 6 负，对最小循环为 1 胜 4 平 5 负。mu 每成功一次的费用分别为两者的 2.50 倍和 1.58 倍。即便只看三端都三次全过的 `fix-git`、`constraints-scheduling` 和 `log-summary-date-ranges`，9 次成功中 mu 用了 112 次请求、提出 177 个工具调用；Pi 分别为 67 和 73，最小循环为 74 和 84。这个事后分组只用于定位差异。
- **不能用退出状态替代评分。** mu 正常结束 14 次，其中 `large-scale-text-editing` 第 3 次未通过。13 次耗尽请求，其中 5 次已通过、8 次未通过。另有 3 次模型失败，均未通过。Pi 正常结束 24 次全部通过，6 次预算停止中 2 次通过；最小循环正常结束 21 次中 20 次通过，9 次预算停止中 2 次通过。`financial-document-processor` 三端共 9 次全部用满预算且未通过，不能单独归咎于 mu。
- **区分已知和未知的错误。** mu 的 `cancel-async-tasks` 和 `regex-log` 第 2 次均在单次输出 16,384 token 处收到 `finish_reason=length`，不是耗尽 20 次请求。`sqlite-db-truncate` 第 1 次最后收到 `tool_calls`，累计 10 次提议、9 次观察，内核终态为模型失败；未保留原报文，无法判断具体被拒原因。不能将这三次一律解释为上下文容量不足。
- **优先检验工具反馈。** mu 提出 589 个调用，其中 507 个为 `run_process`，实际发布 588 个观察，82 个 `ERROR`、0 个 `DENIED`。非零退出（包括有意运行的失败测试）也计为错误。`multi-source-data-merger` 第 1 次有 13/26 个错误并耗尽请求，后两次均通过。Pi 未统一采集工具错误，不能用空值代表零。Pi 的观察数来自最后一次模型输入，不保证包含最后一批执行，不能代替实际动作数。
- **区分装配和单变量。** 本组没有隔离 Memory、提示词或微内核变量。后续[单变量对照](live/experiments.md)使用同期新样本，未用增加预算后的选择性补跑覆盖本组数据。

### 实验条件

[付费工作流](../.github/workflows/benchmark-live.yml) · [固定题单、调度与请求计量](live/runner.py) · [Harbor 装配](live/live_agent.py) · [Pi 与最小循环](live/client.mjs) · [统计](live/report.py)

- 对第 2 节的 10 道题逐一核对校验和。每道题 × 3 个客户端 × 3 个新容器 = 90 次。按题序和样本号轮换先后顺序，每个客户端在同一题各排第一、第二、第三一次。首题第一个样本的 3 次试跑计入总数，剩余 87 次不重复。只凭协议、计量、环境和评分是否正常决定能否继续，不以题目得分筛选或重跑。
- DeepSeek `deepseek-flash` / `reasoning_effort=max`，不覆盖采样参数，单次输出上限 16,384 token（含思考）。上游请求、响应分别至多 1 MiB；不放宽各客户端原有容量。每试次 20 次 HTTP 尝试、原题 Agent 限时 900 或 1,200 秒。无自动重跑；全程最多 1,800 次请求，在计划完成或余额用尽时停止。多个 VM 并行，认证、余额或服务错误会停止发生错误的分片，不能撤回在途请求。此次没有另设人民币固定封顶。
- 题面和通用执行说明相同。mu 用生产 Task、Keep、Chat 投影及读／写／编辑／进程四工具；Pi 1.10.0 用 `read,write,edit,bash`，禁用扩展和技能；最小循环只用 Bash。容器外都走相同的非流式 Chat 接口，Pi 在容器内把完整响应转换为 SSE。各自负责构造下一轮历史，不在计量端修复或补写历史。系统提示、工具和内部上限并非完全相同：例如 mu 每条命令 120 秒，每流保留前 2,048 字节；最小循环每条命令 30 秒，合并输出后最多保留前 16,384 个 JS 码元。这是装配对比，不是某个内核机制的因果消融。
- 独立 verifier 奖励是成功判据；每题三次全报，不择优。`budget` 表示因预算而停止，不是简单统计请求数等于 20 的试次；第 20 次也可能正常结束。10 题等权的单次通过率等于该端通过次数除以 30。单次成功成本包含失败尝试的消耗；无成功或缺用量时不填零。工具请求数不是执行成功数；重复项指同次任务内名称和参数串完全相同的调用，不能据此断言重复副作用。不同客户端没有统一的副作用审计能力。

### 运行与隔离边界

只有指定仓库所有者首次创建[工作流](../.github/workflows/benchmark-live.yml)中显式列出的运行分支时才触发付费阶段；各批分支及授权范围见[单变量实验](live/experiments.md)。**创建新运行分支可能再次付费**；普通推送、PR 及 UI 重跑不会触发新推理。当前版本在注入密钥前拒绝启动已存在最终 CSV 的实验。每轮必须另获授权，横向评测确认首题三端有效后才可启动后续分片。模型凭证只通过 `BENCH_MODEL_API_KEY` 注入计量步骤。

试跑前用合成响应验证 `pwd` 及工具反馈、思考字段回传和 verifier 负对照。正式计量由标准库父进程完成，只向 `https://api.deepseek.com/chat/completions` 发送模型消息及本地函数定义。Harbor 仅继承显式白名单环境，用宿主私有 Unix socket 与父进程通信。题目容器无宿主挂载，执行时断网，仅通过 `docker exec` 的标准流交换请求和响应。Agent 结束后强制重启容器，保留文件、清除存活进程，恢复评分安装依赖所需网络，再由 Harbor 投放上游测试。因断网和重启，本结果不适用于要求外网或常驻服务的任务。未修改上游镜像、题面文件或测试。Docker 隔离不等于对抗恶意镜像的独立安全边界。

`trials.jsonl` 只保留校验和、分数、停止原因、用量、时延、工具名和计数等，不导出消息、推理、工具参数、命令输出、原始错误体或密钥。将各分片工件解到单独目录，在空目录执行 `python3 /path/to/benchmarks/live/report.py */trials.jsonl`。缺样、重复、题目不符或服务返回的型号不一致时拒绝汇总。
