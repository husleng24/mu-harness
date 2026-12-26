# R34–R41 离线证据格式 v1

由仓库根目录运行。检查器仅读取本目录及仓库里的统计定义，不启动任务、不访问网络、不写账本。判据见[实施目标](../../r34-r41-goal.md)。

```sh
python3 -B benchmarks/test_verify_goal.py
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

退出码 1 表示 `PARTIAL`，在 `missing` 列明欠缺项。2 表示 `INVALID`，材料冲突、格式错误、未核销费用、违规效果都要先处理。只有材料齐备、独立复算和报告一致才返回 0 和 `PASS`。这只能检查脱敏记录的一致性。执行者仍须复核原始测试、独立判题、受保护账本、审批来源、客户端出处和时序。测试仅在临时目录合成记录，禁止将其作为实测。

## 冻结清单

[manifest.json](manifest.json) 的 `null` 表示尚未取得或冻结，不能推断为授权或零费用。D 的题目摘要和两类测试数量来自 [DEEP_SWE](../../../benchmarks/live/runner.py)。V、T 必须各补三道未参与调试、仓库互异的真实任务。记录稳定 ID、仓库标识、任务 checksum、新增和原有测试数、交付类型，以及起点、镜像、含获准用户变更的输入、独立判题器、题意各自的 SHA-256。保留题使用脱敏标识，实际材料由独立准备者保管。顺序按 `order` 的 24 个位置，V 轮换 B/C，T 轮换首位。

`policy` 记录真实模型版本 model、推理强度 effort、服务条件 service、网络条件 network、CPU 数 cpu、内存字节 memory_bytes、每次的请求数 max_requests 与毫秒 max_ms、每次和全轮费用上限 trial_units、total_units。scope_sha256、toolchain_sha256、authorization_sha256 分别绑定授权策略、工具链、当轮明确授权。rates 给出 hit、miss、output 单个 token 费率。所有费用用整数，1 单位为 0.00000001 元。不得将本文件用作授权来源。

首次自主请求前对完整清单调用 [plan_digest](../../../benchmarks/verify_goal.py)，冻结为 plan_sha256。参与摘要的对象包括 schema、seed、tasks、order、policy、controls，另以 A 绑定 versions.A、以 inventory 绑定 A 的 linux 和 darwin 两份发现清单。对象摘要按 Python `json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)` 默认 ASCII 转义后编码为 UTF-8。所有摘要为小写十六进制。版本、测试清单及明确批准的修订可分阶段追加，保留原始提交。A/B/C/F 各自记录 40 位 commit、source_sha256 构建输入、binary_sha256 Linux 实验二进制、config_sha256 生效行为配置。Pi 和 Codex 另记官方来源 origin 为 official 以及具体 release。把各端协议和能力差异写入报告。inventory 按平台和构建配置用独立的 CTest 发现清单填入测试名，不从通过数反推。

### 费用和时段

若预留和实际计价不同，policy 另填 reserve_rates 与 window。reserve_rates 和 rates 均为 hit、miss、output 三项整数。每项预留单价须不低于对应实付单价。window.start_ms 和 window.end_ms 是一次连续获准服务时段的 UTC Unix 毫秒时间戳，含起点，不含终点。时段与费率由本轮授权和已核实的服务条件确定。不得根据时钟自动切换费率或进入下一时段。

派发前从 max_input、max_output 整数上界计算预留，输入取 reserve_rates 两种输入价的较高值，输出取该表的输出价。未指定 reserve_rates 时沿用 rates。核销只按 rates 和实际用量。窗口内的 [账本](../../../benchmarks/goal/journal.py) 同时保存上界和 reserved_ms、settled_ms。预留持久化前后检查时段，受信驱动仍须在实际传输前检查期限并强制用量上界。截止、时钟倒退、金额不符、结果不明或跨窗结算都须停止，已写入的未决预留保留待核对。检查器核对所有试次与计费控制的窗口、时序、上限、计量及累计余额。无窗口且两种单价相同时保留原账本接口。

## 控制

[results.jsonl](results.jsonl) 每行一个对象，以 stage、task、version、platform、trial 唯一定位。kind 为 control 或 trial。另填 commit、artifact 和 sha256。artifact 必须是本目录下单层 `evidence/*.json` 普通文件。sha256 按文件原始字节计算。文件内重复 platform 和 commit 以核实归属。控制可分行，名称不得重复，开发中 version 为 work 的记录不抵正式验收。脱敏产物只保留必要事实，原始材料在受保护位置复核。

控制文件以 checks 标记要验收的名称，以 details 按名称给出实测数据。必需项见清单 controls。仅有布尔通过标记无效。

- release 和各 asan 项记录 exit、total、passed 测试名数组、skipped 数组与 arch。release 记录实际 binary_sha256 与 minimal 两行输出，Linux 上用于试验的程序摘要须与版本清单一致。独立的修复版重建只对照基线测试清单。asan 组还需 asan 和 ubsan 实际验证标记。
- environment_pair 的 decision 与 keep 分别记录决策、批准、独立检查三项计数。四种长任务、chat_smoke 直接保留各脚本的 JSON 行数组。核对调用与预算、归档量、命名值选择、停止类型、峰值和派发数。feedback 记录 peer_sha256 及两组 cases，分别核对输入输出摘要、决策次数和批准数。historical_tables 和 live_unit 记录 exit，后者另记 total。历史统计只用于复算。
- grade_D1 等按题给出 verifier_sha256 与 rows，沿用 [nop 和 oracle](../../../benchmarks/live/deep_swe.py) 的两条原始判分结构。判题控制必须在对应自主请求之前。
- 工程控制使用 exit、passed 具名测试数组和 log_sha256。逐项名称见检查器 CASES。build 还需 isolated_ctest，按 A Linux release 清单核验。candidate 的 counterexample、positive、reverse 是实际布尔结论，负结果也要保存。defaults 用 selected、空 overrides 和 effective_sha256 证明 F 无覆盖时的生效配置与所选版本相符。正式 transport 控制另给出 rounds 为 2、entry、model、version_sha256，均须符合已冻结条件。计费控制同样需要 events 和 ledger_sha256。

正式判题控制先于该组自主试次。B 需先通过 R35–R38 工程控制。完成 B 的三次 D 才能记录 R39 正式诊断，随后记录 R40 候选控制并采集 C。完成 R40 首试及必要修订后才可记录最终版本默认行为、三端传输和 T 的判题控制。单独的合成预演不抵正式位置。

## 自主试次

平台固定 linux。文件内另记 kind 为 autonomous、source 为 live、task、version、trial、entry、plan_sha256、version_sha256、input_sha256、verifier_sha256。版本摘要绑定对应版本对象。entry 为 mu run、mu_submission_open/run、pi 或 codex。模拟、回放、旧 worker 不得参与。isolated、authorized、cleanup 必须为真，pending 为假。trace_sha256 关联各自独立的脱敏执行证据，不能跨试次复用。ledger_sha256 取 Journal.events(position, trial=trial) 所返回完整计量数组的规范摘要。对已合入活动字段的 events 使用检查器 meter_digest 可得同一摘要。只保留 id、model、reserved、charged、input、hit、miss、output、settled 和存在时的 max_input、max_output、reserved_ms、settled_ms。受保护原账本仍由执行者独立核对。

events 按派发顺序保存。每项有全局唯一 id、实际 model、input、hit、miss、output、reserved、charged、settled，且 input 等于 hit 加 miss。核算每次派发前的上限和响应后的实付，计入失败与无效尝试。另记本轮动作 approvals、repeated、edits 次数，retested 表示最后修改后有实际复测，elapsed_ms 为相对试次起点的毫秒。时间不得倒退。可选 dispatches 必须等于请求事件数。试次另有总 elapsed_ms、stop、独立判题标志 independent、同判题控制结构的 rewards、diff_sha256、delivery、verified 和 success。未交付填 none 与 verified 为假。提交交付记录 git_commit，补丁记录 apply_check 和 applied，保留工作树记录 history_unchanged。核验交付的 delivered_sha256 必须等于冻结差异摘要。

成功须能核对真实输入、输出用量与修改活动。正常失败照实计分，不能重做。独立证明的外部故障可用 stop 为 external_invalid、success 为假并附 fault_proof_sha256。先核销，保留原始行，缺口继续待验。原位置无有效结果时不能继续后面的自主试次。仅经明确批准后在 amendments 中追加 position、plan_sha256、original_sha256 和 authorization_sha256。第二次使用 trial 为 2，replaces_sha256 指向原始文件摘要，报告同时保留 first_only 口径。

## 复算与报告

summary 的 groups 逐组列分母、成功和失败数、无效数、缺口、用量、费用及复测。pairs 的三项按左端胜、平、负排列。attempts 保留逐次结论。无分母时为 null。检查器按 R40 重新选择 B 或 C，候选没有收益可形成完整负结果。待全部证据齐备时，将复核后的输出中 summary 对象单独存为 summary.json，在 report.md 用相对链接引用。这个附件包含清单和结果摘要，任何输入变化后都须重新核对。检查器不推断自然语言的通过结论。
