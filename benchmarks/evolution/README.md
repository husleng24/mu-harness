# E0：Actions 上的 Flash 配对验收

已完成：[结果与脱敏证据](results.md)。基线和候选均 6/6 完整交付，合计 69 请求、峰值费率估算 ¥0.2887；没有能力或成本提升结论。以下为采样前固定的设计及预检中断记录。

## 事前固定的目标

E0 增加配置可见性和离线修复基线，不改变默认预算、Memory、提示词或权限。预期是描述准确、旧执行不回退；不预设模型解题率改善。本实验不能把继承的未提交修改算作 E0 效果。

- 基线：`c252e855f1b7648db8aff4ad51c50af2f52d6ce0`。从 `2d948c1` 加入评审时继承的必要运行源码、测试和被引用的 Python 测试模块，不包括凭证、个人配置、tmux 日志和未跟踪的历史实验载荷。
- 候选：`795df19f02f6d78992f9a070e836bf1ecf7c23a4`，只叠加 E0 的 12 个代码／测试文件。两侧编入同一份 `bridge.c`。
- 运行入口：实际 `mu_run_command`、Task、Host、Chat 适配器和逐动作终端审批。仅以实验传输代替凭证加载和直接 HTTP；父进程将原生请求原样送往 DeepSeek，原生响应完整交还适配器，不重写工具、提示词或推理档位，不剥离私有历史以换取容量。不是原版 `mu` 主函数与直接联网 HTTP 的全路径测试，也不是特殊自动授权 worker。

## 已获授权的范围与预算

`deepseek-flash` / `high`，每次最多 **20 请求、64 步、8192 输出 token**，默认 Decision/2，无日志。三类公开合成开发任务：取整边界修复、跨文件计费规则、长日志中的最新路由。每题两次新旧配对，共 **12 个启动位置／最多 240 次 HTTP**。同题第一次 baseline→candidate，第二次反向；每次全新容器。不以这些小题代表陌生真实仓库或长任务能力，不与其他 Agent 排名。

总模型预算按冻结的峰值费率估算 **¥10**（缓存输入／未缓存输入／输出为每百万 ¥0.04／2／8，不是账单）。每次发送前按请求 UTF-8 字节、协议额外预留及最大输出预留最坏估算，已预留金额先落盘；取得合法 usage 后换为实际估算。缺失计费信息、HTTP／传输异常、请求不合约或执行异常停止整批，保留预留费用。触及预算保留未启动位置，不自动重试或补跑。付费阶段时间预算 40 分钟，单次容器 360 秒，HTTP 超时 90 秒；工作流最多 60 分钟，Actions 额度另计。

## 隔离与证据

API key 只存在 runner 父进程，立即从继承环境移除，不写文件或下传。每次使用断网、只读根文件系统、非 root、cap-drop、no-new-privileges、512 MiB、2 CPU、64 PID 的 Docker 容器，无宿主挂载或 Docker socket；工作区和临时目录使用有界 tmpfs。实际 inspect 核验配置后才发请求。模型修改的 Python 代码只在这种容器内运行。授权器只逐次批准固定检查命令及题面列出的目标文件，不批准任意 shell 或修改检查器。

独立 oracle 在另一个全新受限容器运行，不进入 Agent 镜像。固定参考解只用于无密钥阳性控制。最终正确、scope 保持、CLI 正常结束、真实失败检查在修改之前、最后一次修改之后检查通过且无拒绝，全部满足才计 `delivered`。正确文件但缺少复测不计交付，模型完成声明不作判据。

只有计数、错误类别、检查与修改请求号、文件／请求摘要、配置、用量、预留费用和独立结果进入工件。私有 reasoning 只在当前适配器与提供方之间瞬时转发，不保存、不输出。不保存完整响应、请求、终端输出、工具参数或最终回答。无密钥控制中的 reasoning 字段是明确的合成填充，用于验证超过 PTY canonical 行长后的透明传输。

## 两阶段启动

1. `bench/agent-evolution-flash-01` 仅构建及离线验收，永不注入 key。两侧定向 CTest；每题阴性／参考解阳性；六次实际修复；新旧全部请求逐一相同；两侧各有日志阻断与虚假完成对照。
2. 只有上述预检成功后，创建一次性 `bench/agent-evolution-flash-spend-02` 指向已验证提交。付费步骤同时要求该分支刚创建、run_attempt=1。普通推送及 Actions rerun 都不能再次付费。

首次无密钥 run [51001692393](https://github.com/husleng24/mu-harness/actions/runs/51001692393) 全部通过。原 `spend-01` 的 run [51002228327](https://github.com/husleng24/mu-harness/actions/runs/51002228327) 在重复的离线 CTest 阶段遇到 `tui_login` 失败，付费步骤被跳过；没有 `study.json`，没有 HTTP 或模型费用，12 个付费位置均未启动。

定位发现是测试只等 HTTP 行出现便读取整页断言，PTY 读可能停在重绘的一半。强制将读分成 64 字节后，旧版和候选都能复现；继续读取，两侧的 token 说明和计数都存在。`pty-wait.patch` 给两侧应用相同的测试等待修正：等齐原断言所需字段，不删除断言、不改超时或产品源码。此修正后重新无密钥预检，`spend-02` 仅承接尚未启动的原 12 个付费位置，不增加预算或重跑已开始的模型试次。两侧运行源码版本仍固定为上面的提交。

本机复现无密钥测试：

```sh
python3 -B -m unittest discover -s benchmarks/evolution -p 'test_*.py'
# BASE and CANDIDATE must be disposable checkouts of the exact revisions above.
bash benchmarks/evolution/build.sh "$BASE" "$CANDIDATE" /tmp/e0
python3 -I benchmarks/evolution/suite.py preflight /tmp/e0/results/preflight.json
```

`build.sh` 会在两个一次性 checkout 的 CMake 文件附加相同的测试目标，不应用于开发工作区。Docker 构建期间可联网安装运行依赖，所有 Agent／oracle 容器断网；镜像内容摘要随结果记录。

## 采用判据

先看无密钥契约与完整请求等价是否成立；不成立则不启动付费阶段。真实结果保留全部 12 个位置，分别报告实际开始、协议完成、最终文件正确、完整交付、费用和停止位置。任一候选新增失败要逐项检查，不能直接归因于 E0 或用重跑覆盖。小样本中分数相同只提供无回退线索，不是统计等价证明；分数提高也不能仅凭一次随机配对宣称能力提升。SQLite 阻断是预先保留的限制，本轮不解除。
