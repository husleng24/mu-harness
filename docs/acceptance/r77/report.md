# R77 工作区连续性与编辑冲突

2026-12-30 · **离线冲突恢复通过，真实配对未完成。** 纯文件基线没有留下可交付的修改。隔离 Git 组未启动，后续编辑冲突修正仅做了离线验证。两项改动都没有真实交付增益结论。

## 真实任务在哪里停下

任务来自 [pypa/packaging #1650](https://github.com/pypa/packaging/pull/1650)。这是该仓库的新问题，R76 已使用过同一仓库。实测使用当时冻结的实验环境，早于本次 Store 修正。

| 作业 | 用时 | 已核对的结果 |
| --- | ---: | --- |
| [无模型预检 C1](https://github.com/husleng24/mu-harness/actions/runs/52756701011) | 88 秒 | 同一 Git 查询在纯文件副本退出 128，在隔离 Git 副本退出 0。能分别观察用户改动、任务改动和新增文件。 |
| [无模型预检 C2](https://github.com/husleng24/mu-harness/actions/runs/52757134011) | 86 秒 | 复核只读挂载与清理。两组初始模型请求逐字节相同，均为 7,352 字节。初态通过既有 5,363 项检查，问题仍可复现。参考版通过扩展后的 5,369 项检查。 |
| [纯文件基线 D1](https://github.com/husleng24/mu-harness/actions/runs/52757542148) | 作业 124 秒，试次 64.880 秒 | 16 个动作提议，11 次显式审批，0 次确认修改。用户文件保留，最终净差为空，独立重建仍能复现问题。 |
| 隔离 Git D2 | 未启动 | D1 有未决效果，按停止条件结束。未补跑。 |

模型在第 2 轮读到相关源码，第 4 轮读到解析器和分词器，第 8 轮才首次申请编辑。自首次相关源码到申请编辑相隔 57.083 秒。动作 23 的 `apply_edits` 返回错误并明确未应用。动作 24 的 `write_file` 获准后只留下 `uncommitted`，无法确认是否执行。没有首次有效修改或末改复测。缺少动作 23 的原始错误码和 Store 阻断请求号，无法将这次中断归因于匹配冲突或 Git 缺失。

DeepSeek Flash high 共 8 次请求，均已结算。输入 120,576 tokens，输出 5,747 tokens。按试验时峰值单价估算 **¥0.08993632**，未与账户账单核对。非模型费用 ¥0。已按 SHA 清理 6 个临时引用。原始报文和实验账本未随代码发布。

## 哪些行为已能复现

**检查工作区。** [Git 视图](../../../app/runtime/check_git.py)只在受信执行方主动接入时生效。它将获准的原始快照写为唯一提交，把含用户改动的任务初态写入索引。当前文件来自每次检查的获准副本。`git diff --cached` 展示用户原有改动，`git diff` 展示其后的已跟踪文件变化，`git status --short` 还可看到新增文件。执行方负责只读挂载、版本复核、隔离和清理。普通 `mu run` 不会自动创建 Git 仓库，命令进程与临时文件不跨检查延续。

**编辑失败后继续。** 在 [原版 956c8b5](https://github.com/husleng24/mu-harness/commit/956c8b5fb11c718fc951c9b392138a7da226963c) 上，Store 会将未发生替换的匹配冲突留作未决效果，拦截下一次已获准的写入。现在普通单任务由原生适配器确认替换尚未发生、清理无误，再由 Store 核对尝试、观察和发布。满足[持久记录契约](../../memory.md#91-执行顺序)才记为 `conflict`。原错误保留，后续写入逐项重新批准。权限错误、清理失败、缺少凭据或错配仍不能解除阻断。

[冲突控制](../../../benchmarks/delivery/r77/test_conflict.py)在同批与跨轮、开启与关闭检查通道两种条件下，分别让相同的首次编辑得到无匹配或多处匹配。原版 8 种组合全部阻断。新版离线决策器按实际错误选择不同修正，8 种均保留用户行，回读末次修改并通过独立检查。两种权限错误仍阻断。[Git 控制](../../../benchmarks/delivery/r77/test_git.py)和[工作区控制](../../../benchmarks/delivery/r77/test_workspace.py)另行核对快照、无仓库、输入边界及不完整反馈。

## 本地复现

仅从拟合并的文件构建，Release 与启用 ASan、UBSan 和泄漏检查的 Debug 各通过 125/125，关闭 Store 的 Debug 通过 65/65。Git 视图通过 6 项测试。两个启用 Store 的构建分别通过 3 项工作区测试和 2 项冲突测试，后者覆盖 8 种恢复和 2 种权限错误。

在可信的非特权 Linux 副本中使用 Python 3.12、GNU ld 和 `/usr/bin/git`。临时目录各级父目录需可读、可进入。以下命令只使用合成文件和拦截 HTTP 的 `mu_offline`，无需模型密钥或外部仓库。

```sh
(
set -eu
test "$(id -u)" != 0
export ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
d=benchmarks/delivery/r77
python3.12 -IBS "$d/test_git.py"
for cfg in release debug
do
    mode=Release
    san=OFF
    if test "$cfg" = debug
    then
        mode=Debug
        san=ON
    fi
    b=build/$cfg
    cmake -S . -B "$b" -DCMAKE_BUILD_TYPE="$mode" -DMU_ENABLE_SANITIZERS="$san" \
        -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_ANTHROPIC=ON \
        -DMU_BUILD_GEMINI=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON \
        -DMU_BUILD_DOUBAO=ON -DMU_BUILD_TUI=ON -DMU_BUILD_STORE=ON
    cmake --build "$b" -j8
    cmake --build "$b" --target mu_offline decision_peer -j6
    ctest --test-dir "$b" --output-on-failure -j3
    MU_DEEPSEEK_API_KEY=synthetic-key python3.12 -IBS "$d/test_workspace.py" "$b/mu_offline"
    MU_DEEPSEEK_API_KEY=synthetic-key python3.12 -IBS "$d/test_conflict.py" "$b/mu_offline"
done
cmake -S . -B build/nostore -DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON \
    -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=OFF
cmake --build build/nostore -j6
ctest --test-dir build/nostore --output-on-failure -j3
)
```

要核对旧行为，在另一份 `956c8b5` 副本启用 DeepSeek 和 Store 并构建 `mu_offline`，将上面的冲突脚本参数换为该二进制的绝对路径。预期 8 个恢复用例失败，诊断中请求 2 为 `published_error`，同批阻断请求 3，跨轮阻断请求 4。

下一次实测优先记录脱敏的编辑错误类型、Host 停止阶段和 Store 阻断请求号，检验模型在确认发生真实冲突后能否自主修正、复测并交付。R77 已结束，不重发旧试次。
