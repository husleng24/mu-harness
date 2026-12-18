# 从写入到交付的两组对照

2026-12-19，沿用 [2d948c1](https://github.com/husleng24/mu-harness/commit/2d948c183605b31adee3a1b7b8d7ebaa3362ee9e) 的单任务执行路径。按[预先登记的范围](../../docs/optimization-plan.md#24-2026-12-18-固定模型的两组交付实验)，先检查判题器、工具回传和交付证据，再看模型能否独立完成。两个实验回答不同的问题。

- **受控接手。** 在合成 Git 仓库中给定不同起始状态。先看检查成功后是否仍会漏提交，再测试当场告知缺口的影响。检查命令、目标文件和是否要求提交都来自公开任务描述。
- **自主解题。** 在固定的六个公开容器中，只替换记忆策略。Decision 超过两组后每次重建。Checkpoint 8/2 超过八组后重建，随后保留原生交互直到下一个边界。每次重建都保留最近两组，历史证据仅按当前请求回查。没有额外的 Git 提示。

## 六题参照

按 [Harness Leaderboard v0.1.18](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/7c507ffbe0700ee599ac9b8658baa696bcccca1e/hlb/data/benchmarks.json) 的 smoke 子集选题。下表是[公开逐次记录](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results)中的通过次数，每格 3 次。模型标识均为 DeepSeek-V4.1-Flash / high。

| 基准 | 任务 | Pi 1.2.0 | Codex 0.162.1 | Claude Code 2.1.300 |
| --- | --- | ---: | ---: | ---: |
| Terminal-Bench 2.1 | configure-git-webserver | 2 | 0 | 1 |
| | portfolio-optimization | 3 | 3 | 3 |
| | rstan-to-pystan | 3 | 3 | 3 |
| DeepSWE v1.1 | httpx-streaming-json-iteration | 3 | 1 | 2 |
| | tengo-destructuring-bindings | 1 | 2 | 3 |
| | eicrud-keyset-pagination-cursor | 1 | 1 | 1 |

参照使用不同服务商和执行环境，μ 走 DeepSeek 直连。μ 每格只跑 1 次，题目此前已用于检验环境和工具。此处只定位同题差异。不能将 6 题合成榜单分数，不能比较三次全过率，也不能据此更改默认配置。

```sh
python3 -B benchmarks/harbor/call_budget.py build-reference --fetch
python3 -B benchmarks/harbor/call_budget.py build-reference
```

[统计脚本](call_budget.py)固定清单及六份 CSV 的 SHA-256，核对 1,755 条已评分记录的任务、轮次、模型、档位和框架。每组的 `smoke_passes` 可复算上表。完整清单的通过数用 `passes`，计算调用次数分布的子集用 `measured_passes`。

## 怎样判定交付

[接手实验](check_delivery.py)使用两套发布号、六种起点、两种记忆配置和全新的断网容器。历史前缀由真实工作进程执行。接手后最多 12 次 Qwen3-4B-Q4_K_M 本地生成。独立检查逐字节核对三个文件，并比较完整 HEAD 树、工作区残留和指定检查的有效性。已有正确提交时还要求 HEAD 不变。算通过必须有正常终答。文本终答对照不得改变任何文件。已交付起点单列，不计入新增交付。

接手实验的判定器只承认独立的 `["sh","verify.sh"]` 检查。写入或未识别的外部命令会使先前检查失效。这个判定可能漏掉等价的复合命令。提示组与对照组都在检查通过后比较初始提交，仅提示组在第一次发现 HEAD 未变时把这项事实加到下一次系统消息。提示中没有目标文件、判题结果或代执行命令。两组均不拦截终答，不增加派发额度。

## 怎样复核自主解题

[工作流](../../.github/workflows/long-trials.yml)平时只接受无密钥验证。12 个位置各用独立的 Ubuntu 24.04 运行器和同一静态工作进程。每个位置都要通过空操作、参考解和真实工具配合合成模型的检查。判题器分别给出 0、1、0。每次合成运行中首轮执行 `pwd`，次轮须收到工具反馈和回放的推理字段。合成用量不计费。

- **终端题。** [Harbor 适配器](../live/live_agent.py)在模型阶段只允许访问 Ubuntu 和 PyPI 的四个软件源域名。确认有效名单并检查允许及拒绝两条路径。判题前恢复原网络，保留容器内已启动的服务。限制软件源可能影响其它安装路径。
- **仓库题。** DeepSWE 按原任务断网，另起容器验收基准至 HEAD 的补丁。单独记录[提交与待提交变化](long-tasks.md#工作区与提交差异)，新增测试和回归测试分别计数。检查发现待提交变化不能说明由谁写入。
- **有效性。** `reward` 来自独立判题，`valid` 来自[预先冻结的完成规则](../live/long_trials.py)。保留无效试次的原始得分和开销。参数错误中止时拒绝整个末批。若达到价格门槛，桥接层可先关闭，此时没有工作进程终包，动作列留空。服务中断没有计量时按已登记尝试扣减次数，费用仅合计有完整计量的响应。
- **观测边界。** `replacements` 只计专用文件工具确认的替换，不能识别任意进程写入。`returned_after` 表示末次替换后至少一个命令有确定退出状态，`rerun_ok` 表示前后有相同提议且最后一次此类复跑退出 0。二者均不证明测试通过。`repeated` 数的是同一试次内相同工具和参数的再次提议，包含必要的复测。

[离线报告器](../live/long_report.py)核对来源提交、运行文件、上游版本、任务摘要、两个对照、同题首请求、逐次回执、重建边界和动作数。不会导出指令、模型正文、推理、参数、文件路径或补丁。操作系统与编译器记录只保留在原运行产物中。
