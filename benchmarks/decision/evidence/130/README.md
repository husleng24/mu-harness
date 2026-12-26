# 第 130 节：验证记录

## 不同来源不能合并

- [deepseek.jsonl](deepseek.jsonl) 是 **E1/E2** 的 69 条脱敏实测记录，来自[上一批](https://github.com/husleng24/mu-harness/actions/runs/51817748399)，不是本次接口对照的数据。
- [e5-fixed.jsonl](e5-fixed.jsonl) 是 [E5 Intel 无密钥预检](https://github.com/husleng24/mu-harness/actions/runs/51884202575)的 `offline.jsonl` 原件，SHA-256 `e1aef8703a51152752fb8bd94dcd3f24afdb96377ece4cc57d14b8166061bc15`。12 行是两个固定策略 × 两份输入 × 三组接口，全部使用本地模拟应答和真实候选执行、审批及交付。时间字段记录机器耗时，不是人类审阅或模型服务时延。
- [e5-run.json](e5-run.json) 是 [E5 付费运行](https://github.com/husleng24/mu-harness/actions/runs/51884562738)的状态摘录和缺失字段，**不是用量回执**。`null` 表示未确认，不能相加、折算为零或计为通过或失败的位置。没有 `paid.jsonl` 可用于排名。

## E5 复算

[冻结源码与判据](https://github.com/husleng24/mu-harness/tree/bfe975aff9e0cd85e61067a4c1c7ecb0550ac937/benchmarks/decision/interfaces)和[离线构建](../../interfaces/README.md)。下面第一条命令只读工件。第二条使用构建说明中的 macOS 本地实验程序，另测保持不动的备注行长度对单次写入审批字节数的影响，不改变或追加固定对照数据。

```sh
python3 -I -B benchmarks/decision/interfaces/report.py offline benchmarks/decision/evidence/130/e5-fixed.jsonl
python3 -I -B benchmarks/decision/evidence/130/review_size.py "$probe"
```

[计量工作流](https://github.com/husleng24/mu-harness/blob/bfe975aff9e0cd85e61067a4c1c7ecb0550ac937/.github/workflows/coding-env-e5.yml)只启动一次。2026-12-26 02:34:45 UTC 进入计量步骤，任务超过 18 分钟，02:52:31 提交取消请求，02:56:16 GitHub 确认 `cancelled`。作业注释为超时；后续复算和上传步骤没有完成。查询工作流和第 1 次尝试的日志压缩包均为空，作业日志返回 404。无法确认中断位置、是否发出请求或产生费用，不推断是模型、网络或运行器故障。不得以预检或旧批次填补本批。未重试，追加付费试次须重新授权。

## 超时负对照（无密钥）

另在 [1846235](https://github.com/husleng24/mu-harness/tree/1846235680a8531c3963f3fb8d1972f8a3bd05e2/benchmarks/decision/interfaces) 把计量器接到只等待、不返回应答的本地函数，不调用 HTTP。将步骤上限设为 1 分钟、作业上限设为 10 分钟，让后续步骤有时间检查及上传。[运行 51887452332](https://github.com/husleng24/mu-harness/actions/runs/51887452332) 的步骤日志报告超时，检查器在进入模拟函数 72 秒后核对到一次尝试、零条回复并拒绝评分。负对照要求中断，不能以工作流整体绿色当作模型成功。

[e5-offline-fault.jsonl](e5-offline-fault.jsonl) 是 4 行模拟工件原件。第一行 `paid=false`，最后一行 `synthetic_sink`，中间是原计量器生成的批次标识和尝试。它不是付费运行的残余数据。该验证只覆盖运行器仍能执行后续步骤的情况，不能保证运行器丢失时仍能保存本地回执。
