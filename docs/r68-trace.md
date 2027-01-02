# R68 · 从提议到交付的脱敏轨迹

一次分析覆盖一份已关闭 Store 的一个主流 Run。先独立保存输入版本、传输、审批、变化和判题证据，再将它们与 Store 对齐。采集器只读，不发模型请求，不执行工具，不代替审批。旧记录缺少的事实保留未知。不得依据 `tool_id` 识别动作，也不得由最终净差推断首次有效修改。

## 离线复现

在仓库根目录使用[启用 Store、Codex 和 DeepSeek 的本地构建](build.md)，无需凭据或网络。下面两个 `decision_peer` 流程只读写临时合成文本，不执行项目命令。正式试次仍须使用受信的生产入口和独立客机。

```sh
set -eu
dir=$(mktemp -d)
cmake -S . -B "$dir/build" -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_STORE=ON -DMU_BUILD_DEEPSEEK=ON
cmake --build "$dir/build" --target decision_peer --parallel 4
(cd benchmarks && python3 -BS -m unittest -v r68.test_trace clients.test_attempt_capture goal.test_native_feedback)
python3 -IBS benchmarks/r68/test_store.py "$dir/build/decision_peer" -v --trace "$dir/trace.json"
python3 -IBS benchmarks/r68/trace.py "$dir/trace.json"
```

最后一条命令可单独复算任何一份同格式脱敏轨迹。合法负结果仍有报告。输入不合法或超过 4 MiB 时退出非零，不回显原始数据。对照脚本比较启用与关闭事件采集时的全部 Chat 输入、回复、投票和最终文件字节。真实 CLI 读到合成内容后提出原生编辑，拒绝一次后再次申请，下一轮由实际编辑结果触发完成。未运行目标测试，因此该控制应得到 `not_retested`。

同一脚本还在四个独立的 Store 中分别触发无匹配、多处匹配、编辑区间相交和目标文件不存在。离线决策器根据实际错误选择修改方式。请求 4 执行失败且保留原文件，请求 5 收到错误，请求 6 再次获批后产生第一次修改。每个场景都核对用户原有内容及最终版本。目标文件不存在时还要确认错误路径上没有新建文件。

## 受信端接线

从 `benchmarks` 导入。对每个 Run 独立收集事件。待 Store 写端关闭后，在持有原始材料的受信环境内执行以下步骤。

```python
from r68.trace import analyze, capture

trace = capture(store / 'memory.sqlite3', run, task_sha256=case_sha256,
                initial_sha256=initial, events=events, review=review)
report = analyze(trace)
```

`task_sha256` 取冻结题目承诺。另从 Store 的实际任务生成 `prompt_sha256`。初态和前后版本均绑定同一授权文件范围，包含既有用户修改，排除构建产物。用同一份清单重算每次文件修订。首次观测到不一致就报告，不能用最后一次快照补前面某次编辑。

`events` 按时间排序，每项有 `kind` 和 `ns`，来自同一单调时钟。除首项外还包含整数 `request`。远端传输在产生该事件的一侧记录，不拼接多台机器的时钟。

| kind | 内容 |
|---|---|
| `start` | 唯一首项，后续时间减去它作为本 Run 的相对纳秒 |
| `model`、`reply` | 主流模型请求号和 `body`，分别为真实 Chat 请求与响应字节。按实际发出与收到记录 |
| `vote` | 动作请求号、`model`、`action`、`tool`、完整 `args` 对象、布尔 `allowed` 和 `before_sha256`。来自实际审批，不根据模型提议补造 |
| `result` | 动作请求号和独立测得的 `after_sha256`。下一项修改前必须完成该次测量。拒绝后如测量，版本必须保持不变 |

最多 70 个主流模型调度，每批最多 8 个动作。使用 Chat 的 262144 字节请求和 1048576 字节回复上限。只核对实际发布的 Store 提议。按 Run、模型请求、批内动作、动作请求、记录号及内容逐项核对。尝试与已发布观察结合才计执行。最后一批未达的动作保留其序号，不能据此宣称执行。普通工具消息核对完整原生上一批，重建视图核对原始提议和观察。只剩摘要的旧事实不计作反馈可见。未获授权外发的内容只留在受信端，尤其是原始事件、模型内容和 Store。

