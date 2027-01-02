# 从看见证据到交付可核验的修改

2027-01-02 · [主线架构](../../design.md) · [记忆选择](../../memory-usage.md) · [独立副本](../../isolated.md)

**保留 Decision 默认值。** 六个样本中，Capacity 和 Native 都让先前读到的目标行留在下一次输入。另一组真实试验中，模型即使始终看得到反例，也没有修好故障。上下文连续性、实际修正、末次修改后的验证和可交付性要分别测量。先让主线能准确呈现这些事实，再用新题检验哪一种选择更适合日常工作。

## 两条研究线各改变了什么

| 现场 | 主线处理 | 能否证伪 |
| --- | --- | --- |
| 重建时刚读过的源码和公开说明移出原文 | Capacity 按字节选择固定后缀。Native 对 Flash 的当前请求和重建候选逐一预检，优先保留公开交互 | 原文件删除后按引用找回原观察。改变内容、转义和额度，检查是否在错误的时机派发 |
| 原例通过，调换两个参数后失败 | 保留可回查的原始结果，测试根据两次实际输出决定是否修改 | 改变故障位应改变写入，改变无关注释应保持决策。仅进程退出码无法区分两个版本 |
| H1 精确编辑失败后，下一次已批准的编辑无法执行 | 只对确认父目录有效、末级缺失、未替换、清理完整且匹配发布的失败结清尝试 | 同批和分批都须重新授权。权限、未知效果、清理或发布失败不得放行 |
| 中断前检查通过，继续时工作区已变 | 显式 Native 交接报告上次已记录替换的当前字节状态，保留历史检查范围 | 只改参考文件时，目标摘要仍匹配，当前验证仍未知。删除或换成链接时不得伪称匹配 |
| 候选能运行，却未必能交付 | 冻结版本后独立验收，重建差异、确认清理、单独授权导出 | 验收通过且预算耗尽仍为 `incomplete`。核验失败、未执行和导出失败分别记录 |

这些检查使用既有执行路径，不要求模型遵循特定调查顺序。普通本机命令可能在非零退出前修改文件，不能借用隔离环境的证明。普通任务不会自动创建持久日志。

## 历史实测与评审

以下两个原始结果文件来自研究工作区当时的内容，包含未提交进展。基线提交只用于定位来源，不能单独还原工作区。本次没有重发模型请求，也没有修改旧成绩。

- [工作台组合参数](completion.json)来自 `mu-capability-loss` 的 `docs/acceptance/capability/workbench-completion/results.json`，基线 `de8b56f`。8 组共 210 次自主请求，5 组到费用边界停止。4 个原本正常的现场通过独立检查，4 个故障现场均未修复。两组直接给出反例的故障任务中，60/60 次请求含反例，42/60 次可见带故障的源码。自行调查的一组在原例通过后给出答复，独立检查仍拒绝。以上只说明这些现场，无法把失败统一归因于上下文丢失。
- [H 轮交接](handoff.json)来自 `mu-native-session` 的 `docs/acceptance/m8-handoff/results.json`，基线 `84382e2`。μ 的独立验收为 2/3。该工作区同目录的 `adoption.md` 记录模型盲审为 C、A、B，可原样采用 1/3。H3 的检查通过，但扩展字段 `name` 可能与真实通知形参相撞。主线增加了真实通知回归。模型评级与用户采纳分开统计。
- H1 现场只证实下一次操作在工具执行前因日志错误中止，未保留完整底层错误。融合前在本地重现了其中一条路径，缺失目标返回 `target_type_or_permissions`，已发布的错误令下一次编辑被 `unresolved_effect` 拦截，文件未变。修正后保留 `target_missing` 原错误，另一次批准的有效编辑可以执行。此次复现支持该机制，未能反推现场的唯一原因。

## 当前主线离线结果

[六题探针](../../../benchmarks/delivery/daily_memory.py)在相同的 Flash 配置下重放固定输入。第三次读取后，Decision 当轮直接保留目标行和首轮公开说明各 0/6，按引用回查成功 6/6。Keep、Capacity 和 Native 直接保留两者各 6/6。缩小读取范围或在任务中点名标识符也能让目标行保留 6/6，首轮说明仍为 0/6。

