# R39 诊断准备

冻结版 A 的离线对照复现了一个具体边界。23 次读取都成功，最后一批结果进入本地观察记录，但下一次 Chat 请求在发送前因字节上限停止。仅改变同长度填充字符后，同样的 23 次读取能进入最后一次模型决策。这个结论限于合成输入，无法解释真实 D 题中的失败原因。当前无 A/B 自主对照，不决定 R40 候选或默认行为。

## 复现与反证

使用目标第 5 节构建的 A Release [decision_peer](../../../benchmarks/decision/peer.c)，其二进制摘要与 [macOS A](evidence/a-darwin.json) 记录一致。[脚本](../../../benchmarks/diagnosis/pressure.py) 通过真实 CLI、Chat 编码器和文件读取工具运行。合成传输只经本地标准输入输出。没有加载历史压缩包、外部模型、任务仓库或凭据。以下命令中的 b 为独立的 A 构建目录。

```sh
python3 -B -m unittest discover -s benchmarks/diagnosis
out=$(mktemp -d)
python3 -B benchmarks/diagnosis/pressure.py "$b/decision_peer" --out "$out/trace" > "$out/summary.json"
python3 -B benchmarks/diagnosis/diagnose.py "$out/trace/pressure.json" "$out/trace/plain.json"
```

[实测摘要](../../../benchmarks/diagnosis/pressure-a.json)在两次新建临时目录的运行中逐字节一致。每页 4096 字节，每次最多 8 个动作，checkpoint 8/2。主对照的页数、答案、读取参数、三次合成工具提议、上下文和预算均相同。压力组在每四个填充字节中放一个双引号，普通组填充句点。下一次读取位置来自真实报告的偏移与长度，最终答案取最后一页首行。

| 条件 | 成功读取 | 实际发给本地传输的各次请求字节 | 终态 |
|---|---:|---|---|
| 压力，23 页 | 23 | 2747、95783、188833 | 第 4 次派发在传输前因 request_capacity 停止 |
| 普通，23 页 | 23 | 2747、38439、74145、105377 | 正确恢复 |
| 压力，22 页 | 22 | 2747、95783、188833、258606 | 正确恢复 |
| 普通，23 页，更改首行 | 23 | 2747、38439、74145、105377 | 答案随实际内容改变 |

两组的第一个可见差别是请求 1 的第一个动作结果。磁盘上同为 4096 字节，公开观察长度分别为 5205 和 4181 字节。两组均经过模型请求 1、10、19。压力组最后可继续决策的是 19，最后一个成功观察是 26。请求 27 记录了本地失败，未进入传输。普通组的请求 27 收到了最后一批观察并回答。两组最后一次已发送的请求大小不能作为失败请求的大小。结合 [Chat 字节契约](../../../adapters/models/protocols/chat_completions/chat.h)、明确错误、派发和传输次数差，可定位到文本请求容量。没有证据表明发生了记忆淘汰或模型忽略。

## 接入正式驱动

[诊断器](../../../benchmarks/diagnosis/diagnose.py) 只读脱敏 JSON。正式驱动应按请求实时保留关联，最终 CLI 日志只覆盖当时仍在上下文中的记录，不能据此补造全程。下列路径由受信驱动提供。每次试次单独保存，禁止将合成记录登记到 results.jsonl。

```sh
python3 -B benchmarks/diagnosis/diagnose.py "$TRACE_A" "$TRACE_B" \
  --left-evidence "$TRIAL_A" --right-evidence "$TRIAL_B"
```