对于 [Store 已结清的编辑失败](memory.md#91-执行顺序)，采集器先读取尝试的分类，再在脱敏前核对 `apply_edits` 提议与同一请求已发布的失败观察。两类都要求 `reviewed=0`、`applied=false`、`change=null`、`durability_confirmed=false`、`cleanup_pending=false` 和 `cleanup_error=none`。

| `mu-r68-1` 中的操作 | 必须核对的原始证据 |
|---|---|
| `operation=conflict` | `no_match`、`multiple_matches` 或 `overlapping_edits`。`edit_index` 指向提议中的一项，从 1 起算。相交至少涉及第二项 |
| `operation=missing` | `target_missing`。未进入文本匹配，没有 `edit_index` |

两类都保留 `status=error`，计入编辑尝试和执行，不计入修改。独立实测的前后版本不一致时拒绝轨迹。缺少版本记录时保留证据缺口，不能判为完整采集。普通失败保留 Store 的原分类，不能根据错误文字或文件摘要倒推结算结果。

`review={}` 可作暂存检查。独立核对后填写 `complete=True`、`facts` 数组和可选 `delivery`。各项事实包含 `request`、`kind` 和独立证据的 `proof_sha256`。

| kind | 独立核对的事实 |
|---|---|
| `relevant` | 该次实际读取的内容与任务相关 |
| `failure` | 该次已确认的非零检查复现了指定失败 |
| `effective` | 对这次净修订有独立的目标贡献证据。仅凭最终通过无法定位时不得标注 |
| `test` | 该次已确认的成功检查确实覆盖目标测试。须在末次净修改后核对同一版本。新改动、版本证据缺失或后续目标失败会使旧复测失效 |

`delivery` 单独记录布尔 `approved`、`delivered`、`passed`，以及相对时间 `approved_ns`、`delivered_ns`、`graded_ns`、`final_sha256`、`patch_sha256`、`proof_sha256`。未发生的步骤无时间时使用 `None`。交付须绑定实际净修改、导出审批和独立回执。总检另核对授权、真实通道、计费与独立重建。脱敏轨迹的结构校验不能证明原始回执真实。

## 读报告

- `requests` 是观测到的模型请求数，`dispatches` 是主流 Store 调度数。分母另列提议、执行、编辑提议、编辑尝试、编辑执行和有完整回执的检查数。跨任务分母由本轮清单确定。按 `parent` 关联交接前后的 Run，不能将两者的局部请求号直接相加。
- `first` 中的首次事件带请求、记录和证据摘要。`models_before` 为发生该事件前已发起的模型请求数，包含产生提议的当次请求。时间未知保留空值。没有即时回执时可另报告第一次从后续模型输入确认的上界 `observed_by_ns`。状态 `observed`、`absent`、`not_applicable`、`unknown` 分开。首次实质修订和首次有独立贡献的修订分列。命令造成变化另列并拒绝计入已确认的隔离检查。
- 重复提议按完整工具名和原始参数摘要判断，忽略临时调用 ID。一个决策的全部动作都已观测且各自的原修订、提议、审批决定、状态、输出和新修订组合均出现过，才计一次无新证据。新输入、新输出或缺测会中断连续计数。最长连续次数为 `max_stale`。
- `stop` 区分未提议、校验无效、投票前后守卫、拒绝、无变化、撤销、缺观察、未返回反馈、未复测、未交付、判题失败和通过。历史证据不足时不推断。`complete_capture=False` 不能补足正式试次验收。`passed` 仅为此试次的独立判定。

## 本轮实测的独立复核

在受信端使用 [trace_review](../benchmarks/r67_r71/trace_review.py) 的 `observations(result)` 获取须核对的实际读取和前台检查。每项审核都绑定操作号、观察摘要、独立证据摘要与事实列表。已审无关的列表为空，缺少审核的观察保持未知。`review(result, judged, relevance)` 将每次修订与[另一客机的重建结果](r67-r71-cases.md#试后核验与第一次有效修改)逐条对齐。中间版本因已证实的语法、测试或范围问题无法判分时，保留该次和相关相邻版本的未知贡献及证据。缺少回执不能据此算作完整采集。

`passed` 单独反映独立测试与版本核对。客户端正常结束、同版复测、修改与交付授权和用户改动完整性由总检另行合取。不同客机的单调时钟不能直接相减。此时 `graded_ns` 留空，`grade_elapsed_ns` 只表示独立判题耗时。
