# R67–R71 进度

本轮尚未验收。仓库 `main` 起点 `4532ae79594d0e2ee8e0f1997cfcdef35b436264`，本地比 `origin/main`（`305f806`）多三项历史提交。起点没有已跟踪修改。四个 .DS_Store 和五份未跟踪研究或提案文档保留在原处。仅纳入上一轮为本任务准备的目标与启动文档。没有读取或重开 R41、R65 的私有记录。

| 项目 | 状态 | 版本和证据 | 缺口与下一步 |
|---|---|---|---|
| R67 | PASS（客机） | [fbc52ed 联调回执](evidence/R67.json) | [独立复现](../../check-supervisor.md#复现控制) |
| R68 | PASS（离线） | aa4ac55，[回执](evidence/R68.json) | [按说明复算](../../r68-trace.md)，正式试次仍逐项检查 |
| R69 | WAITING | 0/20，[构建回执](evidence/local-build.json) | [安全恢复](#当前恢复位置)。需完成本地预筛和校准，未冻结 B |
| R70 | WAITING | 0/16 | 待 D 证据选择唯一变化因素，冻结 C 后开放 V |
| R71 | WAITING | 0/24，[三端合成控制](#三端合成控制) | 待 V 判定、冻结 F 与三端条件后开放 T |

## 当前恢复位置

当前是本地 `main`。用户既有改动不动，`origin/main` 仍为 `305f806`。本轮获准的临时验证分支 `bench/r34-controls-01` 到 `b1bcc1f`，独立检出位于 `build-r67/public`。核对本轮 19 个临时作业均已结束。五个连接测试均取消并确认清理。无本轮待核实效果。授权 ¥100 尚未使用，未创建真实模型账本。控制 0/12 个计费请求，正式 0/60 个位置，替代 0/3 次。清单还未登记，机器摘要中的可派发额度为零。

先在仓库根目录执行以下**只读**检查。确认现行用户授权、工作树与远端作业后再接续。第一条命令不访问账户或远端，第二条预计返回 1。

```sh
python3 -IBS benchmarks/r67_r71/desktop.py --local status
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
```

用户追加了[本地 QEMU 授权](local-consent.json)，从本机离线校准继续。历史托管作业只证明此前控制。停止连接临时端点，不更改远端。专用目录及校验和见[本地复现](../../r67-local.md)。加入本机部署后，当前源码与旧托管模板不再相同，旧托管发布预检必须拒绝。平台改变前，未发出任何付费请求。本地缓存、[对齐后的原生控制](#对齐-pi-和-codex-的实际启动)和[5461966 装配复测](#5461966-上的-μ-装配复测)已通过。已冻结三批中的 L4 全部筛完，仍缺 6 道。下一步先核对以下缓存与[已确认的预筛证据](#复算三批预筛)，按[继续位置](#继续位置)准备新来源并事前冻结新增队列及清单。未补足前不封存、不派发。

```sh
python3 -IBS benchmarks/r67_r71/local_inputs.py "$HOME/.mu-r67-private/qemu/linux"
```

## 历史起点

首检未发现本轮验收目录、账本、作业或在途执行。无本轮外发、授权、预留、支出或未决效果，可用外部预算 ¥0。未授权远端作业，不推送。当前主机为 Apple Silicon macOS，未配置本轮专用客机。不能以本机测试替代 Linux 结果。

## 复现起点

在空的构建目录从 Git 导出，避免混入开发树产物。下列命令在仓库根目录运行。R66 里的 Linux 专属命令另在对应环境执行。

```sh
set -eu
D=$(mktemp -d)
export D
mkdir "$D/base"
git archive 4532ae7 | tar -C "$D/base" -x
cd "$D/base"
cmake -S . -B "$D/mac" -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_TUI=ON -DMU_BUILD_STORE=ON -DMU_BUILD_CODEX=ON -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON
cmake --build "$D/mac" --parallel 6
env -i HOME="$D" PATH="$PATH" ctest --test-dir "$D/mac" --output-on-failure --parallel 2
(cd benchmarks && python3 -BS -m unittest goal.test_transport goal.test_meter goal.test_attempt)
```

首次实际构建目录为被忽略的 `build-r67/`。80 项 Python 测试在同版本的主工作树运行。下一条安全命令为 `git status --short --branch`，再按上表逐项核对。

## 工程基线 f61b6fa 之后

用户明确批准[三项范围](consent.json)。按 2026-12-29 15:46 UTC 取保守起点，30 天内仅用既有 DeepSeek API。全轮 ¥100，已付与预留均为 ¥0，正式请求 0，控制计费请求 0，替代 0。公开临时分支是“不推送”的唯一例外。已确认仓库公开且使用 [GitHub 标准托管 runner](https://docs.github.com/en/billing/concepts/product-billing/github-actions) 与 [模型公开费率](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，派发前还要核验当时条件和账户余额。

Linux 基线使用公开产品 305f806。至本轮起点的三项历史改动限旧试次脚本与记录。临时分支只发布工作流调整与本轮脚本。前两次分别因 [PATH 缺 CMake](https://github.com/husleng24/mu-harness/actions/runs/52556480514) 和 [缺少 libcurl 开发包](https://github.com/husleng24/mu-harness/actions/runs/52556647791) 结束，均未发模型请求。补齐环境后[第三次](https://github.com/husleng24/mu-harness/actions/runs/52556795604)在公开源码根目录运行 `bash benchmarks/r67_r71/linux_baseline.sh` 对应脚本。见 [R66 摘要](evidence/R66.log)。非特权离线回归不替代 R67 客机实测。

## R68 和本轮检查器

从 aa4ac55 的 Git 归档按 [R68 说明](../../r68-trace.md) 独立复测。复用 4532ae7 的全提供方 decision_peer，二者之间无 C 代码差异。采集回归 29/29、启闭与 Store 对照 3/3。示例是合成输入，判据标签为测试标注。拒绝过一次的编辑经重新审批在请求 6 落地，最终缺少复测，复算输出 `not_retested`。该结果没有计入正式成绩。

```sh
python3 -IBS benchmarks/r68/trace.py docs/acceptance/r67-r71/evidence/R68-trace.json
(cd benchmarks && python3 -BS -m unittest r67_r71.test_cases r67_r71.test_verify)
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
```

题集/总检 26/26 个离线测试通过。未冻结的清单不代表派发许可。总检预期退出 1，下一项为 R67 一次性客机控制。

## 计量和无凭据传输

[账本和计量契约](../../r67-r71-verifier.md)采用独立目录。核对三项授权的费率、窗口、替代和请求总数，撤销、错误或核销不明时停发。`(cd benchmarks && python3 -BS -m unittest r67_r71.test_verify r67_r71.test_ledger r67_r71.test_cases r68.test_trace goal.test_meter -q)` 在 macOS 上 82 项合成测试通过。只打开临时测试账本，未初始化真实请求库。

按[传输构建说明](../../r67-model-wire.md)复验 Release 和 ASan/UBSan，各 10/10。受信试验传输仅换 HTTP POST 边界，保留生产 CLI 入口、审批、Chat 适配器与 Host。原版二进制单独保留。真实对外请求必须由 Mac 账本核准，客机没有 API 凭据。上述控制未使用外部模型。

## R67 客机实测

- [首轮](https://github.com/husleng24/mu-harness/actions/runs/52558221620)首次部署中，真实编译失败已复现，CLI 在发出模型帧前终止。换成与生产选项一致的模型别名，并令只含两个私有子目录的父目录可读，不能确定两处变化各自的作用。[第二轮](https://github.com/husleng24/mu-harness/actions/runs/52558579923)第一份输入已经通过，第二份未完成。独立的 GCC 引用链反例表明合成策略误选了包含头文件的源文件。改为按包含报错的实际行选择目标，未改产品策略。
- [修正后联调](https://github.com/husleng24/mu-harness/actions/runs/52558983440)覆盖两次完整修复、拒绝和两种中断交接。[最终控制](https://github.com/husleng24/mu-harness/actions/runs/52559470086)再次核验以上路径，另有九项故障保留 Store 未决，后代、临时区、挂载和客机均已回收。详见 [Linux 回执](evidence/R67.log)。普通 Bash 的对照沿用同版 R66 的 `test_ordinary_failure`。没有外部模型调用。
- 对应源码为 `git archive 305f806` 加 `git archive fbc52ed:r67` 覆盖。两份源树在同一空目录展开后按[部署说明](../../check-supervisor.md#复现控制)运行。独立重算客机 377 项清单、两份带用户改动的初态、编辑文件和策略摘要，核对全部退出与回收行。实际发布到临时分支的各文件与本地实现逐字节一致。macOS 上启动器、快照、交付分别通过 2、9、14 个确定性测试。
- 客机运行真实内核编译与测试，模型为合成策略。可证明输入变化会改变修复选择，不能据此推断真实模型成功率。正式 60 个位置仍为 0。下一步为独立准备者的候选校准和冻结。未开启真实账本，剩余 ¥100，未决外部效果 0。

## R69 候选预检

候选程序和正式验收分开。独立准备者对 78 个互异仓库完成静态准备，尚未确认可用题数。按[筛选规则](../../r67-r71-cases.md)冻结以下队列，只有先前同层候选不足才使用后备。除摘要与计数外，清单、依赖和判据留在独立目录。

| 批次 | L1/L2/L3/L4 | 队列 SHA-256 | 清单 SHA-256 |
|---|---|---|---|
| 首批 | 21/16/12/9 | 2004fbf4b2c3ef665b79248e46570c1763802511c968f0235c1d977060e91175 | 63bf989bfb3d7355be31e72f7210836dc5aa75cc5935a46da0f69410986ee97a |
| 后备 1 | 3/1/7/4 | 7abfca4d84ac8430c19a82761d5789969c7d745ab6b28e86c4c2dae5a4ef067b | 336bade75b6eb705cb2b3677c86270c3e59f3f7dbe59dafd5ab9b7e46b967798 |
| 后备 2 | 0/1/1/3 | 3106557d4edb2aa73530990a562e76c335945807516687241a140bd23bda3f6f | bb88d337554739a7bc4cca24313a811079a0d47bc7c18ee6134747c8917ba0da |

[第一次合成连接](https://github.com/husleng24/mu-harness/actions/runs/52561139241)和[第二次](https://github.com/husleng24/mu-harness/actions/runs/52561624985)分别在独立临时作业生成新身份。两次 Mac 经原系统代理建立外层 HTTPS 均在握手时遇到 6 次 EOF，没有一次发送应用数据。只知道故障发生在 HTTPS 握手阶段，不能从中确定代理、网络或服务端的责任。已分别取消并通过 GitHub 作业步骤核对 Clear temporary test files 成功。没有题目派发或未决扣费。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_cases r67_r71.test_cases_assets r67_r71.test_cases_screen r67_r71.test_grading_guest r67_r71.test_calibration r67_r71.test_hosted r67_r71.test_link -q)
```

本地合成回归 53/53。下一步先用固定公开的合成包在无网客机执行校准和试次控制，使用 [trial_demo.py](../../../benchmarks/r67_r71/trial_demo.py) 及锁定的 Linux 工具。单独核对正式传输和平台可用性。未冻结 B 之前不得派发。

## R69 客机路径和登记

- 1f6dd08 后的[合成联调 1](https://github.com/husleng24/mu-harness/actions/runs/52562357699)校准通过，μ 未在 admission 前完成构建。用精简源树独立运行 CMake 复现默认 example 依赖的 `tests/fake_adapters.c` 缺失，补齐两个输入后整份源码单测可生成 Release。Pi 1.12.0 的修复、拒绝、超预算三个合成场景通过，Codex 未完成。[脱敏摘录](evidence/trial-demo1.log)。
- [合成联调 2](https://github.com/husleng24/mu-harness/actions/runs/52562999819)已构建 μ，进入启动核对，在首个模型请求前退出。发现父目录 0711 无法满足 `env/workspace/snapshot.c` 的逐级只读打开。改为根所有、仅受信客户端组可读和穿越的 0750，两个私有子目录仍为 0700。Codex 0.180.0 未声明原生 apply_patch，拒绝派发。[脱敏摘录](evidence/trial-demo2.log)。
- [合成联调 3](https://github.com/husleng24/mu-harness/actions/runs/52564383358)五次合成模型交换、三项动作审批和另行导出，独立新客机重建并判分通过。校准前后分别为目标 0/1、1/1，旧测均为 1/1。核对生产和传输版二进制摘要，Mac 独立复算 268 项源文件清单，摘要与[客机回执](evidence/trial-demo3.log)一致。这只确认了公开合成题，未冻结 B。
- [第三次临时连接](https://github.com/husleng24/mu-harness/actions/runs/52564707214)再次发生六次 TLS 握手 EOF，client_sent 为零。作业已取消并确认清理。三次没有传出题包、调用服务或占用正式位置。若临时连接不可用，保留 WAITING，禁止改成明文或把判题材料放入公开分支。
- 计费、时序和结果写入分别参见 [服务审查](../../r67-r71-service.md)、[逐项复核](../../r68-trace.md#本轮实测的独立复核)和 [离线总检](../../r67-r71-verifier.md)。判题有确证的候选错误保留空分数。遇到无法确认的旧测结果不采纳候选。独立账本仍未创建，支出、预留、未决效果均为零。

从快照复现时，在新空目录分别展开 `git archive 305f806` 与 `git archive 32da55b:r67`。只在已授权 Linux KVM runner 准备好锁定工具后运行下列第一条。其余为本地回归。

```sh
python3 -IBS benchmarks/r67_r71/trial_demo.py "$client"
(cd benchmarks && python3 -BS -m unittest r67_r71.test_trial_runner r67_r71.test_verify r67_r71.test_ledger r67_r71.test_service r67_r71.test_trial_guest r67_r71.test_trace_review r67_r71.test_trial_record r67_r71.test_cases_registration r67_r71.test_record r68.test_trace -q)
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
```

上述本地回归 106/106。总检实际退出 1，依次缺计划授权绑定、D 版本冻结、cal-D01 和 D01/B 等后续结果。另有 Codex 原生控制待核对。无正式计费。

## 三端合成控制

- b7a14d5 后复核逐项审批、导出、版本观察、原生投票与费用。加入文件时 Git 的两个文件名都来自 b 树，新增真实 git diff 回归。明确区分服务仅返回别名与实际版本可证。别名回执须核销且不得放行试次。控制失败或客户端未回收时，Mac 不将新判题包交给 runner。
- [fabf6be](https://github.com/husleng24/mu-harness/actions/runs/52564772504) 已获得 Codex 补丁能力，第一条命令仍缺少预期观察，[记录](evidence/native-3.log)。[3f43434](https://github.com/husleng24/mu-harness/actions/runs/52565441598) 的 [Pi 与 Codex 摘录](evidence/native-4.log) 显示 Pi 1.12.0 单独通过同题重建。该作业整体失败，Codex 在只读视图中无法为 bwrap 准备挂载点。
- 只给原生启动器准备独立只读视图与空挂载点。获批的实际命令仍在绑定的无网租约中执行，未扩大写权限。[ac7ceb6](https://github.com/husleng24/mu-harness/actions/runs/52566128334) 的 [Codex 0.180.0 控制](evidence/native-5.log) 覆盖修复、拒绝和预算耗尽。[be8e5da](https://github.com/husleng24/mu-harness/actions/runs/52566473000) 的 [Codex 同题重建](evidence/native-6.log) 通过。Pi 和 Codex 各 4 次合成交换，μ 为 5 次。三端的重建均使用与客户端分离的独立客机。这些是前置联调，F 冻结后仍须正式复测，详见[原生客户端](../../r71-native.md)。

从仓库根目录复核如下。首组 222 项通过，传输 10 项、Store 3 项通过，启闭采集两次均得到 `71de4b8e0e59c22b08bd4abe4761179d5a6e082be700a515ec8e3f878d310698`。联合检查退出 1，WAITING。无正式派发、扣费或预留，¥100 尚未使用。

```sh
(cd benchmarks && python3 -BS -m unittest $(find r67_r71 -name 'test_*.py' ! -name test_model_wire.py | sed -e 's|/|.|g' -e 's|\.py$||'|sort) r68.test_trace clients.test_attempt_capture goal.test_native_feedback -q)
python3 -IBS benchmarks/r67_r71/test_model_wire.py build-r67/wire-Release/mu-study -q
python3 -IBS benchmarks/r68/test_store.py build-r67/mac/decision_peer -q --trace build-r67/r68-now.json
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
```

## R69 桌面控制和交接 f463687

在先前三次附着失败后，分别只改变一个客户端条件。[等待 75 秒后核对作业再连接](https://github.com/husleng24/mu-harness/actions/runs/52567566765)与[明确声明 HTTP/1.1](https://github.com/husleng24/mu-harness/actions/runs/52568525411)均发生 6 次握手 EOF。没有改代理、放宽证书校验或发送请求正文。共五次作业在 Mac 侧观察到 30 次 EOF。用 GitHub 元数据分别复查运行身份、提交、取消和清理，见[脱敏记录](evidence/attachment.json)。证据不足以归因到代理、Cloudflare 或其他网络环节。停止在相同条件下重复作业。

本地重新核对三批 78 个包及顺序、元数据和内容承诺，没有打开给客户端的试题。独立技术预筛回执 0 份，L1、L2、L3、L4 分别还缺 12、8、8、8 题。B 构建描述使用 b008e35 树和已在同一清单实测的二进制；真实 D 版本尚未冻结。Pi 的早期合成控制后原生接线已有更新，不能用该次摘要放行当前版本。冻结 F 后三端都须按生产配置重做控制。

合成回归用临时 SQLite 和真实登记、计量、逐项授权、封存、复算与关账代码，外部服务和托管作业均为替身。无编辑按失败记录，二次归档不重记。已复现并修正过期或撤销后发布、只读账户查询失败占位、校准未入账时插入探针、批准路径跨请求错配。中止只有在明确未读取任务包且已核对作业取消与清理时才允许单独归档预筛。未收齐的正式试次一律保留待核对。

[干净源码复查](evidence/desktop.log)的 macOS Release 为 68/68，Store 3/3，模型传输 Release 10/10。链接器报告重复静态库警告。其后仅修改桌面侧 Python 与说明。用 f463687 导出树完成联合 355/355。离线总检与实际工作树逐字段一致，退出 1，首先缺授权与计划绑定、D 冻结、cal-D01、D01/B。复现时按本页起点的构建方式将源版本改为 f463687，另按[传输构建](../../r67-model-wire.md#离线构建与核对)生成 mu-study。在干净源码根执行以下命令。

```sh
(cd benchmarks && python3 -BS -m unittest $(find r67_r71 -name 'test_*.py' ! -name test_model_wire.py | sed -e 's|/|.|g' -e 's|\.py$||'|sort) r68.test_trace clients.test_attempt_capture goal.test_native_feedback goal.test_transport goal.test_meter goal.test_attempt -q)
python3 -IBS benchmarks/r68/test_store.py "$D/mac/decision_peer" -q --trace "$D/trace.json"
python3 -IBS benchmarks/r68/trace.py docs/acceptance/r67-r71/evidence/R68-trace.json
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
```

## 独立重放 a91e153

在临时合成样本上复现了写入已校验、但独立重放可以漏过的问题。旧程序会接受替换 μ 生产二进制摘要、删除模型版本字段、同步改写授权文件与其外层摘要、调换协议来源等记录。已让写入与重放共用相同的启动配置、原生客户端约束、版本观察投影和服务身份核对。具体约束见[公开重放](../../r67-r71-verifier.md#公开重放与私有账本的一致性)。

- 核对冻结的 μ 二进制和配置、原生客户端版本及其来源、授权内容、协议正负观察、对应端点最近一次已核销观察与当次末回复。实测失败或外部中断也要逐笔计量。跨时窗、错协议和不明费用均不得作为完成结果。
- 先在旧逻辑上复现拒绝测试失败，随后修正代码与合成数据。模拟全轮的夹具明确加入各端所需的协议观察及费用。真实约束仍要求核对独立账本与原始证据。合成样本的正负结论、额度与实测报告完全分开。
- 使用上一节同一套联合命令，在 a91e153 对应的源码上[复测 366/366](evidence/identity-replay.log)。仅桌面验收代码和用例发生变化。干净导出与主工作树均返回 WAITING、退出 1，与入库摘要逐字段一致。临时分支最新仍是 b1bcc1f，19 个作业全部终止，未发起新作业。无在途、预留、付费请求或未决效果。下一条安全命令仍为 `python3 -IBS benchmarks/r67_r71/desktop.py status`。

## 切换到本机断网客机

2026-12-30 在 6e5d0e8 上恢复。Mac arm64 上的临时 QEMU 由已校验的瓶装软件包精简，未安装系统服务。188 个锁定的公开输入已核对。[首次启动](evidence/tcg-smoke.log)用了同一份合成输入。空补丁目标 0/1，参考补丁目标 1/1，旧测均 1/1，客机已关机，镜像已清除。这次控制未登记为题库预筛或正式校准。联合复测 54 项通过。链接器仍有重复静态库警告。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_local_inputs r67_r71.test_local_guest clients.test_runner_inputs r67_r71.test_screening_runner r67_r71.test_calibration r67_r71.test_trial_runner r67_r71.test_desktop -q)
```

## 本机生产入口与独立判分

在本地客机实际从源构建 μ，使用固定的合成输入，只有收到真实失败和文件内容后才提出修改。五次合成决策、三次逐项审批、一次单独导出及新客机独立判题[通过](evidence/tcg-smoke.log)。已重建一致的交付，目标 1/1，旧测 1/1。两台先后关机，镜像均已清理。总耗时 321.62 秒。实测生产和传输二进制及输入清单与此前的托管合成记录相同。尚未将控制计作正式试次。

已将本机部署和附加授权纳入登记和回放。桌面记录每次启动、客户机关机和判题机关机的证据，按部署区分本地串口与托管 TLS。离线复现了替代位置跨服务时窗时既有身份过期且新探针被拒绝，在原审批仍有效时允许仅为该端点进行独立计量的身份核验。补测了错误端点、重复探针和未核销等拒绝情形。采用“独立重放”一节的联合命令，工作树 395 项通过，无真实账户访问。首次筛选前先执行 `python3 -IBS benchmarks/r67_r71/desktop.py --local status`，未登记时基线为空。

## 本地首批预筛与编译复用准备

在 b612565 上执行 `python3 -IBS benchmarks/r67_r71/desktop.py --local demo`，耗时 67.49 秒，回收摘要为 `8b4c59a77ccd9a025640b2f2df935b25a14b1f36d09a0aca8d7e6f78cf82af6c`。同一入口执行 `--local batch --limit 1` 耗时 72.51 秒，旧测失败 1，入选 0，回收摘要为 `1d96cbc56027b25253430e61a545f7afa0c644018046aa94887afcea581098d2`。接着按原顺序执行 `--local batch --limit 4`，结束前仅核对本地状态。

首次合成运行包含每题相同的编译。加入[只读编译产物](../../r67-local.md#复用经核对的构建产物)，只改任务启动器的安装方式。将该文件恢复为 b008e35 的字节后原清单摘要仍为 31dfa592，包含新启动器的实际摘要为 bd7fd472。已复测以下 48 项。首次运行中缺少缓存文件正确拒绝，但用例期待的错误文字过窄，已明确错误消息包含清单含义后重测。尚待客机实测复用与独立重建，未冻结 B。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_desktop r67_r71.test_dispatch r67_r71.test_local_build r67_r71.test_local_products r67_r71.test_trial_runner r67_r71.test_trial_guest r67_r71.test_local_guest -q)
```

### 评分镜像核对

长任务在启动后仍可能遇到判题源码变化。实际组装的评分清单须与期望摘要一致，才允许启动第二个客机。回归 `(cd benchmarks && python3 -BS -m unittest r67_r71.test_trial_runner.Grading -q)` 用不一致的评分清单验证没有启动。该项为离线拒绝控制，真实部署的接线与独立重放另行验证。

## 独立预筛回执

第二个预筛批次（4 个包）在 5e41576 前后使用与 demo 相同的 347a2d7 部署。耗时 188.89 秒，回收摘要为 `d2d6df128b2e55afd71259f1a6fc9f1d4250a58051df3cc6a106ac0aea0a9002`。本轮前 5 份预筛回执的汇总承诺 `ca0f27bbc5f8b167c1a8051d4d008b67fd7f32fe394a6a794e0a1480e8c6166b`。通过 1，旧测未全过 1，导入错误 1，测试执行错误 2。L1 至 L4 缺额为 11、8、8、8。全部均为未分配的技术预筛，不进入盲测分母。7bf7865 后开始 `--local build-control`，无付费请求。

### 授权、构建和校准的独立重放

先用临时合成清单复现替换本地构建记录或伪造校准日志未被总检发现的问题。现在本地清单同时绑定构建回执和部署；核对实际版本、环境、合成输入、执行器、计数、退出及回收。重复作业和闭合摘要会被拒绝。公开记录一致但原始回执丢失或替换时，私有核查也禁止在该位置发出模型请求。原始数据不对外发送。按“独立重放”一节的联合命令和统一入口，在干净树上[411 项通过](evidence/tcg-smoke.log)，总检仍为 WAITING（退出 1）。从 Linux 纯构建客机取得两份产物，单独核对 SHA-256 与文件权限通过。

### 本地构建与安装回归通过

`python3 -IBS benchmarks/r67_r71/desktop.py --local build-control` 共耗时 361.58 秒，含无任务的干净构建、在另一台干净客机中只读装配、五次合成决策、修复复测、导出和第三台客机上的独立重建与判题。各客机均正常退出并清理。实测配置、产品和执行器见[构建回执](evidence/local-build-7bf7865.json)，SHA-256 为 `277ca6c54f4850de037ee1013045a57b70022c6b10e4a1a5821c2aa40f17425b`。B 的候选构建来源为 7bf7865。仅核对产物后才能用于新的独立任务，未在本次控制中测量稳态加速比。2301932 已提交的公共重放与私有回执检查不会改变客机输入。入口只读 `--local status` 报告部署目录是否存在，运行期间不能据此判断关机或清理成功。

首五例后，按原队列执行 `--local batch --limit 10`。第三后备批仅在独立准备者本地预排元数据审核顺序，方法摘要 `4a8a1264fabcbf4b9f654a6dbf14d046466c79ac5bbc946d6a6dac2a1c16fee1`，顺序摘要 `5c3d418a9177056db3e35210987657d97135e8b8a5c01a486857c117a101a9ca`。尚无新增题目登记，这两项摘要不能替代队列和候选清单。

### 逐题明细和计量条件

[逐题明细](report.md#逐题明细)重用公开总检。在本轮工作树中，输出 60 个缺测位置，退出 1。用 `(cd benchmarks && python3 -BS -m unittest r67_r71.test_positions r67_r71.test_verify -q)` 复测 35 项，含全量合成、缺测、付费中断和无效证据。2026-12-30 北京时间 09:15 复核 [DeepSeek 官方版本及费率](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，Flash 版本及空闲、峰值单价仍与原登记条件一致。该只读检查不证明实际返回的服务身份，不能代替当次时窗的费率核对和独立计费探针。限定本轮 18:00 至次日 09:00 的连续服务窗口，未访问账户，费用 ¥0。

### 前 15 份

`--local batch --limit 10` 耗时 670.91 秒，7 份合格，1 份未满足目标测试条件，2 份测试执行失败。复核逐项摘要、回执、平台、时序及关机后累计 15 份，选中 8 份，L1、L2、L3、L4 还缺 4、8、8、8。前 15 份回执汇总承诺 `e5f65b8099ff24fefc1dad2aa1ae238892ef6f071ddf09279d5f89313fa0a4e0`。[已确认的各批摘要](evidence/local-screening.json)仅包含合成控制和独立预筛，不能替代正式校准。随后执行 `--local batch --limit 12`。整批关闭前勿重复启动。

### 27 份已闭合回执

第一次 `--local batch --limit 12` 用时 636.12 秒，合格 8，导入失败 1，测试执行错误 3。累计合格 16，L1 至 L4 仍缺 1、3、8、8。前 27 份回执承诺 `e249e9afc5d6bf0c900ee0bb509367f2fb720a5423234d1f180cfa77d903c215`，见[批次记录](evidence/local-screening.json)。第二个 12 包批次处理中。为便于实时查看，`python3 -IBS benchmarks/r67_r71/desktop.py --local status` 现在另给当前批次的文件数和总数。读取时不会解封试题，文件数不代表已清理或已合格。用 `(cd benchmarks && python3 -BS -m unittest r67_r71.test_desktop -q)` 验证 6/6。

### 首批已按需求筛完

- 第二个 12 包批次耗时 918.51 秒，8 个合格，1 个旧测失败，3 个测试执行错误。共 39 份，入选 24，回执集合摘要 `4608f99e486616f33ada0038e840f68eed6c4e09e88631c3223e4d44b804104c`。
- 第三个 12 包批次耗时 633.08 秒，3 个合格，4 个旧测失败，5 个测试执行错误。共 51 份，入选 27，回执集合摘要 `e2d2d95a84a241a65d887e999c054621a04a9edcb667fceca6efbcfad44fc4c9`。
- `--local batch --limit 9` 在同一队列内仅余 2 个所需候选，耗时 92.84 秒。导入和测试执行失败各 1。共 53 份，入选 27，回执集合摘要 `fadf392c5b71a8d2a859546cee330a5a2865fb7655991a42ba67adcfa462b0f7`。满足配额的 L1、L2 不再执行。继续相同命令按需取第一后备批。未登记试次、未使用账户、无远端改动。
- 原两份公开索引未使用的额外 L4 静态审核位置共 18 个，均不具备入列条件。审核脚本 SHA-256 `8da3baa0ab87e3c0388c54a2d3d6160ef2e9a9cb3f22b40da0526df649709eae`，16 项合成准备测试通过。11 个元数据不满足要求，7 份公开源码归档经匿名校验后发现调用链、旧测试、测试身份或跳过问题，收据链头 `d8e617facab0afb3396ad1b0aa066248a15f38aab439979d0295749a96c35e25`。未新增候选，未在 Mac 执行任何项目代码。

### 复算三批预筛

在 e93ece9 上分三次执行 `python3 -IBS benchmarks/r67_r71/desktop.py --local batch --limit 9`，逐批复核状态和回收。每次只取同一队列各层仍需的数量。最后一次之后没有可继续派发的 L4 候选。剩下的 14 个候选均为已足量的其他层，保留未测。

| 队列 | 耗时（秒） | 实测 | 合格 | 导入错误 | 测试执行错误 | 累计回执 | 回执集合 SHA-256 |
|---|---:|---:|---:|---:|---:|---:|---|
| 后备 1 | 224.74 | 6 | 0 | 0 | 6 | 59 | deeda270a159ea8a66650f02c15be1561cf7c0dc285833984ac82733906e326f |
| 后备 1 | 116.64 | 2 | 2 | 0 | 0 | 61 | 9266570a9366402bf4c6eaafff4ca59655e3fd18a3cbab2c2efcd0332a54d52d |
| 后备 2 | 184.28 | 3 | 1 | 1 | 1 | 64 | 5c3312489d0dbe7bd96278b32d6cda913cff0e31dfb1fc655304b14bb9945946 |

L1、L2、L3、L4 分别合格 12、8、8、2 份。L4 的 16 份中 4 份旧测失败、9 份测试执行出错、1 份导入失败。没有进一步的错误分类证据。各层累计合格 30 份。未登记计划，正式试次 0/60，账户未使用，费用和预留均为零，客机目录与待确认批次均不存在。原始材料留在本机。独立准备者按原方法追加核对新的公开题源，仅限未见的普通缺陷，不将候选数当合格数。

以下入口只读原始作业和冻结清单，核对[公开汇总](evidence/local-screening.json)。不需要重新运行客机。初始测试观察到旧入口没有只读复算路径。实现后 37 项通过，合成控制和 10 个批次重放与原独立脚本的结果一致。合成控制不计入候选数。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_desktop r67_r71.test_screening_runner r67_r71.test_cases_screen -q)
python3 -IBS benchmarks/r67_r71/desktop.py --local screening-report |
  python3 -IBS -c 'import json,sys; data=json.load(sys.stdin); assert data==json.load(open("docs/acceptance/r67-r71/evidence/local-screening.json"));print(len(data["jobs"]),data["candidate_counts"])'
```

本次按“独立重放”一节的联合命令，在暂存树干净导出中 419/419 通过，仍有重复静态库的链接警告。另运行 `python3 -IBS benchmarks/r67_r71/test_model_wire.py build-r67/wire-Release/mu-study -q`，Mac 专用合成通道 10/10 通过。总检退出 1，状态 WAITING，首个缺口仍为计划登记和授权绑定。起点至当前、暂存及未暂存的空白检查均通过。

### 长链候选的独立静态审核

以下批次均未生成新的封存位置或预筛队列。公开来源总数包含重合项和不适用的题，不能求和作为样本量。复核时分别从本机原件检查方法和顺序摘要，并重放预审。只在 Mac 上处理静态字节，没有运行任何外部项目源码。

| 新来源 | 核对结果 | 方法 SHA-256 | 审核顺序 SHA-256 | 结果摘要或回执链头 |
|---|---|---|---|---|
| [SWE-bench-Live](https://huggingface.co/datasets/SWE-bench-Live/SWE-bench-Live/tree/dab87cb04e8200db52ed385e6cb91af853a29595/data) | 1,888 个 ID 中 319 个满足文件数初筛。进入原有限制检查的 77 个中，55 个测试数量超限，22 个题面不合格。入列 0 | 8f7a3e93c583c25cfccf98f534429d161c7636bfca8a841687211bf6291e6cdb | b869e53e4f3d4cec804098716f4a78ec673f4f11eb5c1b1b70f7250c087c46d9 | 991a41319a473603b70a7c9585ea49fe041ec8964016cb2332a6393bc4c4478a |
| [SWE-rebench-V2 清理后的 Python 子集](https://huggingface.co/datasets/whitecircle/swe-rebench-v2-clean-python-tasks/tree/17038e42a5a92252531a7fa4be271cb97c6a936d) | 4,337 条、508 个仓库，191 个 L4 位置，20 个进入细审，9 份源码归档。10 个缺陷依据不足，2 个测试不支持，2 个归档根路径不符，其余涉及路径、内容、大小、旧测改动、补丁不完整或缺少三文件链。入列 0 | c16f27b1cead01d4e2bad80de7b8203f05694b95fa46dcdb386bbd1e2f6becad | ba007fc252f0e2d64aa90e55cf8fb37bf681304b2f3094b1e5b0e7db22480910 | 51fbed8dda49f869e384e262ce7ad69c1918c14f62166a8d14f82dec63c94853 |
| 公开 GitHub 已合并 PR | 两批 200 个，90 个进入差异审查。79 个生产文件数不符，4 个混有其他生产格式，其余涉及测试、路径、大小限制。入列 0 | ae2cecfa16d9989588c35269e96418a4369cba7a3652573a9036a4cf8f09f916 | 82ca02e8395769452ab8f736d0aeb63a554e2cafb1ab3d75a970e325a80b1fca | 2c36a07cfaa392c36819884db230621494308a473dc486e877585aa7090f595b |

第 5 个准备目录的恢复说明摘要为 dc7421d8ef9a4056b6d7010ce473a0396bd1d8c377a3f7a4a556f35ddb3ccb62。归档根路径不符时中止该项，保留拒绝，没有再发获取请求。各目录编号只表明准备顺序，进入正式候选前需另做跨队列去重和冻结。仅在保留准备原件的机器上执行以下离线复核。

```sh
(
  set -eu
  cd "$HOME/.mu-r67-private/curation"
  check_metadata() {
    (cd "$1" && shift && env -i PATH=/opt/homebrew/bin:/usr/bin:/bin HOME="$PWD" TMPDIR="$PWD" LC_ALL=C LANG=C python3 -IBS -X utf8 "$@")
  }
  check_metadata reserve4-staging audit.py
  check_metadata reserve5-staging reserve5.py status
  check_metadata reserve6-staging collect.py audit
)
```

### 本地 Pi 和 Codex 兼容性

在 b08665c 上分别指定 `CLIENT=pi` 和 `CLIENT=codex`，依次显式调用 `native_runner.run`，使用同一已校验的本地客机部署、纯合成输入和响应。逐端独立核对以下明细。两端的修复从退出 9 到末版退出 0。修复、拒绝、限额三项的模型交换数、执行数、拒绝数分别为 [4,3,0]、[2,0,1]、[1,1,0]。仅修复改变了初始版本。两次均确认关机及临时目录回收。未接触实际账户或题目，未发出真实请求。合成命令不能替代 F 冻结后每端两轮正式控制及 T 盲测。两条本地启动记录的脚本骨架如下，已有回执时只执行下方复核命令。

```sh
set -eu
unset MU_DEEPSEEK_API_KEY
umask 077
cd benchmarks
time python3 -IBS - "$CLIENT" <<'PY'
from pathlib import Path
import os,sys,time
sys.path.insert(0,str(Path.cwd()))
from r67_r71 import desktop as d, local_platform, native_runner
client=sys.argv[1]
assert client in ('pi','codex')
r=d.screening_runner.Runner(d.ROOT_EVIDENCE,d.ROOT/'build-r67/public')
out=r.root/'evidence'/('local-preflight-'+client+'.json')
with d.record._locked(r.base):
    r._consent()
    assert not os.path.lexists(out) and not os.path.lexists(r.pending)
    deployment=local_platform.measure(r.root)
    assert r._demo()==deployment.platform_sha256
    start=time.time_ns()//1000000
    result=native_runner.run(deployment.client,deployment.client/'cache',client,local=deployment.local)
    end=time.time_ns()//1000000
    assert result['cleaned'] and result['synthetic'] and local_platform.measure(r.root)==deployment
    data=d.record._json(dict(purpose='local compatibility before registration',started_ms=start,ended_ms=end,platform=deployment.binding(),**result))
    d.record._store(out,data)
    print(client, 'synthetic', (end-start)/1000,d.sha(data),[row['counts'] for row in result['controls']])
PY
```

| 客户端 | 客机实测秒数 | 原始汇总文件 SHA-256 |
|---|---:|---|
| [Pi 1.12.0](evidence/local-preflight-pi.json) | 105.883 | 89b0cf67e094b23e7ba7ea79d529a0a31816ac2aa8dcf19badbb4b7d96aa0313 |
| [Codex 0.180.0](evidence/local-preflight-codex.json) | 227.270 | ae0272ff51f900c0dc7fc9dee80a3ce39aac2c04c0d344835a37d3890cd53e69 |

从仓库根目录只读复核，不会再启动客机。二进制摘要与本轮锁定的原始包解出值相同。

```sh
(
 unset MU_DEEPSEEK_API_KEY
 cd benchmarks
 python3 -BS - <<'PY'
from r67_r71 import desktop as d, native_image
from pathlib import Path
import hashlib, json
root = d.ROOT_EVIDENCE/'evidence'
prev = 0
deployment = json.loads((root/'local-build-7bf7865.json').read_bytes())['local']
for name in ('pi', 'codex'):
    raw = (root/f'local-preflight-{name}.json').read_bytes()
    data = json.loads(raw)
    assert data['synthetic'] is True and data['cleaned'] is True and data['platform'] == deployment
    assert prev < data['started_ms'] < data['ended_ms']
    prev = data['ended_ms']
    items = data['controls']
    assert [x['scenario'] for x in items] == ['repair','deny','budget']
    assert [x['counts'] for x in items] == [[4,3,0],[2,0,1],[1,1,0]]
    assert [x['blocked'] for x in items] == [False, False, True]
    assert [x['initial_sha256'] == x['final_sha256'] for x in items] == [False, True, True]
    assert (items[0]['before'], items[0]['after']) == (9,0)
    version = items[0]['release']
    assert all(x['release'] == version for x in items)
    assert version['entry'] == name and version['release'] == native_image.RELEASE[name]
    print(name, version['release'], version['binary_sha256'], hashlib.sha256(raw).hexdigest())
PY
)
```

### 入选条件与来源复核

在 9cb7eeb 上，从原始归档、来源元数据、清单、用户副本、判题包和已关闭回执交叉核对首三批。78 个仓库分属 78 个独立组。元数据汇总摘要 c1bdcfbfe59f641ab6052ca168e84f45a421181c795cfc1d0ade5c156605998b。已合格的 8 个 L2 均有复现依据，8 个 L3 均涉及多个生产文件，2 个 L4 的每份三文件链均有两处语法关联。这项检查无法单独证明动态调用路径。形态核对不代替校准或正式成绩。

```sh
helper="$HOME/.mu-r67-private/curation/verify-first-three.py"
shasum -a 256 "$helper"
(cd benchmarks && env -i PATH=/opt/homebrew/bin:/usr/bin:/bin HOME="$HOME" LC_ALL=C python3 -IBS -X utf8 "$helper")
```

本机复核脚本 SHA-256 为 bbcf1398ac29f5ccee0c26c28c25be0165c0187e63d506cdc55e3b027426d3a7。以下编号为私人准备目录编号。每个新草案均须另行审核和冻结才能入队。不得把未进入正式预筛的项目算作模型失败。

| 编号与公开来源 | 方法 SHA-256 | 顺序 SHA-256 | 当前证据 |
|---|---|---|---|
| 7 [Scale-SWE-Verified](https://huggingface.co/datasets/PrimeIntellect/Scale-SWE-Verified/tree/2c29b67e0ea4d7819f60d8a10d7475a7ad89ccd6) | 38c915a47b42772c4f341c2e556559bf408b6cd2aea734298b4124b900bf840c | ebf637073e159fe424be081d233b29e2af02af6c14c5cba2fab755633f0be33c | 原始汇总 26d393949a2d74b39cd79891750251f38aaf82824e65f81e748427dec5f24ffe |
| 8 [SWE-rebench-V2-PRs](https://huggingface.co/datasets/nebius/SWE-rebench-V2-PRs/tree/fbf0ecf50f268d5344149e2f0097db6bede83737) | 814b530c86ee02ea16fed2aafaf3ceeecf68b9c91e36c7031460d2f95a82a908 | 646a15de356e33227cb8c10ee4e95d9371550d73a927ba8f7b2f6e968e894ab9 | 区间回执 f90e4e7fdcaa3c45aed074bb0d877bd73a70942ec8d8d07fb875869a9e40c8e3 |
| 9 首批准入范围的额外未入队输入 | 740816fcafb5662c3d2c9a953ecf07f47e6cf2a6ff1fde716dc28fd07072b303 | ddf39b44b6c7bd8f40d001795ef27a8fc0b03cf95f231a2e995a803467759b04 | 归档汇总 9a69230010a8a36f579ace476f9b19927044a830b789ccb0bfceb3b22a267c38 |
| 10 [MEnvData-SWE](https://huggingface.co/datasets/ernie-research/MEnvData-SWE/tree/edfaa7bf15ada849c3bd63f55a5e3ab9e85359c2) | 2471ab5da5e04fa81f0a78c9cca5a1c52f2a2f4a6612cd0d8e3e1dd923ea4d50 | 0770dd87cce23d8fff74ec3c65ba44a76e512c519749ba6735b7f05f43911a40 | 回执 64cdd743e521a3c779beb4bdd9d01d821ab01f6c809613120f5a6ae9c6e0dffa |
| 11 [SWE-rebench 完整索引](https://huggingface.co/datasets/nebius/SWE-rebench/tree/89cdfbab4ab1bd8f5a658bb212d1b63624f4f881/data) | b3028e14bfa5d3a3381d65c006aee2369017826cb0db3fec8ec1206df259b144 | 26dabe3fe17948c77cf8435cb9b6101f9f5630627fc431ec6d8ab85d83907149 | 元数据汇总 db9a5a46e1fe0d4d52faaee54cb20cd7d06b3a4301105f92cb9f57c864f8fcc0 |

- 7 只处理开发者原始测试，不取合成脚本。17,202 条记录中，284 条的原 PR 和测试补丁路径有重合。另冻方法 4b7c1c0170dd16ae06a18a267ca6d644a71def46ccc2404cf274785344b7ba61，在 279 条中能逐字节拆分并原序重建，26 项进入源码审核，无合格包。回执 e394d6be5de19c0b548c85f0bceb3369bae8bfaa77c276609c6e1eb5b1757f34。按原 SHA-256 重新取得 8 份缺依赖的公开归档并留存，7 项另有链路、补丁或测试问题，1 项需要原生依赖。只读依赖核对摘要 b6e34537e77fd6c0217e06144580fccadd5ffd03aa909908b934eb5a986ad406。
- 8 取 261 个区间共 246,740,432 字节，没有获取完整分片或题库镜像。按许可、pytest 和变更文件数找到 13,171 条，公开 PR 原始缺陷陈述等条件剩 143 条，按预排的区间顺序检查其中 41 条，0 个入列。余下 102 条缺测。离线重放原区间与摘要，结果 99ab3e6f721ed3f203101e41d9c151d7f69ebde32252b8e2e6228b58346377ab。只证明所取区间。
- 9 原三批的后备预审曾把首批允许的 12 项目标与 180 项旧测收窄到 6 与 90。新来源只对没有入队、没有执行过的输入恢复首批范围，仍保留完整测试及各组字节限制，附带文档须验证与执行无关才保留原貌。代码、测试、三份生产文件、隔离和校准条件不变。1,006 个审核位置中 19 个进入源码检查。7 份超过压缩传输限制，5 份触发隐私检查，余下涉及测试节点、网络、文件类型、文档或调用链。均未入队。
- 10 核对完整 JSONL。477 条 Python 记录中 23 条进入 L4 初选，1 条通过题面预审。无法静态核实完整测试身份，拒绝。只保留该归档的传输摘要与结果，可离线重放到初选并核对回执，不能从摘要重做最后的源码检查。
- 11 前一索引仅含 6,542 条。完整两片 21,336 条与原索引有重合，不相加。排除既有记录和仓库后，414 个位置中仅 1 个通过全部静态元数据筛选。初次本地驱动重复初始化，其后私有目录限额沿用了旧值，均在取归档前中止。核对无获取意图后修正。第一次 HTTPS 获取未收到正文，curl 返回 16。没有题包或判题结论。复核时修正审核程序在绑定方法摘要前复制旧值的问题。用既有记录复算，不再执行该次获取。原汇总 54744336012d4383f6c6e6af56db0a83acfe63fd9da68bb4b3da180c660a8fb9。
- 11 另冻公开传输核查 b020537ea8cc18f56c6cf35067ef15e885f24ab44b99e323e34ff98dfc9737ff。原 HTTPS 请求没有正文，仅用相同公开提交、相同 TLS 校验和容量，显式指定 HTTP/1.1 一次，取得 180,650 字节。完整预审拒绝，未确认三文件调用链，回执 a7d1525af9326219f2e023bd131cdb26d3278356c6622d4e2501d44d556a7b2b。没有补试、重新发出模型请求或重复执行项目。

私有原件的重放入口如下。8 的重放器禁止网络及外部进程。9 的首次并行复核因独占锁拒绝，未强行解锁，由持锁准备者完成离线重放。11 的两种传输分别保留。上述五个目录没有产生新增队列，正式试次仍为 0/60，未建立计费账本。

```sh
(
  set -eu
  p=$(command -v python3)
  cd "$HOME/.mu-r67-private/curation"
  offline() {
    (cd "$1" && shift && env -i HOME="$PWD" TMPDIR="$PWD" HTTPS_PROXY="$HTTPS_PROXY" "$p" -IBS -X utf8 "$@")
  }
  shasum -a 256 reserve7-staging/separated/{report.json,dependency-review/report.json}
  offline reserve8-staging replay8.py
  offline reserve9-staging run9.py audit
  offline reserve10-staging evaluate10.py replay
  offline reserve11-staging audit11.py audit
  offline reserve11-staging public-http1/recover.py replay
)
```

## Linux 终验的逐项基准

在 57b33ce 后核对 [R66 原回执](evidence/R66.json)。起始本地 4532ae7 对 305f806 的差异未改 CMake 或 CTest 注册。归档的临时分支 c00d709 上 `r67-baseline.sh` 与仓库的 `linux_baseline.sh` 字节一致。首次按现行产品目录清单导出时，该旧版本不含可选的 environment 目录，Git 在启动客机前拒绝。改为从该提交导出完整源码并排除文档与无关配置。使用[复现命令](../../r67-r71-verifier.md#独立核对-linux-基准)在一次断网客机中完成四次配置及 `ctest --show-only=json-v1`，耗时 89.90 秒，已确认清理。独立清单 SHA-256 为 `38eb1294da1a8eb18a4d19cfbe6c4ba5d77d86a48a3a9ce92852a9ba04685266`。Release 125、ASan/UBSan 86、Store 关闭 41、独立 env 3 与原日志数量一致。这些名称是重建结果，不能恢复原日志未收录的逐条状态，也不计入终验实跑。

先用合成终验回执把 env 的基准及通过列表同步删到只剩 env，旧检查器未拒绝。固定独立清单后，缩减列表及替换清单均被拒绝。执行 `(cd benchmarks && python3 -BS -m unittest r67_r71.test_verify r67_r71.test_record -q)`，38 项通过。本次未改变生产代码、预筛记录、授权或计费状态。

## 登记前的隔离输入核对

70d2d8e 的干净暂存树通过 420 项离线及 10 项传输测试，公开总检仍返回 1，首个缺口是登记。排查后续阶段时，在未使用任何题目的条件下复现两处输入错配。

- 原生合成场景设 8192，正式串口路径设 65536，两个配置摘要不能相互作证。原 9cb7eeb 保留为历史兼容性结果。采用正式上限后，仍要求每次操作 120000 毫秒、预算负控仅一个模型请求。分别从原生控制与串口合成任务交叉核对程序、配置、适配器、执行器、Pi 的 Node 及退出清理。执行 `(cd benchmarks && python3 -BS -m unittest r67_r71.test_native r67_r71.test_local_native -q)`，旧版各场景观察到 8192，修正后 26 项通过。此处只做协议和身份预检，须在 F 冻结后另验 R71。
- 切换工作树源码后，现有执行器提交标识不会随产品改变，工作树源码却会进入基线客机。旧 B 二进制搭配另一份源码清单被启动检查拒绝。准备按已冻结的完整提交读取产品原始字节，保持受信执行和判题输入不变。先验证读入路径，覆盖交替取 B、C、B，新增和删除文件、模式变化、未提交文件、链接、错误对象与过期受信输入。首次用旧支持文件时发现工作树变化未拦截，补入二次核对后通过。用 7bf7865 重建 268 个输入，逐一等于先前 B 的清单。真实 C 仍须等 D 后提出。

## 后备来源 7、8、9 的独立复核

以下均早于正式登记。不改变三份既有队列，实际新增合格 L4 为零。三个来源均有先前的审核记录和外部获取限制，不能用后续复核覆盖首次失败。

| 来源 | 原件及过程 | 可复算结论 |
|---|---|---|
| 7 | 唯一仅剩原生依赖问题的输入只核了 Linux 包目录，读取 150,837 字节，未安装。两份展开内容分别为 50,232,618 和 121,609,548 字节，加上 pytest 共 173,356,980 字节 | 单个必需动态库已有 106,825,154 字节，大于单份依赖树 67,108,864 字节上限。依据摘要 bffb49b1f77f7ea798f132fc753425532929160d16fd2ab31d489b985dc13268 |
| 8 | 先前 102 条未审元数据经筛得到 26 条，涉及 25 个独立 PR。新计划 0ee808652fc858cd681fc21d2b4288b0e4b0e22539239f1b404411c3a1a2e52f。18 个通过测试补丁审核。生产补丁末个区间 HTTP/2 出错，保留中断，已完成的 14 个区间当时只保留摘要。恢复方法 ff829f50c2f7479f8dbc5eaea2f0b96163065071d0cbef7943a2a1817aeb2fcf 严格核对原 14 个摘要并补齐第 15 个，按组保存。增量共 62 个请求含中断，保守计 422,365,077 字节 | 3 项通过生产补丁及完整测试节点审核，摘要 75f55e7d6a9116c7102201d82cc25b78f6a29f149808555681c4c2b60235e631。三份公开归档均中止于 TLS 握手，无正文。另冻方法 fd34a7378bba0efb050bda5625aa5b9381d33b2d0adbc4f6935040b919454369，使用默认协议协商分别核对一次。各有一份归档过大、文件类型不符、无可证三模块链。回执链头 92673d504b69344f2d8a72ac47405cc54d91e6a6be0a7c34ffe576b087057ef4。未保存拒收归档正文，离线重放到回执为止 |
| 9 | 仅核查前次超过 8 MiB 的 7 个静态传输。冻结方法 91564959930bb5f6c6c769e3efd68c714a10e6ba89163bf6930eda3e7a9d964b、顺序 60607633a4b2744fd40df7c7bd0242a31be2c9a7901742e90d2e767fafc2ba09。前两份原前缀一致，达到 16 MiB，第 3 份 TLS 握手失败后停止，未重发。原回执 babe1c286d7942a9b9a1a105c27aee505f37bfc66dfceae9b68b9c7551ae997b | 仅余下第 4 至 7 份使用方法 74fdd2a7699583c026a8cc2b33303771c926f0f7b4d618375bb838d3d0a13af3 与顺序 b355b05fae37a6d3a4662b33653f0d23fe0ec498bcf4b37be781df98b0ae542c。原前缀均一致，另两份达到 16 MiB，两份完整归档分别含跳过测试或不允许的隐私内容。第 3 份仍缺证，不能计为技术失败。新回执 f1bf11fc6b2c9f27bc0b3c2476249d064b1e4eae73a148bf7342bcb86a9ed147 |

复核脚本只在有原件的本机使用。实测 8 的脚本要求从初始目录调用，9 的后两份拒绝带代理变量的环境。首次调用分别触发工作目录与环境断言，即时退出。按下列入口复算，四份结果摘要与上表一致。

```sh
(
  set -eu
  unset MU_DEEPSEEK_API_KEY
  p=$(command -v python3)
  cd "$HOME/.mu-r67-private/curation"
  shasum -a 256 reserve7-staging/separated/dependency-review/native-review/bounds/report.json
  (
    cd reserve8-staging
    env -i HOME="$PWD" TMPDIR="$PWD" HTTPS_PROXY="$HTTPS_PROXY" "$p" -IBS -X utf8 ../reserve8-extra-staging/replay8r.py
    env -i HOME="$PWD" TMPDIR="$PWD" HTTPS_PROXY="$HTTPS_PROXY" "$p" -IBS -X utf8 ../reserve8-extra-staging/archives8.py status
  )
  (
    cd reserve9-staging
    env -i HOME="$PWD" TMPDIR="$PWD" "$p" -IBS -X utf8 stopped9.py audit
    env -i HOME="$PWD" TMPDIR="$PWD" "$p" -IBS -X utf8 suffix9.py audit
  )
)
```

## 逐位置的来源与正式派发入口

8efeeab 后接入[按冻结位置选择输入](../../r67-local.md#按冻结位置选择输入)。旧代码只接受 D/B，且合成回归观察到程序被替换时，`client_input` 已调用一次。现在从已核验的计划选择唯一下一位置和端点，加载只读提交中的 μ 文件或复算原生包身份，核对缓存、适配器及执行器。实际装配再比对一次。错配不许解封或启动。D 后只有已冻结的本地 V 和 T 可进入相应路径，已登记的 B 必须再核。保留逐项审批、协议验证、题目校准和判题机独立回收要求。

在仓库根执行 `(cd benchmarks && python3 -BS -m unittest r67_r71.test_desktop r67_r71.test_dispatch r67_r71.test_local_products r67_r71.test_local_build r67_r71.test_trial_runner.CommittedImage r67_r71.test_trial_runner.Grading r67_r71.test_product_snapshot -q)`，48 项通过。合成计划覆盖 B、C、C、B 的交替次序，T 三端的协议、错位拒绝、配置漂移、阶段不符和独立输入。未选择真实 C 或 F。此前控制不证明新增的程序与提交绑定。核对没有登记或阶段冻结后，将原 7bf7865 控制回执原样归档，摘要未变。新执行器须重新执行 `python3 -IBS benchmarks/r67_r71/desktop.py --local build-control` 并核对成功，才可登记。已冻结的客机平台、校准程序和判题材料不变。

## 对齐 Pi 和 Codex 的实际启动

两次都是登记前的兼容性验证。采用与生产相同的 65536 输出上限与 120000 毫秒动作时限。模型回复均为合成内容。控制和串口实测使用不同的合成缺陷，后一条路径的修改与导出均依赖实际检查结果，另启客机重建并判题。两端均在断网客机确认修复 9 → 0、拒绝后执行 0 次、预算负控只接受 1 次请求。各自串口控制有 4 次决策，3 次工具审批和单独导出，重建后目标与保留测试各 1 项通过。退出和清理均已确认。

| 客户端 | 合成控制 | 串口及独立判题 | 版本摘要 |
|---|---|---|---|
| Pi 1.12.0 | [88.597 秒](evidence/local-aligned-pi.json) | [129.875 秒](evidence/local-pair-pi.json) | 6513b8d4f0bff256fee6e8a527f17f5bd723c6cc0291dd760c02143ba23191b8 |
| Codex 0.180.0 | [171.194 秒](evidence/local-aligned-codex.json) | [153.689 秒](evidence/local-pair-codex.json) | 4a7f143163c898e1147cc4a41b24a959bea60133c6af347e2f385e7ba94875c4 |

先后在独占锁下调用 `native_runner.run` 和 `trial_demo.exercise`，仅使用已确认的 `synthetic.blob`。控制代码为 8efeeab。随后在 5461966 用 `local_platform.client_manifest` 重读实际缓存和适配器，核对包、二进制、Pi 的 Node、配置与执行器。独立复算得到上表两个版本摘要。下面只需公开材料，不调用服务或启动客机。在该提交或原生试验输入未变化的版本运行。不能用这些回执替代 F 冻结后的 R71 控制。

```sh
(
  set -eu
  unset MU_DEEPSEEK_API_KEY
  cd benchmarks
  python3 -BS - <<'PY'
from pathlib import Path
from r67_r71 import desktop as d, native_runner, trial_runner as runner
base = d.ROOT_EVIDENCE / 'evidence'
for client in ('pi', 'codex'):
    blob = (base/f'local-aligned-{client}.json').read_bytes()
    control = d.parse(blob)
    pair = d.parse((base/f'local-pair-{client}.json').read_bytes())
    assert pair['control_sha256'] == d.sha(blob)
    assert pair['platform'] == control['platform']
    assert control['started_ms'] < control['ended_ms'] == pair['started_ms'] < pair['ended_ms']
    assert pair['synthetic'] == d.screening_runner.SYNTHETIC
    source = d.object_digest(runner.inventory(runner.sources(False, client)))
    assert pair['manifest_sha256'] == source
    version = native_runner.verify_trial(client, control, pair['trial'],
                                         manifest_sha256=source, trial_cleaned=pair['cleaned'])
    print(client, version['release'], d.object_digest(version))
PY
)
```

5461966 的干净暂存树按[联合命令](#独立重放-a91e153)运行 439 项，全过，链接时仍提示重复静态库。Mac 合成传输另有 10 项通过。公开总检报告 WAITING，仍缺登记与全部正式位置，退出 1。无费用、无模型请求、无远端改动。

## 5461966 上的 μ 装配复测

已完成 `python3 -IBS benchmarks/r67_r71/desktop.py --local build-control`。从 Git 提交 54619667c2d1ab3f6590ee1e1fdb659eddc7ce00 取得输入，复用 7bf7865 上已核验的两份只读 Linux 程序。合成控制在断网客机中以五次决策完成修复和复测，审批后导出，另一个客机重建并核验目标和旧测，均确认回收。共 108.35 秒。本次没有重新编译或下载。新旧两份控制的配置、来源清单、两份程序、校准、判题和平台摘要逐一相同，变更仅限执行器测量的提交及摘要。当前[构建回执](evidence/local-build.json) SHA-256 为 a242d66666b998ac336e539c8c6a112f96fd798a2912d5e4620d245c6ad9488f。

按[只读复算](#独立预筛回执)再次核验 64 份回执，结果与原汇总逐项一致。桌面状态无正式账本、无试次、无待归档校准、无在途客机或未决效果。预检通过不等于 B 已冻结。独立运行总检及 `python3 -IBS benchmarks/r67_r71/positions.py docs/acceptance/r67-r71` 均返回 1，机器摘要与重算相同，尚缺 106 项，第一项是计划登记及授权绑定。各阶段仍为 0/20、0/16、0/24。没有动用本轮 ¥100。

## 原始缺陷与完整测试的补充审核

[Berth core](https://huggingface.co/datasets/JayPatel2574/berth/tree/a5cc5b1a5c564ab8bbd3f8c37e5554efc7e805a9) 仅核原始 issue 元数据，未取项目归档。301 条中 10 条满足三份生产文件初筛，5 条超过数量预筛值，2 条涉及删测或不稳定记录，其余 3 条缺合规的 pytest 节点。按顺序审核，0 条可入列。对数量超限的 5 条单独核对，3 条仍超过列表字节限制，1 条有删测或不稳定记录，另 1 条缺完整问题描述。5 条同时有节点格式问题。原始排除结论未变。

| 审核 | 方法 SHA-256 | 排除记录 SHA-256 | 汇总 SHA-256 |
|---|---|---|---|
| 13，顺序 c39d6625b56456c03dff93550ec8cb29d9611766a755676297e30b5ef290e599 | cc23134b37eaa886378bd6d0c000fb4f4535140c4e18f7e967d97cd6d95255db | 9fae36b6faae99da0fceed86f2aa329d6f9f140f3ec8cf13f2e376812502bb45 | d660e1c43b1ea407c9cc151f27f44ce5b2775d43ced3cd528ff33c4923e4ae9f |
| 13，独立复算超限组 | b69d778df841903be5940bc5955e66ec0053423f75065e2ba1fb75f7ca56c36c | b19eac6c29c7be3d71a5de6f09b39cb300ddc2ba19e786ee982afac332387786 | 67f1b9109a028d010a0d4919ce770f0044ee5774b2fd0d3dbf376d939e46e9dc |

[SWE-Next 的字段说明](https://huggingface.co/datasets/TIGER-Lab/SWE-Next/blob/main/README.md)列明问题描述由差异和执行证据生成，未提供可独立核实的原始问题陈述。本轮未取该来源的题目。两份 Berth 统计已在本机复算。

```sh
(
  set -eu
  cd "$HOME/.mu-r67-private/curation/reserve13-staging"
  env -i HOME="$PWD" TMPDIR="$PWD" /opt/homebrew/bin/python3 -IBS diagnose13.py
  env -i HOME="$PWD" TMPDIR="$PWD" /opt/homebrew/bin/python3 -IBS sensitivity13.py verify
)
```

### 更大测试集的六份新输入

来源 12 仅核对此前未入队、未取过归档的记录。原始 SWE-rebench 与完整索引去重后的新增部分各 1 份，额外来源 4 份。保留三份实改生产文件及其调用链证据、完整测试节点表、每份列表规范 JSON 32768 字节、旧测原 JSON 小于 30000 字节和既有时限。考察 2 份超过 12 项目标测试和 4 份超过 180 项旧测的输入，无删测。方法 37f681f449614d1d6f6bf0175d6471f8e499aa394966cd6a0ffdd4983f84d2f6，聚合 6ba4ac3904c05e45c0b02cb8bf9c676271775bec7d9f9cd7c128654c3213aa78，顺序 98424982608ab9ca18be576db8756d34080e3e7d246fdaa9ac4280d2329da882。复核时直接把方法行与汇总行一起读为单个 JSON，解析失败。改为分别核对独立方法文件、汇总文件和下列回执重放。没有据此重发网络请求。

六份静态归档各取一次，共计 9,016,097 字节。首项后读回时发现旧读取器复制了上次的全局方法摘要。保留首项，修正绑定顺序，仅继续后五项。初始代码 b016f408c6e95e77258ac8834c6b83cc30787d75da6c9366a56ee6519af97a22、规则 20aa10b8dd2a5e829a9422e85217f676748513e8a692b0a842f276ddf8c668d2。修复代码 92110fb175ed028ae50dc5318c14476da456ffb9114a9157f6a4183a76893b1f、规则 248fdcf5dfe3aeedd0d1db4031e1196f175628469d758c2be6700d05f83e1cb3。两份缺可证的三模块调用链，其余分别为未知测试节点、非常规文件、归档超限和静态源码核验未决。最后一项已收到完整归档，不能据此判定上游项目失败。0 份进入队列。汇总 d354a132d0f1166fedadad7fdef1a1fdfff9fe91755ad18fbe3900a949cb1a7b，链头 eab38c2d81d07d8d50560403e0cd3035cd4734fa6104915a159e9b9a86e57915。独立复算一致。拒收归档不保留正文，重放仅核对元数据、传输记录与静态审核回执。

```sh
(
  set -eu
  cd "$HOME/.mu-r67-private/curation/reserve12-staging"
  p=$(command -v python3)
  env -i HOME="$PWD" TMPDIR="$PWD" "$p" -IBS -X utf8 survey12.py status
  env -i HOME="$PWD" TMPDIR="$PWD" "$p" -IBS -X utf8 resume12.py status
)
```

### 继续位置

当前已核来源中没有尚可派发的 L4 输入。技术预筛合格 30/36，其中 L4 只有 2/8。前 64 次预筛均有闭合回执。没有正式计划、账户访问、费用预留、在途客机或未决执行。原始判题条件未改。候选审核的缺测不计为正式失败。仍需补足 6 份独立长链输入，未缩减 36 题与 60 个位置。

已提出一项只适用于全新输入的备选筛法，需用户确认后才能采用。要求真实调用链跨至少三份生产文件，参考解实改其中至少两份。保持所有已有归类、判题、完整测试和费用上限，另列新增口径。未获确认时仍按原来的三份实改筛选。先运行页首两条只读命令，在独立准备目录预排新来源与顺序，核验历史和前序排除指纹，冻结新增队列的两个摘要并记入 `screening_runner.QUEUES` 后，才执行 `python3 -IBS benchmarks/r67_r71/desktop.py --local batch --limit 6`。不能直接重复前面三个队列，不能以临时题代替保留题。

## 在 a9ee65f 之后复核候选与盲测入口

本次只补验收入口，未改产品或原有队列。在临时目录构造 60 位置的纯合成数据。旧检查器接受只换源码摘要、复用 B 程序的 C，也接受三端重复使用同一份空对象日志。单独篡改 D01/B 启动摘要及将 μ 的 R71 日志改为 `{}` 后，两项拒绝测试均先报 `ValueError not raised`。已修复，真实结果仍缺测。

- 本地 R70 在归档前检查控制构建、两份程序、冻结配置、实际 Git 差异和判题输入。V 必须使用同一候选。正式 μ 路径用校准、启动与 R68 题面共同核对生产程序及传输版身份。在临时 Git 仓库用合成改动验证过数据流和原生端清单不漂移，构建及执行用替身。D 未完成前没有真实 C。登记步骤见[本地入口](../../r67-local.md#冻结后执行控制)。
- R71 逐端要求两轮新的独立控制，重算反馈、拒绝、预算和版本，核对协议观察、时窗、撤销、独立工作区和清理。三端同一输入的重复夹具被拦截，随后分配独立随机种子。已闭合双轮可以在之后重读，缺少闭合的启动意图拦截重试。已知的登记前回执不能复用。公开重放仍需搭配原始回执和私有账本复核。
- [μ 登记前单轮](evidence/local-mu-round.json) 在本机独占锁下，以 `local_platform.measure` 和 `desktop.baseline` 核对 5461966 的两份程序及受信环境。读取固定合成包后调用 `mu_control.run(deployment, raw, version, current=runner._consent)`。三次独立的生产任务和一次独立判题客机用时 244.182 秒。修复 5 次请求，先观察失败再改，末改后通过，独立重建目标和旧测各 1/1。拒绝场景 2 次请求，零执行。预算为 1 时仅派发 1 次，命令失败已确认，进程返回 1，零修改、零交付。回执未单列内部错误码，不能独立断言特定枚举值。收到退出并复核平台无残留。文件 SHA-256 为 7c63f16e8cfac11942f18eca14003a198c34f522abc4bc6975bb2afe648b5e59。
- 从暂存树 `b83ee56e67d62d0cb67cb6fbf641e57e31baef15` 的干净源码运行 464 项离线测试，75.192 秒通过。链接器警告 libmu_posix_output.a 重复，未导致失败。独立运行模型传输测试 10 项通过。复用此前的 Pi 1.12.0 与 Codex 0.180.0 兼容性材料，核对实际包、执行器与配置，重放三端共 19 个不同的启动、输入、补丁、日志或轨迹指纹。未启动正式控制。

以下命令只重放公开材料。正式双轮只能在 F 和三端版本冻结后进行。

```sh
(
  set -eu
  unset MU_DEEPSEEK_API_KEY
  cd benchmarks
  python3 -BS -m unittest $(find r67_r71 -name 'test_*.py' ! -name test_model_wire.py | sed -e 's|/|.|g' -e 's|\.py$||' | sort) r68.test_trace clients.test_attempt_capture goal.test_native_feedback goal.test_transport goal.test_meter goal.test_attempt -q
  python3 -IBS r67_r71/test_model_wire.py ../build-r67/wire-Release/mu-study -q
  python3 -IBS - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
from r67_r71 import desktop as d, phase_controls as cp
root = d.ROOT_EVIDENCE / 'evidence'
load = lambda name: d.parse((root / name).read_bytes())
mu = load('local-mu-round.json')
assert d.sha(Path(cp.mu_control.__file__).read_bytes()) == mu['code_sha256']
assert mu['cleaned'] and mu['local'] == load('local-build.json')['local']
seen = set()
cp._round({k: mu[k] for k in ('started_ms', 'ended_ms', 'receipt')},
          mu['version'], mu['version']['source_sha256'], seen, 0)
for client in ('pi', 'codex'):
    raw = (root / f'local-aligned-{client}.json').read_bytes()
    saved, pair = d.parse(raw), load(f'local-pair-{client}.json')
    assert d.sha(raw) == pair['control_sha256']
    manifest = pair['manifest_sha256']
    version = cp.native_runner.verify_trial(client, saved, pair['trial'],
        manifest_sha256=manifest, trial_cleaned=pair['cleaned'])
    data = {k: saved[k] for k in ('synthetic', 'log_sha256', 'cleaned', 'controls', 'image_sha256', 'runtime_sha256')}
    cp._round(dict(started_ms=saved['started_ms'], ended_ms=saved['ended_ms'], receipt=data),
              version, manifest, seen, 0)
assert len(seen) == 19
print('pre-registration only', len(seen))
PY
)
```

### 补充核查剩余 L4 来源

只读核查此前区间缓存中 12 个完整行组、12,000 条元数据。先按历史和已审仓库指纹排除，再以实际生产补丁复核，额外 14 条均未通过。其他 104 个行组缺少完整列，按现有元数据找出的 4 条至少三文件的剩余记录均与已审仓库重合。没有下载新正文，不能声称已核查这些行组的全部源码。方法 f759d1562de2dd81e52179d5df12a4b91e78e2eb9932c87516dfb474b7e4451c，汇总 664782cd65266f21f1f1087a5be5e8f310f669cea69fe66c8b803797b6527486。首次复算缺少旧模块导入时要求的代理环境变量，随后按原准备环境复算摘要相同。脚本的离线钩子禁止联网。

```sh
(
  set -eu
  cd "$HOME/.mu-r67-private/curation/reserve14-staging"
  p=$(command -v python3)
  env -i HOME="$PWD" TMPDIR="$PWD" HTTPS_PROXY="$HTTPS_PROXY" "$p" -IBS -X utf8 scan14.py status
)
```

状态仍为 WAITING。64 份回执复算与归档一致，30/36，L4 缺 6 份。原口径和 60 个正式位置保持不变。没有打开真实试题、启动远端作业或访问模型账户。待核销、预留和支出均为 0，授权上限剩余 ¥100。总检退出 1，106 个顺序缺项，首项为计划登记和授权绑定。下一步按[继续位置](#继续位置)复核新增来源，不能从候选构建或盲测入口跳过 D。

## af22ed4 后的严格长链复核

目标第 4 节和[选题规范](../../r67-r71-cases.md#私有清单)要求 L4 能证明长链难度，T 的 L4 要求多文件交付。三份生产文件都要被参考解改动，是本轮准备器对长链的操作定义，最早见私有 `choose.py` 的 `ctype`，文件摘要 06d6f61fd6d715228f40652de843de3b55607148bfb361c5fdb463aef3df4a52。新增审核仍要求三实改、连续调用和完整测试。未改目标、已排位题、旧回执或授权。

### 15 原始缺陷与开发者测试

从 [SWE-Interact 固定版](https://huggingface.co/datasets/sweinteract/sweinteract/tree/2005fb10bbe93880766d2211cc146692ea551eb8) 取两份 Python 数据，从 [Arctic SWE Data 固定版](https://huggingface.co/datasets/Snowflake/arctic-swe-data/tree/a4762de8fb5e349c095cfcf7190ef4eed6e42f30/data/curated) 取一份 rebench。三份共 19,030,547 字节，均核对 LFS 全文摘要。只考察关联 issue 原文或未改写的上游题面，不采用模型强化测试。[SWE-Next 的数据说明](https://huggingface.co/datasets/TIGER-Lab/SWE-Next/blob/9af83fbfb3db47baa5ec0b15268c1b68acdec963/README.md)标注题面由差异和执行材料生成，未下载题库。

| 子集 | 原始条目 | 按旧队列、来源仓库与主题过滤后 | 静态初审线索 | 新增候选 |
|---|---:|---:|---:|---:|
| SWE-Interact 开发集 | 70 | 60 | 0 | 0 |
| SWE-Interact 在线集的静态材料 | 30 | 18 | 0 | 0 |
| Arctic 既有测试子集 | 1,705 | 1,156 | 2 | 0 |

在私有目录初次写顺序表时，离线写入检查未正确区分新文件和已打开的描述符。两份空占位和一次未生成脚本正文的命令均未用于筛选。改用独占创建后，权限收紧操作又被离线检查阻止。该文件原权限 0600，单独改为 0400，再从已下载的原始列重算相同顺序，确认后才筛选。没有重取数据。以下均为 SHA-256。

- 来源规则 15c72c9919c21a04a4b5eec0a28d8748c1dee4bc509ba77b79d9d8a76f8babeb，排除集 1c13949b96689166e67e14f8e0ac4418014ff12bc19844987e3e323acb6fb5c3，位置顺序 559d69a59909649ace0d08ffbfdde34b612f00586d461d71e326bc1b590c233c。
- 初审方法 93f2d5a309b8345cfbeeccf9216963b879ce06d30a6ffddda0c9ba66c5212c79，汇总 9aecf013517fd338836216541e7431366c20b155153129e5504dcc8efbc5b2e8。交叉复核 33bdec30e22313be6e3e7673cfc48f67cbcf370166aadd1f1e35daee819a54a5，其中一项与来源 5 的 ID、基线、补丁和题面均重复。
- 仅另一项进入源码审核。方法 aec679db249246a511e893024258a8d9edacf44b1818438dded536236bc1376a，匿名 HTTPS 取固定基线一次，1,253,376 字节。审核回执 0a207cd252d0d283548d8ba213d310ef03d1b50a2122813b59373275a8e22baf。附带文档未通过独立无关性检查，另从相同静态归档核对，三份生产文件也未能证明连续调用。未执行项目，未入队。

### 16 公开合并记录

四次匿名 GitHub 搜索返回 365 项，冻结后分两段审查 120 和 42 个不同仓库的差异。后段包含首批未读的 23 个和旧公开搜索未读的 19 个，均未重取。共 166 个不同请求，保守传输 6,809,378 字节。首个拒绝原因分别为生产文件数 104、隐私 44、超量 7、混合格式 2、无测试 2、路径 2、差异结构 1。0 项通过，无仓库归档或客机启动。复算使用最小元数据投影和请求回执，未保留被拒差异原文。

| 阶段 | 方法 SHA-256 | 顺序 SHA-256 | 汇总 SHA-256 |
|---|---|---|---|
| 初批 | 4e319395f39db591dfd0fd76be2eaa61d0044b5b213aa2df48cd92d64dc96b4a | 228758e8c80904e930b0894929f4a4be9ae84cf3982bfaa3b3640ddfa2579f1f | 16454b7a34db77dfa5cf76d5cf4e7c8a7089400a8d4b22e5a9142319185e4c53 |
| 后续 | dd5ed2723b7d293e06461633d4b2c1c7408ba7b8b795c4fc4d008d2630ffbbbd | 4029fb13dd97f028a2aac8e6f3e27383b49bf7d5cea3bd763cb246a043a62a37 | 418c03f0df016726f699c0264e18a52e75ca6f06f54d9295f049ebb2ecbfcd44 |

15、16 合并为 163 份新仓库排除指纹，文件摘要 c89268a90f07c32ecb16cb19406551159da48eecda7517994dfaf4653039cd39。以下只在有本轮私有准备材料的机器上重放。15 的导入依赖既有代理环境变量，状态模式只访问缓存。

```sh
(
  set -eu
  cd "$HOME/.mu-r67-private/curation/reserve15-staging"
  p=$(command -v python3)
  for script in collect15.py index15d.py screen15.py audit15.py source15.py diagnose15.py combined15.py
  do
    env -i HOME="$PWD" TMPDIR="$PWD" HTTPS_PROXY="$HTTPS_PROXY" "$p" -IBS -X utf8 "$script" status
  done
  cd ../reserve16-staging
  for script in screen16.py suffix/run16b.py
  do
    env -i HOME="$PWD" TMPDIR="$PWD" /opt/homebrew/bin/python3 -IBS -X utf8 "$script" verify
  done
)
```

### 17 开发者原有测试的完整性

[PrimeIntellect SWE-Lego-Real-Data 固定版](https://huggingface.co/datasets/PrimeIntellect/SWE-Lego-Real-Data/tree/3212fb9cb76ff13526a96aff4294597c54e11ca5)有 4,432 行。只取所需列的字节区间，核对版本、区间与本地摘要。没有核对整包 LFS 正文，不将局部校验表述为整包认证。

首批 74 次中有两段在传输握手时失败，均未收到正文。首轮仅覆盖 4,022 行，摘要 c3a9b4991ede4862b9ef716c6151ccdb9de9f21d927dc8ae47ef55346805014a。保留两次失败，更换读取方式后，仅补齐两段和依赖它们的新区间。合计 81 次，79 份完整区间回执，实收 17,371,587 字节。所需区间缺测 0。

仓库排除后余 2,706 行，许可和原始身份核对后 2,180 行，缺陷题面核对后 454 行，测试基线与依赖检查后 90 行。仅 1 行通过三份生产文件条件，缺完整的开发者旧测试清单。未缩小回归范围。无新增候选，无源码归档和项目执行。最终汇总 SHA-256 为 4ff7e678c5db2a8c099e3ec3272b63a6a288afa5f90773ff447122ed65c85b05。

以下复算在本机禁止联网和写入。脚本 SHA-256 为 2ab4ae6c3ae4a37ea9264126eaac386bba14f7fd462b24e885dc5126993aa60d。两次重放均退出 0，结果摘要为 f342333bf5c112850c4f9da0e0eb7d61975b77703713a30b6f2c57cca0e5955d。

```sh
(
  cd "$HOME/.mu-r67-private/curation/reserve17-staging" &&
  python3 -IBS offline17.py
)
```

### 18 上游索引抽查

[SWE-rebench-V2 原始索引](https://huggingface.co/datasets/nebius/SWE-rebench-V2/tree/d7608f017a29ab256400ad4b73d5248d97204966)有 251 个行组、32,079 行。为了检查来源 5 和 15 之外还有哪些原始题号，用原私有种子、版本和行组序号的摘要排序，预定前 24 组。只在本地核对抽中部分。余下 227 组没有覆盖，不能断言上游题库已穷尽。

| 检查 | 结果 |
|---|---|
| 题号、语言、许可 | 3,072 行中 Python 707 行，许可符合 518 行 |
| 历史排除 | 来源 5 和 15 有 5,039 个互异题号。排重后余 170 行，再核仓库后余 127 行 |
| 题目与生产改动 | 77 行题材或长度不符，34 行生产文件不足，4 行主题不适用，2 行超出差异范围，余 10 行 |
| 测试及原始题面 | 2 行测试数量过多，2 行缺测试，3 行不符合原题面等检查，1 行主题不适用，余 2 行 |
| 原规则复核 | 两行分别被文件格式和主题规则排除。新增候选 0 |

保留两处初筛修正。原比较将 27 个仅有大小写区别的仓库名判为不匹配。按规范仓库名在原缓存复算后，进入测试核对的行数从 6 变为 10。参数化测试的初步名称检查应与来源 3 和 9 一致，仅比较参数前的名称，实际判定仍使用原始完整列表。重放十行后才取两项基线字段。第一次读取本地列解析器源码时动态函数不支持反查，改为使用已核摘要的本地源文本后再冻结。全部 62 个 HTTPS 区间均核对版本、范围、长度和摘要，共 26,554,677 字节。未验证整包正文，未下载项目归档或运行项目。

| 本地材料 | SHA-256 |
|---|---|
| 来源与区间上限 | `7d4ded0ad52adf714553b4b799fb214e80a3c28ef149b01cfb1766af8217c0c6` |
| 预排抽样 | `a12c581ae8b18685724733a78b9ea682946dff243b8be1f676762da0fb4f8927` |
| 题号排重 | `014bac871462444152c00b4f91002b1ece52d89eb5c0104ea70cb55733f9a894` |
| 规范仓库名复算 | `02510b959a2e66e7d7467289229de9f30ec17bd5c7609b905bad261e8ff6a2c7` |
| 复核完整测试 | `19654a6246d34211020d5804a923e3e9fe7e7699b3e225806aa89e063051b101` |
| 区间集合 | `442cd5697136e624e60a9187d3dff53578c0918d041983d07b3b79ba4a7f4348` |
| 最终判定 | `3fff616a12a6707497a135bfeaba23b3f93f2173623b6c11e95711f941b73ff3` |
| 离线复算脚本 | `5acb107f72903d484f42a8eb1e740a016611ddf595ba9c6ef145a7e8e09d4044` |

只在保有本轮材料的机器上复算。脚本禁止写入、网络和子进程。以下两项均退出 0。

```sh
(
  set -eu
  cd "$HOME/.mu-r67-private/curation/reserve18-staging"
  p=$(command -v python3)
  for mode in ranges gates
  do
    env -i HOME="$PWD" TMPDIR="$PWD" HTTPS_PROXY="$HTTPS_PROXY" "$p" -IBS -X utf8 offline18.py "$mode"
  done
)
```

### 本次复核结论

来源 15 至 18 的静态审查未增加可入队题目。没有启动新的客机、托管作业、协议检查或付费试次。已重放[预筛回执](evidence/local-screening.json)，64 份与归档一致，30/36，L4 为 2/8。页首状态检查返回 WAITING。总检及位置表均退出 1，106 项按顺序待补，第一项为计划登记与授权绑定。公开摘要与重算结果一致。没有在途批次、待核销或预留，已支出 ¥0，授权剩余 ¥100。候选构建回执一致不代表 B 已登记。未选择 C 或 F，三端差距与产品是否达标均未知。

恢复时按[继续位置](#继续位置)执行。仍需六份新的、可独立复现的 L4。可以提供新的公开来源，或在只面向未入队新题的补充口径获得确认后另做预排。既有结果不重分，不重跑失败预筛，不提前开放 D、V、T。