- 正式输入的 kind 为 autonomous，source 为 live，task 为 D1、D2 或 D3，version 为 A 或 B。scope_sha256 与 [试次材料](schema.md) 的 plan_sha256 相同。trial、version_sha256、ledger_sha256 必须与该次正式材料的同名字段一致。试次中的 trace_sha256 按完整轨迹 JSON 对象的规范摘要核对。turns 依次对应已发送请求，event_id 与既有计量 events 的 id 逐个相等。诊断器不预留、核销、重试、修改账本或授予权限。
- 每条 turn 保存公开的模型 request 号、event_id、bytes、输入和响应的 input_sha256、response_sha256 及 calls。跨版本比较的摘要只包括模型可见内容和实际输出，排除传输级随机标识。调用项用本轮 action 号和 tool_id 关联 proposal_sha256、单独的 observation 请求号、status 与 output_bytes。状态为 ok、error 或 denied。缺少可靠结果时填 unknown 和空 observation。直接在后续请求里核对到完整输出时另记 shown_request 与 visible_output_sha256。对已核对的文件版本变化提供 before_sha256 和 after_sha256，对实际发起的复测提供 retest_sha256。无法确认是否在最后改动后复测时输出 null。
- facts 按观察和后续模型请求给出 observation、request、proof_sha256 及可验证的 captured、retained、shown、used。各字段只在有原始记录、投影、实际报文或事前规定的行为判据时才填布尔值，未知留空。按首个已证伪环节区分未捕获、已淘汰、未展示、已展示但未采用。可查到历史引用不代表具体事实已展示。动作被拒、证据不足或无法证明模型行为时保留 unknown。
- stop 记录 kind、request、dispatches、attempts、finish、memory_error、host_api、host_error。只在明确匹配本地 Chat 容量诊断及 error_sha256 时归为 request_capacity。明确的记忆预算耗尽记 memory_budget，完成记 complete，其余填 other。delivery 未核验时为 null。已有独立证据时填写 required、outcome、proof_sha256，区分 verified、missing、denied、unconfirmed 和 unavailable。单纯未观察到提交不足以判定遗漏。
- 比较按位置找首个可观测差别，保留双方请求号、最后决策、最后观察和可核验版本。真实研究仍需按 D 的三题分别核对差异、失败前可继续的位置及反证。首次可见差别本身不支持因果结论。只在 B 与 A 的同条件原始记录齐备后，才按目标判定正式 R39。

## 与正式总检关联

按 D1、D2、D3 顺序，为每题的 A 和 B 各保存一份脱敏轨迹到 evidence 目录。每份文件只含本次 JSON 对象，不写模型正文、原始工具输出或秘密。按[规范摘要](schema.md)计算整份轨迹的 trace_sha256 并写入自主试次后，再用上面的双输入命令生成对应 comparison。文件缩进和换行不影响轨迹摘要。试次文件本身仍由 results.jsonl 的原始字节摘要绑定。

总检仅选取已完成身份、独立判题、派发和账本核验的有效试次。正常失败进入比较。经证明的 external_invalid 原记录仍计费用，只有批准后的同位置有效替代可进入比较。不得将合成压力样例用作这六个位置。动作被拒绝时允许未执行，不能因为没有执行就将拒绝改成模拟观察。

[总检](../../../benchmarks/verify_goal.py) 按每题原始事件顺序复核整份 comparison。没有可证实的差别时 first_difference 为 null。明确的 complete、request_capacity、memory_budget 必须与试次相符，其他停止原因在轨迹中编码为 other，在诊断中保持 unknown。交付未取得明确证据时填 null，不能由未知推断交付失败。每题的 counterevidence_sha256 是 comparison.counterevidence 的规范 JSON 摘要。总检从两份实测轨迹重算反例、次数及对应摘要。独立执行者另核对原件和最小实验是否只改变一个因素。

### 首试轨迹的核对边界

两侧工具观察等长但内容不同，原比较器把最早差异归到下一次输入。补入输出摘要、审批与动作前版本后，在当前结果处即可定位。观察的可选证据只在双方均有记录时判定差异。单边缺项单列 `first_evidence_gap`。已展示的事实是否被采纳仍可为未知。`python3 -B -m unittest discover -s benchmarks/diagnosis` 和 `python3 -B benchmarks/clients/test_attempt_capture.py` 共 22 项通过，含等长对照、单边缺口和后续输入差异。

正式 D 的 A、B 每项还需 `evidence/hosted-d1-a-1.json` 这类脱敏回执。对应文件由 `goal.hosted_proof.path` 确定。总检核对作业、连接身份、正式模式、清理、任务与客户端、原始启动摘要、判题回执、服务窗口和账本摘要，禁止多次使用同一个托管作业。真实预演标记的材料不能用来关账。该文件只支持事后交叉检查，不替代现场核对。

