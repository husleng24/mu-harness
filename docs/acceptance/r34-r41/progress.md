# R34–R41 执行进度

当前工作树为 `mu-harness`，分支 `main`。[PR #14](https://github.com/husleng24/mu-harness/pull/14) 合并前在 `mu-environment` 的 `refactor/environment-first` 分支执行。起点 d499d13，首次核对时工作树干净，无本轮历史。A 固定在 0735d53e7afc9754ead90e02f3c68e640028962c。目标见[验收约定](../../r34-r41-goal.md)，命令与限制见[报告](report.md)。

| 项目 | 状态 | 最后验证的产品 | 证据 | 尚缺 | 下一步 |
|---|---|---|---|---|---|
| R34 | PASS | 0735d53 | [双平台与观察对照](results.jsonl)、[原生写入](edits.md#回执复核)、[真实提交和独立判题](delivery.md#回执复核) | 无，见[首试两种口径](report.md#r34-关闭时的独立复核) | 保留 3 次有效失败和 2 次外部故障 |
| R35 | PASS | 586636e | [24 次 Linux 入口](evidence/b-entries.json)、[监督故障](evidence/b-guest-suites.json) | 无 | [F 复测已核对](report.md#双平台终验) |
| R36 | PASS | 586636e | [构建控制](evidence/b-r36.json)、[独立复验及原判据失败](independent.md) | 无 | F 与 B 为同一提交，已核对输入 |
| R37 | PASS | 586636e | [交付控制](evidence/b-r37.json)、[组件](repository.md) | 无 | [F 复测已核对](report.md#双平台终验) |
| R38 | PASS | 586636e | [跨平台核对](evidence/b-r38.json)、[双端清单](evidence/b-matrix.json) | 无 | [F 复测已核对](report.md#双平台终验) |
| R39 | PASS | 586636e | [三对实测及反例](diagnosis.md#r39-结论) | 无 | 保留未知项及大批量反例 |
| R40 | PASS | 378b267 与 586636e | [冻结记录](candidate.md#冻结-c)、[D1 替代](trials.md#d1-c-单次替代)、[D2](trials.md#d2-c-首试)、[D3](trials.md#d3-c-首试)、[V 三对及采纳决定](candidate.md#采纳决定) | 无，未采纳 C | [F 默认行为已核对](report.md#f-的原生-macos-结果) |
| R41 | WAITING | 586636e 选为 F，双平台已验 | [客户端](clients.md#托管-kvm-客户端实测)、[只读核验](joint.md#只读文件控制)、[最终版本核验](connection.md#最终-μ-版本与回执) | 缺 T1/Codex 有效结果、T2/T3 六项和总检 | [真实链路合成预检通过](trials.md#合并后复验)，[第五次替代已获准登记](trials.md#第五次替代登记)，待冻结服务窗口开放后派发 |

## 恢复检查

- 2026-12-29 在 `main` 的 `d84201b` 登记[仅限 T1/Codex 第五次的批准](evidence/authorization-t1-codex-5.json)。截至登记时未派发。原账本核对 25 条均已关闭、¥18.35649712 已核销、余 ¥11.64350288，无在途或预留。下一步运行 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"`，复核冻结窗口和费率、登记顺序、前序作业和临时分支 `3a05cb5`。仅在窗口内使用全新客机启动第五次，前四次已关账，旧动作及请求不得重放。T2/T3 顺序不变。

- 2026-12-29 `8ec4f60` 后将[并发读取预检](trials.md#第五次替代的条件检查)接入替代试次证据检查。原始登记表和正式结果未改。无新增批准时 `next_position` 拒绝第五次、拒绝第六次并阻止越过 T1。六组离线回归 37/427/395/27/19/3 全部通过。总检仍退出 1，17/24 有效，未新增费用或预留。恢复时先核对 `python3 -IB benchmarks/goal/codex_batch.py status "$private"`。若获第五次单独批准，按第 4 节关联原始试次、第四次中断和本次预检，复核服务条件与余额后才可派发。

- 2026-12-29 在 `main` 的 `642d82e` 恢复。合并后的树与 `269002e` 一致，交付版与研究版仍分开记录。本树的 4 个未跟踪 `.DS_Store` 和 5 份研究草稿均未改动。[合成作业](trials.md#合并后复验)已清理，无模型派发。25 条账本记录均已关闭，累计 ¥18.35649712，剩余 ¥11.64350288，无预留。第四次末项执行结果仍未知，关联的客机已销毁，禁止重放。总检 `PARTIAL`，有效 17/24。
  - `python3 -B benchmarks/test_verify_goal.py` 通过 37 项。`python3 -B -m unittest discover -s "$suite"` 依次检查 `benchmarks/goal`、`benchmarks/clients`、`benchmarks/diagnosis`、`tests/guest`、`tests/restricted`，分别通过 426、395、27、19、3 项。六组共 907 项通过。
  - 先运行 `python3 -IB benchmarks/goal/codex_batch.py status "$private"` 复核原账本。仅新授权可登记第五次替代，须绑定第四次中断和本次预检，核对冻结时段、模型、价格和预算后才能派发。尚未登记或启动第五次，不能跳过 T1/Codex。后续顺序为 T2 的 Pi、Codex、F，再到 T3 的 Codex、F、Pi，最后汇总并总检。

- 2026-12-29 **草稿 PR 交接。** 按最新要求，先提交并推送 `refactor/environment-first`，向 `main` 开草稿 PR，取代下文等终验后再提 PR 的安排。本次停在交接，不合并、不启动新试次。除原有 7 个未跟踪的 `.DS_Store` 外，交接前工作树干净。研究版 F 仍为 B（`586636e`），未采纳 C。产品 `9e81e2a` 的[双平台复验](report.md#草稿输入与交付复验)与 `c336cee` 的[试次统计](report.md#前-24-次尝试的判题与中断)分别保留。
  - 离线复核入口为 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`。退出 1，`PARTIAL`。R34–R40 已通过，R41 等待。24 次尝试覆盖 18 个预登记位置，17 次有效且均失败，7 次外部中断。缺 7 个有效结果，无法给出三端排名。含协议控制共 1267 次请求，25 条记录已关闭，实付 ¥18.35649712，额度余 ¥11.64350288，无预留。末次客机执行结果未知，客机已回收，不得重放审批、执行或模型请求。
  - 若另行恢复，先在持有原账本的环境中运行 `python3 -IB benchmarks/goal/codex_batch.py status "$private"`，复核未决效果和预算。T1/Codex 第四次已消耗原批准，后续真实链路合成预检未通过。仅在预检通过且取得新的单次替代授权后才可登记下一次试验。其后按 T2 的 Pi、Codex、F 和 T3 的 Codex、F、Pi 顺序补测，再生成汇总并重跑总检。

- 2026-12-29 `a74e8c9` 后按目标第 4 节复核[前 24 次尝试](report.md#前-24-次尝试的判题与中断)。未判题的组不再显示零回归或零上下文中断，拒绝把活动耗时或审批数填入无观察的计量事件。核对 `fde2a47` 原行号，第四次中断发生在 `reply(decision)` 等候下一帧。六组离线实测 37/425/395/27/19/3 全通过。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 仍返回 1，17/24，7 次无效，账本 25 条已关闭，¥18.35649712，无未决扣费。远端作业均终止。下一步先核对 `python3 -IB benchmarks/goal/codex_batch.py status "$private"`，待真实路径预检通过及单次替代获准后再登记。

- 2026-12-29 `9e81e2a` 交付修正的[两端复验](report.md#草稿输入与交付复验)均通过，Linux [f37538b](https://github.com/husleng24/mu-harness/actions/runs/52339677319/job/161879493319) 已核对七台客机，macOS 原生四组全部通过，输入一致。末次合成预检 [772750c](evidence/runner-codex-batch-5-attach2.json) 再次在首个应用报文之前停止，作业取消并清理，私钥删除。`python3 -IB benchmarks/goal/codex_batch.py status "$private"` 核对 25 条已关账记录，无预留或待扣，1267 请求含控制 ¥18.35649712，余 ¥11.64350288。不得重放旧授权或效果。六组 34/425/395/27/19/3 全通过。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 返回 1，17/24 有效，另 7 次无效。原批准已用完，等待新的 T1/Codex 单次替代授权及真实合成预检，两者齐备后才能登记和派发。然后按 T2 Pi/Codex/F、T3 Codex/F/Pi 实测，汇总并总检。仅在完整验收后推送交付分支、提 PR 并通过检查后合并。保留 7 个原有未跟踪 .DS_Store。

- 2026-12-29 `ba53208` 后在旧二进制停住小窗进程，让已输入文本和回车与放大重叠，稳定触发 `origina!` 断言。原普通用例保留。修改后按原有小窗规则消费待处理的输入，直至收到 `MU_KEY_IDLE` 再恢复草稿，期间仍处理取消和粘贴分隔符。Mac `ctest -R '^restricted_draft$' --repeat until-fail:40` 和 `ctest -R '^restricted_'` 分别通过 40 次及 3 组。下一步按新提交复验 550 个输入，研究版本 F 不变。

- 2026-12-29 `b03d46c` 的[交付版原生记录](evidence/pr-darwin.json)已按 Git 内容重算。合成 D1 [0f88609](evidence/runner-codex-batch-5-endpoint.json) 在创建临时地址时超时，未发布 ready，已清理，零计费。离线 [8daee3d](evidence/pr-linux-initial.json) 未通过 `restricted_draft`。保留原始失败，在 [f1535d4](https://github.com/husleng24/mu-harness/actions/runs/52338833272/job/161876567320) 对同一输入加行号和 40 次压力对照。Mac 通过 40 次普通复测，刻意让放大和排队回车交错时复现提前打开审核。待修正和另行复验。

- 2026-12-29 `7f91232` 后已核对 F 与交付前产品代码相同。单独修正受限启动授权显示、目录扫描内存与完整构建命令时限的说明。旧实现对 CLI/TUI 默认上限和宽目录三项断言失败，修改后 `ctest -R '^restricted_'` 三组通过，另在干净原生 macOS 目录实跑 67/21/32/3 项。550 个输入已逐项与独立副本比对。产品交付修正不回填冻结 F 的研究记录，下一步从提交重算输入摘要，独立报告 Linux 复验范围。

- 2026-12-29 `5ed2567` 后，Mac 本地 262144 字节固定回复的第 3–6 段同时注入 EOF，完整重组通过。公开 D1 合成预检 [37b49ce](evidence/runner-codex-batch-5-attach.json) 首次连接前五次握手均 EOF，未发送应用报文，已取消、清理。再以独立端点 [0f88609](https://github.com/husleng24/mu-harness/actions/runs/52337378835/job/161871586045) 复验。两次仅允许离线合成报文，不派发模型，不解封任务。下一步核对 `r41-codex-batch-06` 的回执与清理。

- 2026-12-29 `39f9434` 后[四路握手对照](trials.md#并发握手对照)先失败再通过，六组共 903 项通过。仅改本机握手失败后的排队，不增加连接数、补读数或派发。当前仍为 17/24，无新费用。须单独核对下一次授权、合成预检和登记，不能复用已消耗的许可。

- 2026-12-29 `fde2a47` 后 [T1/Codex 第四次](trials.md#t1codex-尾部分段中断)已中断、清理、独立复核和关账。`diagnostic_driver.py status` 核对 25 条已关闭记录，1267 次请求、¥18.35649712，余 ¥11.64350288，零预留。末次客机执行结果未知，不得重放。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 返回 1，有效 17/24，外部无效 7 次。下一步复现并发读取失败。原替代授权已用，须新授权及预检才能派发。其他工作树及本树 7 个未跟踪 .DS_Store 均未修改。

- 2026-12-28 `7c9753e` 后 [bd77f90](evidence/runner-t1-codex-4-attach2.json) 再次首次握手 EOF，0 发送、0 预留，无启动回执或审批，取消并确认回收。`ready` 写入后约 119 秒正式驱动停止，同一临时地址随后两次仅外层 TLS 握手成功。改为在加载账户前检查已验证的 `ready.json`、主机证书和握手可达性，失败即不派发。相同 `trial=4` 准备 [942bc69](https://github.com/husleng24/mu-harness/actions/runs/52328670780/job/161841750299)，查 `r41-t1-codex-08`，准备编号不计为派发。

- 2026-12-28 `12d0d93` 后 [c52573d](evidence/runner-t1-codex-4-attach.json) 外层首次握手连续 6 次 EOF。0 个 HTTP 应用请求、0 个审批和预留，未到启动验收。已取消并确认回收，账本未改。相同 `trial=4` 重新准备 [bd77f90](https://github.com/husleng24/mu-harness/actions/runs/52327880806/job/161839013619)，查 `r41-t1-codex-07`。合并评审发现默认输出上限显示零、目录一次列举和完整构建时限注释三处问题。已在独立 12d0d93 副本对照，待正式试验后单列交付复验，不改已冻结评测输入。

- 2026-12-28 `306ddfa` 后启动临时分支 `c52573d` [52327151273](https://github.com/husleng24/mu-harness/actions/runs/52327151273/job/161836508154)。核对 `r41-t1-codex-06` 与受保护账本 `trial=4`，没有额外的替代授权。

- 2026-12-28 `b45df22` 后 [D1 保存分段预检](trials.md#t1codex-保存分段预检)已验收。按用户本次回复只登记 T1/Codex 第 4 次。`status` 账本含 23 次正式尝试及一条独立控制，预留和未决为零，余 ¥11.78442776。`r41-t1-codex-06` 已通过原准入与执行树核对。

- 2026-12-28 `90d852b` 后补强总检的双平台矩阵复核。以前同时改 F 清单与报告后可漏掉 `restricted_entry`，也可能漏报两端源码摘要不同。现复核 F 的平台输入摘要与文件数、对 B Release 和 A Debug 的逐名覆盖和新增项。`python3 -B benchmarks/goal/test_registered_inputs.py` 六项通过，实际 F 两端 550 个文件一致，正式试次、产品和费用未改。

- 2026-12-28 `c555626` 后 [T1/Codex 第 3 次中断](trials.md#t1codex-第三次中断)已关账。用户授权在独立复核、修复和预检通过后再追加一次同条件替代，原 ¥30 总上限，余 ¥11.78442776。`fac8313` 已回收，控制加正式共 24 条已关闭，仍为 17/24 有效。临时分支 `3f1bbc8` 的[固定响应中断预检](https://github.com/husleng24/mu-harness/actions/runs/52326047205/job/161832711519)使用 `r41-codex-batch-04`。用户另要求全部验证结束后推送面向 main 的 PR，检查无误再合并，尚未执行。

- 2026-12-28 `9ce7262` 后 [573ef07](evidence/runner-t1-codex-3-prepare.json) 取公开镜像清单遇限流。日志 `Verifying public image manifest` 后等待 15、30、60 秒，`Study stages none`。没有启动回执、审批、模型预留或派发。临时文件清理成功，Mac 端点私钥已删除。受保护账本仍有 23 条关闭，余 ¥11.81491048。按目标第 4 节保留相同试次号，重新准备 [fac8313](https://github.com/husleng24/mu-harness/actions/runs/52323266943/job/161823136700)，核对 `r41-t1-codex-05` 与 `trial=3`。

- 2026-12-28 `7b6bd69` 已按第 3 次启动 [52322346413](https://github.com/husleng24/mu-harness/actions/runs/52322346413/job/161820018402)。临时分支 `573ef07`。恢复时核对 `r41-t1-codex-04`、`started.json`、受保护账本及托管状态，不因等待中断重发。

- 2026-12-28 `d461e37` 后，D1 预检通过并确认回收。已[登记 T1/Codex 第 3 次](trials.md#t1codex-格式预检)。本地合成测试原来把新增的推理项当成第四个工具调用，现单独核对推理项、三个调用及逐个遗漏时的拒绝。总检套件 34、421、392、27、19、3 项通过。核对账本、服务费率、`r41-t1-codex-04` 和固定树后按 `trial=3` 启动。只允许这一项追加替代。

- 2026-12-28 `03181a6` 后，[协议检查](connection.md#codex-返回格式核对)已核对 1 个未派发预留和 1 个已计费响应。正式 22 次和 1 个独立控制已关账，1209 请求共 ¥18.18508952，余 ¥11.81491048，无预留与未决。公开 D1 合成回送预检 [52320847605](https://github.com/husleng24/mu-harness/actions/runs/52320847605/job/161814968646) 在临时分支 `0f77683` 启动，查 `r41-codex-batch-03` 的 `control.json` 与托管关闭回执。T1/Codex 第 3 次还未登记。

- 2026-12-28 `ba04054` 后已复核 [52316953438](evidence/runner-t1-codex-2.json) 清理、原始账本与调用栈。`diagnostic_driver.py status "$private"` 应为 22 个已关闭，1208 个请求 ¥18.18399752，余 ¥11.81600248，无预留或未决。临时分支 `faef9cd`。用户允许独立合成协议检查至多两次，且仅在证明外层故障、修复并预检通过后允许 T1/Codex 再追加一次等条件替代。全轮仍限 ¥30，当前没有第 3 次登记。

- 2026-12-28 `d956e87` 已核对 T1/Codex 第 2 次的原始记录、授权、账本、费率、执行树和校准输入。仅在临时分支 `faef9cd` 启动 [52316953438](https://github.com/husleng24/mu-harness/actions/runs/52316953438/job/161801536353)，核对 `r41-t1-codex-03` 的 `started.json` 和第 2 次账本后再续做。目录编号包含一次未派发准备，计量始终用 `trial=2`。

- 2026-12-28 `12ce2af` 后用户明确授权继续。只为 `R41/T1/Codex` 登记第 2 次，关联原无效记录 `d65ad886` 和已通过的合成预检 `84a64839`，不增加 ¥30 总上限。历史 21 次全部对账，余额 ¥11.81917552，未决与预留为空。临时分支前序 `270def6`。`next_position` 按第 2 次通过，未重算之前的分母。

- 2026-12-28 `25458c8` 后只做了离线修订链接和调度树校验，889 项通过。[恢复步骤](trials.md#t1codex-恢复入口)。`status` 21 次关账，¥18.18082448 已核销，无在途费用。总检查退出 1，7 个有效结果和汇总缺失。没有新增授权、远端变更或付费调用。

- 2026-12-28 `40a57bd` 后[修正后的 D1 合成验证](connection.md#codex-同批回调)通过，作业 `52275089401` 已确认回收。已登记[首试中断](trials.md#t1codex-中断复核)。唯一账本 21 次全关，17 有效、4 外部无效，1207 请求、¥18.18082448，余额 ¥11.81917552，无预留和未决。远端 `270def6`，无在途作业。T1/Codex 替代未经单独授权不得放行。其后依次 T2/Pi、Codex、F，T3/Codex、F、Pi。

- 2026-12-28 `f1db453` 后公开 D1 报 `competing`，与正式回调相同顺序，已回收。更改外层同时就绪调度后[再次合成验证](connection.md#codex-同批回调)，`270def6`，作业 `52275089401` 和 `r41-codex-batch-02`。正式样本仍无替代，未派发。

- 2026-12-28 `490882a` 后[三提议合成复现](connection.md#codex-同批回调)启动，查 `gh run view 52274263682 -R husleng24/mu-harness`、`r41-codex-batch-01`。正式账本有未关闭试次。`codex_batch.py status "$private"` 只读上次中断，不能恢复正式派发。

- 2026-12-28 `7e17542` 后 [T1/Codex 首次派发中断](trials.md#t1codex-首次派发中断)。作业 `52272242168` 已清理。`r41-t1-codex-02` 和受保护账本有 1 个已结算请求、4 条放行记录，确认销毁端点。余额 ¥11.81917552。原始效果缺失，未登记有效结果或替代。禁止新首试和自动补跑。用公开 D1 离线复现调度问题。

- 2026-12-28 `e3d1d98` 后 [T1/Codex 首次准备](trials.md#t1codex-准备中断)停在外部 TLS 握手，未派发，已确认清理。复核账本、费率后用 `409fe85` 再准备，检查 `gh run view 52272242168 -R husleng24/mu-harness` 和 `r41-t1-codex-02`。

- 2026-12-28 `1126dc3` 已关账 T1/F 和 T1/Pi，剩余 ¥11.82643552，预留 0，未决为空。临时分支最后 `22bfcf9`，作业已结束。T1/Pi 的 1825 秒超过当前窗口余时。下一登记窗口 UTC 10:00 起先复核模型、费率与 `status`，T1/Codex 仍使用 `clients-t1 B`，随后按原顺序测 T2、T3。

- 2026-12-28 [T1/Pi 首试](trials.md#t1pi-首试)已核对，`diagnostic_driver.py audit` 通过。关账 17/24 有效，1206 请求、¥18.17356448，关账时无未决。剩 7 项。

- 2026-12-28 [T1/F 首试](trials.md#t1f-首试)已核对，`diagnostic_driver.py audit` 通过。关账 16/24 有效，1136 请求、¥17.89777652，关账时无未决。剩 8 项。已启动 [R41/T1/Pi](https://github.com/husleng24/mu-harness/actions/runs/52228511055/job/161510652260)，复核 `r41-t1-pi-01` 与项目账本后续做。

- 2026-12-28 `6b3ed84` 后 [T1/F 第一次准备中断](trials.md#t1f-准备中断)，账本无该位置派发，已清理。复核价目与原条件后启动 `db4c5e9`，以 `gh run view 52221860858 -R husleng24/mu-harness`、`r41-t1-f-02` 和唯一账本核对。有首个模型派发即记首试，不自动补跑。

- 2026-12-28 `d08322c` 后[重新校准 T1](trials.md#t1-重新校准)通过。远端临时分支 `5306e03`，无在途作业。`diagnostic_driver.py status` 已关账 18 次、1066 请求、¥17.55922176，预留 0，无未决。`verify_goal.py` 返回 1，缺 T 九项及汇总。按原授权与冻结时段复核费率，在 T1 使用已校准的 `clients-t1 B`，T2/T3 使用 `clients B`。

- 2026-12-28 `fa32611` 后[第八次定位](connection.md#t1-收集副本的生存期)见空间不足。原判题失败照录。`5306e03` 在全新客机验证释放临时收集目录，核对 `gh run view 52212920108 --repo husleng24/mu-harness` 和 `r41-t1-calibration-03`。尚无 T 模型派发，余 ¥12.44077824，无在途扣费。

- 2026-12-28 `05f9f55` 后 T1 定位至补丁收集后、原验证器确认退出前。诊断期间改写脚本的路径已弃用，前次作业已清理。`0f5e0ee` 已启动[原判题后检查](connection.md#t1-参考修复检查)，核对 `gh run view 52211166853 --repo husleng24/mu-harness` 和 `r41-t1-grade-probe-08`。¥12.44077824 可用，无在途扣费。

- 2026-12-28 `0c8950a` 后核实 T1 定位在 `assembled` 之后失败，已清理。`043d0b9` 已启动[客机内阶段核对](connection.md#t1-参考修复检查)，用 `gh run view 52210012222 --repo husleng24/mu-harness` 核对 `r41-t1-grade-probe-07`。无付费请求，余 ¥12.44077824。

- 2026-12-28 `5be020c` 后 T1 在拉取清单时受限流，已清理。六组回归 34、406、389、27、19、3 项均通过。保持同一诊断树，`58e9a1f` 已启动，核对 `gh run view 52208782902 --repo husleng24/mu-harness` 与 `r41-t1-grade-probe-06`。总检仍为 `PARTIAL`，无预留，余 ¥12.44077824。

- 2026-12-28 `e074c69` 后 T1 第四次定位失败并回收，未判断具体失败阶段。[新增固定阶段标记](connection.md#t1-参考修复检查) `41dad81` 已启动，核对 `gh run view 52208086793 --repo husleng24/mu-harness` 和 `r41-t1-grade-probe-05`。无模型请求，余 ¥12.44077824。

- 2026-12-28 `f2650df` 后 T1 第三次定位无回执、已清理。[修正归档位置的定位作业](connection.md#t1-参考修复检查) `d2375d1` 已启动。核对 `gh run view 52206477645 --repo husleng24/mu-harness` 与 `r41-t1-grade-probe-04`。实测历史仍为 18 条，余 ¥12.44077824。

- 2026-12-28 `d477e6c` 后核实 T1 的三处标记为构建失败汇总，诊断已回收。[第三次定位](https://github.com/husleng24/mu-harness/actions/runs/52205517169/job/161436992960)对应 `r41-t1-grade-probe-03`，`gh run view 52205517169 --repo husleng24/mu-harness`。完成 [F 源码和合同复查](report.md#f-与-a-交付前复核)。六组 34、404、389、27、19、3 项通过。无正式 T 请求，余 ¥12.44077824。

- 2026-12-28 `bc66b31` 后 [T1 参考分类](connection.md#t1-参考修复检查)重现同一得分。已核回执和临时文件清理，拒绝用该结果校准。首次定位时六组 34、401、389、27、19、3 项通过。待核对 `5d48031` 的 `r41-t1-grade-probe-02`，`gh run view 52204350964 --repo husleng24/mu-harness`。仍无 T 试次，余 ¥12.44077824，无付费预留。

- 2026-12-28 `08fc67c` 后 T1 的参考修复未通过，已清理，[拒绝记录](evidence/rejected-t1-1.json)不计分。`0aabdbb` 已启动单独的[非计分定位](https://github.com/husleng24/mu-harness/actions/runs/52203322834/job/161429934530)，用 `gh run view 52203322834 --repo husleng24/mu-harness` 与 `r41-t1-grade-probe-01` 核对。T1–T3 尚无正式请求，不放行付费，余 ¥12.44077824。

- 2026-12-28 `3810d68` 后 T2、T3 校准均已通过并回收，目标测试分别 0→59 和 0→47，原有测试均全过。T3 查询计时时单作业 API 两次 EOF，改取同一运行的 jobs 列表中同一作业，不重跑。T1 仍在执行，`gh run view 52202105649 --repo husleng24/mu-harness`。实测账本无变化。总检 `PARTIAL`，尚缺 T1 校准与九次实测。

- 2026-12-28 `b518741` 后核实 T1 首次准备受镜像源限流，已清理。保持同一判题输入，待核对 [T1 第二次准备](https://github.com/husleng24/mu-harness/actions/runs/52202105649/job/161426043164) `r41-t1-calibration-02`。T2、T3 的前次作业继续，见[执行记录](trials.md#t-判题控制)。无预留和未决推理，余 ¥12.44077824。

- 2026-12-28 `a29e42d` 后总检的 `native_controls` 和 `holdout_ready('T')` 通过，启动独立校准 [T1](https://github.com/husleng24/mu-harness/actions/runs/52201332710/job/161423575520)、[T2](https://github.com/husleng24/mu-harness/actions/runs/52201396136/job/161423778433)、[T3](https://github.com/husleng24/mu-harness/actions/runs/52201462983/job/161423987299)。各看 `gh run view <run> --repo husleng24/mu-harness` 和 `r41-t<N>-calibration-01` 的就绪、判题、临时文件清理回执，未核对前勿重跑。仅复用公共工具，T 不做跨作业缓存。无计费，余 ¥12.44077824。

- 2026-12-28 `73552f3` 后 [D1 Pi 合成控制](report.md#r41-两轮接线)通过。两次反馈，允许一次，拒绝一次，第三次预留被拒。TLS 1.3 共 13 次交换，未改仓库，已清理。实测计费仍为 1066 次 ¥17.55922176，无预留，无未决，余 ¥12.44077824。同一导出树的三端控制齐备，可按 `calibration_driver.py` 检查 T1–T3。

- 2026-12-28 `8930412` 后 [D1 F 合成控制](report.md#r41-两轮接线)通过。两次反馈，允许一次，拒绝一次，第三次预留被拒。TLS 1.3 共 13 次交换，未改仓库，已清理。实测计费仍为 1066 次 ¥17.55922176，无预留，无未决，余 ¥12.44077824。已启动 [D1 Pi 接线](https://github.com/husleng24/mu-harness/actions/runs/52200733773/job/161421677038)，用 `gh run view 52200733773 --repo husleng24/mu-harness` 核对，不重复提交。

- 2026-12-28 `8a41c60` 后 [D1 Codex 合成控制](report.md#r41-两轮接线)通过。两次反馈，允许一次，拒绝一次，第三次预留被拒。TLS 1.3 共 15 次交换，未改仓库，已清理。实测计费仍为 1066 次 ¥17.55922176，无预留，无未决，余 ¥12.44077824。已启动 [D1 F 接线](https://github.com/husleng24/mu-harness/actions/runs/52200625526/job/161421338883)，用 `gh run view 52200625526 --repo husleng24/mu-harness` 核对，不重复提交。

- 2026-12-28 `dcf76f0` 后第十一次合成定位已确认清理。更新客机目录和前台反馈，重算两项客户端驱动摘要。六组离线检查 34、399、389、27、19、3 项通过，差异检查通过，总检 `PARTIAL`，15/24 有效，尚未解封 T。`5475066` 已启动 [同输入 Codex 作业](https://github.com/husleng24/mu-harness/actions/runs/52199937054/job/161419164312)。用 `gh run view 52199937054 --repo husleng24/mu-harness` 核对 `r41-control-codex-03`，勿重复启动。无付费或预留，实测累计 ¥17.55922176，余 ¥12.44077824。

- 2026-12-28 `c7cf41b` 后确认第十次定位的两个目录已提供，挂载准备到另一目标后退出，清理通过。`7162e2a` 已启动 [后续检查](https://github.com/husleng24/mu-harness/actions/runs/52198249488/job/161413775254)。用 `gh run view 52198249488 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-11`。余额 ¥12.44077824，无预留和外部推理。

- 2026-12-28 `64b5c3f` 后复现诊断状态行与保留字段冲突，清理通过。`90714e3` 已启动 [后续检查](https://github.com/husleng24/mu-harness/actions/runs/52197660327/job/161411839598)。用 `gh run view 52197660327 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-10`。余额 ¥12.44077824，无预留和外部推理。

- 2026-12-28 `b4bcd6c` 后确认 Bubblewrap 准备阶段标记对应 `/src/.agents`，清理通过。`80f4317` 已启动 [后续检查](https://github.com/husleng24/mu-harness/actions/runs/52197346646/job/161410804101)。用 `gh run view 52197346646 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-09`。余额 ¥12.44077824，无预留和外部推理。

- 2026-12-28 `4e33b3e` 后确认 Codex 的 `EROFS` 错误来自合成任务，退出结果不完整，清理通过。`98bedc5` 已启动 [后续检查](https://github.com/husleng24/mu-harness/actions/runs/52196741872/job/161408868735)。用 `gh run view 52196741872 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-08`。余额 ¥12.44077824，无预留和外部推理。

- 2026-12-28 `f63b903` 后空目录对照阴性，已确认清理。`1ece820` 已启动 [原始目录定位](https://github.com/husleng24/mu-harness/actions/runs/52195900947/job/161406177583)。用 `gh run view 52195900947 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-07`。实测账本无新增费用、无预留，仍余 ¥12.44077824。

- 2026-12-28 `282e92e` 后排查定位到只读文件系统错误，无执行终态。先前作业清理完毕。`e595a31` 已启动 [空目录同题对照](https://github.com/husleng24/mu-harness/actions/runs/52195139950/job/161403744194)。用 `gh run view 52195139950 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-06`。无计费、无预留，仍余 ¥12.44077824。

- 2026-12-28 `4d707e5` 后复现后置回调没有对应执行状态。未收到命令退出回执，未登记通过。上个作业清理完成。`38e9ad0` 已启动 [核对合成错误类别](https://github.com/husleng24/mu-harness/actions/runs/52194488429/job/161401635770)。用 `gh run view 52194488429 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-05`。余额仍为 ¥12.44077824，无付费请求在途。

- 2026-12-28 `62874ec` 后定位作业因导出目录选择错误，旧配置在开始前被拒绝，作业取消和清理均确认。无付费，余额 ¥12.44077824。`3749828` 已启动 [更正目录后的非计分定位](https://github.com/husleng24/mu-harness/actions/runs/52193859538/job/161399634655)。用 `gh run view 52193859538 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-04`。

- 2026-12-28 `9507b79` 后 Codex 的配置控制推进到审批回复后中断，客机清理完成，未计入接线。`bffa86d` 已启动 [审批后定位](https://github.com/husleng24/mu-harness/actions/runs/52193310362/job/161397885465)。用 `gh run view 52193310362 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-03`。全轮仍余 ¥12.44077824，不派发付费请求。

- 2026-12-28 `b5f69e0` 后修正 macOS 子进程加载同名 `test_transport` 导致错误模块的回归。重放 `(cd benchmarks/goal && python3 -B -m unittest test_transport.Gate.test_hard_stop test_transport.Gate.test_metered_protocols test_control_driver)`，之前 1 错误 1 失败，明确限定模块后 5 项通过，重命名的客户端测试 13 项通过。六套回归 34、399、375、27、19、3 项均通过，`git diff --check` 通过。Codex 的 `52192703689` 仍需核对，先检查 `r41-control-codex-02`，不要重复启动。未改测量输入，¥12.44077824 可用。

- 2026-12-28 `2fda74a` 后第二次定位确认登录 shell 快照无匹配授权，停止且已清理。只在客机 Codex 配置禁用自动快照。旧 μ、Pi 两个非计分控制[归档](evidence/pre-snapshot/registration.json)，须在新树重新验证。实测账本无变化，余 ¥12.44077824，无预留，无未决。`abea81c` 已启动 [同输入 D1 Codex 验证](https://github.com/husleng24/mu-harness/actions/runs/52192703689/job/161395938955)。用 `gh run view 52192703689 --repo husleng24/mu-harness` 核对 `r41-control-codex-02`。

- 2026-12-28 `e39605d` 后首次非计分定位复现 Codex 在出现 shell 请求、尚未观察到钩子时中断，已清理。`test_control_driver.py` 3 项通过，覆盖独立复核拒绝诊断记录。总检 `PARTIAL`，15/24 有效，无预留，¥12.44077824 可用。`3187bb5` 已启动 [第二次固定标记定位](https://github.com/husleng24/mu-harness/actions/runs/52191974100/job/161393583614)。用 `gh run view 52191974100 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-02`。

- 2026-12-28 `ebebd6f` 后 [Codex 接线](connection.md#codex-d1-接线排查)在合成回包时中断，已清理，没有模型调用。`f6abe31` 已启动 [无计分定位作业](https://github.com/husleng24/mu-harness/actions/runs/52191323698/job/161391483964)。用 `gh run view 52191323698 --repo husleng24/mu-harness` 核对 `r41-control-codex-probe-01`。 T 尚未解封。唯一账本仍余 ¥12.44077824，无预留或未决。

- 2026-12-28 `b770ecb` 后 [D1 Pi 合成控制](report.md#r41-两轮接线)通过。两次反馈，允许一次，拒绝一次，第三次预留被拒。TLS 1.3 共 13 次交换，未改仓库，已清理。实测计费仍为 1066 次 ¥17.55922176，无预留，无未决，余 ¥12.44077824。`a3dac2b` 已启动 [Codex 控制](https://github.com/husleng24/mu-harness/actions/runs/52190610389/job/161389196724)。用 `gh run view 52190610389 --repo husleng24/mu-harness` 核对 `r41-control-codex-01`。

- 2026-12-28 `79d7425` 后 [D1 F 合成控制](report.md#r41-两轮接线)通过。两次反馈，允许一次，拒绝一次，第三次预留被拒。TLS 1.3 共 13 次交换，未改仓库，已清理。实测计费仍为 1066 次 ¥17.55922176，无预留，无未决，余 ¥12.44077824。`f72375f` 已启动 [Pi 控制](https://github.com/husleng24/mu-harness/actions/runs/52190054253/job/161387395955)。用 `gh run view 52190054253 --repo husleng24/mu-harness` 核对 `r41-control-pi-01`。

- 2026-12-28 `e8f6133` 后 F 首次接线停在端点启动前。确认清理，无模型调用。[公开快照预检](connection.md#公开快照预检)记录失败、复现和最小修改，六套离线回归 855 项通过。新树仅替换受限客机打包时的快照读取，已在 `76b2a1a` 启动[第二次合成控制](https://github.com/husleng24/mu-harness/actions/runs/52189428581/job/161385395046)。核对 `gh run view 52189428581 --repo husleng24/mu-harness` 与 `r41-control-f-02`，不重复启动。¥17.55922176 已核销，余 ¥12.44077824，无预留。

- 2026-12-28 `f9ce456` 后在 `mu-environment` 复核 F 终验。保留 Linux 两次失败，修正一次性客机的工具链布局后仓库套件通过，未改产品。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 返回 `PARTIAL` 退出 1，首缺 F 接线，15/24 有效。余额 ¥12.44077824，无预留，无未决。`1c9880a` 的 [D1 F 合成接线](https://github.com/husleng24/mu-harness/actions/runs/52189003148/job/161384006487)在原临时分支启动。用 `gh run view 52189003148 --repo husleng24/mu-harness` 和 `r41-control-f-01` 核对两轮反馈与回收，无需模型凭据。只保留原有 Finder 文件未跟踪。

- 2026-12-28 `0c2d709` 后 V3/C 的 70 个请求和 15 条命令重审通过。总检 `PARTIAL` 退出 1，18 条记录含 3 条外部无效，15/24 位置有效，均失败。原始首试 13 有效、2 无效，915 次 ¥15.47355656。含替代共 1066 次 ¥17.55922176，零预留，无未决，剩 ¥12.44077824。总检选择 B，R40 负结果通过。`python3 -IB benchmarks/goal/final_matrix.py "$new_folder"` 在原生 Mac 已启动。临时分支 `0c08467` 的[离线作业](https://github.com/husleng24/mu-harness/actions/runs/52187134160/job/161378039902)已进入断网客机。只复用公共依赖，未启用试次传输。下一步查 `gh run view 52187134160 --repo husleng24/mu-harness`、核对收据并审查两端结果，不启动 T。

- 2026-12-28 `6d42e4d` 后 V3/B 已关账，`diagnostic_driver.py audit` 通过。原测试 2/2，目标 0/78，无编辑、提交或回归。总检 `PARTIAL` 退出 1，17 条记录含 3 条无效，14 个有效位置均失败，余 10。996 次已核销 ¥16.76087768，余额 ¥13.23912232，无预留。核实[服务条件](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、单次 ¥5.24288 预留和输入后，`R40/V3/C` 在 `r40-v3-c-01` 启动[原临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52184863734/job/161370718017)。`83cc717` 只切换 C 的三份实现文件、摘要与身份绑定。先 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 核对在途、凭据清理及原始记录，不得重复启动。

- 2026-12-28 `6d0c493` 后按总检更新报告首页的原始首试与含替代统计，补充双平台、对照和计时复验命令。原计时器只接受 μ，Pi、Codex 的回执保有完整的脱敏派发序列。`python3 -B -m unittest discover -s benchmarks/diagnosis` 先复现三个拒绝，再按客户端分别与账本流核对，27 项通过，未注册位置和跨端混用继续拒绝。`python3 -IB benchmarks/diagnosis/timing.py "$private/r40-v2-b-01" | cmp - docs/acceptance/r34-r41/evidence/timing-v2-b-1.json` 退出 0。V3/B 正在连接原作业，先看原进程和账本，勿重复派发。

- 2026-12-28 `7e4722f` 后 V2/B 账本及独立判题收齐，`diagnostic_driver.py audit` 通过。V2 两版均未交付，原测试 295/295，目标 0/24。V2/B 后总检 `PARTIAL` 退出 1，16 条记录含 3 条外部无效，13 个有效位置全部失败，余 11 个位置。926 次已核销 ¥16.21236164，零预留，余额 ¥13.78763836。`R40/V3/B` 已通过顺序、题目、[费率](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)和 ¥5.24288 单次预留检查。`r40-v3-b-01` 已启动[原临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52183031066/job/161364739229)，`d467cdd` 只改作业前序绑定与一次性证书摘要。先 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 核对在途状态及原始账本，不得重复派发。

- 2026-12-28 `4a05f2e` 后 `python3 -B -m unittest discover -s benchmarks/goal -p test_cli_session.py -k reviewed_commit` 通过。原合成编辑用 shell 重定向，依约被拒；改用已批准范围内的格式化命令作为合成样例。Pi、Codex 各沿用真实回调协议，单列 Git 批准，验证独立提交评分、反向到达的 Codex 回执、篡改顺序与编辑计数。未增加命令权限，未触发真实客户端或服务。六套回归 34+396+375+26+18+3 共 852 项通过，`git diff --check` 通过。V2/B 独立判题仍待收齐。

- 2026-12-28 `8f84474` 的 548 文件清单先在独立空目录做预检。`bash benchmarks/live/verify.sh` 退出 0，`python3 -B -m unittest discover -s benchmarks/live` 退出 1，106 项中两项缺少 `benchmarks/harbor/worker.c` 和 `delivery.sh`。只补两项，后者复用原公开文件。按同一流程重取两版快照，550 个文件，B 摘要 `abde4489395be0c504a0d33352a03440e27eeffb80dab8ef531a7e28e0c47b20`、C 摘要 `17dbc254d2c32def04a5f8e6b2ddee016cf51bbb740f53cc854fe8609d7887f5`。相同的对照输入已在空目录重测 106/106，历史统计复算退出 0。本地 `python3 -IB benchmarks/goal/test_final_matrix.py` 3 项通过，含原 42 文件双输入的决策和审批检查。六套回归 34+395+375+26+18+3 共 851 项通过。新增 `final_matrix.py` 与 `final_release.py` 只在 V 结果齐全后才能实测或生成 F 候选记录。V2/B 在途，未推送终验材料。

- 2026-12-28 `python3 -IB benchmarks/goal/runner_export.py matrix B <new>`（再以 C 单独运行），在各自已核准的 V 源码树叠加并重取归档，以 `matrix.files` 复算 548 个输入的模式、长度和摘要。只有 61 个增补文件，未加研究记录和题库。`python3 -B benchmarks/clients/test_hosted_job.py` 14 项、`python3 -B -m unittest discover -s tests/guest -p test_matrix.py` 3 项通过，含客机权限标志不跨任务保留、未知输出字段不公开、退出和清理确认。六套完整离线测试 34+392+375+26+18+3 共 848 项通过。只允许 V3/C 后原分支一次离线终验转入同一版本的 D1 三端对照，尚未选择 F 或推送终验。V2/B 仍在途，禁止重启或并发派发。

- 2026-12-28 `6a1fc4c` 后[V2/C](trials.md#v2-c-首试)登记完成。15 条关闭，12 项有效，3 项外部中断，余 ¥15.06597140，预留 0。`python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 后核实 `r40-v2-b-01`。下一位置 R40/V2/B。

- 2026-12-28 `fd5481c` 后[外部客户端判题](clients.md#外部客户端正式判题) 845 项离线回归通过。V2/C 70 次核销，累计 ¥14.93402860，预留 0。恢复先查 `r40-v2-c-01` 和账本，复核独立判题与清理。

- 2026-12-28 `4c4ce73` 后[正式会话核对](clients.md#正式会话与反馈核对)离线 3+6+36 项通过。V2/C 运行中，`r40-v2-c-01` 先查唯一账本、再查回执。

- 2026-12-28 `40b3fe8` 后[三端启动及独立控制证据](clients.md#三端启动及独立控制证据) 840+1 项离线回归通过。V2/C 首试已派发。恢复先查 `r40-v2-c-01` 和账本，不重发。

- 2026-12-28 `295c6e7` 后[三端同树校验](connection.md#三端同树校验)本地核对通过，两套客户端材料均未发布。V2/C 已接通，恢复先查 `r40-v2-c-01` 和账本。

- 2026-12-28 `93c825c` 后[两轮控制审批](clients.md#两轮控制的审批和回执)离线回归 838 项通过。[V2/C 作业](https://github.com/husleng24/mu-harness/actions/runs/52178085595)已启动。先核对唯一账本和 `r40-v2-c-01`，不重发。

- 2026-12-28 `6435c19` 后 [V1/C](trials.md#v1-c-首试)已登记。14 条关闭，11 项有效，余 ¥16.37362184，无预留。执行 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 核对唯一账本，随后检查 `r40-v2-c-01`。下一位置 R40/V2/C。

- 2026-12-28 `d97cfe0` 后[两轮计量控制](clients.md#两轮计量控制)离线回归共 835 项通过。V1/C 运行中，先核实唯一账本和 `r40-v1-c-01`。

- 2026-12-28 `5a8a483` 后 [CLI 启动准入](clients.md#外部客户端启动准入) 11+2 项与 V1/B 留存复核通过，V1/C 已接通，按 `r40-v1-c-01` 和账本核对。

- 2026-12-28 `173c6db` 后 [CLI 回执检查](clients.md#cli-回执的独立检查) 831 项离线测试通过。V1/C 已有 ready，先查 `r40-v1-c-01` 与账本。

- 2026-12-28 `d5e8979` 后 [V1/B](candidate.md#v1-对照)已登记有效失败，13 条关闭，预留 0，余 ¥17.12429796。R40/V1/C 准入通过，开始 [V1/C 作业](https://github.com/husleng24/mu-harness/actions/runs/52176540940)。恢复时先运行 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 并核对 `r40-v1-c-01`，不重发。

- 2026-12-28 `e7d99bb` 后 [两端共用流程](clients.md#两个-cli-共用的客机流程)离线测试 830 项通过。V1/B 正式 70 次请求已核销 ¥1.49865604，累计 ¥12.87570204，预留 0，余 ¥17.12429796。恢复先核对 `r40-v1-b-02` 独立判题、清理和账本。

- 2026-12-28 `4a5de65` 后 [Codex 客机命令交接](clients.md#codex-客机命令交接) 8 项离线测试通过。V1/B 进行中，先核对 `r40-v1-b-02`，无替代授权。

- 2026-12-28 `cb6ade8` 后 [Pi 正式配置](clients.md#正式输出上限与-pi-配置)修复预检数值遗留，重测 5+9 项。未改变 μ 构建、模型或预算。V1/B 正在运行，先核对 `r40-v1-b-02`。

- 2026-12-28 `9793cd5` 后 [Codex 补丁权限](clients.md#codex-补丁写入时段)离线观察 32 项通过，未测真实客机。V1/B 已派发，先查 `r40-v1-b-02` 和账本。

- 2026-12-28 `06dae5d` 后 [Codex 事件核对](clients.md#codex-单项审批和结果顺序) 15 项离线测试通过。V1/B 已派发，恢复时先查 `r40-v1-b-02` 和账本。未提前解封 T。

- 2026-12-28 `c0facff` 后 [Codex 拒绝回执](clients.md#codex-拒绝回执)通过 6 项离线测试。`r40-v1-b-02` 的 [R40/V1/B](https://github.com/husleng24/mu-harness/actions/runs/52174510413) 已派发正式请求。按唯一账本实时核对预留和余额，不能重试。

- 2026-12-28 `49225cd` 后 [Pi 运行回执](clients.md#pi-运行回执与收集)离线通过。固定 V 快照后，原导出测试的读取次数 10 与实测 14 不符，增加两版本各两份固定脚本的身份核对，保留原文件集合和差异测试。六组 34+385+342+26+15+3 项通过。核对 `r40-v1-b-02` 和账本后再继续。

- 2026-12-28 `778b6f0` 后 [Pi 客机启动](clients.md#pi-客机启动与回收)完成本地合成测试。首次全套发现同名 preflight 模块，改为显式引用 clients 后复跑，六组共 803 项通过。已开始 [V1/B 第二次准备](https://github.com/husleng24/mu-harness/actions/runs/52174510413)，先核对 `r40-v1-b-02`，准备前 12 条关闭、余 ¥18.62295400。

- 2026-12-28 `5583578` 后 [V1/B 第一次准备](trials.md#v1-b-首试)在镜像清单限流处停止。`diagnostic_driver.py status` 及意图表核对无派发、无未决，仍余 ¥18.62295400。下一次先核对 `R40/V1/B` 和旧客机清理。Pi 客机接入为本地验收代码，未改 B/C。

- 2026-12-28 `05de21d` 后 V1 双对照已通过并按原始摘要登记。`python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 核对 12 条关闭、预留 0、无未决，余 ¥18.62295400。总检查 PARTIAL，15 次正式试次未齐。已按顺序启动 [R40/V1/B](https://github.com/husleng24/mu-harness/actions/runs/52173783890)，恢复时先核对 `r40-v1-b-01` 及唯一账本，不重发。

- 2026-12-28 `623846b` 后 [外部 HTTP 交接](clients.md#外部-cli-的-http-交接)完成离线测试。六组 Python 34+385+328+26+15+3 共 791 项通过。V1 第六次准备已接通，未放行任何付费请求。

- 2026-12-28 `21cea4d` 后确认 V1 [第五次准备中断](connection.md#v1-回环解析对照)，已清理，未计分，未计费。`r40-v1-grade-06` [新作业](https://github.com/husleng24/mu-harness/actions/runs/52172927323)待核。V1 校准前禁止付费。

- 2026-12-28 `bef166c` 后 [Codex 已完成工具结果](clients.md#codex-原生结果与模型输入) 5 项合成测试通过。V1 [原条件离线校准](https://github.com/husleng24/mu-harness/actions/runs/52172629165) 在 `r40-v1-grade-05` 执行，先核对该作业，未付费。

- 2026-12-28 `5f6756e` 后首次回环修复复验遇到[公共镜像清单限流](connection.md#v1-回环解析对照)。核对 `r40-v1-grade-04`、临时客机回收与 12 条关闭，¥11.37704600 无未决。尚无 V1 合格对照。镜像源冷却后仅继续离线复验。

- 2026-12-28 `50a6b56` 后 [V1 非计分诊断](connection.md#v1-回环解析对照)保留，单独补齐独立判题根的回环映射。Python 六组 34+385+317+26+15+3 共 780 项，差异检查通过。`r40-v1-grade-04` [校准作业](https://github.com/husleng24/mu-harness/actions/runs/52172158282)已接通，等待两个原判据结果，未启动 V 付费试次。

- 2026-12-28 `f88d6bf` 后 [Pi 回调进程间测试](clients.md#pi-回调与下一轮请求的顺序)通过，尚缺客机官方客户端的集成。V1 单独诊断仍等回收，账本未动。

- 2026-12-28 `decfccd` 后 [独立诊断](connection.md#单独定位验证题判题故障) 的本地测试通过。Python 六组 34+384+311+26+15+3 共 773 项，差异检查通过。`r40-v1-probe-01` 已接通，下一步核对 `diagnostic.json` 和托管回收，禁止将诊断作为正式校准。

- 2026-12-28 `0a3236f` 后 V2 [两项控制](trials.md#v-判题控制)复核通过并入表。`PARTIAL`，12 条已关闭，9 条有效，仍缺 15 项。未派发 V 付费请求，V1 诊断 `r40-v1-probe-01` [作业](https://github.com/husleng24/mu-harness/actions/runs/52171468049)已发起，不能作校准使用。

- 2026-12-28 `6bfd1b3` 后 [V1 判题未过、V3 入表](trials.md#v-判题控制)。V2 客机关闭后在 `r40-v2-grade-02` [新作业](https://github.com/husleng24/mu-harness/actions/runs/52170973769) 重新准备。仍有 15 个有效试次待跑，累计 ¥11.37704600，无新付费请求。禁止将 V1 两次零分作为模型成绩或有效校准。

- 2026-12-28 `1a3a8ca` 后 V1 第二台客机在发包前证书验证失败，已核实清理和零发送。[本机校准命令](connection.md#mac-单题校准与复核)采用 D 组系统根证书，默认 0 张、显式指定 123 张。`r40-v1-grade-03` 对应[新作业](https://github.com/husleng24/mu-harness/actions/runs/52170302317)。余额 ¥18.62295400，预留为零。

- 2026-12-28 `d90e808` 后 V1 [第一次准备](connection.md#v1-初次附着)在连接前中止。已取消并核对客机清理、零发送，余额不变。`r40-v1-grade-02` [作业](https://github.com/husleng24/mu-harness/actions/runs/52152625114) 重新准备，核对原回执后再写入。

- 2026-12-28 `e003ed1` 后 D3/C 已核销并复核。D 有效 9 个，均失败，另有 3 次无效，681 请求，¥11.37704600，无预留。总检 `PARTIAL` 缺 15 项有效结果。[D 对照](candidate.md#d3-对照与-d-组汇总)没有交付改善。`holdout_ready` 允许校准 V。`r40-v1-grade-01` 仅准备 V1 [两项离线对照](https://github.com/husleng24/mu-harness/actions/runs/52152422064)，尚未放行 V 付费请求，T 封存。

- 2026-12-28 `67fc3b3` 后只读耗时分解可用于已关账的 V 和 T 中的 μ。`python3 -B -m unittest discover -s benchmarks/diagnosis` 26 项通过，D3/B 的 `timing.py` 输出用 `cmp` 核对，与已有回执逐字节相同。R40/D3/C 正在等独立判题，未放行 V。

- 2026-12-28 `26dbfaa` 后[核对 Pi 文件操作](clients.md#pi-文件操作边界)，6 项文件测试、6 项 Node 事件测试通过，Python 六组共 765 项。`r40-d3-c-02` 已收 70 次回复，余额 ¥18.62295400，预留为零，待独立判题及关账，不得重复派发。

- 2026-12-28 `de66069` 后 [Pi 工具回调](clients.md#pi-原生工具事件的离线核对)合成测试通过。六组 Python 34+378+304+25+15+3 共 759 项，Node 另过 5 项。Eicrud 已在新作业接通且收到真实回复，`r40-d3-c-02` 正在执行，未开 V。

- 2026-12-28 `b1f60f3` 后 Eicrud [首次准备](connection.md#eicrud-c-派发前错过附着窗口)等待失败，客机回收，未启动试次。确认无意图、无计费及无未决，已删除一次性私钥。D3/C 原第 1 次改由 [52150435251](https://github.com/husleng24/mu-harness/actions/runs/52150435251) 准备。核对 `r40-d3-c-02`。上次确认的试次前余额 ¥19.66349712，账本为准。

- 2026-12-27 `6c050be` 后[完成 Tengo](trials.md#d2-c-首试)。总检 `PARTIAL`，8 条有效失败、3 条无效，缺 16 个有效结果。D3 前复核 11 条关闭、611 请求、¥10.33650288，余 ¥19.66349712，无未决。Eicrud 首试 [52133890604](https://github.com/husleng24/mu-harness/actions/runs/52133890604) 已启动，核对 `R40/D3/C` 第 1 次、`r40-d3-c-01`，禁止重复派发。首次准入 V 需 D3/C 的独立终态和关账。

- 2026-12-27 `2896ab6` 后 [TLS 内存交接](connection.md#外部客户端复用已认证连接) 8 项及 V 导出测试通过。V 两套各 13 个文件均与先前目录相同。当前 D2/C 已取得超过 40 次回复，仍需核对终态、实际差异、判分和费用。

- 2026-12-27 `2bdc196` 后[大报文和授权回执](clients.md#大报文和授权回执的离线控制)通过，六组 34+378+295+25+15+3 共 750 项。离线控制未改 V 工作流源码或实测登记。D2/C 正在运行，仍须核实终态与判题。

- 2026-12-27 `76faea2` 后按发布源码核对 [Pi、Codex 回调](clients.md#将原生事件绑定到完整提案)。同文不同参数、非本地补丁和嵌套事件的合成控制通过。六组 34+376+290+25+15+3 共 743 项通过，未更改冻结 μ 驱动或对照条件。D2/C 在运行，新增的回调摘要只应用于尚未开始的 R41 外部客户端。

- 2026-12-27 `a31045b` 后完成 [HTTPX 替代及逐项审计](trials.md#d1-c-单次替代)。[B/C 同题](candidate.md#d1-对照) 均未交付。总检退出 1，10 条关闭，7 条有效失败、3 条无效、缺 17 次，541 次请求共 ¥8.60285320，派发 D2 前余 ¥21.39714680，预留为零。D2/C 第一次 [52124622863](https://github.com/husleng24/mu-harness/actions/runs/52124622863) 已启动，核对 `r40-d2-c-01` 和账本，禁止重发。已补齐本地 `preparation-30611a0/official-0b9fabbb.tar.gz`，只核对 `inventory.ARCHIVE` 全包摘要，V/T 仍封存。

- 2026-12-27 `65c32d0` 后完成[Pi 和 Codex 来源复核](clients.md#对照客户端来源)，三份 KVM 记录、锁文件、发布标签和程序摘要可复算。六组离线测试 34+374+290+25+15+3 共 741 项通过。总检 `PARTIAL`，仅统计 9 条已关记录，D1/C 第 2 次已收到超过 40 次回复，最终费用须以实时账本为准。未选择 F，未解封。

- 2026-12-27 `5954279` 后[按请求实测原始结果边界](candidate.md#逐次核对实际展示)，在 B 的 210 份原始检查点上核对全部三题，25 项分析测试通过。D1/C 第 2 次仍在执行，尚未入表，待独立终态和核销。不得重复发起。

- 2026-12-27 `af821c3` 后，D1/C 第 2 次作业 [52122247008](https://github.com/husleng24/mu-harness/actions/runs/52122247008) 在运行，已收到第 8 次模型回复，尚无终态。勿重复派发。核对账本中 `R40/D1/C` 第 2 次及 `r40-d1-c-replacement-01`，以实时账本为准。另完成[校准回执写入](connection.md#从人工复核的校准回执写入本地证据)合成测试。六组离线检查 34、371、290、24、15、3 共 737 项通过，收紧已有结果文件检查后复测 4+15 项通过。V/T 未解封。

- 2026-12-27 `c8b5722` 后收到 D1/C 同条件单次替代的明确授权。[修订](evidence/authorization-d1-c-2.json) 关联原始中断 `c9689fd1` 和离线预检 `a9aabc2a`，仅新增 `R40/D1/C` 第 2 次。旧费用保留，总限 ¥30、单次 ¥10、70 请求、3 小时。临时副本与正式登记均通过 `next_position(..., trial=2)`。截至派发前 9 条关闭、471 次请求、¥7.31026728，余 ¥22.68973272，无未决。先核对 `r40-d1-c-replacement-01` 与对应作业，禁止重复派发。

- 2026-12-27 `cc0941e` 后用[只读命令复核已关闭的六次 μ 试验](trials.md#从已关闭的私有回执独立复核)，420 次请求和 1248 条授权决定逐一对上，原提案、公开摘要和初始判分均未变化。`benchmarks/test_verify_goal.py` 及 `unittest discover -s` 的 `benchmarks/{goal,clients,diagnosis}`、`tests/{guest,restricted}` 共 34+370+290+24+15+3=736 项通过。总检查 `PARTIAL`，9 条关闭，471 请求，¥7.31026728，余 ¥22.68973272，无待核销。`next_position` 返回 `no approved replacement`，既有两项修订仅为 D1/A。D2/C、V、正式三端控制和 T 的前置检查均拒绝，F 未选。下一条安全命令为 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`。须先收到 D1/C 单项替代明确授权，核对原记录、同条件预检和窗口再登记。用户的 7 个未跟踪 `.DS_Store` 未处理。

- 2026-12-27 `9409d21` 后补充[首次快照与终态](trials.md#冻结-c-的首次上下文快照与终态)。冻结 B、C 在大首组下第 4 轮代数实测 1、0。桌面核验改为按前三组观察字节推导，六组检查通过 34+368+290+24+15+3=734 项。9 条关闭，¥7.31026728 已核销，余 ¥22.68973272。无待定请求，未启动新作业。D1/C 替代仍需本轮单独明确批准，禁止跳到 D2/C 或提前解封。

- 2026-12-27 `19c90ef` 后[重算判题与逐轮活动](schema.md#复核公开的原生试次)。总检旧版在临时副本错误接受六种重新计算文件摘要的改动，修正后全部拒绝。原始 6 个有效失败、3 条外部中断、471 请求、¥7.31026728 不变。六组离线检查 34、368、288、24、15、3 共 732 项通过。`verify_goal.py` 保持 `PARTIAL`，未发起替代。

- 2026-12-27 `dd51d0e` 后 [Pi/Codex 的桌面审批与核销](clients.md#外部客户端的桌面审批与核销) 通过模拟传输与临时数据库核对。`python3 -B benchmarks/test_verify_goal.py`、`python3 -B -m unittest discover -s` 依次对 `benchmarks/{goal,clients,diagnosis}`、`tests/{guest,restricted}` 共通过 34+366+288+24+15+3=730 项。总检查仍缺 18 个有效结果，9 条关闭，未决 0。保留 D1/C 单项替代等待状态。无新增费用，未改正式清单、结果或工作流。

- 2026-12-27 `a51ef01` 后完成 [F 的准入、工作流与回执合成复核](connection.md#最终-μ-版本与回执)。六组离线检查分别通过 34、356、288、24、15、3，共 720 项。总检查仍为 `PARTIAL`，9 条关闭、6 条有效失败、缺 18 项，471 请求 ¥7.31026728，剩 ¥22.68973272，无待核销。未改登记、未派发、未选择 F。下一步仍须 D1/C 的单项替代授权。

- 2026-12-27 `84e1f21` 后补齐 [三题准备时间复算](connection.md#实际准备时间)，直接使用原有作业回执。D1/C 取消前公共依赖与原盘的两项命中经日志确认。三题合计 764 → 335 秒，只比较准备。未重跑付费试次。

- 2026-12-27 `c94df84` 后完成 [Pi/Codex 提议和反馈的离线核对](clients.md#外部客户端的提议与反馈核对)，未接通正式运行。六组测试 `benchmarks/test_verify_goal.py`、`unittest discover -s` 的 `benchmarks/{goal,clients,diagnosis}` 和 `tests/{guest,restricted}` 分别通过 34、353、287、24、15、3，共 716。R41 仍待 F 和真实三端预检，未开 T。

- 2026-12-27 `048710b` 后完成 [V 交替构建的本地校验](connection.md#v-的公开构建输入核对)。`test_hosted_job.py`、`test_hosted_proof.py`、`test_diagnostic_driver.py`、`test_calibration_driver.py`、`test_validation_export.py`、`benchmarks/test_verify_goal.py` 共 60 项通过。账本未变化。保留 D1/C 的 WAITING，下一项独立工作为核对 Pi 和 Codex 的工具授权。

- 2026-12-27 `96a34bd` 后 [R40/D1/C 首试外部中断](trials.md#d1-c-首试的外部校验中断)已按 `c9689fd1` 单独关账，9 次尝试、6/24 有效、0 成功、余 ¥22.68973272，无预留或运行中请求。仅修改桌面测量，冻结 C 不变。`52115235816` 在相同二进制完成三组合成预检，零付费。`benchmarks/test_verify_goal.py` 和 `unittest discover` 的 `benchmarks/{goal,clients,diagnosis}`、`tests/{guest,restricted}` 分别通过 34、346、285、24、15、3 项。总检 `PARTIAL`，`results.jsonl` 摘要 `52eda5820ee72c6b2e9bce6941d63356dd7ca1c241362061fd92dd9cc4b140a8`。不复用 A 替代授权。未获批准前不登记替代，不派发，不开 V/T。

- 2026-12-27 `96a34bd` 后 `R40/D1/C` 首试 `52113641931` 命中[两项缓存](evidence/cache-d1-c-1.json)。Mac `attempt.py:133 → native_feedback.py:128` 在第 8 次派发前报错，46 次收发成对。7 次已核销 ¥0.02494592，累计 471 次 ¥7.31026728，预留 0。末批 Bash 拒绝，两次读取获准，缺少末批观察、终态和判题。作业取消，清理成功。保留原始证据，不重发，未判定替代。

- 2026-12-27 `f7e0b1c` 后冻结 `378b267`，本机 67 项、托管 8 项通过。账本仍为 464 次、¥7.28532136。下一项 `R40/D1/C`，目录 `r40-d1-c-01`。每次恢复先用 `diagnostic_driver.py status` 和作业检查排除未决项。

- 2026-12-27 `e0d2f7a` 后先登记[单因素与回退条件](candidate.md)。从 B 分出本地候选，仅改变默认近期组数的选择规则，测试前不派发 D/C，禁止打开 V。

- 2026-12-27 `e436ae6` 后关闭 [Eicrud B](trials.md#d3-b-版首试) 与 R39。`python3 -IB benchmarks/goal/diagnostic_driver.py status "$(git rev-parse --git-common-dir)/mu-r34-r41-private"` 核对 8 条，¥7.28532136，无预留、未决或运行中试次，余额 ¥22.71467864。总检 6/24 有效、0 成功。R40 先写单因素假设并跑决定性验证。V/T 尚封存。

- 2026-12-27 `54c85fe` 后离线核对[桌面交接](connection.md#桌面交接与二次核对)与回执，698 项通过。总检仍为 PARTIAL，5 个有效位置。D3/B 正在同一作业内运行，核账勿重复。

- 2026-12-27 `588e8f6` 后关闭 [D2/B](trials.md#d2-b-版首试)，5 个有效位置、2 个无效项，394 请求 ¥6.32102916，无未决效果。两项缓存命中，准备 97 秒。开始 [D3/B](https://github.com/husleng24/mu-harness/actions/runs/52109831572)（`r39-d3-b-01`），恢复时先查唯一账本、作业和回执，不再启动同一项。

- 2026-12-27 `fdb1081` 后完成[单题交接的合成连接](connection.md#单题客户端的交接时序)，119 项离线通过，校准与正式客户端在不同入口各自核对依赖。D2/B 仍在原作业，下一步核对收尾和判分。保留题还需正式桌面和工作流接入。

- 2026-12-27 `6665410` 后完成[单题交付及核验](connection.md#单题交付与校准共用独立核验)的 36 项离线检查。未打开 V/T。D2/B 已确认连接并派发，核对 `r39-d2-b-02` 与 `R39/D2/B`，勿再派发。

- 2026-12-27 `171f390` 后完成[Mac 校准复核](connection.md#mac-单题校准与复核)的离线验证，共 63 项通过。总检仍为历史 6 次 4 有效，真实累计以未关闭 D2/B 账本为准。`5a2a96e` 恢复两份输入后校验 1 秒，至可连接 97 秒。D2/B 在运行，V/T 未解封。

- 2026-12-27 `6459b7d` 后 [D2/B 首次准备在发送前停止](connection.md#d2-派发前连接失败)，清理成功，累计 ¥5.20279052、预留 0，登记未占用。首次握手等待仅在发送前生效，34 项离线控制通过。新身份 [5a2a96e](https://github.com/husleng24/mu-harness/actions/runs/52108091911) 的目录为 `r39-d2-b-02`，复核 `R39/D2/B` 进程、账本与终态，禁止重复启动。

- 2026-12-27 `e139a5c` 后扩展 [D 准入与回执核对](schema.md#c-使用与-b-相同的原生构建条件)，184 项离线通过，原 6 条结果摘要不变。三份公开原盘及工具共 3483645463 字节。D2/B 仍在同一作业，暂存的 `cache-d2-b-1.json` 与该次对应。V/T 未启用。

- 2026-12-27 `2d48809` 后关闭 D1/B。有效失败，独立判题 0，累计 324 次 ¥5.20279052，预留 0，剩余 ¥24.79720948，6 条终态，4 个有效位置。`verify_goal` 返回 1 PARTIAL，缺 20。已核对相同输入及首个偏差、实际缓存命中与耗时。[D2/B 作业](https://github.com/husleng24/mu-harness/actions/runs/52107368118) `51e2efb` 已启动，`r39-d2-b-01`，下一步 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 后核对 `R39/D2/B`、进程及终态，禁止重复派发。

- 2026-12-27 `323028e` 后补充[C 的原生构建核对](schema.md#c-使用与-b-相同的原生构建条件)，`test_native_build.py` 5 项、`benchmarks/test_verify_goal.py` 34 项通过。使用合成候选验证身份漂移拒绝，真实 C 仍为空。D1/B 等待原进程收尾和独立验收。

- 2026-12-27 `468e3ff` 后复核[构建输入单次测量](clients.md#构建输入的单次测量)，10 项通过，与 `3d4342b` 逐项核对 467 个产品文件无差异。未冻结 C。HTTPX B 仍在原来有效的远端作业上，恢复先核对账本、进程和终态。

- 2026-12-27 `c3554cc` 后复核[决策间隔](diagnosis.md#重复提议间隔)，55 项离线检查通过。A 中恰好相隔三轮重提 99 次，逐项清单均未展示前次结果，93 次上次成功且输出相同。未改变 B 或选择 C。D1/B 原进程仍在运行。

- 2026-12-27 `66dbe91` 后完成[仅工具目录的校准模板](connection.md#保留题仅复用公共依赖)，22 项离线通过，原 D1/B 历史仍逐字节匹配。未发布校准，未解封题目。D1/B 仍在原作业内，恢复先核对私有账本。

- 2026-12-27 `cc26b25` 后验证[公共依赖单独复用](connection.md#保留题仅复用公共依赖)，16 项离线测试通过，隔离入口及临时公开副本导入通过。V/T 未打开，后续仅恢复工具目录。D1/B 的缓存元数据已保存，首试仍由原进程持有，恢复先从下条账本与托管状态核对。

- 2026-12-27 `ca37a41` 后完成 R34。A 22 项控制齐，3 有效失败、2 外部无效，254 个请求 ¥3.94145232，关账时剩余 ¥26.05854768，预留 0，总检 PARTIAL 缺 21 个位置。六组 34、333、268、21、15、3 共 674 项离线检查通过。R39 第一项 [3d4342b](https://github.com/husleng24/mu-harness/actions/runs/52104726309) 在准备 D1/B，私有目录 `r39-d1-b-01`，先核对 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"`、进程、`events("R39/D1/B")` 及终态，禁止重派。

- 2026-12-27 `5b52ce4` 后实测 [B 的历史查回与容量反例](diagnosis.md#b-的历史查回与容量反例)。独立构建 B 的 decision_peer，8 个合成控制逐字节复验，21 项诊断测试通过。D3/A 仍在运行，B 的真实首试尚未开始。

- 2026-12-27 `c9b0ef7` 后通过[受信端双控制](preparation.md#受信端的双控制判定)及相关 28 项离线检查。D3/A 真实首试仍在进行，账本余额以实际派发及核销为准。

- 2026-12-27 `56a95f6` 后补上[反证重算和篡改测试](diagnosis.md#从公开轨迹复核反证)。54 项通过，未重跑模型。D3 首次准备 272 秒，公共依赖与 D3 盘分别保存 417890886 和 1280129528 字节，33 段预检通过后已开始 D3/A。

- 2026-12-27 `bd8657f` 后将[单项校准入口](connection.md#保留题的单项校准入口)接入真实判题函数。内存通道五项通过。D3 公共输入的首次校验通过，等待实际存储和连接结果。

- 2026-12-27 `d5e8cab` 后 D2/A 关账。总检 PARTIAL，184 次 ¥2.82711824，2 有效、2 无效、22 缺测，余额 ¥27.17288176。首次应用缓存的[99de4e9 公共作业](https://github.com/husleng24/mu-harness/actions/runs/52102502007)准备 D3/A，私有目录 `r34-d3-a-01`。先核对 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"`、进程及 `events("R34/D3/A")`，勿重派。

- 2026-12-27 `ec98230` 后补齐[精简判题代码的导出校验](preparation.md#在隔离导出目录核对判题程序)，合成控制与相邻判题共 51 项通过。D2/A 使用 `bcbddf8` 仍在运行，未重派。

- 2026-12-27 `b53fd79` 后[准备公共缓存并改进分段读取](connection.md#缩短重复下载与分段等待)。第六组全检完成，合计 668 项通过，增补镜像描述固定值和首次连接预检后，定向复验缓存与驱动通过。已用私有临时索引核对完整 D3/A 及下一作业的渲染，尚未启动 D3。`bcbddf8` 仍按原流程运行，先核对 D2/A 的 `Journal.status()` 和末态。D3 仅在 D2 关账后启动，公开树须与 `CACHE_TREE` 对应。

- 2026-12-27 `fd2f659` 后复核[交互耗时](diagnosis.md#交互耗时)，2 个新增离线用例通过。用户已允许缓存公共依赖和 D 三份原始只读盘及镜像描述，限免费存储，排除 V/T、凭据、运行后内容和试次记录。`bcbddf8` 已通过准入，D2/A 正在派发。

- 2026-12-27 `cec7eb2` 后核实[重复提议的反例](diagnosis.md#对照重复提议与当轮输入)，659 项离线检查通过。D2/A 的 `4da053a` 作业在获取公开镜像清单时连续限流，等待 15、30、60 秒后停止，`gh api repos/husleng24/mu-harness/actions/jobs/161096690673` 证实清理成功。未到连接阶段，事件和意图为空，未计费，已销毁该次临时身份。[bcbddf8 作业](https://github.com/husleng24/mu-harness/actions/runs/52099817368)重新准备同一首试，私有目录 `r34-d2-a-02`。先查该进程与 `events('R34/D2/A')`，勿重派。

- 2026-12-27 `2d918b5` 后 D1/A 有效失败已入账。总检 PARTIAL，1 有效、2 无效、23 缺测，114 次 ¥1.19259164，余 ¥28.80740836。[4da053a 的 Tengo A 首试](https://github.com/husleng24/mu-harness/actions/runs/52099450037)开始准备。私有目录 `r34-d2-a-01`。先核对进程、`Journal.status()` 与 `events("R34/D2/A")`，勿重派。

- 2026-12-27 `026d750` 后补齐[独立双控制的受信端回调](preparation.md#双控制在同一份只读盘上的边界)。656 项离线检查通过，补测 1800 秒边界及清理通过。D1/A 仍在运行。

- 2026-12-27 `50cc759` 后[单题私有连接](connection.md#单题判题的私有连接)在合成控制中通过。34+330+259+14+15+3 共 655 项离线检查通过，后又以同一测试覆盖服务端关闭路径。D1/A 仍在进行，已核销 49 个本次请求，下一步先核对客户端终态及独立记录。

- 2026-12-27 `ccb6a4f` 后复用[同一判题程序及启动记录解析](preparation.md#保留题的独立判题程序)，652 项离线回归通过。实测 D1/A 执行期间未替换任何客机代码或派发条件。

- 2026-12-27 `687256e` 后补入[单题判题输入复核](preparation.md#在正式判题前核对一个保留位置)，六组 34、328、256、14、15、3 共 650 项通过。`2b7c6f6` 已通过准入并开始 D1/A 追加替代，10:03:15 UTC 核实 11 次已核销，全轮已计 ¥0.52832632。当次尚未结束，余额以后续私有账本为准。

- 2026-12-27 `46c8037` 后补上[保留题时序核验](schema.md#保留题的解封顺序)，实题仍封存。34+327+256+14+15+3 共 649 项通过。总检 PARTIAL，44 个请求均已核销，余 ¥29.53669268。[派发前设施超时](trials.md#追加替代派发前的客机超时)未消耗追加替代。[2b7c6f6 作业](https://github.com/husleng24/mu-harness/actions/runs/52091390920)重新准备同一次 `trial=3`，私有目录 `r34-d1-a-replacement-02b`。先检查该作业与 `diagnostic_driver.py status`，禁止重复派发。

- 2026-12-27 `b4501c7` 后长报文断线、合成端到端及清理通过，647 项离线检查通过。仅本次获准补入 `R34/D1/A` 的 `trial=3`，[e0b2440 作业](https://github.com/husleng24/mu-harness/actions/runs/52083607443) 已启动。私有目录 `r34-d1-a-replacement-02`，核对进程、`Journal.status()` 和 `events('R34/D1/A', trial=3)`，禁止重复派发。

- 2026-12-27 `5b2f2c0` 后验证[密文分段补读](connection.md#只读补取最新的密文分段)。用户新授权仅允许 D1/A 再追加一次等条件替代，须通过长报文断线和原链路控制才能启动。`e9a0767` 的[无凭据预检](https://github.com/husleng24/mu-harness/actions/runs/52082851772)已启动，未派发模型。

- 2026-12-27 恢复核对 `a412ce0` 后的 [D1/A 第二次外部故障](trials.md#第一次替代的独立对账)。`python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 两条均关账，预留 0，剩余 ¥29.53669268。两作业均已取消及清理，未确认内部终态，禁止当作有效样本。先验证传输修正，未获新的适用授权不得派发。

- 2026-12-27 `815e805` 后增加[逐案独立复核后的本地记录](meter.md#正常结束后的本地记录)。638 项离线检查通过，保留签名改变、重复记录时原文件不变的测试。替代试次已核销首批请求，按 `trial=2` 核查。

- 2026-12-27 本地 `5704100` 后补入 [D3 判题器已有的数据库信号](trials.md#d3-的数据库证据)，33+322+250+14+15+3 共 637 项离线检查通过，尚未用于托管 D3。D1/A 替代作业仍在准备，账本无新请求。

- 2026-12-27 首个真实样本 [D1/A 外层正文超时](trials.md#d1-a-版首试的外层传输中断)，33 次 ¥0.39951236 全部核销，原始行已关账。总检 PARTIAL，0 有效，1 外部故障，24 缺测。仅此项获准替代，`manifest.json` 追加修订，已通过独立传输预检和 635 项离线回归。[4790af5 的替代作业](https://github.com/husleng24/mu-harness/actions/runs/52074389450) 已启动。私有目录 `r34-d1-a-replacement-01`，先核对进程、该目录和 `Journal.status()`，读 `events('R34/D1/A', trial=2)`，禁止重派。

- 2026-12-27 补充[单边证据与托管回执的交叉检查](diagnosis.md#首试轨迹的核对边界)。六组回归 31、308、243、14、15、3 共 614 项通过。`4061d4f` 作业仍在准备，尚未派发。

- 2026-12-27 `420477c` [启动通过但桌面附着超时](trials.md#托管-d-试次的启动记录)，账本无记录。`hosted_receipt.py` 的 `auto` 现按确切提交号取作业，12 项本地测试和实测查询通过。临时分支 `4061d4f` 的 [52072325235](https://github.com/husleng24/mu-harness/actions/runs/52072325235) 正在运行，桌面已串联就绪、准入、单次试验和回执核对。私有目录 `r34-d1-a-03`，需先查看进程与账本，严禁重复启动。

- 2026-12-27 `889ed96` 在[公开 ECR 取清单](trials.md#托管-d-试次的启动记录)时持续限流，GitHub 已确认结束。Mac 端无启动、无意图、无请求、无费用，剩余 ¥30。`python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 核对后仍为 R34/D1/A，待相同来源恢复。

- 2026-12-27 本地 `cef8117` 后补齐[中断证据和逐试次关账](meter.md#中断和首试关账)，38+31 项通过。公开临时提交 `889ed96` 对应 [R34/D1/A 启动作业](https://github.com/husleng24/mu-harness/actions/runs/52070858619)，仅改临时工作流参数，仍在准备。核对私有账本和 `r34-d1-a-01` 的就绪、审批及终态文件后续做，禁止重派。

- 2026-12-27 已通过[完整预演](connection.md#单任务预演实测回执)，[计划和服务时段](meter.md#首次派发前登记)冻结为 `0b6691e0…`。新建唯一私有账本并重开核对，¥0、无预留、无未决。修复 7 项测试在新计划校验提前拒绝时未继续测来源的用例。六组 31、304、241、12、15、3 共 606 项通过。总检退出 1，缺 24 试次。下一步按[只读恢复命令](report.md#r34-原生单任务预演与登记)核对状态后启动 R34/D1/A。

- 2026-12-27 `59d1067` 已确认取消。新增[就绪、关闭和启动核对](connection.md#单任务原生预演)，仅空的外层 HTTPS 握手遇 EOF 可重新连接。客户端 237、goal 297 项通过。下一步核对临时分支 `2d696ea` 仍无凭据的预演。账本未开启，剩余 ¥30。

- 2026-12-27 新增[逐票核对和正式记录转换](meter.md#诊断题的逐项授权和终态复核)，含日志页与实际平台参数，单测 20+10 项。此前六组通过 31、290、226、12、15、3 项。临时分支 `59d1067` 在 Mac 初次 TLS 握手收到 EOF，已删除本地临时私钥并发起取消。无费用。

- 2026-12-27 `412dc34` 的托管预演通过实测启动，在第 4 次合成请求处中断，已确认取消。[工具列表复现与修正](connection.md#单任务原生预演)的 7 项测试通过。下一步复核临时分支 `59d1067` 作业 52069421165。没有正式调用、未决费用或本地项目执行。

- 2026-12-27 单任务预演首次在临时连接就绪前停止。已将就绪检查后移至[启动实测之后](connection.md#单任务原生预演)，本地运行 `python3 -B benchmarks/test_verify_goal.py` 和对 `benchmarks/{goal,clients,diagnosis}`、`tests/{guest,restricted}` 的 unittest discover，共 31、271、225、12、15、3 项通过。`verify_goal.py` 退出 1，`PARTIAL`，缺 24 次，未用款。下一步核对 `7ec5ae5` 的运行阶段与两端回执。

- 2026-12-27 [第二次镜像限流与诊断消息联测](connection.md#单次诊断的消息和观察)。临时分支 `352d6e7` 作业已结束，未进客机。六组本地回归 31、271、203、12、15、3 共 535 项，未决与支出均为零。下一步接入单次客机的原生调用和实测修改摘要。

- 2026-12-27 已提交[候选计划计算](meter.md#候选登记和服务时段)前的离线测试，69 项通过。仅验证计算结果，未冻结正式计划，尚无请求或预留。后续复核临时分支 `352d6e7` 运行结果。

- 2026-12-27 `ecd2967` 因公开镜像限流停止，未启动客机或模型。已[消除重复拉取并复核启动摘要](trials.md#一份登记镜像贯穿启动与判题)，27 项通过。下一步同一分支再做必要离线预检。无未决效果，剩余 ¥30。

- 2026-12-27 [文件身份与 Git 权限](delivery.md#既有文件和独立身份)的六组本地回归通过 31、261、188、12、15、3 共 510 项。临时分支 `ecd2967` 运行 [52066529817](https://github.com/husleng24/mu-harness/actions/runs/52066529817) 仅做离线预检，须复核结果。无密钥调用或预算预留。

- 2026-12-27 新增[原生消息与单次审批](meter.md#原生请求与单次审批)。六组通过 31、261、165、12、15、3 项，总检查 `PARTIAL`，24 项仍缺。正式密钥与唯一账本留在 Mac，未读取 GitHub 密钥。下一步在隔离客机核对已有文件与新文件的属主。

- 2026-12-27 D1–D3 的[提交与未交付判题入口](trials.md#诊断题的独立判题入口)通过 22 项本地测试。未启动新试次，账本未初始化，¥0，原结果集未变。下一步接入冻结采集。

- 2026-12-27 [c56e5c2 联动预检](connection.md#联动实测回执)通过 32/32 帧，4/4 交付决策，独立判题 2/2，双方关闭回执一致。无在运行的临时作业或未决效果。六组回归 31、245、161、12、15、3 共 467 项。真实试次 0/24，余额 ¥30，实际预留及支出 ¥0，未冻结正式计划。

- 2026-12-27 [试次输出上限](meter.md#对照的实际输出上限)已接入启动、计量、证据核对。六组 31、245、160、12、15、3 共 466 项通过。API 域名仅核对 TLS，未发模型或账户请求。正式 0/24，已用与预留 ¥0。

- 2026-12-27 [公开题单和镜像证据复核](preparation.md#封存和镜像回执的交叉核对)通过。六组回归 31、242、160、12、15、3 共 463 项，原始 results.jsonl 未变。总检查仍为 PARTIAL，尚缺全部 24 次首试。无费用、预留或未决请求，V/T 继续封存。

- 2026-12-27 [HTTPX 联动预检](connection.md#httpx-联动预检)已在[同一公开临时分支](https://github.com/husleng24/mu-harness/actions/runs/52064604938)启动。六组回归 31、239、160、12、15、3 共 460 项通过。仍仅使用离线模拟回复，正式试次和预留均为 0。

- 2026-12-27 新增[原生终态核对](meter.md#试次终态)，13 项临时账本和内存用例通过。仅此核对器尚未接入真实试次，正式派发和费用均为 0。

- 2026-12-27 用户已另准[正式传输与必要预检](connection.md#正式传输范围)，仍限 ¥30。Mac 保管唯一账本和密钥。已修复[过期放行](meter.md#原生回复时限)，六组离线测试 31、239、129、12、15、3 共 429 项通过。总检查 PARTIAL，未启动正式试次，预留、实付、待核销和未决交付均为 0。下一步在同一临时分支做固定 HTTPX 端到端预检。

- 2026-12-27 [A/B 驱动清单](report.md#核对两个版本的实测程序)已从三次托管 KVM 记录复核。`python3 -IB benchmarks/clients/check_build.py`、31 项证据检查及 129 项客户端离线测试通过。新旧程序按架构分列。正式计划、账本仍未创建，未解封 V/T。总检查 PARTIAL，首试 0/24，预留、已付、待核销和未决交付均为 0。没有启动新作业。

- 2026-12-27 [合成通道追加诊断](connection.md#追加授权和诊断)。第一例外层 TLS 握手超时，第二例使用系统已配置的 HTTPS 代理后双向认证、3 次往返和关闭通过，双方回执一致。已停止，不重跑。临时分支 911ac33，main 仍为 e141623。6 组本地回归 31、235、125、12、15、3 共 421 项通过。总检查退出 1，PARTIAL。正式 0/24，额度 ¥30，已付、预留、待核销、未决交付均为 0。正式试次未启动。

- 2026-12-27 [固定合成连接测试](connection.md#实测)未通过。5fc5b22 就绪归档已核验，Mac 报 TimeoutError，双方无完整回执。已确认作业取消及清理步骤成功，Mac 一次性私钥已删除。未重发。六组本地回归共 419 项通过，模型请求、预留、实付和未决请求仍均为 0。无正式跨机传输授权。

- 2026-12-27 修复[原生反馈、撤销及放行意图](meter.md#原生反馈撤销和放行意图)核对。六组 31、235、114、12、15、3 共 410 项本地回归通过。仅使用合成模型和临时账本。用户另准在同一公开分支用一次性 runner 做一次固定合成报文的双向加密连接测试，不含正式试次。

- 2026-12-27 [6142276 客机预检](delivery.md#回执复核)4/4。批准的两个真实 Git 提交分别在全新客机判为 0 分，拒绝的两例均无提交。16 次模拟交换，真实调用、预留、已付、待核销均为 0，余额 ¥30，正式账本不存在。六组离线回归 31、223、114、12、15、3 共 398 项通过。总检查 PARTIAL，24 个首试均未派发。工作树只余原有未跟踪 .DS_Store，公开临时分支终点 6142276，main 仍为 e141623。未启用正式传输，V/T 保持封存。

- 2026-12-27 已将原生 μ 的逐项审批和模型交换接入[同一试次](meter.md#submission-接入同一试次)。`python3 -B benchmarks/goal/test_attempt.py` 的 10 项合成用例通过，无账户调用、真实记录或外部传输。正式授权与跨机通道仍待核对。

- 2026-12-27 [独立审批和提交预检](delivery.md)已在临时分支 6142276 启动。仅公开 HTTPX 离线控制，不改 main。六组本地回归 31、216、113、12、15、3 共 390 项通过。总检查退出 1，正式试次 0/24，余额 ¥30，未决请求及交付均为 0。待核对运行与产物。

- 2026-12-27 [文件写入和拒绝](edits.md#回执复核)4/4，已与[四端读取](joint.md#只读文件控制)8/8 交叉核对，程序、源码、HTTPX 输入和 Git 身份一致。`python3 -IB benchmarks/clients/check_joint.py` 通过。六组本地回归 31、208、99、12、15、3 共 368 项通过。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 退出 1，PARTIAL，正式 0/24，未决请求、预留和支出均为 0。最新公开分支 2b68564，main 仍为 e141623。未部署正式传输，未建立正式账本。

- 2026-12-27 新增[原生授权写入与拒绝](edits.md)，只用全新 HTTPX 副本和合成响应。公开分支 2b68564 仅启动这组预检。六组本地回归 31、208、98、12、15、3 共 367 项通过。无客机完整回执前不计实测通过。

- 2026-12-27 [托管 KVM 只读文件控制](joint.md#只读文件控制)8/8，本地 `python3 -IB benchmarks/clients/check_joint.py` 独立核验 12 个模拟交换，未决 0。新控制不解决主动连接被拒，未验证通用执行或写入交付。用户确认保留公开临时分支，不改 main。未创建私有仓库，未获正式试次远端传输授权。总检查 PARTIAL，真实消耗及预留 ¥0，24 个首试均缺失。

- 2026-12-27 [0916d06](joint.md#只读文件控制)独立进行项目核验、四端读取及原生 μ 审批预检。旧套接字结果保留失败。公共分支没有私有模型传输，正式账本、V/T 未外发。

- 2026-12-27 [跨时段结算](meter.md#跨时段共用一个账本)保留单窗口兼容性，支持预登记同价时段，测试覆盖跨段延长、改序和不正确的费用归属。六组本地回归 31、208、87、12、15、3 共 356 项通过。总检查仍为 PARTIAL。真实窗口未登记，未派发。

- 2026-12-27 [453538c](joint.md#首次联验与诊断)仍在 Codex 因连接拒绝而停止。未放宽权限。新增[通用 μ 入口](clients.md#独立审批的-submission-入口)，本地 A/B 导出源码分别编译链接通过，未启动项目。六组本地回归 31、207、86、12、15、3 共 354 项通过。尚缺真实任务隔离和交付验证。

- 2026-12-27 [首试准入和关账](meter.md#正式首试的证据与账本)复用总检查与唯一账本。`python3 -B benchmarks/test_verify_goal.py` 31 项，`(cd benchmarks && python3 -B -m unittest goal.test_goal.JournalTests goal.test_attempt)` 17 项通过。临时账本模拟不代表已部署服务。本地仍无正式账本，首试 0/24。

- 2026-12-27 [同机诊断](joint.md#首次联验与诊断)确认工具入口在用户命名空间中误判文件所有者。453538c 在同一公开临时分支复核，保持 Codex 原只读配置。仅合成控制，未产生正式事件。

- 2026-12-27 [派发审核](meter.md)改为在预留之前传入待外发的不可变字节，须带回对应摘要。先复现仅传摘要导致审核看不到尾部变化，再跑 `(cd benchmarks && python3 -B -m unittest goal.test_meter goal.test_transport goal.test_mu_chat)` 和客户套件，37 + 73 项通过。未据此授予出站权限。

- 2026-12-27 [试次原始时限](meter.md#试次原始时限)在预留事务中核对，重开账本不能延长试次。六组本地回归 30、201、73、12、15、3 共 334 项通过。合成账本与正式预算隔离，真实支付和预留仍为 0。总检查 PARTIAL，24 项首试缺失。

- 2026-12-27 工作盘与客户预检已分别完成并保存至 f9c6b99、ca93e2f。新增[同机只读联验](joint.md)，本地 6 组离线测试共 330 项通过，其中 71 项客户控制。GitHub 在 [f97a0e1](https://github.com/husleng24/mu-harness/actions/runs/52056129958) 使用同一个临时分支，仅运行一次新的 D1 联验。前六个项目检查完成，第七项 Codex 未生成回执，整组失败。改用固定分类定位，在 [e648ff5](https://github.com/husleng24/mu-harness/actions/runs/52057005864) 复核。总检查 PARTIAL，未登记正式二进制，未派发。

- 2026-12-27 [51dda96 受控客户端](clients.md#托管-kvm-客户端实测)通过 8/8，12 次虚构核销均相符。[全仓独立控制](amd64.md#httpx-全仓工作盘及进程回收)本地 f9c6b99。六组离线回归 309 项通过。已核对[公开费率](meter.md#2026-12-27-服务复核)，没有正式服务调用。还须在同一环境中联合核对客户端、项目程序、受信控制及交付权限。用户批准的 GitHub Actions 仅限离线预检。

- [D1 全仓工作盘和清退](amd64.md#httpx-全仓工作盘及进程回收)在 2fecacd 的独立 KVM 作业实测通过。该批客户端预检因 bubblewrap 下载地址失败，未启动客户进程。原因和独立复测见[客户端记录](clients.md)。尚无同客机端到端结果。

- 2026-12-27 [私有题单恢复](preparation.md#恢复时只取已核对的题单)只读核对 9/9，未读取 V/T 映射。当前判题回执在 907a9ea，授权、计划和模型计量无变化。新增客户端与全仓预检在本地准备，未改变已验收产品版本。

- 2026-12-27 用户暂停时取消了 b8c4c9f 的任务，保留前两题完整回执。恢复时 9687d58 仅重做 Eicrud 对照。[六项 KVM 结果](trials.md#托管-kvm-对照回执)全部符合预期。当前校准 3/3，正式派发 0/24，未决 0。用户又批准同一公开临时分支的必要 A/B 构建源码、无凭据客户端与公开 D 题项目隔离预检，不含正式账本、私有材料、V/T 或付费。

- 2026-12-27 [单试次传输](clients.md#单次试验的客户端传输)离线测试 40 项通过。账务检查版本 43d46fc。当前客机帧已变更，历史 ARM 结果只适用于旧探针。此时尚未将客户端或产品代码加入判题分支。

- 2026-12-27 恢复后按[授权和预留复算](meter.md#授权和预留的独立复算)修正总检查，89 项离线回归通过。未建立正式请求账本，余额 ¥30。工作树内各层 .DS_Store 属于本轮工作之外的未跟踪文件，保留不动。

- [临时分支和复验说明](trials.md#2026-12-27-公开判题分支)。[首个 runner](https://github.com/husleng24/mu-harness/actions/runs/52031551461) 和[第二个 runner](https://github.com/husleng24/mu-harness/actions/runs/52031735508) 均在镜像元数据下载时停止，没有启动题目。第二次在约 1.5 秒内尝试第五次读取，下载工具退出 1，未取得 HTTP 状态码。依据 [ECR Public 配额](https://docs.aws.amazon.com/AmazonECR/latest/public/public-service-quotas.html)将匿名读取改为串行间隔一秒，无法据此断定前两次的失败原因。[第三次运行](https://github.com/husleng24/mu-harness/actions/runs/52031920263)使用 0cf8109，16 个导出文件已与本地逐字节核对。核对 42 个层、KVM 自检及 D1 原盘成功。D1 空操作启动在客机报告网络前退出，未取得计数。失败日志摘要 58b9a1bd771a55f858a313324b87c06c9f90231b005a29696730c48ab5aa1846。
- [bcb7da5](https://github.com/husleng24/mu-harness/actions/runs/52032388192) 令自检盘使用与判题相同的 0400 权限。诊断区分模拟器错误、退出通道和计分，禁止输出客机原始文本。没有放宽启动串、时限或计数。此次在第一项公开镜像元数据读取时收到 TOOMANYREQUESTS，未启动客机。[后续运行](https://github.com/husleng24/mu-harness/actions/runs/52032582021)使用 a9d2703。下载、自检和 D1 工作盘复核通过。D1 空操作启动期间出现 Permission denied，QEMU 退出 1，没有客机网络或判题回执。失败日志摘要 0443c3b028084b806764b42c569c88ba9da31c6d5a1ddcbaa0cf2606f3e18ba2。
- [0b5cc62](https://github.com/husleng24/mu-harness/actions/runs/52032982073) 尝试按 kvm 组运行，sudo 在切换身份的预检中要求密码，未启动题目。后续使用[现有用户与设备所有权规则](https://github.com/husleng24/mu-harness/actions/runs/52033082052)。两次启动失败的已知错误文本按当时启动器复算均与登记摘要一致，见[故障核对](amd64.md#托管-runner-上的-kvm-权限)。

- 本地已停止判题并卸载 QEMU 10.0.0，清理镜像、虚拟盘、系统包和客户端缓存。现有双平台证据是卸载前取得的。不要在 Mac 自动恢复客机或在宿主执行题目。当前 amd64 客户端预检见[记录](clients.md#linux-x86_64-客户端准备和本机停止记录)。

- 本轮[授权](approval.json)总上限 ¥30，已用 ¥0，余额 ¥30。派发、预留、待核销、未决交付均为 0。R33 不沿用。控制进程未继承 MU_DEEPSEEK_API_KEY，交互式登录 shell 可见，仅检查是否存在。未建立正式请求账本。2026-12-27 用户另准临时分支 bench/r34-controls-01 上的三题六次离线判题，复用 deep-swe.yml。不含密钥、保留题、私有记录、模型调用或产品分支推送。
- 受限入口 B 为 586636e，双平台共 38 个真实场景通过。A、B、Pi、Codex 的合成模型传输再验 8/8。μ 原生传输先单独模拟 6 次，再接入 Pi、Codex 后共同模拟 12 次，逐次预留和核销均相符。690aad6 已核对[提交采集与独立重建](collection.md)。首次试跑的旧脚本回执已因摘要不符被拒绝。两台新客机复验 [HTTPX 无关提交](evidence/d1-delivery.json)，原测试 1404/1404、新增 0/108、奖励 0，符合预期，不计为自主试次。f347310 的六组离线回归 239 项通过。当前产品路径和正式客户评测的边界见[报告](report.md)与[传输记录](clients.md)。
- [九套镜像](evidence/registry.json)的 64 个不同层均完成双摘要校验。[九题工作盘复核](evidence/observations.json)9/9。首次第 7 项因同时保留两份盘空间不足中止，30611a0 改为完整流式比对并从空目录复验成功。V/T 继续密封，准备方保留私有草稿，公开清单只登记总摘要。
- [D1](evidence/a-d1.json) 和 [D2](evidence/a-d2.json) 空操作、参考解均为 0/1，旧测试 1404/1404 与 132/132。[D3](evidence/a-d3-rejected.json)解决 MongoDB 日志轮换后仍为 0/0，旧测试分别为 94/168、161/168。[追加诊断](evidence/d3-diagnostic.json)为 167/168、155/168，最后一次发现 13 项超时。保留原始时限和计数，不替换首试。当前 Mac 的 x86 模拟器仅支持 TCG，显式 KVM 已验证拒绝，当时未验证正向。[显式工作盘](amd64.md)已在 TCG 合成夹具确认初始可用 20 GiB，11 项启动检查通过，尚未验证完整题库任务挂载。
- 5a09796 将工程 Release 与正式试次启动程序分列。A、B 已验证 aarch64 发行程序，x86_64 试次程序和驱动尚未部署。f347310 按 690aad6 重新生成并核对三题各两份判题程序及启动镜像。六份原始日志按历史程序可复算，按现程序全部被拒绝。D1、D2 原通过只作历史，D3 原失败保留。当时三题合格校准为 0/3，本机 TCG 复核只完成 D1 空操作，参考解阶段按用户要求中断。[中断记录](evidence/local-tcg-stop.json)不计入完整控制。见[复核记录](report.md#正式试次启动程序和判题校准复核)。
- 总检查返回 1，PARTIAL。24 个首试均缺失。没有可做采纳判断的候选，不得从旧失败推断当前原因。产品改动保留在本地。临时验证分支从公开 main e141623 单独准备，之后按新增授权扩展无凭据预检。

先执行 `git status --short --branch`、`git worktree list`、`git rev-parse HEAD`，再核对受保护的审批、试次与待定请求。下一条安全命令为 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`。执行 `python3 -IB benchmarks/clients/check_joint.py` 复查读取、写入和固定命令提交。不得将其视为通用工具授权。固定 HTTPX 跨机预检已通过。继续准备真实任务的逐项审批、受限执行和工具反馈，不能沿用固定命令控制的许可。正式运行还需同端权限、生产传输、身份、工作盘和时限证明。核实本地账户、费率、服务窗口与执行位置后方可冻结计划与唯一账本。任何条件不足不得派发。
