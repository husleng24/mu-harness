# R67–R71 进度

本轮尚未验收。仓库 `main` 起点 `4532ae79594d0e2ee8e0f1997cfcdef35b436264`，本地比 `origin/main`（`305f806`）多三项历史提交。起点没有已跟踪修改。四个 .DS_Store 和五份未跟踪研究或提案文档保留在原处。仅纳入上一轮为本任务准备的目标与启动文档。没有读取或重开 R41、R65 的私有记录。

| 项目 | 状态 | 版本和证据 | 缺口与下一步 |
|---|---|---|---|
| R67 | DOING | [起点在 macOS 的离线回归](evidence/mac-baseline.log) | 部署真实检查、回收、交接和导出，在专用 Linux 客机复验 R66 与本轮控制 |
| R68 | DOING | 起点见上 | 实现旁路采集、关联与单条离线复算 |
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