## 对照重复提议与当轮输入

在受信 Mac 上对已记录的原生试次运行以下只读命令。目录来自受保护的试次记录，不能上传。检查器核对关账材料、服务端作业、审批、计量和每轮可见工具结果摘要。按函数名及原始参数内容的规范摘要寻找最近一次相同提议。比较该观察号与重复决策当轮的工具结果清单，并核对状态和实际可见输出摘要。只比较原始观察记录，不推断摘要里的语义、模型理解或使用情况。同一批动作没有中间模型输入，缺少任一可见输出也不能推断输出相同。

```sh
private="$(git rev-parse --git-common-dir)/mu-r34-r41-private"
python3 -IB benchmarks/diagnosis/repetition.py "$private/r34-d1-a-replacement-02b"
python3 -B benchmarks/diagnosis/test_repetition.py
```

[D1/A 的第三条记录](evidence/repetition-d1-a-3.json)两次重算逐字节相同。54 次重复中，上次结果本轮仍逐项可见的有 4 次，其中 3 次是拒绝，1 次成功。50 次不在当轮逐项结果里，其中此前成功 39 次、拒绝 11 次。53 次两次输出摘要相同，末尾 1 次没有后续输入可比。首次重复是请求 35 重提请求 31 的动作，34 号拒绝结果当时仍在输入中。因此“每一次重复都由上一次原始结果不可见造成”有反例。尚缺 B 对照与单因素实验，不据此选择 C。

## 交互耗时

`python3 -IB benchmarks/diagnosis/timing.py "$private/r34-d1-a-replacement-02b"` 按相同的试次、原始意图和轨迹摘要复核[不重叠时间段](evidence/timing-d1-a-3.json)。640590 毫秒中，70 个模型请求从预留到结算合计 139107 毫秒。审批意图落盘至下一个已确认边界，读取 93 次共 209610 毫秒，普通命令 28 次共 105111 毫秒，拒绝 57 次共 135077 毫秒。其余 51685 毫秒。边界包括通信、动作与下一条记录的准备，不能解释为纯网络延迟或人工等待。GitHub 运行耗时另计，不能再把这些区间加到作业总时长上。

用同样的只读命令传入 `"$private/r34-d2-a-02"`。D2/A 实测 [1061109 毫秒](evidence/timing-d2-a-1.json)，模型 215399，读取 508709，普通命令 112645，拒绝 163205，其余 61151。[128 次重复提议](evidence/repetition-d2-a-1.json)中 125 次缺少上一次的逐项结果，3 次仍有逐项结果。输出相同 126 次，变化 1 次，未观察 1 次。请求 36 首次重提请求 22 的动作，24 号原始观察不在本次逐项清单。两次输出相同。

核对拒绝反馈时先用 `diagnostic_driver.check_reviews` 匹配各轮，再比对私有投票规范摘要与公开回执的 `votes_sha256`。以请求号对应观察号，逐项比对工具名摘要和 `sha256(b'permission denied')`，保留无法确认的项。D1/A 拒绝 55 项 bash 和 2 项 read_file，57 项均收到同一 17 字节反馈。D2/A 拒绝的 48 项均为 bash，其中可证实模型看过同一反馈的有 47 项，最后一项无下轮。授权成功的普通命令也有大量重复，不能假设只有拒绝才导致重复。

## 从公开轨迹复核反证

原校验仅要求 counterevidence_sha256 是 64 位十六进制字符串，`python3 -B benchmarks/test_verify_goal.py -k test_formal_diagnosis_comparison_is_recomputed` 中替换为任意其他摘要未被拒绝。原合成夹具同样填了无关摘要，改为核对两个真实输入摘要和无重复时的空分组，再分别替换摘要和计数，两者都须拒绝。

