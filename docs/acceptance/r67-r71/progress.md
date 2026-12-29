# R67–R71 进度

本轮尚未验收。仓库 `main` 起点 `4532ae79594d0e2ee8e0f1997cfcdef35b436264`，本地比 `origin/main`（`305f806`）多三项历史提交。起点没有已跟踪修改。四个 .DS_Store 和五份未跟踪研究或提案文档保留在原处。仅纳入上一轮为本任务准备的目标与启动文档。没有读取或重开 R41、R65 的私有记录。

| 项目 | 状态 | 版本和证据 | 缺口与下一步 |
|---|---|---|---|
| R67 | DOING | [macOS 回归](evidence/mac-baseline.log) | 部署真实检查、回收、交接和导出，在专用 Linux 客机复验 R66 与本轮控制 |
| R68 | PASS（离线） | aa4ac55，[回执](evidence/R68.json) | [按说明复算](../../r68-trace.md)，正式试次仍逐项检查 |
| R69 | WAITING | 0/20 | 待 R67、R68 通过后冻结 B，校准 D |
| R70 | WAITING | 0/16 | 待 D 证据选择唯一变化因素，冻结 C 后开放 V |
| R71 | WAITING | 0/24 | 待 V 判定、冻结 F 与三端条件后开放 T |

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
