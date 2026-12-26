# R34–R41 执行进度

工作树 `mu-environment`，分支 `refactor/environment-first`。起点 d499d13，首次核对时工作树干净，无本轮历史。A 固定在 0735d53e7afc9754ead90e02f3c68e640028962c。目标见[验收约定](../../r34-r41-goal.md)，命令与限制见[报告](report.md)。

| 项目 | 状态 | 最后验证的产品 | 证据 | 尚缺 | 下一步 |
|---|---|---|---|---|---|
| R34 | DOING | 0735d53 | [双平台与观察对照](results.jsonl)、[题单](trials.md) | 镜像、判题、模型接线和 3 次首试 | 核验 D 的实际镜像与工作区 |
| R35 | DOING | 75e5cb3 | [监督进程](evidence/supervisor.json) | 全链取消和崩溃后的物理回收 | 在 956b9a2 上重跑 Linux 双入口 |
| R36 | DOING | 0735d53 | [独立构建](guest.md) | 冻结副本与复验的输入对应 | 比对两端 562 项摘要和 CTest |
| R37 | DOING | 0e44bf9 记录 | [组件](repository.md) | 双端混合补丁、拒绝、源漂移 | 在同基线重建并逐字节比较 |
| R38 | DOING | ef56f45 | [受限入口](../../restricted.md) | 集成版双入口故障与正常流程 | 用 956b9a2 生成新镜像 |
| R39 | DOING | 7416681 对照 | [离线定位](diagnosis.md) | B 和 D 自主记录 | 在 B 冻结后核对 A/B 首次偏差 |
| R40 | TODO | — | [预登记](manifest.json) | 真实归因、单一候选、D/V 首试 | 根据 R39 选择一个因素 |
| R41 | DOING | — | [登记顺序](manifest.json) | F、三端预检、T、终验 | 核对两款对照客户端的离线工具回传 |

本轮已获[限定授权](approval.json)，总上限 ¥30，已用 ¥0，余额 ¥30，派发 0，预留 0，无待核销请求或交付。首次核对时当前进程、登录 shell 和 launchd 均未提供指定环境变量。尚未建立正式账本，完成预检前不得派发。R33 已结算，不沿用。未推送，未创建远端工作流。未提交的并行改动归属为检查器、独立验证、客户端控制和本验收记录。最近失败为取消测试驱动混用字节与字符串，已改为字节比较，须重新运行。6 个保留题按摘要封存，无真实试次。

恢复时先运行 `git status --short --branch`、`git worktree list`、`git rev-parse HEAD`，核对本地提交及受保护账本。下一条离线检查为 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`，缺测时应返回 1。无样本时不得根据旧统计开启试次。