`diagnose.compare` 为正式 A/B 各自绑定整份轨迹，并按提议摘要找最近一次相同动作。分开列同批次、上次结果为成功、拒绝、错误或未知。若重提该动作的恰好是第一次包含上次结果的请求，加后缀 `_first_shown_in_repeating_turn`。每组给出第一次的原始决策、观察及重提决策与观察号。没有后缀不代表当时不可见，能否在更晚的请求看到原始结果须核对私有记录。

D1/A 的 54 次中有 40 次上次成功，3 次恰在首次看到拒绝时重提，例为 31 → 34 → 35 → 39。D2/A 的 128 次中有 120 次上次成功，1 次恰在首次看到拒绝时重提，例为 71 → 72 → 73 → 74。由此能排除全部重复都来自拒绝，或全部重复都来自原始反馈缺失。两项都不能证明模型理解了反馈。`python3 -B -m unittest discover -s benchmarks/diagnosis` 与 `python3 -B benchmarks/test_verify_goal.py` 合计 54 项通过，私有检查结果与 D1、D2 已保存 JSON 逐字节相同。

## B 的历史查回与容量反例

这是等待 A 的独立判题时进行的**合成机制实验**。起因是 D1/A、D2/A 中既有上次成功的大结果被再次请求，也有拒绝结果仍可见时重复请求。已记录的只是输出长度、摘要、结果和后续可见性。不能把大结果一律当作某个文件的全文，也不能从中推断模型为何重读。此实验不选择候选，不构成正式 A/B 归因。

从 `git archive 586636efcf6f0d92157257146d277e3a0e4feb50` 解至独立空目录，在 Darwin arm64 采用目标第 5 节的完整 Release 配置，仅 `cmake --build "$b" --parallel 4 --target decision_peer`。`python3 -IB benchmarks/diagnosis/history_cost.py "$b/decision_peer"` 两次输出相同，[实测记录](evidence/history-b.json)含二进制、各请求与反馈的摘要，整体 SHA-256 为 `b5977a6e932d02f7f0967abb781f7cbead01c6539bf59e757a6ffb4880449534`。`python3 -B -m unittest discover -s benchmarks/diagnosis` 21 项通过。

同一 Chat 入口、文本、读权限和决策函数。只用当前请求中的观察取下一个文件名或所需答案。首个文件长 16384 字节，连续读取三份文件，要求返回首尾两份的末行。每对只改变 `--memory-keep-groups` 的值。对照前 3 个请求逐一同摘要。另做短文件、换词、额外决策与大批量反证。历史查回按当前 source_revision 和原始记录号进行。测试没有第二次读取文件。

| 同组条件 | 保留两组 | 保留三组 |
|---|---|---|
| 每轮一个文件，限 4 次 | 第 4 次只能取得历史结果，预算耗尽，未作答 | 第 4 次答对 KITE/OAK |
| 每轮 8 个文件，按 12288 字节生成同组大文件，限 5 次 | 第 4 次查历史，第 5 次答对 | 完成 24 次读取，准备第 4 次传输时触发 request_capacity |

省略参数与显式保留两组的短链观测相同。第 4 个请求分别为 4997 与 20433 字节。首文件缩为 64 字节时，默认设置从摘要中直接取得末行。允许第 5 次决策时，历史查回结果与原始观察的 SHA-256 一致，答对。把 KITE 换成 DUSK 后，三组版本答案同步改变。大批量两组版本实际发送 2884、103884、192608、186348、109603 字节，三组版本只发出前三个。故增加保留组数会在一组条件下减少一次决策，在另一组条件下失去继续工作的能力。实题预算和默认值未改变。

### D3 与基线汇总

对 `"$private/r34-d3-a-01"` 使用相同两条只读命令。[678253 毫秒](evidence/timing-d3-a-1.json)里面，模型 120343，读取 320231，命令 57321，拒绝 122243，其余 58115。53 个 bash 拒绝全部对应同一 17 字节反馈。[134 次重复](evidence/repetition-d3-a-1.json)中上次结果在逐项清单内 5 次、清单外 129 次，133 次可见输出相同、1 次不同。上次成功 116 次，上次拒绝 18 次，其中 3 次首次看到拒绝就重提，例如 21 → 23 → 24 → 26。

