# R34–R41 验收报告

按[实施目标](../../r34-r41-goal.md)判定。[进度](progress.md)随实测更新。自主试次按[已关账结果](results.jsonl)复算，原始首试和获准替代分列。后文保留各阶段的现场记录，文中零派发等历史数字只对应记录当时。

## 当前实测

R34–R40 通过。按[采纳门槛](candidate.md#采纳决定)，C 未使任何验证题从失败变为成功，F 选择 B。[T1/F](trials.md#t1f-首试) 和 [T1/Pi](trials.md#t1pi-首试) 均未提交。Pi 有工作树变化但末次修改未复测。T1/Codex 四次外层中断均已核销，[第四次中断](trials.md#t1codex-尾部分段中断)发生在最后一条授权之后。还缺该位置和 T2、T3 共七个有效结果。[合并后真实链路合成预检](trials.md#合并后复验)通过，未调用模型，未进入计分。[第五次替代已单独获准并登记](trials.md#第五次替代登记)，未派发。独立的[合并前交付版本](#草稿输入与交付复验)已完成双平台复验。

截至 T1/Codex 第四次中断关账，只汇总已独立核对并关账的记录。在途请求和预留见[进度](progress.md)。

| 统计范围 | 计划 | 已启动 | 有效 | 成功 | 失败 | 无效 | 缺测 | 请求 | 费用 ¥ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 仅原始首试 | 24 | 18 | 15 | 0 | 15 | 3 | 9 | 1056 | 16.09515928 |
| 含获准替代 | 24 | 24 | 17 | 0 | 17 | 7 | 7 | 1266 | 18.35540512 |
| D / A | 3 | 5 | 3 | 0 | 3 | 2 | 0 | 254 | 3.94145232 |
| D / B | 3 | 3 | 3 | 0 | 3 | 0 | 0 | 210 | 3.34386904 |
| D / C | 3 | 4 | 3 | 0 | 3 | 1 | 0 | 217 | 4.09172464 |
| V / B | 3 | 3 | 3 | 0 | 3 | 0 | 0 | 210 | 3.32550512 |
| V / C | 3 | 3 | 3 | 0 | 3 | 0 | 0 | 175 | 2.85667064 |
| T / F | 3 | 1 | 1 | 0 | 1 | 0 | 2 | 70 | 0.33855476 |
| T / Pi | 3 | 1 | 1 | 0 | 1 | 0 | 2 | 70 | 0.27578796 |
| T / Codex | 3 | 4 | 0 | 0 | 0 | 4 | 3 | 60 | 0.18184064 |

单独的 Mac [协议控制](evidence/protocol.json)有 1 次实际调用，¥0.00109200。含控制的全轮总计 **1267 次，¥18.35649712**，¥30 额度余 ¥11.64350288。

计划和缺测按预登记位置计算。已启动、无效、费用和请求按实际尝试累计。D1/A 两次、T1/Codex 四次、D1/C 一次外部中断均计费，原始首试一行不含追加尝试。成功数为零时每成功成本不可计算。尚无有效结果的组不报告成功率。

### 前 24 次尝试的判题与中断

截至 T1/Codex 第四次中断，覆盖 18 个预登记位置。下表按是否取得有效判分拆开尝试。独立的 1 次协议控制另计。耗时从首次预留算起，有效行计至客户端结束，无效行只计至观察到中断。它不含启动客机和独立判题时间。

| 范围 | 尝试 | 请求 | 输入 token | 输出 token | 耗时 ms | 费用 ¥ |
|---|---:|---:|---:|---:|---:|---:|
| 有效 | 17 | 1155 | 21913405 | 830974 | 12928771 | 17.68531124 |
| 外部中断 | 7 | 111 | 2135971 | 41932 | 1384967 | 0.67009388 |

17 次有效尝试中 15 次耗尽请求预算，2 次达到动作上限。按试次累计，独立判题的原有测试通过 6044/6044，确认因上下文或请求容量停止的有 0 次。全部未提交，判题基于空操作状态，不能据此推断临时改动无回归。有效尝试共重提 1532 次、人工操作批准 0 次。重提按同一次任务中相同的调用名和参数统计，包含被拒绝的提议。自动审批和研究授权不计作人工操作批准。

只有 T1/Pi 修改过工作树。前 13 个请求没有修改。第 14 个请求对应的首次变化在 69666 毫秒时获确认，计时取授权往返的确认边界。累计 21 次修订变化，末次修改后实际复测为 0/1。另 16 次没有实质修改，首次修改时间和改后复测不适用。7 次外部中断缺少完整活动记录，不能填零。总检只以有效判题为 `old_lost`、`context_interruptions`、`edited` 和 `retested` 的分母。组内没有有效判题时它们为 `null`。含缺测的全组重复、人工批准数保持 `null`，费用和用量保留所有尝试。

| T1 客户端 | 旧测 / 目标 | 判分 | 请求 | 重提 | 人工批准 | 用时 ms | 费用 ¥ |
|---|---|---|---:|---:|---:|---:|---:|
| [μ F](trials.md#t1f-首试) | 4/4 · 0/5 | 0 | 70 | 55 | 0 | 598216 | 0.33855476 |
| [Pi](trials.md#t1pi-首试) | 4/4 · 0/5 | 0 | 70 | 14 | 0 | 1305315 | 0.27578796 |
| [Codex 四次中断](trials.md#t1codex-尾部分段中断) | 缺测 | 缺测 | 60 | 未知 | 未知 | 864724 | 0.18184064 |

μ 对 Pi 只有 1 对有效结果，0 胜、1 平、0 负，两端均失败。μ 对 Codex 没有可比较结果。中断后重新做题不算恢复成功。此处不作三端能力排序，任务仍缺七项。

## R34 基线

从干净 d499d13 启动。用 `git archive 0735d53e7afc9754ead90e02f3c68e640028962c` 解到新目录，独立设置绝对 TMPDIR，不使用模型凭据，执行目标第 5 节。开发机为 macOS 27.3 arm64，Apple clang 21.0.0，CMake 4.0.1，Python 3.12.5，QEMU 10.0.0。系统可找到 macOS 的 Pi 和 Codex 可执行文件，没有找到 Docker 或 Podman 命令。能找到文件不证明 Linux 隔离预检、授权或模型条件成立。已有长任务压缩记录仅用于离线复算。

[D1 首试和替代前核验](trials.md#d1-a-版首试的外层传输中断)保留了首个真实外部故障。第 33 个模型响应已结算，后续客机传输中断。该次 ¥0.39951236 计入总额，缺少独立判分，未进入有效成功率分母。[首次替代](trials.md#第一次替代的独立对账)也在外层正文中断。两次共 44 个模型请求，¥0.46330732，均无评分。原始口径与完整费用由总检重算。

[D1/A 的有效替代](trials.md#d1-a-版追加替代的有效失败)在请求预算耗尽时没有改动和提交。独立判题原有 1404/1404，新增 0/108。单看首试无有效分母，合并获准替代后该位置为 0/1，完整成本 ¥1.19259164。R39 需核对 B 的行为后再归因。

[D2/A](trials.md#d2-a-版首试)同样在请求预算耗尽时无修改、无提交，原有 132/132，新增 0/91。两题的[准备时间](connection.md#实际准备时间)与[重复提议](diagnosis.md#对照重复提议与当轮输入)单独核对。

### R39 已核对的配对

| 题目 | A / B 交付 | 重复提议 A / B | 费用 ¥ A / B | 首个偏差与反证 |
|---|---|---|---|---|
| [HTTPX](trials.md#d1-b-版首试) | 均无提交，均 0 分 | 54 / 70 | 0.72928432 / 1.26133820 | [首轮输入相同，提议已不同](diagnosis.md#d1-的-ab-逐项比对) |
| [Tengo](trials.md#d2-b-版首试) | 均无提交，均 0 分 | 128 / 93 | 1.63452660 / 1.11823864 | [相同提议也有输出变化](diagnosis.md#d2-的-ab-逐项比对) |
| [Eicrud](trials.md#d3-b-版首试) | 均无提交，均 0 分 | 134 / 119 | 1.11433408 / 0.96429220 | [A 动作上限，B 请求上限](diagnosis.md#d3-的-ab-逐项比对) |

[复核与反例](diagnosis.md#r39-结论)。A 列为有效结果，另见下表的原始口径。样本仅三对，不作版本优劣或优化收益推断。

### R34 关闭时的独立复核

A 在两平台的 13 项 Linux、9 项 macOS 登记控制齐全。KVM 三题各用新客机分别运行空操作和参考解，奖励按顺序均为 0 和 1，旧测全过。三题有效尝试均未修改或交付，无人工干预，旧测无回归，改后复测率和每成功成本均不可计算。

| 有效样本 | 停止原因 | 旧测 | 新增 | 请求 | 费用 ¥ | 重复提议 |
|---|---|---:|---:|---:|---:|---:|
| [HTTPX 第三条](evidence/trial-r34-d1-a-3.json) | budget | 1404/1404 | 0/108 | 70 | 0.72928432 | 54 |
| [Tengo 首试](evidence/trial-r34-d2-a-1.json) | budget | 132/132 | 0/91 | 70 | 1.63452660 | 128 |
| [Eicrud 首试](trials.md#d3-a-版首试) | action_limit | 168/168 | 0/14 | 70 | 1.11433408 | 134 |

原始三次首试有效 2、无效 1，0/2 成功，173 个模型请求共 ¥3.14837304。含获准替代共 5 次，3 有效、2 无效，0/3 成功，254 个请求共 ¥3.94145232。有效部分 210 个请求 ¥3.47814500。保留外部故障费用和缺失的活动指标。A 的结果只能说明该条件下的基线，R39 仍须逐题对照并检查[反证](diagnosis.md#d3-与基线汇总)。

## R35–R38 设计与验证顺序

现有 Submission 能接收预先准备的租约，普通入口没有部署方。部署需要比项目程序更多的权限。Linux 的受信监督进程只在专用客机内创建一次性 tmpfs 和 cgroup，在独占的非特权身份中运行同一 Submission。运行时仍逐次准入，监督方独立清理，不复用部分成功或清理未确认的资源。macOS 启动同一离线客机，通过单独受信通道交接一次任务，不挂载宿主目录。无后端、断线、审批取消、身份或版本漂移必须停止。

受限选项为显式选择，旧选项默认保持原状。CLI 和工作台共用一次性装配，主机持有交互审批、模型传输和最后的创建式导出。使用有界清单、精确的原始内容和路径变化授权，单独批准核验和发布。候选程序只获得受限副本与独立构建区。只读任务不因部署获得执行权。用同一入口上的确定性模型反馈、故障和拒绝验证次序与清理，另列真实模型试验。

完整构建需提供超过旧文本上限的依赖和非文本测试夹具。保留小清单默认值，另以实测确定完整构建配置，分别核对原始输入、实际可编辑文件、冻结结果、独立验证和应用重建。R37 的路径变化合同见[仓库运行时](../../repository-runtime.md)。不以客机外构建替代受限构建。

### A · macOS 原生实测

[测试名称与各场景输出](evidence/a-darwin.json)由 CTest 实际通过名称与 `ctest --test-dir "$b" --show-only=json-v1` 对齐。完整 Release 64/64，示例逐行匹配。另开新目录，`-DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON`，导出 `ASAN_OPTIONS=halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1`。按第 5 节配置 tools 无 Store、tools 加 Store、独立 Environment，分别 21/21、32/32、3/3。每组用 `otool -L` 和 `nm -u` 抽查实际链接的 ASan 和 UBSan 符号，无跳过。

离线短题两种模式均 4 次决策、一次批准、两次独立检查。200 文件的 24 个用例均符合预期，包含预期耗尽。Chat 8/2 窄记录和 3/1 转义记录均 73 次恢复成功。8/2 转义压力在第 15 次派发触及 request_capacity，实际 14 次传输。历史表复算一致，106 个单元检查通过。此处没有真实模型调用。总检查返回 1，当前 0/24 启动。已见容量差异仅用于 R39 排查，不能据此选定优化。

### R35 入口反例与装配

用 A 的 `mu run --runtime restricted --deployment /no-image --manifest /no-inputs --provider stdio --model controlled --workspace /missing --allow-read --requests 1 -- inspect` 仅收到通用用法。新增显式受限入口需要在模型打开前验证选择，关闭额外服务，绝不转回默认执行。部署目录由操作员直接指定，属于受信软件，禁止从项目读取部署命令。部署组件使用系统 Python 3 处理文件清单、离线 Linux 客机生命周期和通道。C 端重用选项、终端审批与 Submission，保持普通运行无此依赖。受限首版使用显式 stdio 模型传输，模型驱动在客机外，可对同一 Chat 协议注入确定性反馈，测试不需要凭据。候选、核验、批准和导出各有独立结果。

### A · 一次性 Linux 客机实测

通过 [客机配方](guest.md)分别以 `--suite baseline`、`tools`、`store`、`environment` 运行，传入固定的 `--revision 0735d53e7afc9754ead90e02f3c68e640028962c` 和受信工具链包。四组均使用 `--runtime-inputs`。aarch64 Linux 6.12.115、glibc 2.41、GCC 14.2、CMake 3.31.6、Python 3.13.5，只有 lo。非特权进程 UID 1000，无附加组，NoNewPrivs=1。[名称、镜像摘要、控制结果](evidence/a-linux.json)按 CTest JSON 清单、JUnit 状态和运行输出核对。Release 121/121，三组检查 33/33、48/48、3/3，未跳过，示例和两种根探针通过。短题、长题、Chat、历史与单元检查结果符合与 macOS 相同的预期。四次关机前均为 populated 0。A 的版本字段使用 Linux `mu`、客机 source manifest 和 CONFIGURE 行选项（以 LF 结束）的 SHA-256。

完整树 614 项共 8,605,435 字节，候选构建所需目录加根清单 562 项共 6,857,829 字节。一次观测构建耗时 47 秒，构建目录 42,963,867 字节、1,850 个 inode。整套含离线控制运行 235 秒，客机组峰值 291,958,784 字节、24 个进程或线程。仅代表这次完整客机测量，未证明受限候选通过。

### R36 配额选择

旧 32 MiB 的盘放不下单份构建，30 秒不足以完成一次编译。显式 build 配置需要同时容纳两份源码、两份约 43 MB 的构建和临时文件，采用 160 MiB、8192 个 inode、4 CPU、768 MiB 内存、64 个进程或线程、禁交换和最多 180 秒的单次构建期限。内存留给编译峰值、双份暂存和编译波动。独立客机全测另计。准入和每次启动都校验同一配置。旧租约和默认清单不变，不接受两套限额的拼接。

## R35 · 监督进程与实际入口

75e5cb3740499e3e89825c8e0945a1c92ed37768 的[清理回执](evidence/supervisor.json)来自 `python3 -B tests/guest/launch.py --inputs "$INPUTS" --runtime-inputs "$RUNTIME" --revision 75e5cb3740499e3e89825c8e0945a1c92ed37768 --job tests/guest/supervisor.py --guest-root --timeout 90`。核对错误选择、身份、准备中断、两种配额、非零退出、断线、超时、重启和模拟卸载失败后的拒绝复用。夹具代替 relay，未用它证明完整前端通过。

## R34 题单和 R36 探针

[诊断题来源](trials.md)已核对固定公开归档，录入 D 的题意、起点和判题器摘要。尚无实取镜像与输入身份。R36 冻结 A 的[独立客机结果](guest.md)显示原缺陷能稳定重现，保留用户行的修复版在 `environment_pair` 未通过，原始 CTest 为 120/121。判据额外拼接同一用户行。保留该失败作为历史事实，单列判据修正后的复验。

## R34 观察对照与 R35–R38 集成

用客机配方和 A，执行 `python3 -B tests/guest/launch.py --inputs "$INPUTS" --runtime-inputs "$RUNTIME" --revision 0735d53e7afc9754ead90e02f3c68e640028962c --job "$PWD/benchmarks/goal/feedback.py"`。[结果](evidence/a-feedback.json)显示旧头加用户行触发 4 次请求、1 次批准，换成其修复输出后仅 2 次请求、无批准，内容保持一致。D 已登记，V/T 仅登记独立准备的承诺摘要。尚未运行真实题。R39 的[合成容量对照](diagnosis.md)只证明能区分请求编码失败，本轮尚未选定优化因素。

[组件复验](repository.md)与[受限入口](../../restricted.md)分别记录原始资源约束和交付控制。首次完整构建进入候选后因 /tmp 不可写失败，改用 build 档的独立 scratch。macOS 的 /dev/fd 启动方式失败，改用私有、一次性 initrd。e482912 首次全量链接暴露两个升级测试目标未链接新命令，ef56f45 修复后 macOS Release 66/66，离线控制通过。Linux 集成脚本在新取消用例中把 PTY 原始字节当作文本，956b9a2 更正并补充 Darwin 通道控制。后续按集成版另列结果。

## 集成版本 B 与平台清单

首个集成产品为 956b9a2a83d845ae8edc532108af265c4a3a1aa5。复核后 B 更新为 586636efcf6f0d92157257146d277e3a0e4feb50。[两平台清单](evidence/b-matrix.json)按第 5 节从各自干净目录复测。Linux 用[客机配方](guest.md)的 baseline 套件，macOS 从该提交 git archive 后使用新 TMPDIR。Linux 123/123，macOS 67/67。两边都增加 restricted_entry 与 restricted_draft，macOS 另有 restricted_transport，没有遗漏 A 的测试。两边离线短题、各 24 个长控制、Chat 压力与 106 项无凭据单测符合预期。Linux 的二进制与配置按 A 相同方式取摘要。工程验证含本地确定性模型，不算自主解题，亦未替代 F 的回归。

## R35–R38 集成验收

用同一个 B 运行[受限任务](../../restricted.md)。专用 Linux 客机使用 UID 1000 的普通命令行和前台工作台，真实终端、逐项请求审批、离线决策。macOS 原生客户端在 arm64 上由 QEMU 启动同一组 Linux 组件。部署程序、输入、二进制、启动镜像和回收事实分别保留。完整 Linux Release 的 123 项与受限任务内重建 A 的 121 项分开统计。

| 阶段 | 主要观测 | 证据 |
|---|---|---|
| R35 | Linux 两种入口各 12 次。读和无动作均未进行写入，修复后重启无额外修改。取消 130 和崩溃 -9 均只发出一次请求。每次结束核对租约与 cgroup 不存在，最终监听路径已删除。故障夹具另验不匹配身份、部分准备、无效选择、断连、超时、卸载失败及拒绝再借用。 | [路径及回收](evidence/b-entries.json)、[专用故障](evidence/b-guest-suites.json) |
| R36 | 两端各两种入口对干净版核验后无补丁，对旧缺陷在自定义根复现失败，读取后修复、复测，再从冻结副本用新 scratch 构建。5 次派发、3 次动作确认、核验与导出各一次。补丁重建的 562 项与独立客机输入一致。 | [独立判据](independent.md)、[实际清单](evidence/independent.json) |
| R37 | 四次混合补丁均修改两项、新增空文件、删除、重命名，保留未提交行和无末尾换行。对同基线先 git apply --check 再应用，逐项比对。导出本身不应用、不提交。拒绝时关闭，审批后源漂移则停止。Store 关闭和启用分别 66、72 个用例，含原 42 文件对照、冲突、链接、越界、取消和回执丢失。 | [交付](evidence/b-r37.json)、[故障清单](evidence/b-guest-suites.json) |
| R38 | macOS 两入口各 7 个真实部署场景。与 Linux 交叉比较批准顺序、判定、输入和补丁。另用原生 restricted_transport 注入缺客机、启动故障、断线及过期回复，确认无派发或发布。 | [两端对照](evidence/b-entries.json)、[原生回归](evidence/b-matrix.json) |

原判据在含用户行的修复版中重复添加该行，原始 120/121 仍保留。独立客机仅替换外部 environment_pair 的期望计算，源码和被测二进制相同，复验 121/121，0 跳过。工程判定采用该有明确反证并修正的判据。短任务无独立核验时，结束记录中核验 started=0、code=-1，不据此推断模型是否执行过命令。取消及漂移的通道已关闭时不编造清理回执，Linux 用外部目录和组状态核对，macOS 用客机进程终止、私有临时镜像消失和下一次全新启动核对。

### 复验入口

先按[构建说明](guest.md)准备工具链目录。按[独立复验](independent.md)生成 result.json。按[受限部署](../../restricted.md)设置 rev 为 586636e 的完整提交、A、b、d、control 和 source，执行 Linux 命令并将标准输出存为 linux.log。b 必须来自同一提交的全配置原生 Release。

```sh
set -eu
for ui in run tui; do
  for task in budget mixed build clean refuse drift cancel; do
    python3 -B tests/restricted/exercise.py "$b/mu" "$d/control" "$ui" "$task" \
      --source "$d/source" >"$d/macB-$ui-$task.log"
  done
done
python3 -B tests/restricted/compare.py "$rev" "$d/linux.log" "$d" "$d/result.json"
for suite in baseline repository repository-store; do
  python3 -B tests/guest/launch.py --revision "$rev" --inputs "$INPUTS" \
    --runtime-inputs "$RUNTIME" --suite "$suite" --timeout 920
done
python3 -B tests/guest/launch.py --inputs "$INPUTS" --runtime-inputs "$RUNTIME" \
  --revision "$rev" --job tests/guest/supervisor.py --guest-root --timeout 120
```

## 首次派发前的限制

[授权及启动条件](trials.md)、[计量控制](meter.md)、[客户端反馈](clients.md)。登记时预定 24，启动 0，有效 0，缺 24，实付与预留均为零。无法计算成功率、每成功成本或胜平负。没有真实偏差归因或候选采纳决定。

### 对 B 的复核

956b9a2 的原始成功路径和回收证据保留。独立复核另发现准备失败或租约到期时，控制端把提前到达的 CLEAN 当作通道或时序错误。仅给一次派发且第一轮使用工具时，预算终态在受限出口丢失，最终被描述成回收或进程失败。只编译 Chat 而未编译工作台时，帮助也显示了不可用的 tui。纠正错误呈现后再复验。没有已派发的真实样本受影响。

### D1 实测判题

使用 [amd64 专用客机](amd64.md) 和[复验步骤](trials.md)运行 HTTPX。两次独立启动读同一份 969,659,392 字节只读盘。空操作的差异为空，得分 0，原有测试 1404/1404，新增 0/108。参考解的实际 Git 提交差异非空，得分 1，原有 1404/1404，新增 108/108。两次控制各自的 HEAD、Git 树、输入盘、判题器、差异、客机摘要与退出状态见[原始计数](evidence/a-d1.json)。没有模型调用，不能计入 A 的正确率。准入使用原 smoke 的镜像拉取后 20,480 MiB 宿主可用空间条件。判题时 6 GiB tmpfs 在 8192 MiB 客机内使用，未验证任务客户端自身的 20 GiB 工作盘。D2 初次准备时可用容量低于要求，启动前停止，未占用首试。

### 修正后的正式工程版

旧版记录可用 `git show eeae784:docs/acceptance/r34-r41/results.jsonl` 复核。正式 B 取 586636efcf6f0d92157257146d277e3a0e4feb50。由于没有任何已派发的首试，更新工程身份没有消耗试次。提前回收、工作进程错误与实际清理结果现在各自呈现。单次请求预算用例先复现错误，再在四个真实入口确认仅派发一次，均返回 1，报告 request_budget，清理回执完整，没有发布。仅启用 CLI 的帮助与非 UTF-8 终端错误也已修正。

重新核对 Linux 24 个场景和 macOS 14 个场景。两平台 CLI 与 TUI 均复现完整构建、混合补丁、拒绝、取消、源漂移和预算停止。独立客机的输入未变，重新比对四份前端重建和干净版摘要。新一轮 Release 清单、完整离线控制、66/72 两套专用仓库用例及监督故障复验均通过。另按第 5 节在 macOS 对正式 B 开启 Debug ASan/UBSan，三组分别通过 21、32、3 项，实查链接与未定义符号。正式 F 尚未选定。

[独立准备方的离线入口](preparation.md)只负责核对材料。A 与 956b9a2 的传输对照仍是先前实测，不能充作新版或 F 的真实模型试次。

### D2 判题与提交证据复核

使用[同一命令](trials.md)替换 name 为 `tengo-destructuring-bindings`。2026-12-27 00:06 和 00:11 分别启动两个新客机。只读盘 834,466,816 字节，HEAD、Git 树和判题器一致。[两次控制](evidence/a-d2.json)均有独立启动和退出凭据。空差异得 0，原有 132/132，新增 0/91。参考解提交得 1，原有 132/132，新增 91/91。无自主试次和费用。

[提交型题目](schema.md)新增独立重建路径。21 项证据测试与 4 项 Git 回归通过，包含空差异、未提交文件、无关提交、二进制内容、无末尾换行及不匹配的独立记录。旧检查器对三项错误的成功记录未报错，修正后均拒绝。使用局部 Git 夹具验证，完整题库仍需实际客户提交与外层可信收集。

### D3 启动条件失败

[历史预检](../../../benchmarks/harbor/long-tasks.md)已发现 MongoDB 需要 65536 个文件描述符。两次控制预先固定该条件，只给回环地址。12 月 27 日 00:16 首次执行 `eicrud-keyset-pagination-cursor` 的空操作。NOFILE=65536，Git 收集完成，随后 VERIFIER_EXIT=1、GUEST_EXIT=1，停止该组。没有评分、模型请求、费用或重试首试。脚本摘要 `17e30330a5a4be25f841d04d42d40ff67dc595de4c72be5e4ede28da3e6620da`，启动摘要 `1a759e7859d642747be8ae30d2c2862bd140703852821f20e80055820ab54647`，原始日志摘要 `6d27d5091e8aea6990b60edc925df908ee99d60b98ef8ba39d000f42c6813d76`。

检查只读盘目录项和数据库启动参数，发现原镜像的 `/var/log` 为 0:0、0755，日志文件不存在。以 1000:1000 运行的 mongod 无法建立指定日志。受信准备方现在仅创建该文件，使用 0600，所有者为 1000:1000。启动前由非特权进程核对目录不可写、日志与数据库目录可写、文件描述符上限及依赖可用。同一套 test.sh、判题材料、用户身份与超时保持不变。`python3 -B benchmarks/goal/test_grade.py` 的 6 项回归通过。D1 盘从原层再次生成，大小和 SHA-256 与第一次一致。

#### D3 第二次退出与独立服务对照

第二次空操作在 MONGO_LOG=ready 之后仍为 VERIFIER_EXIT=1、GUEST_EXIT=1，没有完整评分。脚本 `42afabeca5fc3def34b1fd267623bae41c6fd9e39b8bd3ab50d1c751a77f6a9d`，启动 `ccf9cef4b557899e09f4d76c7d952c96c4cbe3a1c0d2b7affd1498c556f91597`，日志 `b42711e05d13aabffec79b3758181905074618478ee7b570891d6a8e438dc6c3`。单独给日志文件写权限的方案作废。

再次在专用客机复用 a1bb7e5 的初始化与 inside 降权入口，不装入判题与参考材料。`mongod --version` 退出 0。运行题库规定的 `mongod --bind_ip 127.0.0.1 --dbpath /data/db --logpath /var/log/mongod.log`，预建文件时 mongod 以 1 退出，明确报告 FileRenameFailed，代码 37。启动时轮换已有文件需要目录内的重命名权限。唯一改动是在只读来源的日志路径上覆盖一份独立空目录，命令为 `mount -t tmpfs -o mode=700,uid=1000,gid=1000,nodev,noexec,nosuid,size=32m tmpfs /mnt/var/log`。再次执行相同服务命令，原回环端口就绪，正常关闭返回 0。对照脚本 `fb91e9d7b45fd3f62952706fd66447c6935711a0cd817629c430198824588e75`，日志 `da62b9e74974c49337697e5945f792f1a38d5c68c9c7ff57de86986bfe1ec934`。两次失败均在设施准备期间，无正式请求及计分。

#### 仍未通过的 Eicrud 控制

两次均使用 `NOFILE=65536` 和客机专用空日志目录，均观察到 MongoDB 成功监听及 GUEST_EXIT=0、VERIFIER_EXIT=0。[完整计数](evidence/a-d3-rejected.json)显示空操作原有 94/168、新增 0/14，得分 0。参考解原有 161/168、新增 14/14，得分 0。原 `deep_swe.verify_controls` 拒绝，检查命令返回 1。两组同一盘、起点和原始树，未延长时限、删题、排除测试或代为修复项目。登记输入盘后，九题预锁 PIN 更新为 `02e973ee098e1e4fd9383b3ece4fe247e9e0b53c3c0371dbba2aaa1d9de6f8aa`。工作盘身份可以复用，成绩不能放行。

定位时仅在空操作命令后增加 `--diagnose`，在评分结束后由客机内的非特权进程读取不超过 8 MiB 的报告，按固定类别输出错误计数。过大、不支持的报告或读取失败返回 null。不导出测试名、报错内容或原始日志，不把诊断脚本替代原控制。

#### 旧测试不稳定

[两次诊断](evidence/d3-diagnostic.json)均在原空操作脚本的同一字节序列结束后才追加观测，盘、初始 HEAD 和树相同。第一次得到原有 167/168、新增 0/14。读取原生报告返回空，检查确认判题脚本结束前将其移入 reports/，因此无法回溯该次具体错误。修正读取路径，增加目录移动与隐私回归后，第二次得到原有 155/168、新增 0/14。合并后的 CTRF 报告有 155 项通过、13 项超时、14 项断言类错误。原生旧套件含用于汇总前的额外记录，13 项错误也归类为超时。归因限于这次实测，不能由两组汇总推断最早 74 项失败或参考解 7 项失败的每一项原因。

同一空操作在这台 arm64 Mac 上的 x86_64 TCG 客机先后为 94、167、155 项原有测试通过，机器负载与仿真性能尚未分别控制。不得挑选最高分，不得以多次重跑碰到全通过作为稳定性证明。当前 D3 判题器不准入，真实首试为 0。下一步需在资源充足、独占的适配环境固定相同原始判据、时间、2 CPU 和 8192 MiB 内存，再做同一轮全部对照及隔离验证。优先使用专用原生 x86_64 Linux 客机以检验平台因素，不能将未实测的改进视为通过。

### 九题工作盘核对

在 ARM Mac 真实运行 `qemu-system-x86_64 -accel help`，只有 tcg。按[客机说明](amd64.md)重新执行 `python3 -B tests/guest/amd64/check.py --inputs "$inputs"`，6 组均通过。单独显式选择 --kvm，非适配平台退出 1，没有创建客机。为判题增加显式 KVM 选择前后，比较 2ed1182 的默认命令与当前默认命令，挂盘与不挂盘两者均逐项相同。KVM 正向仍未测。

按[准备方命令](preparation.md)首次核对工作盘，执行时指定 --discard-reproducible-disks。D 三份盘与独立控制记录的大小、整盘摘要、提交、树一致。[整轮未完成](evidence/observations-incomplete.json)，已完成位置 6 个，原始客机回执、独立随机数、两次导出字节一致性与摘要再次核对通过。第 7 个位置完成装盘后，距离同时保存第二份盘且保留 20 GiB 可用容量还差约 596 MB。尚未启动该客机，无未决效果，未生成草稿。核对原始导出摘要并回收本次未启动的临时盘，保留私有输入、回执和失败记录。此次不得计作全量结果。

### 完整的独立准备实测

修正为[第二次导出时比对只读原盘](preparation.md)，不保留第二份工作盘。重新以 30611a0 的工具、原九题预锁值、相同获取索引和全新的私有目录执行 observe.py --discard-reproducible-disks。退出 0。[全量回执](evidence/observations.json)确认 9 个不同启动随机数、9 份干净工作盘、9 次独立重建相符，3 个 D 的初始提交、树和整盘均与各自判题记录相符。逐台复核受信脚本与原始输出，检查每台 2 vCPU、8192 MiB、x86_64、仅回环、只读扇区数、独立退出回执、磁盘和重建计数，确认临时工作盘为 0。重建回执按 D1 至 T3 顺序取各自规范对象摘要，再对这九个摘要的数组取规范摘要，得到 aggregate_sha256。六个保留位置未运行解题或判题。

仅独立准备方可在本地 Git 公共目录的 `mu-r34-r41-private/preparation-30611a0` 中复核。权限 0700，保留了启动前清单、历史筛选、索引、原始独立观测与草稿，不含密钥和预扣账本。其 observation2 为本次完整工作目录。另有首次不完整记录，两次互不拼接。复制后再核对所有文件和聚合值。恢复正式清单时只在准备脚本内部使用当前清单和私有草稿的 tasks，按[预锁约定](schema.md)比对本次 tasks_sha256。公开清单保留 V/T 空位，尚未获准放行，不透露逐题材料。

### 补验原生传输与工作盘

确认 A、B 的正式产品代码从 586636e 后没有再变更。Linux aarch64 与 macOS arm64 的 Release 实际通过清单分别去重为 123 项和 67 项，退出 0，跳过 0。两平台共 38 个受限入口场景，含 10 次补丁交付、4 次拒绝、4 次源漂移、4 次取消、4 次预算耗尽及 2 次崩溃。工程验证仍只使用离线确定性模型。

- [传输控制](clients.md)在专用 Linux arm64 客机实跑两个原生 Submission 与官方 Pi、Codex CLI。先核对 μ 的 6 次模拟核销，再分别按真实 CLI 观测到的字段接入 Chat 和 Responses。最终 8 个正反用例、12 笔合成计量。明细与独立复算见[脱敏记录](../../../benchmarks/clients/observed-transports.json)。这些控制使用只读夹具和内存中的回复，不计入自主试次或服务费用。
- [amd64 工作盘](amd64.md)从只读载荷和一张全新 ext4 盘启动，确认非特权初始净空间 20 GiB，复核只读重挂、失败与超时清理。11 组预检返回 0。曾用文件权限位代替写操作检查，实际只读挂载上该断言失败，已用挂载记录、写入结果与字节复读核实。
- [提交采集与交付反例](collection.md)验证的是实际提交、树、差异及独立评分之间的关系。[HTTPX 的无关提交](evidence/d1-delivery.json)在两台全新的 Linux x86_64 客机上通过重建检查。旧测 1404/1404、新增 0/108、奖励 0，符合预期。核对发现 Git 报错但标准输出为空时旧判据会误判干净。690aad6 收紧命令状态检查。旧 D1、D2 判题只代表原脚本及当时输入。独立准备已另外核实各起点无变更。未来派发前在相同的稳定执行平台重新校准 D1、D2、D3，不能把不同脚本或不同机器的记录拼接成一组正式准入结果。

### 正式试次启动程序和判题校准复核

5a09796 将已验 Linux aarch64 发行程序摘要与正式 x86_64 启动程序分开。核验传输和试次时要逐项对照实际架构、入口、二进制和驱动构建摘要。旧 A、B 工程证据原样保留。当前试次身份仍空缺，不能从 ARM 工程控制推断 amd64 已部署。

原总检查允许 D1、D2 用旧脚本放行。追加新的合格控制被判重复，改用 KVM 时已存 TCG 对照又触发平台不符。原 grade.py check 用旧 HTTPX 两份日志返回 0。f347310 把原始文件、修订后判题输入和批准文件绑定到计划，历史控制单列。保持题目、盘、起点、判据、参考补丁、资源与时限不变。原始 results.jsonl、evidence 及 approval.json 相对 99bbddc 无差异。

1. 按[判题输入复核](trials.md#判题输入复核)在私有临时目录重建六份程序和镜像，全部与登记摘要相符。只将 Git 状态检查恢复为历史版本时，六份程序摘要全部还原。未启动新客机。
2. 对受保护原始日志逐份调用 grade.calibration_row，按原始任务、模式、程序及启动镜像重算，六次均与已存计数、差异、身份和原始日志摘要一致。另核对 D3 的文件描述符限制、日志与数据库就绪标志。按现行清单核对，六次均因旧程序或旧启动镜像被拒绝。此复核没有产生可准入的新判分。
3. 运行 `python3 -B benchmarks/goal/test_calibration.py` 和 `python3 -B benchmarks/goal/test_grade.py`。合成回归分别为 13/13、9/9。含首试前缺一题、重复日志、参考补丁变化、平台混用、历史覆盖和授权不符。总检查中 superseded_graders 为 D1、D2，rejected_graders 为 D3。三题当前均列在 missing 中。
4. `uname -sm` 为 Darwin arm64，`qemu-system-x86_64 -accel help` 仅列 tcg，受信本地驱动没有 MU_DEEPSEEK_API_KEY。尚无可用的稳定专用 x86_64 Linux 环境。恢复时先在适配环境复验判题、三端身份及项目隔离，再核实服务、费率、窗口和唯一账本。V/T 仍封存，不重抽、不提前解题。

### 托管校准阶段的结论

已完成的正式产品验证为 R35、R36、R37、R38。R34 在 GitHub 托管的 Linux x86_64 KVM 客机取得[完整 D1–D3 判题对照](trials.md#托管-kvm-对照回执)。[四端同机只读文件控制](joint.md#只读文件控制)通过 8/8。主动连接控制在 Codex 受限环境失败，通用项目命令和交付仍待验。诊断、采纳和最终比较尚未进入自主试次。预登记 24，派发 0，有效 0，任务失败 0，外部无效 0，缺失 24。实验范围内的模型请求、核销、预留均为 0，余额 ¥30。没有可用的成功率、每成功成本、复测率或胜平负。B 为工程对照，C 和 F 尚未选定，未修改默认策略。账户材料、初始工作盘与客户端生产隔离必须在派发前各自核实。工程端用确定性模型走真实权限、构建、验证及交付路径，使用方法见[受限入口](../../restricted.md)。

2026-12-27 托管 Linux x86_64 实测[客户端控制](clients.md#托管-kvm-客户端实测) 8/8 和 [D1 项目进程回收](amd64.md#httpx-全仓工作盘及进程回收) 1/1。两者独立执行。纳入封存恢复、构建材料核对、进程回收及合成条款拒绝后，本地六组分别 30、199、50、12、15、3 项，共 309 项通过。没有更改产品版本或正式样本。

四端文件预检又核对了客户、工作盘、校准程序三方身份。2026-12-27 本地六组回归 31、208、89、12、15、3 共 358 项通过。`python3 -IB benchmarks/clients/check_joint.py` 通过 12 次模拟交换核算。只读控制不计入正式成功数。总检查退出 1，PARTIAL。受信请求准入与关账使用同一验收逻辑，当前仍无获准的跨机正式试次传输或已冻结的正式计划。

[原生写入与拒绝](edits.md#回执复核)随后在全新的托管客机通过 4/4。两组预检总计 24 次合成交换，其中 12 次在测试账本中，12 次在客机内。两者都未使用 DeepSeek，正式进度仍为 0/24。通过 `python3 -IB benchmarks/clients/check_joint.py` 核对程序和输入相同。最近一次六组回归 31、208、99、12、15、3 共 368 项通过。证据目录与正式结果文件分开维护。原有授权只涵盖公开临时分支中的离线预检，不能将正式请求、凭据、保留题或私有账本发布到该分支。没有采纳决定。

从目标树重新执行以下不含外部请求的入口。完整产品复测见[目标第 5 节](../../r34-r41-goal.md)和[各专用客机说明](guest.md)。在 43d46fc 的[授权校验](meter.md#授权和预留的独立复算)和 9215090 的[单试次传输](clients.md#单次试验的客户端传输)这批修改上，含单对判题恢复的 6 组共 291 项离线回归，分别 30、191、40、12、15、3 项。除总检查因缺项返回 1 外，测试和基线差异检查均返回 0。

```sh
python3 -B benchmarks/test_verify_goal.py
for suite in benchmarks/goal benchmarks/clients benchmarks/diagnosis tests/guest tests/restricted; do
  python3 -B -m unittest discover -s "$suite"
done
git diff --check
git diff --cached --check
git diff --check d499d13..HEAD
git diff --check 0735d53..HEAD
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

### HTTPX 提交和独立判题

[验证目标、身份与命令](delivery.md)。这一控制仅检验提交授权与实际交付的一致性，R34 仍缺三个自主首试。

### 合成通道

[一次性连接实测](connection.md)未通过。已确认公开作业启动和就绪归档，Mac 超时。未传输真实试次材料，未发起费用。

按用户另行授权做了[两次追加诊断](connection.md#追加授权和诊断)。直接连接在外层 TLS 握手超时。采纳 Mac 已配置的系统 HTTPS 代理后，固定合成报文往返 3 次、双向认证和关闭均成功。只证明该测试用例，未放行正式试次。

### 核对两个版本的实测程序

`python3 -IB benchmarks/clients/check_build.py` 核对[驱动构建清单](evidence/native-builds.json)。从 A、B 提交分别提取 229、238 个构建文件，按路径、权限、大小与内容摘要重新计算清单。三个公开预检提交 0916d06、2b68564、6142276 的驱动、工具链锁和启动脚本与本地 3009fa7 对应的八个文件逐字节相同。可在这些提交存在的工作树中复查。

```sh
for revision in 0916d06 2b68564 6142276; do
  git diff --exit-code "$revision" 3009fa7 -- benchmarks/clients/guest.py \
    benchmarks/clients/CMakeLists.txt benchmarks/clients/attempt.c benchmarks/clients/submission.c \
    tests/guest/launch.py tests/guest/amd64/boot.py tests/guest/amd64/debian.lock tests/guest/amd64/alpine.lock
done
python3 -IB benchmarks/clients/check_build.py
```

三次 Linux x86_64 KVM 均启动 Release 目标 `attempt`，使用同版本的 `mu_submission_open/run`。A 程序 746b738f1273、B 程序 e6cd52c93f90，构建对象摘要分别为 5192b935be19 和 47a0a7479371。工程发行程序仍使用原 aarch64 记录。总检查拒绝替换任一实测回执。离线使用的题面和 4096 输出上限仅属于相应控制。正式运行前须重新实测程序、权限、工具与部署参数，不得以此次登记代替。

### 跨机审批与交付

[联动实测](connection.md#联动实测回执)在 Linux x86_64 KVM 中对四个真实 A/B 客户端实例分别核对 8 帧。两份独立评分均正确否定无关提交。Mac 与托管运行的脱敏回执一致。`python3 -IB benchmarks/clients/check_joint.py` 可复算该组控制，六组离线回归共 467 项通过。截至联动控制时模型首试仍为 0/24，暂无采纳决定。

## R34 原生单任务预演与登记

[单任务控制](connection.md#单任务预演实测回执)在实际 KVM 与真正的客户端、Git 和独立判题器之间跑通，合成模型仅用于负向对照。[登记](meter.md#首次派发前登记)保留原控制与封存摘要。条件冻结后 7 项镜像篡改测试在更早的计划一致性检查处被拒绝。仅在测试的临时目录中加入该断言，再计算一份已篡改的临时计划摘要，继续验证独立的镜像来源检查。两个拒绝条件都要成立。没有改正式检查器或判题规则。

Mac 上使用下面的只读命令检查恢复条件。若有在途款项或未决试次，必须先核对该次原始回执，不得再初始化。

```sh
private="$(git rev-parse --git-common-dir)/mu-r34-r41-private"
python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"
python3 -IB benchmarks/clients/check_build.py
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

## R40 假设和决策

见[单因素试验](candidate.md)。

## R41 复验入口

### 版本与判据

`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 离线复算已记录的试次、独立判题、终止原因、费用、替代关系和选版。退出 1 且输出 `PARTIAL` 表示仍有缺测项。研究判断以版本及任务的计分条件为准，工作流成功只证明相应验证作业结束。`python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 从唯一账本核对已关账记录与在途效果。没有原始受保护材料时只能核对已发布的脱敏证据。

### 双平台终验

`benchmarks/goal/final_matrix.py` 从判定选中的 Git 对象取文件。在 macOS 原生非特权用户下运行 `python3 -IB benchmarks/goal/final_matrix.py "$new_folder"`。参数为尚未创建的绝对路径，原始日志仅在本地留存。每种配置使用独立临时目录、干净 HOME、明确工具路径和空凭据环境。依照[目标第 5 节](../../r34-r41-goal.md#5-复验入口)，比对 CTest 注册与 JUnit 全部条目。Release 另跑 CLI、示例、合成短链、四组长任务、Chat、历史复算和单元测试。Debug 三组检查遇错停止及运行时符号。另用实际 Release 的 `decision_peer` 重放获选版本的合成判据，包括未指定组数的默认运行。只允许重新链接所得的程序摘要不同，逐项比较决策、动作和可见证据。

Linux 复用临时验证分支现有工作流。`python3 -IB benchmarks/goal/runner_export.py matrix "$selected" "$new_overlay"` 输出叠加在同版本 V 源码树上的离线验证输入。`hosted_job.render_matrix` 只在 V3/C 后生成，`verify_matrix` 检查前序、完整规范化树和工作流。标准 Linux x86_64 runner 验证公共依赖后，`python3 -IB tests/guest/amd64/matrix.py "$RUNNER_TEMP/mu-public/tools/client" "$RUNNER_TEMP/matrix"` 在 KVM 中依次新启七台断网的一次性客机。四种构建配置均以非特权身份运行。另三台专用于仓库无 Store、有 Store 和监督进程，核对 42 文件双输入、故障与回收。构建和测试程序不在 runner 宿主或 Mac 上获取特权。只导出已筛选的测试结果及摘要。

`python3 -IB benchmarks/goal/final_release.py "$private" "$new_folder" "$review"` 将双平台证据和登记版本写入新的本地审核目录。必须有两端匹配的输入摘要、已核对的作业与归档、完整测试清单、决策对照和已关账历史。该命令不修改正式账本或证据目录，审核通过后才登记。`python3 -IB benchmarks/goal/test_final_matrix.py` 以历史数据验证拒绝缺测、错误审批数和重复行的路径。

### 接线与计时

三端各自用 `control_driver.py run` 在真实入口上执行合成 D1 对照，`control_driver.py review` 与 `diagnostic_record.transport` 重审并登记。两次合成请求、一次同意、一次拒绝，均需在后续客户端输入中核对对应工具结果。第三次额度申请必须被阻止。计量使用独立临时测试账本，不调用付费服务，不计入实际成绩。三端通过后才允许 T 判题校准。

对已关账的试次，`python3 -IB benchmarks/goal/diagnostic_driver.py audit "$private" --folder "$trial"` 从保留材料重放计分，`python3 -IB benchmarks/diagnosis/timing.py "$trial"` 分解从首次预留到客户端终止的时间。模型项按预留至核销计算，包含传输。每次许可从登记到确认，包含往返和实际执行的部分等待。其余时间单列。这些区间不能直接等同于纯推理、纯网络或命令的 CPU 时间。GitHub 作业的启动、环境准备、最后判题、清理另计。

### F 的原生 macOS 结果

R40 的六个验证结果齐全后，按 `f9ce456` 记录的决定取 B 源码 `586636efcf6f0d92157257146d277e3a0e4feb50`。`final_matrix.py` 以 550 个构建和复验输入重新生成四份干净快照，清单 SHA-256 为 `abde4489395be0c504a0d33352a03440e27eeffb80dab8ef531a7e28e0c47b20`。Darwin arm64 原生 Release 67/67、Debug 工具 21/21、工具加 Store 32/32、独立 Environment 3/3。三个 Debug 产物均有 ASan 与 UBSan 符号，遇错停止。Release 和 Store 日志共 9 条链接器忽略重复静态库的警告。所有 CTest 名称分别与 B 的 Release 及 A 对应的 Debug 清单一致，无跳过。

CLI 版本、帮助、源码更新提示与最小示例符合预期。短链两种配置均为 4 次决策、1 次批准、2 项独立检查。200 文件四种配置共 24 个场景满足预期。Chat 两组 73 次均恢复，压力组 14 次后明确报告 `request_capacity`。历史表复算与 106 项离线单测通过。新编译的 `decision_peer` 重放 B 的默认、显式组数、换词和大批量反例，用获选版本对应的 `history_cost.py` 逐项比对，决策与动作一致。上述均为无凭据控制。

### Linux x86_64 构建与工具链预检

[首次作业](https://github.com/husleng24/mu-harness/actions/runs/52187134160/job/161378039902)使用 Linux 6.12.115、glibc 2.41、两颗虚拟 CPU、8192 MiB 和 KVM。与 macOS 使用同一份 550 文件输入。Release、工具、工具加 Store、独立 Environment 的 CTest 分别完成 123、33、48、3 项，注册名和 JUnit 摘要相符。第五台客机完成 `bad-disk`、`bad-limit`、`not-leaf` 和 `no-join` 后退出 1，进程组已空。原作业标为失败，未启动其余两项。保留所有回执，只补跑后三台客机。

[第一次补跑](https://github.com/husleng24/mu-harness/actions/runs/52188064249/job/161381023438)复现 x86_64 动态加载问题。Debian 的 Bash 申请 `/lib64/ld-linux-x86-64.so.2`。[部署契约](../../repository-runtime.md)只提供 `/bin`、`/lib`、`/usr`。在相同挂载范围以 uid 1000 启动原始 Bash 得到文件不存在。只在该一次性客机的可信安装阶段，把工具程序和 GCC 选用的解释器指向 `/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2`，先在完整客机内核对这两个路径指向同一文件。处理 203 个工具文件，核实受限 Bash 正常、GCC 产物选择正确的解释器。原 `controls` 因此通过。随后的 `deny` 在 `test_repository.c:403` 停止，未得到预期的编译运行样例长输出。进程组已空，保留失败。没有更改产品挂载、授予额外权限、修改测试或写回依赖缓存。

[第二次补跑](https://github.com/husleng24/mu-harness/actions/runs/52188311523/job/161381837365)确认单独修正工具解释器仍不足。链接脚本 `libc.so` 的 `AS_NEEDED` 仍指向 `/lib64`，受限编译样例失败。安装阶段校验加载器文件相同后，同步指定 `/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2`，受限编译和执行均成功。Store 关闭和开启两组分别通过 66、72 项，42 文件的两份修复均交付 770 字节，干净输入无改动。监督测试的 5 份回执均确认进程组为空、已卸载且已回收。适用范围限于提供契约内工具链的部署，未证明原版 Debian 的 `/lib64` 布局可直接用于此配置。

[Linux](evidence/f-linux.json)和 [macOS](evidence/f-darwin.json) 的源文件清单摘要相同。Linux 也通过短链、24 个长场景、两组 73 次恢复、14 次压力终止、历史表和 106 个离线测试。执行 `python3 -IB benchmarks/goal/final_release.py "$private" "$folder" "$review"`，核对首次构建、两次补跑、两端清单、默认决策和历史版本。复核后追加两条矩阵记录，F 采用 `586636e`，无配置覆盖，预登记摘要保持不变。接下来独立检查 μ、Pi 1.12.0、Codex 0.180.0 的实际启动和工具反馈。

### R41 两轮接线

在同一公开 D1 输入和一次性 x86_64 KVM 内分别启动真实客户端。`python3 -IB benchmarks/goal/control_driver.py run "$version" "$private" "$folder"` 只允许固定合成回复。对 `git rev-parse HEAD` 放行，对 `git add README.md` 拒绝，按调用标识核对下一轮实际输出和拒绝反馈。独立临时账本在两次模拟核销后拒绝第三次预留。受保护的实测账本无活动。核对 `hosted_receipt.py` 的结束回执后，执行同一驱动的 `review`，人工复核摘要后调用 `diagnostic_record.transport`。每次都须无改动、无提交，原测试 1404/1404、目标 0/108 与空操作一致，且完成卸载和清理。此处没有外部推理，不计入正式成绩。首次打包失败及修复见[公开快照预检](connection.md#公开快照预检)。

下表保留关闭 Codex 自动 shell 快照之前的结果。旧控制不再参与最终接线判定。参见[配置变更和两份原始记录](evidence/pre-snapshot/registration.json)。

| 初次通过的客户端 | 两轮、允许、拒绝 | 通道往返 | 作业含准备 | 证据 |
|---|---|---|---|---|
| μ F | 2、1、1 | 13 | 283 秒 | [回执](evidence/pre-snapshot/transport-f.json) · [计时](evidence/runner-control-f-2.json) · [作业](https://github.com/husleng24/mu-harness/actions/runs/52189428581/job/161385395046) |
| Pi | 2、1、1 | 13 | 250 秒 | [回执](evidence/pre-snapshot/transport-pi.json) · [计时](evidence/runner-control-pi-1.json) · [作业](https://github.com/husleng24/mu-harness/actions/runs/52190054253/job/161387395955) |

[修正只读挂载点、前台交接和自动快照](clients.md#只读前台反馈)后，使用同一份 `cb01d455` 开头的规范化导出树重新接线。前台读取只在一次性客机内启用，三端的初始工作区相同。保留所有以前的失败计时和控制记录。

| 本轮客户端 | 两轮、允许、拒绝 | 通道往返 | 作业含准备 | 证据 |
|---|---|---|---|---|
| Codex | 2、1、1 | 15 | 281 秒 | [回执](evidence/transport-codex.json) · [计时](evidence/runner-control-codex-3.json) · [作业](https://github.com/husleng24/mu-harness/actions/runs/52199937054/job/161419164312) |
| F | 2、1、1 | 13 | 237 秒 | [回执](evidence/transport-f.json) · [计时](evidence/runner-control-f-3.json) · [作业](https://github.com/husleng24/mu-harness/actions/runs/52200625526/job/161421338883) |
| Pi | 2、1、1 | 13 | 221 秒 | [回执](evidence/transport-pi.json) · [计时](evidence/runner-control-pi-2.json) · [作业](https://github.com/husleng24/mu-harness/actions/runs/52200733773/job/161421677038) |

### F 与 A 交付前复核

在 `d477e6c` 复查 F 的部署、头文件和公开用法。`git diff --name-only 0735d53..586636e -- '*.h'` 涉及 10 个内部头文件。核对了前台授权、受限参数、TUI 草稿、构建资源和命令期限、核验时所有权移交、空补丁、路径变化、依赖复制及交付目录等合同。`git diff --exit-code 0735d53..586636e -- mukernel include host adapters` 返回 0。

对照 [README](../../../README.md)、[部署入口](../../restricted.md)、[工作台](../../workbench.md)、[CLI](../../cli.md)、[架构](../../design.md)与[仓库运行契约](../../repository-runtime.md)。`mu run` 和 `mu tui` 以 `--runtime restricted` 进入 `app/runtime/command.c`，TUI 草稿也复用同一部署。`worker.c` 继续用 `mu_submission_open/run` 和 `mu_task_run`。动作、验证和导出分别确认。`client.py` 先核对派发及任务完成、监督清理、暂存摘要，再核对原输入和目标并发布。`supervisor.py` 独立负责进程组、计量和回收。当前能力需要预装部署和受信 stdio 模型程序。macOS 的受限命令运行在 Linux 客机里。CLI 和工作台的交付是批准的新补丁文件。

`git diff --exit-code 586636e..d477e6c -- app environment mukernel include host adapters README.md docs/{repository-runtime,restricted,cli,workbench,design}.md CMakeLists.txt` 返回 0。其间仅有评测、文档和客机测试文件变化。`git diff --check`、`git diff --cached --check`、`git diff --check d499d13..HEAD` 与 `git diff --check 0735d53..HEAD` 均通过。此处是源码和合同复查，实际运行依据仍是上面的双平台记录。T 校准和进度见[试次记录](trials.md#t-判题控制)。

## 合并前的交付修正

研究版本 F 保持 `586636e`。`b03d46c` 将受限请求原有的 4096 输出上限提前到 CLI 和 TUI 的共同解析入口，用户在启动批准前看到实际值。执行端直接读取该值。原先窗口显示 0，实际派发 4096。清单检查逐项读取目录，保留精确拼写检查，对新增目标检查所有大小写冲突。命令时限的公开注释补全完整构建允许的 180000 毫秒。未修改单变量候选、冻结输入、模型接线、计分或判题规则。

`tests/restricted/boundaries.py` 的新检查在原实现中有 3 处失败，覆盖两个界面默认上限和含 512 个无关同级条目的目录。修正后默认 4096、显式 513、拒绝启动时未派发、拼写和目标冲突均符合预期。`ctest --test-dir "$b" -R '^restricted_' --no-tests=error --output-on-failure` 通过三项。交付版的[独立 macOS 记录](evidence/pr-darwin.json)按源码、权限、摘要逐项匹配实际试验副本，550 个输入中 6 个相对 F 改变。在 Darwin arm64 的四个独立目录中，完整 Release、三个 Debug 分别通过 67、21、32、3 项，逐项比对 F 测试名。没有把交付版的结果计入 F。

在原生 Mac 的项目根目录重放交付版矩阵，用单独的空目录保存输出。`darwin` 最后一个参数仅选择用于核对默认决策的对照组。

```sh
python3 -IB - <<'PY'
import pathlib, sys, tempfile
sys.path.insert(0, 'benchmarks')
from goal import final_matrix as fm
record = fm.d.load(fm.d.ROOT, 'evidence/pr-darwin.json')
source, manifest = fm.inputs(record['commit'])
assert fm.v.sha(fm.matrix.canonical(manifest)) == record['source_sha256']
out = pathlib.Path(tempfile.mkdtemp(dir='/private/tmp'))
print(out)
details = {}
for suite in fm.SUITES:
    details.update(fm.darwin(source, out, suite, 'B'))
fm.verify_results(fm.d.load(fm.d.ROOT, 'manifest.json'), 'B', 'darwin', details)
for name in fm.v.CTEST:
    assert set(details[name]['passed']) == set(record['details'][name]['passed'])
    print(name, details[name]['total'])
PY
```

### 交付前 Linux 首测

同一 550 项输入在 [8daee3d](https://github.com/husleng24/mu-harness/actions/runs/52338108931/job/161874081675) 首测。Release 的 [123 项结果](evidence/pr-linux-initial.json)中 122 通过，`restricted_draft` 失败。客机退出 8，进程组为空。首测只保留了 CTest 失败名，无法从该记录确认是哪条 Python 断言。macOS 的 `ctest --test-dir "$b" -R '^restricted_draft$' --repeat until-fail:40 --output-on-failure` 连续 40 次通过。另控制小窗输入和放大的顺序，在旧二进制可复现 `tests/tui_restricted.py` 旧第 74 行断言失败。首次失败记录保留，不能由重复运行通过覆盖。

### 草稿输入与交付复验

保留[首测失败](evidence/pr-linux-initial.json)。在[第二个作业](https://github.com/husleng24/mu-harness/actions/runs/52338833272/job/161876567320)中允许保留两个 PTY 测试的帧行号，并在 CTest 前直接运行 40 次 `python3 -B tests/tui_restricted.py "$b/mu"`，任一失败即停止。这里使用相同的 550 项输入，Linux 程序的摘要与首测一致。[七组客机记录](evidence/pr-linux.json)完整，40 次和完整矩阵均通过，没有复现首测，无法事后还原当时的行号。

另一个可重复的对照是暂停刚显示小窗的编辑器，排入 `x` 和回车，调整窗口大小后恢复进程。尺寸变化可能先于读缓冲区被处理，旧代码重新显示正常窗口后才消费回车，提前将草稿交给审核。Mac 旧二进制未满足 `origina!` 断言。`9e81e2a` 保留原用例并增加强制交错，在收到无待处理输入的空闲事件后恢复编辑，仍允许取消并处理粘贴边界。此修正处理的是已复现问题，不能断言它就是首次 Linux 失败的唯一原因。

[最新交付作业](https://github.com/husleng24/mu-harness/actions/runs/52339677319/job/161879493319)在七台独立、断网的 Linux x86_64 客机里检查 `9e81e2a`。macOS 原生和 Linux 都通过上述含强制交错的 40 次草稿复测。两端按 `final_matrix.inputs` 选择同一提交的 550 个文件，清单 SHA-256 为 `791f27fbc1df0a858c9a52a6cd5502c371c899a0180d0362f294f029525c3f4e`。相对 F 有 8 个输入改变。Linux Release 二进制也有新摘要。冻结 F 的二进制和自主样本均未重写。

| 交付版实测 | Release | Debug 工具 | Debug 工具与 Store | Debug 独立 Environment | 额外核对 |
|---|---:|---:|---:|---:|---|
| [macOS arm64](evidence/delivery-darwin.json) | 67/67 | 21/21 | 32/32 | 3/3 | 106 离线测试和 24 长场景 |
| [Linux x86_64 glibc](evidence/delivery-linux.json) | 123/123 | 33/33 | 48/48 | 3/3 | 106 离线测试、24 长场景、仓库 66/66、72/72 与监督回收 |

三种 Debug 均核对 ASan 与 UBSan。Linux 仓库套件仍使用上文已核验的客机加载器布局。托管端只发布白名单内的脱敏结果。交付版 Linux 离线入口为 `tests/guest/amd64/matrix.py`，在对应作业快照内，以完整工具链依次启动四个构建客机，然后安装仓库工具链再启三台专用客机。作业中检查 `GUEST_EXIT=0`、控制组为空、各套件输入及回执。两次成功的结果均来自各自完整的七套环境。

可在含这两个提交的本地仓库核对记录。前面的 Mac 重放命令将 `pr-darwin.json` 换为 `delivery-darwin.json` 即可运行最新交付版。这里用已有 `rebuilt=True` 路径验证另行构建的程序，逐个比较 CTest 清单。只有冻结 F 使用预登记二进制值。

```sh
python3 -IB - <<'PY'
import sys
sys.path.insert(0, 'benchmarks')
from goal import final_matrix as fm
d, v = fm.d, fm.v
plan = d.load(d.ROOT, 'manifest.json')
for label, commit in [('pr', 'b03d46c8b23fa762b69cdf8e3ae08bf3fa5d7520'),
                      ('delivery', '9e81e2a107543973bce0ecd7a6e5ebce28db2d74')]:
    source, manifest = fm.inputs(commit)
    digest = v.sha(fm.matrix.canonical(manifest))
    for os in ('darwin', 'linux'):
        data = d.load(d.ROOT, f'evidence/{label}-{os}.json')
        original = d.load(d.ROOT, f'evidence/f-{os}.json')['details']
        assert data['commit'] == commit and data['source_sha256'] == digest
        assert data['files'] == len(source) and data['platform'] == os
        details = data['details']
        assert set(details) == set(v.CTEST+v.OFFLINE+(['repository'] if os=='linux' else []))
        v.fingerprint(details['release']['binary_sha256'])
        for key, item in details.items():
            v.check_control(plan, 'R41/F/'+os, key, item, rebuilt=True)
            if key in v.CTEST:
                assert set(item['passed']) == set(original[key]['passed'])
        if os == 'linux':
            assert data['runner']['conclusion'] == 'success'
            assert data['draft_repetitions'] == [f'DRAFT_OK {i}' for i in range(1,41)]
            suites = details['repository']['suites']
            v.check_repository_suites(suites)
            for item in [*suites.values(), *(details[k] for k in v.CTEST)]:
                assert item['commit'] == commit and item['source_sha256'] == digest
        print(label, os, digest, [details[k]['total'] for k in v.CTEST])
PY
```