[长历史探针](../../../benchmarks/decision/chat_budget.py)只借用历史的批次形状和相等关系，使用合成文件。每组 71 批共 286 次读，改变内容长度和引号密度。删除第一个文件后，要求从历史中恢复其原始观察。以下累计字节数是已编码请求之和。

| 策略 | 恢复 | 模型派发 | 重建 | 最大请求字节 | 累计请求字节 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Decision](controls.jsonl) | 12/12 | 876 | 840 | 195,092 | 52,318,120 |
| [Capacity](capacity.jsonl) | 12/12 | 876 | 69 | 261,876 | 127,910,701 |
| [Native](native.jsonl) | 12/12 | 876 | 27 | 2,622,573 | 561,653,376 |

对照文件另有 48 组固定触发间隔的记录，包括未完成轨迹。常规 Chat 对照使用本地型号名。Native 使用 Flash 型号名，专门在第 11 次回复中注入接近窗口的模拟计量，以触发删除后的换代。三组使用同样的步骤和请求额度，协议、窗口与压力条件不同。字节数不能换算成实测费用、模型质量或耗时。72 组常规记录与研究归档一致。12 组 Native 请求字节和较早归档存在差异，使用当前研究工作区副本重新构建和回放后，输出与主线逐字节一致。

[反例闭环](../../../benchmarks/decision/test_native_effects.py)让离线策略读取实际命令的两行输出。正常输入只执行检查，故障输入申请一次精确编辑并再次执行两种顺序。三个模式各覆盖正常或故障、原文或无关注释，共 12 种组合。Native 在取回结果前强制换代。[实际工作台](../../../tests/test_tui_setup.c)另用已保存配置核对两种启动顺序、显示值和配置持久性。离线策略知道该检查什么，无法据此判断真实模型能否自行设计反例。

## 集成核验

- macOS arm64 上，启用 TUI、Store、Codex 和全部 Chat、Anthropic 提供方的 Debug（ASan/UBSan）与 Release 各通过 74/74 项 CTest。关闭 Store 的 Debug（Codex 与 DeepSeek）通过 35/35。
- 断网 Linux x86_64 客机内，Debug 构建通过 9/9 项定向 CTest，包含 `mutations`、`store`、`tool_loop`、`tui_setup`，未运行 Linux 全套。
- 在 Mac 上从当前源码离线构建 Linux Release worker，配合真实 CLI 和离线模型，按[部署文档](../../isolated.md#部署与离线复验)运行 23 种场景，全部符合预期。包括预期拒绝、失败和未完成的场景。正常导出未改动原工作区，`request_budget` 和 `cost_unresolved` 都出现了核验通过但任务未完成的结果。

## 复现

在仓库根目录使用[全功能构建](../../build.md)和本地已有的冻结输入。以下命令只使用离线策略。六题所需仓库快照和长历史压缩包均须本地可读。隔离环境的部署和离线场景另见[部署与复验](../../isolated.md#部署与离线复验)。

```sh
b=build
ctest --test-dir "$b" --output-on-failure
python3 -IBS benchmarks/delivery/daily_memory.py "$b/decision_peer" --capacity --native
for mode in controls capacity native; do
  set --
  if [ "$mode" != controls ]; then set -- "--$mode"; fi
  python3 -BS benchmarks/decision/chat_budget.py "$b/decision_peer" \
    benchmarks/live/evidence/long-70/b_tengo.zip "$@" > "$b/$mode.jsonl" &&
    cmp "$b/$mode.jsonl" "docs/acceptance/fusion/$mode.jsonl" || exit 1
done
python3 -BS benchmarks/r68/test_store.py "$b/decision_peer"
(cd benchmarks && python3 -BS -m unittest delivery.test_daily clients.test_daily_model r68.test_trace)
```

继续实测时，在相同的授权、初始文件、模型、费用和时间条件下比较。逐题记录反例在请求中是否可见、是否改变后续操作、最终差异、最后一次改动后的检查、独立验收、导出和采纳。报告停止原因和未验证项。保留未见新题，避免把诊断过的样本再计为独立成绩。