三份有效轨迹共 654 项工具观察，316 次完全相同的重复提议。上次成功 276 次、拒绝 40 次。304 次在当轮没有上次完整的独立工具结果，另有 12 次当轮仍可见。仅是重提时的观察，不能据此把所有重复都算作可省的调用。无效尝试缺乏完整材料，未补零。

### 重复提议间隔

[Host 计算保留组](../../../host/memory.c)时只数决策。同一批次的请求号可能横跨多项观察。以最近相同提议出现的决策序号之差计间隔，同批为 0。`diagnose.counterevidence` 从公开轨迹重算每种间隔的频数和首例，并纳入 A/B 对照摘要。复查用下列命令。`test_diagnose.py` 另含批内重复、批量回执和空轮，`benchmarks/test_verify_goal.py` 拒绝篡改间隔。

```sh
python3 -IB - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, 'benchmarks')
from diagnosis.diagnose import counterevidence, parse
for p in sorted(Path('docs/acceptance/r34-r41/evidence').glob('trace-r3[49]-d*.json')):
    rows = counterevidence(parse(p.read_bytes()))['turn_gaps']
    print(p.stem, {r['gap']: r['count'] for r in rows})
    print([r['first'] for r in rows if r['gap'] == 3])
PY
```

复核私有显示时，按 `repetition.inspect` 逐轮确认投票、显示与公开轨迹一致，`repeated(turns, views)` 整体摘要须与已保存的 `comparisons_sha256` 匹配。再以每个 `decision`、`origin` 在 `turns` 的序号差分组，和公开计数相等。以下箭头依次为原提议决策、观察、重提决策、观察。

| A | 间隔 0–2 | 间隔 3 | 更远 | 间隔 3 首例 | 间隔 3 中上次成功且输出未变 |
|---|---:|---:|---:|---|---:|
| D1 | 4 | 7 | 43 | 76 → 79 → 88 → 89 | 6 |
| D2 | 3 | 41 | 84 | 22 → 24 → 36 → 41 | 40 |
| D3 | 5 | 51 | 78 | 31 → 34 → 44 → 46 | 47 |

316 次中，距上次 1–2 轮的 12 次均仍显示原始结果，更远的 304 次均不再逐条显示。恰在默认窗口之外一轮的 99 次中，93 次上次成功且输出相同，5 次上次拒绝且输出相同，1 次成功后结果不同。另有 205 次间隔超过 3。不能据此断定增至 3 组就会减少 99 次，或假定摘要内没有足够线索。

### D1 的 A/B 逐项比对

以 `diagnose.compare(trace_a, trace_b, trial_a, trial_b)` 比较 A 第 3 次与 B 首试，结果规范摘要 `6b52d36c5baf19d69578341b6cd6565a3a312b883771e54752566469c93002a6`。首轮输入均为 7213 字节，摘要相等（`f23596de34c5` 开头）。首个偏差就是请求 1 的提议。两边最初两个 bash 均被拒绝，提议摘要均不同，请求 4 均遇到本地错误，观察 5 在请求 6 可见。A、B 的末次决策分别是 247、252，末次观察 249、254。两边均缺交付，独立核对终止为请求预算，单看工具轨迹定位不到模型为何没有完成。不可把首个随机差异解释为版本效果。

[B 的 70 次重提](evidence/repetition-d1-b-1.json)中 52 次上次成功，18 次上次拒绝。8 次仍能看到上次原始结果，其中 6 次是首次看到拒绝时就重提，如 104 → 105 → 108 → 110。62 次未逐项显示，间隔 3 的有 8 次，均上次成功，其中 7 次可确认输出相同，1 次没有最终展示可核对。首例 6 → 7 → 14 → 15 为重复列目录。54 次间隔更远。两边均有看过拒绝仍重提的情况。

[B 计时](evidence/timing-d1-b-1.json)总计 1038235 毫秒，模型 494198，读取 248594，命令 62516，拒绝 147869，其余 85058。模型时间比 A 增加 355091 毫秒。第 19、61、41、23 次调用各用 117614、84352、83259、68410 毫秒，合计 353635 毫秒，输出共 91543 token。四次均为原试次，不是补发。

