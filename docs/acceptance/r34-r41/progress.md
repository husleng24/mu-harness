# R34–R41 执行进度

工作树 `mu-environment`，分支 `refactor/environment-first`。起点 d499d13，首次核对时工作树干净，无本轮历史。A 固定在 0735d53e7afc9754ead90e02f3c68e640028962c。目标见[验收约定](../../r34-r41-goal.md)，命令与限制见[报告](report.md)。

| 项目 | 状态 | 最后验证的产品 | 证据 | 尚缺 | 下一步 |
|---|---|---|---|---|---|
| R34 | DOING | 0735d53 | [双平台与观察对照](results.jsonl)、[题单](trials.md) | D3 判题、正式执行条件和 3 次首试 | 保持原判据，在稳定的专用环境复核三题 |
| R35 | PASS | 586636e | [24 次 Linux 入口](evidence/b-entries.json)、[监督故障](evidence/b-guest-suites.json) | 无 | F 复测 |
| R36 | PASS | 586636e | [构建控制](evidence/b-r36.json)、[独立复验及原判据失败](independent.md) | 无 | F 保持输入对应 |
| R37 | PASS | 586636e | [交付控制](evidence/b-r37.json)、[组件](repository.md) | 无 | F 复测 |
| R38 | PASS | 586636e | [跨平台核对](evidence/b-r38.json)、[双端清单](evidence/b-matrix.json) | 无 | F 复测 |
| R39 | DOING | 7416681 对照 | [离线定位](diagnosis.md) | D 的 A/B 自主记录 | 在 D 完成后定位首个偏差 |
| R40 | TODO | — | [预登记](manifest.json) | 真实归因、单一候选、D/V 首试 | 根据 R39 选择一个因素 |
| R41 | DOING | 586636e 离线 | [客户端](clients.md) | F、正式三端预检、T、终验 | 核实正式同条件权限映射 |

本轮已获[限定授权](approval.json)，总上限 ¥30，已用 ¥0，余额 ¥30，派发 0，预留 0，无待核销请求或交付。首次核对时当前进程、登录 shell 和 launchd 均未提供指定环境变量。尚未建立正式账本，完成预检前不得派发。R33 已结算，不沿用。未推送，未创建远端工作流。当前工作为 amd64 判题控制。586636e 已在两个平台合计通过 38 个真实入口场景。D1 已获 0/1 及原有 1404/1404。D2 首次准备因本地可用空间不足 20,480 MiB 停止。空间满足后 D2/D3 均已准备只读盘。[D2](evidence/a-d2.json) 两组均保留 132/132，新增分别为 0/91、91/91。提交重建的本地 Git 夹具和证据拒绝用例已通过，未运行真实客户端提交。客户端预检原先在独占运行时也无法启动，内核日志确认初始镜像展开写入失败。用 gzip 封装同一输入，内存不变，8/8 真实客户端离线控制通过。按清单重建 A 与正式 B，连同 Pi 和 Codex 再次 8/8 通过，未派发模型。取消和崩溃均已重测。6 个保留题按摘要封存，无真实试次。[9 套镜像](evidence/registry.json)在首次容量预检返回 1 后恢复准入，64 个压缩层全部完成下载及二次离线核验。D3 首次空操作在 MongoDB 启动阶段返回 1，保留原始摘要。第二次判题仍返回 1。独立服务对照复现日志轮换失败，改为每台客机单独的空日志目录后服务通过。[原判题](evidence/a-d3-rejected.json)两组均为 0，旧测试 94/168 与 161/168，记录为未通过。[附加诊断](evidence/d3-diagnostic.json)同一空操作分别为 167 和 155 项通过，最后一次有 13 项超时。禁止使用这些附加结果替换原记录。总检查返回 1，工程证据已登记，正式模型及 F 仍缺。

恢复时先运行 `git status --short --branch`、`git worktree list`、`git rev-parse HEAD`，核对本地提交及受保护账本。下一条离线检查为 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`，缺测时应返回 1。无样本时不得根据旧统计开启试次。
