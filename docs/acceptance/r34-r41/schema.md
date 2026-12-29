# R34–R41 离线证据格式 v1

由仓库根目录运行。检查器仅读取本目录及仓库里的统计定义，不启动任务、不访问网络、不写账本。判据见[实施目标](../../r34-r41-goal.md)。

```sh
python3 -B benchmarks/test_verify_goal.py
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

退出码 1 表示 `PARTIAL`，在 `missing` 列明欠缺项。2 表示 `INVALID`，材料冲突、格式错误、未核销费用、违规效果都要先处理。只有材料齐备、独立复算和报告一致才返回 0 和 `PASS`。这只能检查脱敏记录的一致性。执行者仍须复核原始测试、独立判题、受保护账本、审批来源、客户端出处和时序。测试仅在临时目录合成记录，禁止将其作为实测。

## 冻结清单

[manifest.json](manifest.json) 的 `null` 表示尚未取得或冻结，不能推断为授权或零费用。D 的题目摘要和两类测试数量来自 [DEEP_SWE](../../../benchmarks/live/runner.py)。V、T 必须各补三道未参与调试、仓库互异的真实任务。记录稳定 ID、仓库标识、任务 checksum、新增和原有测试数、交付类型，以及起点、镜像、含获准用户变更的输入、独立判题器、题意各自的 SHA-256。保留题使用脱敏标识，实际材料由独立准备者保管。顺序按 `order` 的 24 个位置，V 轮换 B/C，T 轮换首位。

`policy` 记录真实模型版本 model、推理强度 effort、服务条件 service、网络条件 network、客机加速器 accelerator（tcg 或 kvm）、CPU 数 cpu、内存字节 memory_bytes、每次的请求数 max_requests 与毫秒 max_ms、每次和全轮费用上限 trial_units、total_units。scope_sha256、toolchain_sha256、authorization_sha256 分别绑定授权策略、工具链、当轮明确授权。rates 给出 hit、miss、output 单个 token 费率。所有费用用整数，1 单位为 0.00000001 元。不得将本文件用作授权来源。

首次自主请求前对完整清单调用 [plan_digest](../../../benchmarks/verify_goal.py)，冻结为 plan_sha256。参与摘要的对象包括 schema、seed、tasks、order、policy、controls、sealed_preparation、diagnostic_calibration、approval，另以 A 绑定 versions.A、以 inventory 绑定 A 的 linux 和 darwin 两份发现清单。对象摘要按 Python `json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)` 默认 ASCII 转义后编码为 UTF-8。所有摘要为小写十六进制。版本、测试清单及明确批准的修订可分阶段追加，保留原始提交。inventory 按平台和构建配置用独立的 CTest 发现清单填入测试名，不从通过数反推。

### 发行验证与试次程序

每个版本保留 40 位 commit、source_sha256 产品构建输入、config_sha256 生效行为配置。A、B、F 的 release 对象用 arch 和 binary_sha256 单独登记 Linux Release 发行验证程序。A 和 B 已有的 aarch64 摘要对应[基线](evidence/a-linux.json)和[集成矩阵](evidence/b-matrix.json)。分列前的版本对象可在 `bdc559cfcd34de397e8de6139e1ee8a58a7ab71a` 的清单中复算，历史工程记录保持原样。Pi 和 Codex 的 origin 为 official，release 仍为官方发布版本字符串。

每个版本顶层另有四个试次字段。A 必须在冻结计划前补齐，其余版本在自身正式传输或试次前补齐。未知值填 null，只能表示待验。受信启动器应从实际部署和构建记录复核四项，派发前有任一缺失或不一致即停止。

- arch 固定为 x86_64，对应本研究的 Linux amd64 任务客机。
- entry 固定为该版此次研究采用的准确入口。μ 选择 `mu run` 或 `mu_submission_open/run`，Pi 和 Codex 分别用 `pi`、`codex`。
- binary_sha256 取实际启动的程序字节。无头 μ 取链接同版 Submission 的驱动可执行文件，不能借用发行程序或合成探针摘要。解释型入口取实际客户端入口文件，并在构建清单绑定解释器与依赖。
- driver_build_sha256 取规范化驱动构建清单的摘要。原始清单由受信驱动留存，应能复查产品提交、驱动源码、工具链、构建参数、依赖、入口和产物。报告另列各端协议和能力差异。

本轮 A/B 的 `native_builds` 登记[构建清单原件](evidence/native-builds.json)及文件摘要。每版对象单独按上述 JSON 规范计算 driver_build_sha256。observations 另绑定读取、编辑和交付三份原始回执，均须与对应版本的源码和程序相符。计划摘要包含整个登记项。`python3 -IB benchmarks/clients/check_build.py` 从 Git 复算输入并独立检查这些回执。

正式 transport 和自主试次须分别报告实测的四项及完整版本对象的 version_sha256。检查器逐项比较凭据与清单，不能从版本对象摘要反推出实际启动程序。原始构建清单和启动前实测仍须独立复核。

### 费用和时段

若预留和实际计价不同，policy 另填 reserve_rates 与 window。reserve_rates 和 rates 均为 hit、miss、output 三项整数。每项预留单价须不低于对应实付单价。window.start_ms 和 window.end_ms 是一次连续获准服务时段的 UTC Unix 毫秒时间戳，含起点，不含终点。时段与费率由本轮授权和已核实的服务条件确定。不得根据时钟自动切换费率或进入下一时段。

派发前从 max_input、max_output 整数上界计算预留，输入取 reserve_rates 两种输入价的较高值，输出取该表的输出价。未指定 reserve_rates 时沿用 rates。核销只按 rates 和实际用量。窗口内的 [账本](../../../benchmarks/goal/journal.py) 同时保存上界和 reserved_ms、settled_ms。预留持久化前后检查时段，受信驱动仍须在实际传输前检查期限并强制用量上界。截止、时钟倒退、金额不符、结果不明或跨窗结算都须停止，已写入的未决预留保留待核对。检查器核对所有试次与计费控制的窗口、时序、上限、计量及累计余额。无窗口且两种单价相同时保留原账本接口。

## 控制

[results.jsonl](results.jsonl) 每行一个对象，以 stage、task、version、platform、trial 唯一定位。kind 为 control 或 trial。另填 commit、artifact 和 sha256。artifact 必须是本目录下单层 `evidence/*.json` 普通文件。sha256 按文件原始字节计算。文件内重复 platform 和 commit 以核实归属。控制可分行，同一有效控制不得重复，D 的历史与失败校准按下文单列，开发中 version 为 work 的记录不抵正式验收。脱敏产物只保留必要事实，原始材料在受保护位置复核。

控制文件以 checks 标记要验收的名称，以 details 按名称给出实测数据。必需项见清单 controls。仅有布尔通过标记无效。

- release 和各 asan 项记录 exit、total、passed 测试名数组、skipped 数组与 arch。release 记录实际 binary_sha256 与 minimal 两行输出，Linux 的架构与程序摘要须与对应版本的 release 对象一致。独立的修复版重建只对照基线测试清单。asan 组还需 asan 和 ubsan 实际验证标记。
- environment_pair 的 decision 与 keep 分别记录决策、批准、独立检查三项计数。四种长任务、chat_smoke 直接保留各脚本的 JSON 行数组。核对调用与预算、归档量、命名值选择、停止类型、峰值和派发数。feedback 记录 peer_sha256 及两组 cases，分别核对输入输出摘要、决策次数和批准数。historical_tables 和 live_unit 记录 exit，后者另记 total。历史统计只用于复算。
- grade_D1 等按题给出 verifier_sha256 与 rows，沿用 [nop 和 oracle](../../../benchmarks/live/deep_swe.py) 的两条原始判分结构。判题控制必须在对应自主请求之前。
- 工程控制使用 exit、passed 具名测试数组和 log_sha256。逐项名称见检查器 CASES。build 还需 isolated_ctest，按 A Linux release 清单核验。candidate 的 counterexample、positive、reverse 是实际布尔结论，负结果也要保存。defaults 用 selected、空 overrides 和 effective_sha256 证明 F 无覆盖时的生效配置与所选版本相符。正式 transport 控制另给出 rounds 为 2、model 和上文规定的试次身份及版本摘要，均须符合已冻结条件。计费控制同样需要 events 和 ledger_sha256。

正式判题控制先于该组自主试次。B 需先通过 R35–R38 工程控制。完成 B 的三次 D 才能记录 R39 正式诊断，随后记录 R40 候选控制并采集 C。完成 R40 首试及必要修订后才可记录最终版本默认行为、三端传输和 T 的判题控制。单独的合成预演不抵正式位置。

### B 的 R35–R38 集成证据

四份控制文件都以 related_sha256 绑定同一组 [B 构建矩阵](evidence/b-matrix.json)、[入口记录](evidence/b-entries.json)、[客机套件](evidence/b-guest-suites.json)和[独立复验](evidence/independent.json)。按 evidence 目录下这四个固定文件名记录原始字节摘要。各细项 log_sha256 对应入口记录文件。单独改变引用、替换文件或仅重写通过标记都不足以通过复核。

- 矩阵、入口、套件指向同一个 B 提交。Linux Release 二进制对应 B 的 release.binary_sha256。独立复验的 mu_sha256 对应 A 的 release.binary_sha256。按平台从 A 发现清单加上受限入口的新测试，并重算无凭据控制。
- 核对 Linux 的 12 个场景与 macOS 的 7 个场景各经 CLI 和工作台执行，共 38 条，含两端预算耗尽。逐项核对请求数、批准顺序、退出码、结果、输入和补丁。正常关闭须有启动、进程组为空、已卸载、已移除和无清理错误的回执。实际执行命令的用例还需有资源统计。发生源漂移、取消或进程被杀的入口没有肯定回执，不从退出码推断已回收，另核客机监督方与套件结果。
- 核对 Store 开关、42 文件双输入、关键故障用例和监督方的无效请求、退出失败、超时及再次启动。各套件须退出成功且无残留进程。
- 干净输入和缺陷输入分别与两平台运行记录对应。四个构建修复用例应用补丁后的 rebuilt_sha256 均须等于独立 fixed 输入。原始失败记录保留核对，最终隔离 CTest 绑定 reviewed 日志、fixed 输入和 A 的 Linux 发现清单。R36 与 R38 的 isolated_ctest 须与独立文件逐项一致。

## 自主试次

平台固定 linux。文件内另记 kind 为 autonomous、source 为 live、task、version、trial、arch、entry、binary_sha256、driver_build_sha256、plan_sha256、version_sha256、input_sha256、verifier_sha256。试次程序与版本摘要须符合上文的冻结条件。模拟、回放、旧 worker 不得参与。isolated、authorized、cleanup 必须为真，pending 为假。trace_sha256 关联各自独立的脱敏执行证据，不能跨试次复用。ledger_sha256 取 Journal.events(position, trial=trial) 所返回完整计量数组的规范摘要。对已合入活动字段的 events 使用检查器 meter_digest 可得同一摘要。只保留 id、model、reserved、charged、input、hit、miss、output、settled 和存在时的 max_input、max_output、reserved_ms、settled_ms。受保护原账本仍由执行者独立核对。

events 按派发顺序保存。每项有全局唯一 id、实际 model、input、hit、miss、output、reserved、charged、settled，且 input 等于 hit 加 miss。核算每次派发前的上限和响应后的实付，计入失败与无效尝试。另记本轮动作 approvals、repeated、edits 次数，retested 表示最后修改后有实际复测，elapsed_ms 为相对试次起点的毫秒。时间不得倒退。可选 dispatches 必须等于请求事件数。试次另有总 elapsed_ms、stop、独立判题标志 independent、同判题控制结构的 rewards、diff_sha256、delivery、verified 和 success。未交付填 none 与 verified 为假。提交交付记录 git_commit，补丁记录 apply_check 和 applied，保留工作树记录 history_unchanged。核验交付的 delivered_sha256 必须等于冻结差异摘要。

成功须能核对真实输入、输出用量与修改活动。正常失败照实计分，不能重做。独立证明的外部故障可用 stop 为 external_invalid、success 为假并附 fault_proof_sha256。先核销，保留原始行，缺口继续待验。原位置无有效结果时不能继续后面的自主试次。仅经明确批准后在 amendments 中追加 position、plan_sha256、original_sha256 和 authorization_sha256。第二次使用 trial 为 2，replaces_sha256 指向原始文件摘要，报告同时保留 first_only 口径。

### R39 正式诊断

R39/B/linux 的 details.diagnosis 除 exit、passed、log_sha256 外还须保存 rows，依次为 D1、D2、D3 三个对象。每行包含 task、traces、comparison 和 counterevidence_sha256。traces 仅含 A、B 两个键，值为各自相对于验收目录的 `evidence/文件名.json`。六份轨迹须独立，不能与结果文件共用路径。counterevidence_sha256 保存对应题目反证的 SHA-256，log_sha256 继续绑定最小实验日志。

这六个位置的试次 trace_sha256 均取对应脱敏轨迹**完整 JSON 对象的规范摘要**。按[诊断格式](diagnosis.md)关联试次号、版本、冻结清单、计量摘要和逐个事件 ID。comparison 是 `diagnose.compare` 返回的完整对象，含 left、right 和 first_difference。总检从轨迹和已核对的有效试次重算整个对象。任一字段不一致、缺项、合成或重放标记、混用外部故障原记录都会中止。试次失败、未发现差别或证据不足时保留真实结论。

总检通过该项后，summary.diagnosis 按相同顺序保留每题的 trials 和 trace_sha256 两个 A/B 映射、重算的 comparison 和对应的 counterevidence_sha256。每题反证的内容和因果解释仍需独立复核。

## 复算与报告

summary 的 groups 逐组列分母、成功和失败数、无效数、缺口、用量、费用及复测。pairs 的三项按左端胜、平、负排列。attempts 保留逐次结论。无分母时为 null。检查器按 R40 重新选择 B 或 C，候选没有收益可形成完整负结果。待全部证据齐备时，将复核后的输出中 summary 对象单独存为 summary.json，在 report.md 用相对链接引用。这个附件包含清单和结果摘要，任何输入变化后都须重新核对。检查器不推断自然语言的通过结论。

### D 判题的独立输入

grade_D1 至 grade_D3 的 disk 和 identity 分别记录只读盘摘要、字节数、配置摘要，以及从干净副本读出的 HEAD 和 Git 树。检查器把它们与冻结输入核对，两次控制必须使用相同 HEAD 和树，各有独立的 job、启动镜像、日志与补丁摘要。空操作的补丁必须为空。验证器检查 2 个 vCPU、8192 MiB 和客机退出状态，再结合原判分要求核对。每次启动的真实来源和原始记录仍由执行者复核。

### 判题程序变化后的重新校准

holdout_commitments 与 sealed_preparation 均进入冻结计划摘要。后者的 registry 按文件路径和 SHA-256 绑定获取回执，再按 index_sha256 对照独立准备观测中的 registry_sha256。见[复查入口](preparation.md#封存和镜像回执的交叉核对)。

本轮已有封存题单和[预算批准记录](approval.json)。总检核对批准文件、清单的 approval 及已登记策略中的 authorization_sha256 三者一致。核对摘要无法代替派发前的账户、费率、时段和权限检查。

690aad6 收紧了 Git 工作树检查。清单 diagnostic_calibration 记录程序来源 revision、三份原始文件的路径及摘要、六个新程序和启动镜像的摘要。[重建命令](trials.md#判题输入复核)不执行题目。历史与新控制均只使用 R34/A/linux 的单题 control 行，task 等于检查名且不含计费事件。

- 原 trial 1 的 TCG 材料按原始事实复核，不得删除或改写。D1、D2 原有的通过记录列入 superseded_graders，D3 原失败列入 rejected_graders。三者都不计入首试前置条件。
- 每题从 trial 2 顺序追加。核对新程序、启动镜像和明确的 accelerator，原盘、起点、树及参考补丁必须相同。新日志不可复用。相同输入会生成相同的启动镜像，独立启动仍需另验原始记录。三题的有效平台必须一致，即使 policy 尚未冻结。
- 新的失败控制继续保留。三题各有一对当前程序的合格校准后，方可满足 D 的判题前提。控制序号独立于付费试次，不能借重新校准替换正式结果。

### 独立核对客户端提交

同样的磁盘、初始身份和客机证据也适用于 V/T 的提交型题目。交付已验证的提交另附 `commit_receipt`。其 base 与本题两次判题控制的初始 HEAD 相同，tip 等于 git_commit，tree 为不同于起点的最终 Git 树。ancestor 表示在独立副本验证起点是 tip 的祖先。bundle_sha256 绑定实际客户提交对象，patch_sha256 绑定从这些对象重建的非空差异。input_sha256、verifier_sha256、rewards 与该次试验相同。另记录独立判题 job_sha256、log_sha256 与 guest_exit。原来的检查只核对提交 ID 长度和两处手填差异，空差异或无关提交也能被误计为成功。新增回归在原实现上三例均失败。

在客户进程已停止、原项目只读、收集者拥有另一个私有输出目录时，以原始完整起点运行 `git bundle create "$private/candidate.bundle" "$base"..HEAD` 并保留 `git diff --binary "$base" HEAD` 的 SHA-256、HEAD、HEAD 的树、起点和包摘要。空操作或仅有未提交文件时不得代交。下面两个调用只供受信判题驱动使用。delivery 仅含 base、tip、tree、patch_sha256 和 bundle_sha256。包作为 base64 嵌入一次性 initramfs，当前原始包上限为 8 MiB，展开脚本约 11 MiB。超限显式中止并记录，不能截取部分历史。

```python
program = grade.job(cache, archive, name, "commit", delivery=delivery, bundle=bundle)
proof = grade.commit_receipt(raw, cache, archive, name, delivery, bundle, identity)
```

两次调用之间用新客机、已核验的任务只读盘和 program 得到 raw。只有独立判题机含原判据。客机在另一个干净克隆中核对 bundle 的依赖、唯一 HEAD、祖先、最终树与实际二进制差异，不执行客户分支的程序来采集交付物，不创建提交。原始判题脚本仍在未变更的原始副本中运行。回执按同一份交付重新生成启动脚本摘要并核对退出状态、初始身份、差异和成绩。证据检查不能替执行方证明原始文件来源。当前实现的客机生成器只覆盖 D，尚未对真实客户端运行。离线回归用 `python3 -B benchmarks/goal/test_commits.py` 和 `python3 -B benchmarks/test_verify_goal.py`。

### 未通过的设施控制

正式派发前的 D 判题控制若完整返回但计数未满足登记条件，用单独的 control 行和独立的 trial 序号保留原始两组事实。其 task 是检查名，checks 仅包含该名称及 false，不含 events。检查器同样核对来源、镜像、身份、启动、退出、两项计数范围和差异，并要求至少有一项登记判据确实失败。它把原始计数及证据摘要加入 rejected_graders，保留对应的缺项，不允许进入真实首试。不能把合格对照标成失败。修正设施后另记一对独立实测，不能覆盖原记录。没有产生分数的启动失败只在报告保留诊断和摘要。

### 九题预锁

`sealed_preparation` 指向[全量复核回执](evidence/observations.json)，sha256 核对原始文件，tasks_sha256 绑定准备方私有草稿的完整 tasks 对象。共享清单在正式准入前不展开 V/T，检查器继续报告缺项。准备方可在私有内存中将草稿 tasks 放入当前清单，再做 registration 核对。完整题单有任何变化均拒绝，包括重新计算 plan_sha256 的情况。正式计划摘要还包含 sealed_preparation。此处的九次新启动只确认工作盘身份，不能代替判题，也不能从这些数字推断已派发模型。

### 保留题的解封顺序

私有准备阶段原有的 `holdout.locked` 用于在封存进程内复核整份分配。正式判题改用 `holdout.release(root, dest, slot)`，其中 root 指向本目录，dest 指向私有封存目录，slot 是单个登记位置。先对本地验收材料运行同一份总检查，再判断阶段。V 需要 C 的反例记录以及 D 三题在 C 上的有效试次，失败也算有效。T 需要 R40 全部有效、F 默认值核对以及 F、Pi、Codex 各自的两轮正式传输控制。前置证据必须是更早的记录，同一行的字段顺序没有时间含义。

满足条件后只读取对应集合的私有文件，再核对该位置承诺值以及清单里的题号和仓库摘要。仅返回一个位置的准备信息，不会打印题名、读取另一组、批准发送、运行判题或派发模型。`python3 -B benchmarks/goal/test_holdout.py` 用虚构分配验证顺序、身份与缺少另一组文件时的行为。`python3 -B benchmarks/test_verify_goal.py -k holdout_graders` 复验提前写入 V、T 判题行均被拒绝。

### C 使用与 B 相同的原生构建条件

本轮 `attempt.c` 通过 `mu_run_options_defaults` 取产品默认值，命令行只传请求数、模型、题面与输出上限。产品 CLI 的策略开关可用于离线反例，正式驱动没有这个参数。C 如须改变该默认行为，用单独候选提交，选定 F 前不改 B 身份。`versions.C.driver` 是 `check_build.build_record` 在相同 `mu-b` 目录构建的记录，除 `product` 和 `binary_sha256` 外逐项等同已核对的 B。`source_sha256` 取实际 `product.digest`。构建记录摘要、提交、源文件数、二进制、架构和入口均需核对。由于该驱动没有运行时选项可改变实验因素，沿用 A 或 B 的源码或二进制不能证明 C 已生效。结构核对本身不能代替 KVM 测量或单变量行为测试。

`DIAGNOSTICS` 由 `ORDER` 中全部 D 位置生成。`MU_SLOT` 将 A 指向 `mu-a`，B 与 C 共用 `mu-b`，工具链身份不变。C 准入先复核 A/B，再用已登记的 C 产品清单及二进制逐一匹配本次客机测量。缺少候选反例、前序试次不齐、产品身份不符均停止。该选择只在正式接入前审查，不通过缓存传递任意可执行文件。每个 D 结果都要重算观察、账本及托管回执，R39 的 `diagnose.compare` 单独要求 A 与 B。

`python3 -B -m unittest discover -s benchmarks/goal -p 'test_native*.py'`、同目录 `test_diagnostic*.py`、`python3 -B benchmarks/goal/test_hosted_proof.py`、`python3 -B -m unittest discover -s benchmarks/diagnosis`、`python3 -B benchmarks/test_verify_goal.py`、`python3 -B -m unittest discover -s benchmarks/clients -p 'test_native*.py'` 依次通过 50、2、4、21、34、73 项。合成 C 的准入测试逐一替换源、二进制、构建名和前置控制，均未被当成正确启动。未派发真实 C。

### 复核公开的原生试次

完成初次核验后，`verify_goal.py` 对有原生构建记录的 μ 有效试次再次用 `goal/native_evidence.py` 核对。未交付仍须保留 `collection` 和独立 `nop_receipt`，核对同一题、起点树、空差异、判题任务、启动盘、判分和交付证明摘要。提交回执和空操作回执二者只能出现一项。另将托管端的意图摘要与客户端的终态对照，核对逐项批准、命令回执和复测版本，从原始提议、投票与版本变化重算干预、重复、编辑次数和反馈证据。无编辑轮次只能从公开材料验证用时区间，精确释放时刻仍由私有账本复核。外部中断继续按中断协议核对，不为其补造命令、编辑或判分。

`python3 -IB benchmarks/goal/test_registered_inputs.py` 在临时副本修改 R39/D2/B 的回执、收集树、干预或重复次数，并重算试次文件摘要。原六个样本仍有效，六种改动分别拒绝。`python3 -IB benchmarks/goal/test_native_evidence.py` 覆盖合成提交、未交付、冲突回执、终态与票据不符。

### 单独计费的协议检查

`R41/Codex/darwin/protocol` 是 Mac 端的合成输入检查，登记为 `kind=control`，不增加冻结的成绩位置或替代 Linux 客户端控制。`goal/protocol_check.py` 只认第二次中断之后的独立批准、固定请求字节、模型版本和费率。账本顺序包含两行预留，`ledger_sha256` 绑定两条完整记录。只有第二行产生上游计量和 `control_requests`。第一行保留原编号、原金额上界、核对时间、未派发标识和独立证明，没有虚构 token 或模型用量。该核对只适用于此一历史事实，不能从其他传输错误推导零费用。正式试次前序仍须指向对应的无效成绩记录。
