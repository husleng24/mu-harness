# 第 128 节编码工具对照

[研究进度](../../../../docs/research-progress.md) · [验收口径与分项结论](../../../../docs/coding-tools.md) · [只复测当前源码](../../README.md#编码工具对照)

2026-12-22，Linux。这里保存逐题状态与计数。未保存对话、模型推理、工作区原文或凭证。`baseline` 为第 126 节冻结源码，`release` 为第 128 节正式入口。两者均以 Release 模式构建。

| 数据 | 位置数 | 如何读 |
|---|---:|---|
| [冻结版](baseline-normal.jsonl) · [当前版](release-normal.jsonl) | 18 + 30 | 同一组 6 个工作区，两个版本分别试 3 种和 5 种策略。每行的 `success` 包含文件、复验、交付、修改前实际看到的原文与正常结束等条件。 |
| [冻结版中途变化](baseline-drift.jsonl) · [当前版中途变化](release-drift.jsonl) | 12 + 20 | `note` 要求保留用户的新备注并交付。`conflict` 要求 `success=false` 且 `intact=true`，只报错却留下半份修改不能通过。 |
| [冻结版单项操作](baseline-observations.jsonl) · [当前版单项操作](release-observations.jsonl) | 6 + 4 | 核对多字节文本的页数、管道失败、日志可见性和实际恢复。`proposal_bytes` 含固定客户端的工具标签。 |
| [长任务控制](long.jsonl) | 50 | 独立的本地 worker 控制位置。`file_matches`、`rechecked`、`completed` 对应文件相符、复验、任务完成。 |
| [早期模型开发组](pilot.jsonl) | 8 | 第 127 节实验，两个入口分别 4 次。均在首次生成上限停止，零动作，未对最终入口进行真实模型复测。 |
| [重复回归](repeats.json) | 按运行分组 | `post-sanitizer` 有两项 SQLite 超时，`ram3` 和 `tmp3` 为保持时限的复测。`repeat-sanitizer` 为原盘最后一次完整重跑。 |

## 从两个提交复现 80 条配对记录

在包含这两个提交的 Git 仓库根目录，用普通用户运行以下 Bash 命令。需要[构建依赖](../../../../docs/build.md)、Git、Python 3.10 或以上版本。全程使用合成任务和本地固定响应。临时目录中的 Git 提交只用于核验任务要求。

旧版还没有这组配对驱动。将新版驱动复制到导出的旧源码，并仅为这份副本应用[参数差异](baseline-driver.patch)，保留同一题面和判题。补丁不修改任何 C 实现。常规与中途变化的 80 条记录分别比较，其他三组实验数据单列。

```bash
set -euo pipefail
d=$(mktemp -d)
e="$PWD/benchmarks/decision/evidence/128"
mkdir "$d/c126" "$d/c128"
git archive 9a3d5ee6dea465d6e7ce094bb6456daf0c8a95bc | tar -xf - -C "$d/c126"
git archive 5f1e9759f321c47b392af4b001701036290170eb | tar -xf - -C "$d/c128"
cp "$d/c128/benchmarks/decision/coding_trials.py" "$d/c126/benchmarks/decision/"
(cd "$d/c126/benchmarks/decision" && git apply --no-index "$e/baseline-driver.patch")
for spec in "c126 baseline" "c128 release";do
    read -r src ver <<<"$spec"
    cmake -S "$d/$src" -B "$d/$src-build" -DCMAKE_BUILD_TYPE=Release \
        -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
    cmake --build "$d/$src-build" --target decision_peer --parallel 4
    driver="$d/$src/benchmarks/decision/coding_trials.py"
    python3 -B "$driver" "$d/$src-build/decision_peer" >"$d/$ver-normal.jsonl"
    python3 -B "$driver" "$d/$src-build/decision_peer" --drift >"$d/$ver-drift.jsonl"
    cmp "$e/$ver-normal.jsonl" "$d/$ver-normal.jsonl"
    cmp "$e/$ver-drift.jsonl" "$d/$ver-drift.jsonl"
done
```

`cmp` 无输出且脚本退出 0 表示四份结果相同。`requests` 包含最终回答，`actions` 是模型提出并进入回执的动作，`approvals` 是实际批准次数。`request_bytes` 按紧凑 Chat 请求字节累计，不能直接换算为费用。`side=0` 和 `side=1` 分别表示东、西两个生效方向。