### D2 的 A/B 逐项比对

`diagnose.compare` 规范摘要 `079e31ff37e59a8860803db17ac6528afc30672d5d549cb4e403c200393a6a8e`。首轮均为 5634 字节，摘要 `397a7b8443ea` 开头。请求 1 提议已有差异，两边均被拒。请求 3 的输入也已不同，A 的 4 和 5 分别读失败与本地错误，B 的 4 为本地错误。A 的末次决策和观察为 311、313，B 为 263、265。两者到达请求上限均无修改、无提交。第一个不同的模型提议早于任何工具反馈差异，不能归因于版本。

[B 重提 93 次](evidence/repetition-d2-b-1.json)，上次成功 71、拒绝 22。5 次仍见原始结果，其中 3 次刚看到拒绝仍重提。间隔 3 轮的 17 次中 15 次上次成功、2 次拒绝，全部输出相同。其余 71 次间隔更长。4 次相同提议的结果确实变化，包括 5 → 6 → 18 → 19，不能直接复用旧结果。[计时](evidence/timing-d2-b-1.json)共 670430 毫秒，模型 195491，读取 207156，拒绝 123804，命令 87596，其他 56383。

### 离线复查原始对照

`python3 -IB benchmarks/diagnosis/history_cost.py "$b/decision_peer" | cmp docs/acceptance/r34-r41/evidence/history-b.json -` 再次一致。正式 R39 控制的 `log_sha256` 指向这份 Darwin 合成记录。总检同时核对两项 Linux 首试的真实轨迹与这份独立控制，按原参数和动作检查两种停止原因。`python3 -B -m unittest discover -s benchmarks/diagnosis` 22 项、`python3 -B benchmarks/test_verify_goal.py` 34 项通过。把第 4 次改成第 3 次、把保留 3 改成 2、删除容量中断或改掉查回的答案都会被拒绝。

### D3 的 A/B 逐项比对

`diagnose.compare` 规范摘要 `0da9bbb51086b7c5fd03fabeeed088035ce026d735f7f41d0648039c756ac82f`。首轮均为 5757 字节，摘要 `a96276125695` 开头。两端请求 1 已提出不同 bash，均被拒绝。3 提议不同，均成功。A 的最后观察 301，决策 302 因动作上限未执行。B 的最后决策 282，观察 284，之后请求预算耗尽。均无修订、复测或提交。

[B 的 119 次重提](evidence/repetition-d3-b-1.json)中上次成功 102 次、拒绝 17 次。7 次原始结果可见，含两次刚看到拒绝仍重提。间隔 3 轮的 40 次中，35 次上次成功且输出相同，2 次成功但输出不同（含 3 → 4 → 9 → 10），2 次拒绝，1 次无展示可核。其余 72 次更远。[计时](evidence/timing-d3-b-1.json)共 645905 毫秒，模型 132799，批准读取 288026，命令 58859，拒绝 109110，其他 57111。每段包含对应往返与等待，不代表磁盘 I/O 净耗时。

### R39 结论

三对 [Linux 实题](evidence/b-diagnosis.json)在第一个工具提议就分歧，均未达到第一次实质修改。B 合计 593 项观察，282 次重提，20 次仍见上次原始结果，65 次间隔恰为三轮，197 次更远。三轮中 57 次上次成功且输出相同，4 次拒绝，2 次输出变化，2 次缺少后续展示。不能把全部重复归为遗忘。展示过拒绝也会重提，历史摘要仍可能包含所需信息，输出变化时再次查询可能合理。没有证据证明在某一次失败上丢失了一条特定事实，因果分类保留未知。

能够复现的窄问题是，当前输入刚好不再含所需的原始细节时，查历史多消耗一次请求，足以让有限决策链在答案前停止。Darwin 合成控制给出一次只改保留组数的干预及其反证。实题只提供发生位置和规模，尚未证明这个因素可以带来交付。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 对每对重算首个偏差、最近重复、末次状态、版本和账本，另验合成记录。关账时 `summary.diagnosis` 有三项，总检 PARTIAL，六个有效位置，另有两次获准替代的原始故障。
