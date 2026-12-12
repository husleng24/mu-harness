# 云端验收与 Harness 评测

问题是：在相同的任务、模型和预算下，哪些 Harness 设计能提高独立验收成功率或降低达成目标的成本？**目前只完成无真实推理部分，不能据此排名。**

三个工作流都在 GitHub 托管的临时 Linux VM 上执行，不使用仓库 Secret。任务及 Docker 镜像只在运行器上拉取，不上传 Harbor Hub。私有仓库会消耗 Actions 额度。工作流随 `bench/cloud` 上对应路径的 push 运行；进入默认分支后可手动触发。每个工作流保留 14 天证据。可用 `gh run view RUN_ID` 查看状态或在对应页面查看日志和 Artifacts，不需要在本机安装 Harbor。

## 1. 生产代码回归与配对测量

[Linux 工作流](../.github/workflows/linux.yml) · [本轮运行](https://github.com/husleng24/mu-harness/actions/runs/48990567137) · [验收与失败记录](../docs/implementation-plan.md#36-host任务存储与原生投影重构linux-离线验收)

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

## 4. 真实同模型实验（未执行）

- 冻结上述 10 道题。每题 × mu、Pi、最小循环 × 3 次独立样本 = 90 次任务。每次全新容器，按题轮换三个客户端的先后顺序，固定模型版本、思考档位、单次输出、总请求、时间和费用上限。先确认模型、账单账户、数据范围及凭证隔离；现有工作流没有真实推理开关。不得把长期密钥放入跑题容器或提交到仓库。
- 在真实服务接入前，给三端建立统一、在容器外计量的推理边界，计入失败、重试和辅助请求。只允许提交公开题面、必要工作区材料与工具反馈，不能把参考解、评分脚本、私有仓库或宿主文件发给模型。任务镜像与验证器原样保留。对照失败的题先修复环境，不按 Agent 失败计，也不能静默删题。
- 预先报告每题 3 次独立结果，先按题算成功比例再对 10 题等权平均，不择优。分列 verifier 奖励、正常完成、预算耗尽、超时、协议／工具故障和基础设施错误。全部有效尝试的成本除以独立验证成功数，零成功时报告无可用分母；缺失用量不得填零。未授权动作或重复副作用独立列报。
- 不同原生工具和提示词只能比较整套产品；若要归因于单一机制，另做一次只变一个因素的配对消融。10 题试点不足以推出普遍优劣。
