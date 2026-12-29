# R66 · 失败检查能否继续指导修复

**本地工程通过。实机增益未测。** 基于 [R65 的产品提交](https://github.com/husleng24/mu-harness/commit/11d0195c07b6a34022dcf13111126ba446a873c9)。在 Linux 非特权副本中验证。新增模型调用、远端作业、费用均为零。没有使用历史授权、重发旧请求或更改历史效果。

## 起点和选择

R65 的任务 C 在检查 72 后只有 73 的审批，没有完整的后续动作回执。不能由此断定 73 是否执行。独立合成复现使用原版 `decision_peer`、Store 和 Decision 记忆。前缀重建后，同批第三条命令退出 0 时，第四条写入一个标记。只把退出改成 1，第三条观察保持失败，第四条虽获批却未落地。短用例也复现，失败为请求 2，受阻为请求 3。直接放宽所有非零退出会错误释放普通命令可能已经产生的效果。

选择[专用检查通道](../../check-supervisor.md)。默认路径保持保守。复用现有授权、动作、日志、Store 和交接。没有增加模型或传输重试、独立任务循环、内核状态或凭证恢复。受信监督方独立保有审批和输入版本，核实实际隔离、正常退出、输出和清理。μ 在收到对应确认后仍要匹配当前主流提议、尝试及同一错误观察的发布。仅在事务成功时记作 `checked`。

## 逐项结论

[端到端控制](../../../benchmarks/decision/test_checked.py)以实际命令退出状态和 stderr 驱动离线决策。两份文件都含用户行，初始均待改，断言只改变一个输入。每次检查使用全新临时副本，命令固定为受信内建操作。没有运行任意项目代码。

| 路径 | 实际行为 |
| --- | --- |
| 旧版、新版普通 Bash | 相同脚本即使输出 `{"checked":true}`，退出 7 仍保留未决。后续动作被阻断，净差为空。 |
| 输入 A | 观察 `repair=A`，同批第二条检查执行。读取并只改 A，保留用户行。末改后复测通过，另一份原始副本先失败，应用净差后通过。 |
| 输入 B | 观察 `repair=B`，同样的策略只改 B。用户行、A 及其余输入保留，末改后复测与独立重建通过。 |
| 取消写权限或拒绝编辑 | 保留检查失败和后续观察，没有文件变化。 |
| 发送前中断 | 离线 Chat 在首批后中断。新进程按已发布失败选择 B，重新批准编辑和复测。原两条检查无重放。再次交接仅明确授权本地执行时，普通失败仍阻断。 |
| 完整 HTTP 500 | 使用生产 CLI 目标文件重新链接本地 curl 测试钩子。A、B 均在失败检查后注入一次，明确交接后仅相应文件改一次，再测通过。没有访问模型。 |
| 关联及边界 | 旧关联值、短包、假清理、65537 字节、断开、超时、缺版本、执行前后版本失配、审批不符和清理故障均未结清，没有本机兜底。 |

[env 测试](../../../tests/env/test_env.c)还验证 65536 字节边界、日志末尾、连接类型、取消时已排队的回执、禁用后不再发送。[Store 测试](../../../tests/test_store.c)覆盖不匹配工具、跨 owner、迟到、发布前中断、写盘失败、相同请求号跨 Run 和旧有一次性仓库路径。普通成功仍按现有规则持久化。错误保持 `error` 和 `reviewed=0`。

[测试输出摘录](tests.txt)中全提供方 Release 125/125，ASan、UBSan 和泄漏检查 Debug 86/86，DeepSeek 无 Store 41/41，单独 env 3/3。加入生产 HTTP 500 探针后重测 Release、Debug 和仅 Codex 的 `decision_checked` 均通过。仅 Codex 的构建不含 Chat 中断子例。

自构建清单新增 `env/execution/check.c`。另取清单的 43 个当前文件（337854 字节），只用这些输入以 `MU_BUILD_HOST=OFF`、`MU_BUILD_ENV=ON` 重新构建，env、repository_guard、mukernel 共 3/3 通过。没有执行特权客机夹具。

## 本地复现

在可信、非特权 Linux 副本操作，使用 GNU ld、Unix Makefiles 和 Python 3.12。离线传输脚本在空环境中显式传入 `TMPDIR`，运行前需导出私有临时目录。路径各级目录须可读、可进入且不含符号链接。以下从仓库根目录启动，在子 shell 退出时清理空目录。

```sh
(
set -eu
TMPDIR=$(mktemp -d /tmp/mu-verify.XXXXXXXX)
export TMPDIR
trap 'rmdir "$TMPDIR"' EXIT
cmake -S . -B build/release -G 'Unix Makefiles' -DCMAKE_BUILD_TYPE=Release \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON \
  -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON \
  -DMU_BUILD_GLM=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_TUI=ON
cmake --build build/release -j16
ctest --test-dir build/release -R '^(env|decision_checked|decision_continuity|store)$' --no-tests=error --output-on-failure
python3 -IBS benchmarks/decision/test_checked.py build/release/decision_peer --chat -v
bash docs/acceptance/r66/production.sh
(cd benchmarks && python3 -BS -m unittest goal.test_transport goal.test_meter goal.test_attempt)
ctest --test-dir build/release -j2 --no-tests=error --output-on-failure
cmake -S . -B build/debug -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_CODEX=ON \
  -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON -DMU_ENABLE_SANITIZERS=ON
cmake --build build/debug -j16
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir build/debug -j2 --no-tests=error --output-on-failure
)
```

## 目前进度和历史边界

- **R65 研究部分完成。** `mu run` 已能[报告中断位置、未决效果和交接条件](../../cli.md#模型中断后核对进度)。两次真实首试没有可确认的交付。N 达到输出长度限制，C 缺少末批检查的完整回执，尚未触发计划中的中断。不能据此判断真实接续成功率。
- **R66 工程离线通过。** 隔离失败回执和再次审批已接入可交接的普通 Store。操作系统隔离由受信执行方提供。当前没有经过实测部署的通用执行器。R66 新增模型调用 0 次，费用 ¥0。
- **公开提交复核。** 从 Git 导出仅含已提交文件的源码副本，生产 CLI 的两个合成 HTTP 500 接续用例均通过。传输、计量及请求尝试测试 80/80 通过。以上步骤无需本地历史账本。
- **历史材料保持封存。** 本地按 R65 当时的 64 个摘要复核。离线控制通过，完整复算返回 `R65 PARTIAL`。R65 共 30 笔历史请求，估算 ¥0.77044640，共享上界 ¥7.99407568。C 旧效果仍未决。公开仓库提供产品代码、合成控制和结果摘要，历史账本与私有判据留在原验收环境。

## 采纳边界

保留为显式选择。通道传递受信执行方的确认，不能建立操作系统隔离，也不能发现一个主动撒谎的监督方。当前只验证可信夹具和受控中断，没有自然故障样本、托管执行方或真实模型首试数据。下一步先在新授权的隔离执行环境中无模型核验快照、进程回收、版本漂移与故障断开，再冻结新题实测。保持 R65 封存。
