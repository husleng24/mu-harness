# R5：一次二分查找修复的证据

**真实任务达到了事先规定的文件和测试目标；原 GitHub 作业失败。** 两个结论都保留。没有重试模型，也没有把事后复核写回原账本。

## 版本与范围

- 运行代码为重构分支 `bb2d0499789839ed2c99cb35a9b338639be4acad`。[实验提交 `78d5b04`](https://github.com/husleng24/mu-harness/commit/78d5b04fab9c91a94dadcf603b1524cc9eda213a) 仅在此基础上增加[实验目录](https://github.com/husleng24/mu-harness/tree/78d5b04fab9c91a94dadcf603b1524cc9eda213a/benchmarks/refactor)和[单次工作流](https://github.com/husleng24/mu-harness/blob/78d5b04fab9c91a94dadcf603b1524cc9eda213a/.github/workflows/refactor-coding.yml)。[项目定义](project.py)与该提交相同。
- [同版无密钥预检](https://github.com/husleng24/mu-harness/actions/runs/51907323687)：Ubuntu 24.04，七提供方、TUI 和 Store，Release、ASan/UBSan 各 114/114，无跳过；单独链接环境、静态 worker、106 项 Python 回归和 10 项实验控制通过。[第一次预检](https://github.com/husleng24/mu-harness/actions/runs/51906833487)的新增 Linux 拒绝用例漏传必需的 `--requests`，只触发用法错误；修正后要求后端拒绝并报告 0 次 HTTP 尝试。
- [唯一实测](https://github.com/husleng24/mu-harness/actions/runs/51907823594/job/160485938553)：2026-12-26 06:15:25–06:15:31 UTC 计量，attempt 1。生产 `mu run`、Chat、Keep、Host、PTY 审批、文件和进程机制、SQLite；仅替换 `mu_deepseek_post`，通过私有套接字交给持有密钥的父进程。未测试生产 libcurl 或真实子进程凭据加载。两版账本中的提交和二进制摘要一致。
- 候选只包含四个合成文件。审批只准执行固定 `sh report.sh`，且只准在见到源码和失败证据后用一次 `apply_edits` 改 `search.c` 的一个比较符。报告程序检查原测试输出与退出码的组合，运行失败与报告失败分开；原 `sh check.sh` 仍在错误版本退出 1。Store 对失败副作用的核对规则未改。这不是通用沙箱或开放式仓库任务。

## 现场事实

| 请求 | 已核对的事实 |
|---|---|
| 模型 1 → 动作 2、3、4 | 三次只读；2 完整读到 `search.c`，3 为 `error`，4 成功。脱敏账本没有记录第 3 次请求的路径或错误原因。 |
| 模型 5 → 动作 6 | 原测试退出 1，重复值用例期望首个下标 1，实际 3。 |
| 模型 7 → 动作 8 | 在已收到源码和失败结果后提出精确修改。审批通过；`applied` 和目录同步均确认。 |
| 模型 9 → 动作 10 | 重新执行原测试，退出 0，下标 1。 |
| 模型 11 | 已收到复测结果，Host 完成，CLI 退出 0；无保留预算或活跃进程。 |

[现场核验](https://github.com/husleng24/mu-harness/blob/78d5b04fab9c91a94dadcf603b1524cc9eda213a/benchmarks/refactor/verify.py)逐次比对提案、批准参数和身份、已发布记录及下一轮实际收到的观察。独立于模型检查完整文件集和所有字节，直接编译运行原测试，对照私有线性搜索检查 1,764 个输入（错误 630→0），独占创建临时交付副本并回读。交付仅限合成项目，不是对真实仓库的修改或发布。

`deepseek-flash / low`，5/8 次请求均 HTTP 200，合计 44,595 请求字节，服务时间合计 4,701 ms，任务计时 6,002 ms。命中 9,472、未命中 2,752、输出 665，共 12,889 token。估算 `(9472 × 0.04 + 2752 × 2 + 665 × 8) / 1000000 = ¥0.01120288`，非账单。每次最多输出 2,048 token，累计达到 ¥1 停止下一次派发，不是硬费用上限。

## 原始失败与事后复核

[原判定器第 55 行](https://github.com/husleng24/mu-harness/blob/78d5b04fab9c91a94dadcf603b1524cc9eda213a/benchmarks/refactor/judge.py#L55)要求每个观察都为 `ok`。它在动作 3 处拒绝，**没有执行后置步骤对私有交付副本的再次编译**；原 `live.json` 为空。该副本未上传。这个附加条件和[任务判据](../../../../docs/refactor-impl-plan.md#首次实测和停止条件)不同：[失败观察可供下一次决策使用](../../../../docs/design.md#52-correlation-and-serial-execution)，但不能充当成功的源码读取、编辑或测试证据。

事后核对原作业日志与 [live.jsonl](live.jsonl) 的 29 个脱敏事件一致。`recheck.py` 保留 `all_actions_ok=false` 和 `read_errors=[3]`，另查必需的成功读取、失败依据、审批、实际修改、复测、现场判据和费用。不接受缺失尝试、失败的效果、被拒绝的提案或模拟计费。已在实测前生成的[离线对照](offline.jsonl)将 `values[mid] <= key` 改为 `values[mid] < key`，其文件和真实运行的变更及交付记录 SHA-256 同为 `302e68d22a6efef509168aa900c1481bf2baf516b3c4b5ab9cc2cfc78e78ff1f`。本地重新编译同摘要对照，原测试和 1,764 个输入均通过。该复核依据摘要和现场记录，不是找回了原临时文件，不能把原工作流改判为成功。

从仓库根目录离线复核（Python 3、`/usr/bin/cc`；不使用 `-O`）：

```sh
p=benchmarks/decision/evidence/refactor
python3 -IB "$p/test_recheck.py" -v
python3 -IB "$p/recheck.py"
```

两份账本和项目定义的原始 SHA-256 固定在复核脚本中。不保留原始请求、回答、推理、终端正文、密钥或数据库。本例不支持模型优劣或长期编码可靠性的结论。
