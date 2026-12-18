# 编程智能体评测与 μ 的优化方向

2026-12-18，仓库基线 `2d948c1`。依据公开模型报告的采用情况、评测方法和可复核程度选型。没有行业投票数据，以下优先级针对 μ。

## 哪些评测值得看

[OpenAI 的编码结果](https://openai.com/index/gpt-6-astra/)与 [Google DeepMind 的模型卡](https://deepmind.google/models/model-cards/gemini-3-8-flash/)都报告了 Terminal-Bench 和 DeepSWE。前者衡量在终端环境里完成任务的能力，后者专门检验跨文件、长流程的软件工程。建议用两项覆盖 μ 的主要用途。

| 用途 | 基准与证据 | 对 μ 的用法 |
| --- | --- | --- |
| 对外报告终端能力 | [Terminal-Bench 当前版本](https://www.tbench.ai/benchmarks)为 4.1，[此次更新](https://www.tbench.ai/news/terminal-bench-4-1)修订了判题器的正确性与抗干扰能力 | 报告模型与框架组合。按[官方运行要求](https://www.tbench.ai/run)记录硬件、时限和 GPU 任务覆盖，子集单列 |
| 评估长任务交付 | [DeepSWE v1.1](https://github.com/datacurve-ai/deep-swe)有 113 道原创仓库任务，包含新功能与回归验证 | 看最终补丁的独立判题结果。另记能否找到修改位置、正确写入、复测和按要求提交 |
| 检查仓库修复能力能否迁移 | [SWE-Bench Pro V2](https://labs.scale.com/blog/swe-bench-pro-v2)公开集覆盖 11 个仓库的 642 题，其中 Hard 为 51 题。部分前沿模型在全公开集已接近满分 | 用未参与调优的仓库复验。Hard 单独报告 |
| 判断代码是否值得合并 | [FrontierCode 2.0](https://cognition.com/blog/frontier-code-2.0)按维护者制定的标准考查正确性、设计和完整性，[主榜](https://cognition.com/frontiercode)有 132 题 | 将可合并性作为额外质量目标。没有同一评测器时，内部人工评审单列 |
| 保留历史可比性 | [SWE-bench Verified 默认视图](https://www.swebench.com/)在同一 mini-SWE-agent 下测模型。[OpenAI 的复核](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/)发现测试质量和数据污染问题 | 用于历史参照。其默认模型分数不能回答换用 μ 后的收益 |

**同模型比较优先看 [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/main/README.md)。** 这是托管在 Hugging Face 的独立项目。它用 Harbor 运行 Terminal-Bench 2.1 和 DeepSWE v1.1，公布每次尝试的结局和轨迹。对照时固定模型和推理档位，保留各框架的工具、指令与上下文策略。实际调用次数和费用会不同。看单项通过率和费用，避免将综合排名解释成解题率。

版本与环境会显著改变分数。[Terminal-Bench 2.1](https://www.tbench.ai/news/terminal-bench-2-1)修订了 2.0 的 89 题中的 28 题，Claude Code 配 Opus 4.6 的测量值相差 12.1 个百分点。[Anthropic 的资源实验](https://www.anthropic.com/research/infrastructure-noise)中，仅改变算力配置就使 2.0 的成绩相差 6 个百分点。旧版子集、2.1 同模型对照和 4.1 主榜要分别报告。

## 同一模型下，差距有多大

按仓库已有的 [v0.1.18 清单与校验值](../benchmarks/harbor/call_budget.py)复算[公开逐次结果](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results)。固定 DeepSeek-V4.1-Flash / high，每题每框架 3 次，只计 `pass` 和 `fail`，共 1,755 次。分母以清单实际覆盖的题目为准。

| 题集 | Pi 1.2.0 | Codex CLI 0.162.1 | Claude Code 2.1.300 |
| --- | ---: | ---: | ---: |
| Terminal-Bench 2.1，87 题 | 191/261 · 73.2% | 199/261 · 76.2% | 199/261 · 76.2% |
| DeepSWE v1.1，108 题 | 206/324 · 63.6% | 210/324 · 64.8% | 204/324 · 63.0% |

- **排名对题目组成敏感。** 每题先算两组通过次数之差，对差值的经验分布做题数次离散卷积，除以三倍题数，取 2.5% 与 97.5% 分位。这样按题有放回重采样，保留了三次尝试的关联。Codex 相对 Pi 在终端题上高 3.07 个百分点，区间 [−2.68, +8.81]，在长任务上高 1.23 个百分点，区间 [−5.86, +8.33]。两个题集的三种两两比较均覆盖零。样本不足以给三者排出稳定次序，也不能证明它们等效。
- **任务需要的交互长度不同。** [调用分布](../benchmarks/harbor/long-tasks.md#规模依据)中，终端题有 777 次记录了调用数，中位数 20。长任务 972 次都有记录，中位数 114.5，620 次成功都超过 20 次调用。这能指导压力测试，无法预测强行截短后的成功率。榜单调用数和 μ 的 HTTP 请求数应分别计量。
- **操作记录与交付质量要分开。** 在同一清单的 HTTPX、Tengo、Eicrud 三题，用[公开轨迹接口](https://harness-hub-traj-analyser.hf.space/llms.txt)按 `run_id` 和 `trial` 取工具调用行，关闭推理与输出，每字段最多 200 字符。27 次中，27 次出现常见测试命令字样，26 次出现 `git commit` 字样，最终仅 15 次通过。字符串命中只能用于定位，无法证明命令成功、测试覆盖充分或未命中的那次没有提交。三题都有[明确的提交要求](../benchmarks/harbor/long-tasks.md#工作区与提交差异)。

[HarnessTax 预印本表 1、6、7](https://arxiv.org/html/2612.05657v1)给出了另一组交叉检查。固定 Kimi K3 / high，每组抽 30 题、每题 3 次。Terminal-Bench 2.0 上 Pi、Codex CLI 和 Claude Code 分别为 73.3%、71.1%、72.2%，SWE-bench Lite 上分别为 72.2%、72.2%、76.7%。相对表现随任务变化，不能把跨研究的分差归因于某一个工具。

## μ 目前有哪些证据

[2026-12-15 的五组复验](../benchmarks/live/experiments.md#22-五组独立复验结果)采用 Terminal-Bench 2.0 的十道留出题、DeepSeek Flash / max，每题三次，每次至多 20 个请求。μ、Pi 用 Chat，Codex CLI 用 Responses。由[逐次记录](../benchmarks/live/parity.csv)汇总如下。此次没有 Claude Code，μ 也早于当前主分支。

| 组别 | 通过次数 | 至少通过一次的题数 | 三次全过的题数 |
| --- | ---: | ---: | ---: |
| 当时的 μ 基线 | 14/30 | 7/10 | 2/10 |
| Pi | 16/30 | 6/10 | 5/10 |
| Codex CLI | 11/30 | 5/10 | 3/10 |

μ 在解释器和 SQL 上合计比 Pi 多过 3 次，在 COBOL、排版和压缩上少过 5 次。计入中断开销后，两者每成功一次的模型费都约为 0.315 元。μ 相对 Pi 的按题重采样区间为 [−30.00, +16.67] 个百分点。优先调查同一道题为什么时成时败，特别是那五道只成功一两次的题。继续使用这些题调试后，需要新留出题复验。

[DeepSWE 三题自主实验](../benchmarks/harbor/long-tasks.md#三题自主复测)中，Qwen3-4B 的 34 次尝试有 32 次工作区干净、2 次留下待提交修改，没有一次交出基准到 HEAD 的差异。两次专用写入工具成功后都直接输出终答。三道题共用多轮实验，不能视为 34 道独立题，也不能据此估算强模型分数。[DeepSeek 试跑](../benchmarks/harbor/long-tasks.md#deepseek-flash-试跑)只运行 HTTPX，前 74 轮的 221 个提议中 63 个重复，第 75 轮因参数无效被整批拒绝。按预定口径没有可比较的有效试次，重复也可能来自必要复测。当前没有 μ 在上述两套公开清单上的同条件全量成绩。

### 12 月 19 日追加的同题证据

[正式六题对照](../benchmarks/harbor/paired.md#六题正式结果)中，Decision 和 Checkpoint 8/2 都只通过投资组合。只有该题同时满足两侧有效。公开记录中 Pi、Codex CLI 和 Claude Code 各在 PyStan 通过 3/3 次，而 μ 两次都在解析进程提议时停止。仓库三题六次均未留下提交或工作区差异。当前优先验证能否形成合法动作、执行项目命令并交付修改。新增工具数量或扩大请求上限都缺乏直接证据。

同一模型名称和档位不能消除托管方、环境和工具权限差异。[镜像对照](../benchmarks/harbor/paired.md#仓库镜像里的命令环境)显示同一镜像内的测试工具在不同进程环境里有不同结果。该批样题可用于复现，后续确认收益要换未调试的任务。

## 下一轮先验证什么

沿用[优化计划第 22、23 节](optimization-plan.md#22-长任务执行和云端试跑)，以下是实验建议，均未作为产品默认行为实施。

1. **先验证修改后能否交付。** [现有 CLI 检查](task-usage.md)在运行结束后执行，[Harbor 工作者](../benchmarks/harbor/worker.c)直接调用 `mu_task_run`。先在受控任务里分别构造未改、改错文件、已改未复测、复测后又改动、已达标五种状态。只用任务公开要求与授权范围内能观测的证据，在尚有决策机会时反馈缺口。只对明确要求提交的任务核对提交差异。不自动提交，不给模型看隐藏判题信息，不以文本终答代替独立验收。
2. **再验证能否从读取转向有效修改。** 单独对照编辑后返回局部差异、长输出保留首尾并可续读、历史证据可精确回查三项。按文件是否变化区分重复探索与必要复测。先看独立判题，再看首次有效修改和修改后测试。保留无效批次整批拒绝，用离线回放验证参数诊断，不猜测执行。策略放在应用和适配层，保持[内核职责](design.md)不变。
3. **最后用新题确认收益。** 先复现同模型两组基线，固定任务版本、模型档位、可用权限、环境和时限。另设等费用实验，分开报告。每次只改一项，保留失败成本、基础设施排除数和停止原因。以独立通过率、每成功费用和耗时 P95 判断取舍，辅以三次全过题数。用未参与调试的仓库复验，再决定是否跑 4.1 全量。

[Oppi 的实验报告](https://huggingface.co/blog/harness-hub/introducing-oppi-a-pi-plugin-optimized-for-the-har)提供了可检验的假设。它沿用 Pi 的四类工具，调整工具反馈、进程生命周期和提示词，DeepSeek-V4.1-Flash / high 的两套通过率平均值由 68.4% 上升到 73.9%。作者披露调优时看过同批轨迹，且部分模型成本增加。应在新题上拆分验证，无法把 5.5 个百分点归给某个单项，也不宜由此推导 μ 的预期增幅。

## 复核说明

- 运行 `python3 -B benchmarks/harbor/call_budget.py build-benchmark-review/data --fetch` 核对清单和六份 CSV 的 SHA-256、题目和试次。表中通过数直接计数 `verdict=pass`，包含缺失调用数的已评分试次。脚本中的 `measured_passes` 另要求有调用数，不能直接作通过率的分子。
- 在 `2d948c1` 执行 `bash benchmarks/live/verify.sh`，首处逐字节差异是 `compressor.csv` 表头。[报告器](../benchmarks/live/runner.py)在 `43a56c7` 增加了 `read_directory`。从归档重新生成 19 张表，10 张逐字节一致，另外 9 张仅新增该列，旧列内容全部一致。改动前的 `beace33` 可通过原校验。建议后续固定报表版本或单独迁移旧表，保留逐项断言。
- 调研阶段只分析历史记录和公开数据。随后在 [123ea6c](https://github.com/husleng24/mu-harness/commit/123ea6c) 修复旧表回放。只有历史格式中不存在且整列为零的目录诊断才可省略，非零值强制保留。后续的[受控接手与公开样题对照](../benchmarks/harbor/paired.md)单列。
