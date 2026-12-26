# Decision 记忆实验

## 编码工具对照

在 Linux 仓库根目录使用下列命令。需要 Bash、Git、Python 3 和[构建依赖](../../docs/build.md)。`decision_peer` 运行生产 CLI 和 Host，使用本地脚本响应 Chat 请求，不需要模型、网络或密钥。

```sh
build=$(mktemp -d)
cmake -S . -B "$build" -DCMAKE_BUILD_TYPE=Release \
    -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
cmake --build "$build" --target decision_peer --parallel 4
ctest --test-dir "$build" --output-on-failure --no-tests=error \
    -R '^decision_(coding_tools|process_prefix|foreground_history(_sqlite)?|job_history(_sqlite)?|command_scope)$'
python3 -B benchmarks/decision/coding_trials.py "$build/decision_peer" >"$build/pairs.jsonl"
python3 -B benchmarks/decision/coding_trials.py "$build/decision_peer" --drift >"$build/drift.jsonl"
wc -l "$build/pairs.jsonl" "$build/drift.jsonl"
```

`pairs.jsonl` 有 30 条，按项目、方向和策略记录每次交付。`drift.jsonl` 有 20 条，在首次编辑提案产生后改动用户备注或第二个目标。它包含预期无法完成的对照，直接核对 `revision`、`success` 和 `intact`，不能把脚本退出码当成交付率。可用 `--arms grouped batch` 只运行指定策略。工作区按试次重新创建，结果仅含项目、方向、策略、计数和判题布尔值。`read_first` 只承认在首个修改提案之前，通过实际工具反馈完整收到的原始目标报告。只读空页、部分原文，或在同一决策里先读后改都不能通过。

这两个入口只测当前实现。第 126 节冻结版的对照、分母和限制见[编码工具分工与实测](../../docs/coding-tools.md)。评测模型是否能自己找出入口、选对工具并完成交付，另按下面的自主任务执行。

### 执行证据离线回归

在仓库根目录按上面的配置构建 `decision_peer`。Linux 和 macOS 均可直接运行以下脚本。macOS 不默认注册这组 CTest；使用真实临时路径，避免把系统的 `/tmp` 符号链接当作工作区。要复测 ASan/UBSan，另建 Debug 目录并加 `-DMU_ENABLE_SANITIZERS=ON`。

```sh
export TMPDIR="$(cd "$(mktemp -d)" && pwd -P)"
peer="$build/decision_peer"
python3 -B benchmarks/decision/test_coding_tools.py "$peer"
python3 -B benchmarks/decision/test_command_scope.py "$peer"
python3 -B benchmarks/decision/process_history.py "$peer"
for storage in '' '--store'; do
    python3 -B benchmarks/decision/test_observations.py "$peer" $storage
    python3 -B benchmarks/decision/job_history.py "$peer" $storage
    python3 -B benchmarks/decision/job_history.py "$peer" $storage --jobs
done
```

`test_previous_failure_without_replay` 对相同命令的两次失败分别记账。第一次的断言在前缀和末段之外，第二次的页被拒绝。检查最终回答来自第一次的获批查找，副作用计数仍为两次。`test_log_without_eof` 让本地数据报暂持管道写端，验证退出 0、未收齐和可读取已捕获部分能够同时成立。

### 受限执行和交付离线回归

沿用上面的 Codex、DeepSeek、Store 测试构建。无需账号、外网或模型费用。`candidate_cli` 通过本机 PTY 运行生产 CLI 和离线 Chat 决策器。macOS 需要 `/usr/bin/sandbox-exec`、系统 Bash、awk 和 cat；联网对照只在临时 `127.0.0.1` 端口收发固定字节。Linux 不提供该后端，脚本只验证选项和推理前拒绝，不把它计为隔离通过。

```sh
cmake --build "$build" --parallel 4
ctest --test-dir "$build" --no-tests=error --output-on-failure -R '^(candidate_cli|darwin_tools|run)$'
python3 -B benchmarks/decision/test_candidate.py "$build/decision_peer" -v
```

[单任务测试](test_candidate.py)覆盖脚本和原生写入边界、执行限制设置失败、已有文件保护、输入和参照变化、独立审批与交付读回。[Darwin 测试](../../tests/test_darwin_tools.c)在系统调用边界注入竞争创建、写后变化、同步失败和取消。[CLI 退出码测试](../../tests/test_run.c)区分正常完成、检查失败和取消时跳过检查。保证范围见[受限候选区与交付](../../docs/tools.md#受限候选区与交付)。

### 受限环境中的接口对照

[E5 复测入口](interfaces/README.md)只改变实验二进制注册的动作，在相同单文件权限下分别使用 `bash`、加 `read_file`、再加 `apply_edits`。先固定相同的 Bash 调用序列测声明开销，再让决策器使用可用的原生动作。判题分别检查实际交付和模型收到的修改前依据、修改后读回。离线运行与[结果复算](interfaces/report.py)均不需要凭据；不改变生产 CLI 的工具集。

### 单 Bash、文本记忆和输出容量

[第 129 节报告](evidence/129/README.md)比较就地计算、缩减工具清单、修改冲突、记忆来源和八种输出策略。它从 `70ed602` 导出临时副本，使用真实 CLI、Git 和固定决策器。110 条交付记录复用 6 个工作区，包含预期失败。运行条件、各文件分母和比对方法见[离线重放](evidence/129/reproduce.md)。

```bash
bash benchmarks/decision/evidence/129/run.sh "$PWD"
```

## 其他实验

[从一次交付反推工具设计](../../docs/tool-delivery-research.md)对照从第一步开始的陌生仓库任务、给定相同动作的重放和固定的历史读取。三种结果使用不同分母。

[依据是否仍然有效](evidence.md)交换订单、撤去当前材料或在审批时改动文件。分别检验模型的单次判断、决定前实际收到的内容、用户批准的对象和最终工作区。包含无需权重的确定性回归入口。

[自主修复验收](delivery.md)从首次模型决策开始，在交换配置的仓库里检查最终文件、有效动作和最后一次修改后的复测。脚本化的判题对照单列。

[根据项目事实选择行动](selection.md)使用另一组配对仓库，分别测自主交付和四个已知状态下的下一次决策。可以核对模型是在找说明、选目标、改文件还是复验时偏离了任务。

[长任务回归](../harbor/long-tasks.md)覆盖 200 次联动读取、删除首文件后的回查、两种存储和额度不足。在可选的本地模型实验里，先看模型是否找回原文，再看它能否交付正确答案。

要验证两件事。**哪些信息还能支持正确的下一步？模型是否真的用到了它们？** 前一项用程序、实际文件和来源校验，后一项用独立的本地模型。每一项的分母和成本口径不同。这里记录 2026-12-15 在 Linux x86_64、GCC 11.4 Release 下的实测。原有[库存回归](../memory.py)保留独立对照。

**单任务 CLI 现在默认使用 Decision，保留两组原文。** 下文固定的一组原文实验继续用作历史对照。完整请求表单列默认配置，三文件实验也列出了两组结果。

[决策正确性回归](regression.md)比较同一工具流程下的旧版、当前版和 Keep。它包括版本回退、迟到结果、撤销、长文件的实际回查及模型选择。运行 `sh benchmarks/decision/regress.sh build-dm-regression` 可在新目录内从 `02d0bbc` 构建基线，复现两种后端、完整请求和固定额度的对照。本地模型为可选的单独步骤。

[证据充分性实验](sufficiency.md)分别测试该问什么、什么时候停和证据足够后能否正确行动。包括离线 C 回归、公开 Logic-Q-MT、有限取证、完整工具轨迹和留出工作区的分数校准。实验呈现与采样仅影响基准驱动。

[仓库范围与决策实验](repository.md)在当前单任务 CLI 上比较完整历史、原有 DM 和带摘录的 DM，分开报告能看到哪行代码、选了什么动作、是否正确交付以及花费多少请求。复现固定规则和源文件扫描无需模型。

## 快速运行

从仓库根目录执行。需要可用的 C99 工具链。下面的配置同时打开 Codex 原生编码器和 SQLite，采用仓库原有的构建依赖。测试不需要账户、模型、远程连接或工作区内容。

```sh
cmake -S . -B build-decision -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_STORE=ON
cmake --build build-decision --parallel 4
ctest --test-dir build-decision --output-on-failure -R '^(memory|session|run_memory|decision_.*)$'
python3 -B benchmarks/decision/paired.py build-decision/decision_replay volatile --repeat 10 --output build-decision/views
python3 -B benchmarks/decision/paired.py build-decision/decision_replay sqlite --repeat 5 --output build-decision/views
build-decision/decision_wire > build-decision/wire.jsonl
```

- 只跑内存版可改用 `-DMU_BUILD_MEMORY=ON`，调用 `decision_replay volatile`。Linux 下检测到 Python 3.9 以上时注册配对测试。下面的额外数据和模型实验使用 Python 3.10 及各自列出的包。默认内核构建不需要 Python。
- `test_decision_tools` 真实读取、修改临时文件并调用 grep。核对批准与拒绝的两条路径、旧失败的原文回查、错配请求、旧读数、提案和重复参数。新检查必须有新的授权。另有 `test_run_memory` 验证文件移除后回查以及过期修订拒绝。
- [契约](../../docs/memory.md#12-decision-单任务决策视图)和[CLI 用法](../../docs/memory-usage.md#使用-decision)给出实际行为。以下适配器按特定任务解释数据。CLI 无法仅凭命令或文件名证明测试输入的版本。

## 修改后复测

“现在能复用哪个结果”和“最后一次修改后有没有重新检查”在回滚时有不同答案。[recheck.py](recheck.py) 把同一批观察送入三次真实 Session，只改变 [`mu_decision_query` 的时间要求](../../docs/memory.md#125-修改后的复测)。应用已知工作目录、完整参数和三个输入的精确字节。测试不执行外部命令，不把脚本中的预期答案交给判读器。

```sh
ctest --test-dir build-decision --output-on-failure -R '^(session|decision_recheck_.*)$'
python3 -B benchmarks/decision/recheck.py build-decision/decision_replay volatile --output build-decision/recheck-ram.jsonl
python3 -B benchmarks/decision/recheck.py build-decision/decision_replay sqlite --output build-decision/recheck-db.jsonl
```

每题在第 6 条检查通过，第 9 条修改输入。第 16 至 20 条是一批后续观察。分别保留两组、三组原文，让这批观察跨过摘要边界。三种查询下，最终投影须完全相同，每次会话均有 7 次主请求、10 个动作、无辅助请求。严格查询还必须逐项答对证据类别、紧凑结果和出处。两种后端共执行 288 次会话，按 **24 个场景** 计分。

| 用来回答复测问题的依据 | 三分类正确数 | 错报通过 |
| --- | ---: | ---: |
| 上次结果 `LATEST` | 13/24 | 9 |
| 同版可复用结果 `CURRENT` | 20/24 | 4 |
| 修改后的末次尝试 `AFTER_INPUT` | 24/24 | 0 |

计分时把未检查、版本冲突和未知都映射为未知。6 个通过、6 个失败都须判出。重写同版的用例显式报告了新输入边界。真实工具若确认未实际写入，不应产生该边界。拒绝、错误诊断、回读授权与磁盘重开另由 [Session 测试](../../tests/test_session.c)覆盖。实际执行命令和本地模型判读的分组结果见[优化计划第 21 节](../../docs/optimization-plan.md#21-修改后复测的证据)。

## 成对决策与引用

[paired.py](paired.py) 控制两个对象、两种意图、两种顺序、更新是否落在原始后缀、上次检查成败和最新输入是否不同，共 64 条。每对只改变目标输入条件。当前验收有时需要重测，历史追溯必须维持上次判断。另有 8 条边界用例覆盖空指纹、撤销、重新出现、回退和不同检查范围。

[replay.c](replay.c) 通过 `mu_session_run` 和普通 Host 读取结构化工具批次。Fake 模型只负责请求下一批次，决策题答案不进入 C 驱动。程序在模型边界用 `mu_projection_text` 导出公开视图。读取程序从实际输出作答，动作与绝对来源都对才命中。独立检查会对照全部提案、请求关联、观察及更正后的最新出处。

| 模式 | 动作与出处 / 64 | 当前整对正确 / 16 | 历史整对正确 / 16 | 最终视图字节均值 | 四次视图累计字节均值 |
|---|---:|---:|---:|---:|---:|
| Keep | 64 | 16 | 16 | 2686.5 | 5860.5 |
| Window | 0 | 0 | 0 | 619.5 | 3793.5 |
| Adaptive | 64 | 16 | 16 | 3333.5 | 6507.5 |
| Decision | 64 | 16 | 16 | 1015.5 | 3964 |
| Decision 限定对象 | 64 | 16 | 16 | 819.5 | 3572 |

整对正确要求一对的两条历史都作答正确。每题 4 次主调度、0 次辅助、8 或 9 次工具调用。Window 和 Adaptive 的触发值为 2，保留 1 组。Window 全部返回未知。Adaptive 的前缀均放得下，未测辅助模型。Decision 保留 1 组，超过 1 组就重建。限定对象时由任务明确给出键，提取器在构造状态前过滤，最近完整组仍按原样保留。限定对象只用于本实验的提取器。

两种存储的 320 份最终视图逐字节一致。重复运行不增加独立题数。计时含 Host、工具、公开视图编码和可选数据库的建立与关闭，排除进程启动。易失下 Keep 和 Decision 的中位数为 15.8 和 53.7 微秒，SQLite 下约 30.5 和 30.8 毫秒。均来自共享机器。这里的输入量覆盖每次规范化公开投影，包括首轮空历史，排除固定请求、工具说明及模型输出。累计减少 32.4% 不代表本地速度或提供方账单也有相同比例的变化。

## 完整请求的代价

[wire.c](wire.c) 在真实的 Codex 请求编码器和本地工具之间接入离线响应器。依次读 9 个不同文件，目标代码在首文件末尾，两个不同代码分别运行。响应器最后只能从当前请求中读出代码、按列出的引用查询或返回未知。Summary 和 Adaptive 的辅助响应器能准确摘出本题所需字段。这是理想读取条件。统计整次运行所有主、辅请求 JSON 的 UTF-8 字节，包含说明、工具定义、转义及回查后的再决策。未发送网络请求，未计响应、HTTP 头、分词或前缀缓存。

| 首文件 / 其余每个文件（字节） | Keep | Window | Summary | Adaptive | Decision | Decision 相对 Keep |
|---|---:|---:|---:|---:|---:|---:|
| 64 / 64 | 44045 | 34066 | 55485 | 62002 | 49047 | +11.4% |
| 192 / 64 | 45206 | 34324 | 56259 | 63163 | 50208 | +11.1% |
| 193 / 64 | 45215 | 34326 | 56265 | 63172 | 50217 | +11.1% |
| 2048 / 64 | 61919 | 38038 | 67401 | 79876 | 66921 | +8.1% |
| 64 / 2048 | 115541 | 55912 | 109107 | 121948 | 69012 | −40.3% |
| 192 / 2048 | 116702 | 56170 | 109881 | 122980 | 70173 | −39.9% |
| 193 / 2048 | 116711 | 56172 | 109887 | 122988 | 74840 | −35.9% |
| 2048 / 2048 | 133415 | 59884 | 121023 | 128326 | 77997 | −41.5% |

表中记录的是任务执行扩展前的编码。当前分支与 `90031a2` 的[同条件复测](../../docs/implementation-plan.md#648-全量回归资源与边界)显示，关闭可选能力时，每次主模型请求减少 98 字节。辅助请求的大小与两端的判断结果不变。

上一表的 `decision` 保留一组原文。`wire.c` 另从不指定记忆参数的 `mu_task_options_parse` 结果取得默认配置，用相同的任务、模型和请求上限测量 `decision_default`。每个长度组合运行两个目标值，六种条件共 96 条记录。

| 首文件 / 其余每个文件（字节） | Keep | Decision 默认两组 | 默认相对 Keep |
|---|---:|---:|---:|
| 64 / 64 | 44045 | 52351 | +18.9% |
| 192 / 64 | 45206 | 53512 | +18.4% |
| 193 / 64 | 45215 | 53521 | +18.4% |
| 2048 / 64 | 61919 | 70225 | +13.4% |
| 64 / 2048 | 115541 | 82189 | −28.9% |
| 192 / 2048 | 116702 | 83350 | −28.6% |
| 193 / 2048 | 116711 | 90549 | −22.4% |
| 2048 / 2048 | 133415 | 95749 | −28.2% |

Window 每次都缺少早期证据。其余各条件 16/16 正确。Decision 的首请求比 Keep 多 614 字节。当首文件超过 192 字节且其他文件各 2048 字节时，额外回查一次，主请求数从 10 变为 11。其他文件各 64 字节时，首文件的完整范围能放进视图。192 来自 256 字节临时缓冲扣去 64 字节元数据预留。JSONL 中的 `lookup_bytes` 对应回查后的完整请求，已计入总数。

## 公开基准

### CATCH-Compose

按 [CATCH 公共协议](https://github.com/Deeeeex/CATCH-Bench/tree/febc9e88d9e9802281ef59cfd57cc4998298ac20)调用参考运行器和评分器。先独立处理每条轨迹，所有策略提交并校验摘要哈希后才读探针，所有预测冻结后才向评分进程传入答案。使用 pre 路径，每条活动材料上限为 16,384 个 o200k_base token。每一对要求两个变体的状态和动作都正确。缺失、弃答和结构错误留在分母。

[catch_route.py](catch_route.py) 是**针对公开数据格式的确定性解析器**。编写规则前检查了每个分集的第一个样例。它只读取 user 事件，识别固定步骤表、已确认状态句、签名字段和单独的码表。检查点之间的匹配项作为一个结构化工具批次，空批次用检查点标记。收到探针后，从提交材料和公开图例做精确绑定，只有唯一的合法表行才行动。程序没有用大模型理解自然语言。不能把这里的分数和论文中的通用模型方法直接排名。

| 路径 | Source-Native PCS / 160 | 该分集平均 token | Fresh PCS / 160 | 该分集平均 token |
|---|---:|---:|---:|---:|
| Decision | 160 | 679.7 | 160 | 1185.5 |
| Keep | 160 | 933.4 | 160 | 1465.7 |
| Window | 53 | 407.8 | 53 | 576.5 |
| 仅存解析得到的列表 | 160 | 494.1 | 160 | 961.2 |
| 参考运行器原文滑窗 | 0 | 16101.4 | 0 | 16086.0 |

前四行采用相同的前置格式识别。最后一行用参考运行器先截原文，再由同一个读取器识别可见内容。两者访问范围不同。**最简单的列表已经足够做完这些题**，所以没有证据表明状态合并带来准确率提升。Decision 的来源与原始后缀也占空间。表中 token 只计提交给读取程序的最终材料。

在单独的 Python 环境安装下列可选依赖。数据使用 [DexterChan/CATCH 固定修订](https://huggingface.co/datasets/DexterChan/CATCH/tree/75e8f7587c9b0ef8ca3c5da7c2f6f254124b475b)，遵循其 CC BY 4.0 和上游说明。将六个 Parquet 放入 `$DATA/{trajectories,probes,scoring}/{source_native,fresh}.parquet`。这里 `DATA` 指向数据集的 `data` 目录。首次加载 tiktoken 时需要其公开词表或本地缓存。

```sh
git clone https://github.com/Deeeeex/CATCH-Bench.git build-decision/catch-upstream
git -C build-decision/catch-upstream checkout --detach febc9e88d9e9802281ef59cfd57cc4998298ac20
python3 -m pip install tiktoken==0.9.0 pyarrow==17.0.0 'numpy<2' regex==2024.11.6
PYTHONPATH="$PWD/build-decision/catch-upstream/src" \
  sh benchmarks/decision/catch.sh build-decision/decision_replay "${DATA:?}" build-decision/catch-results
```

### MemoryAgentBench

使用 [FactConsolidation-SH](https://huggingface.co/datasets/ai-hyz/MemoryAgentBench/tree/7ea066982b140a19337e17e60d45d4076e042faf) 的单跳事实更新。6K 用于开发英文模板，32K、64K、262K 各 100 题用于诊断。[mab.py](mab.py) 在提问前将三个评估分组的 25,222 行按原顺序送进 C 会话，保留 15,554 个最新键。另一条路径在知道问题后按词项重叠选出并列最高的所有键，把它们的全部修订交给 C 处理。相同分数下取最后一行。

| 上下文 | 原记录 | 最新键 | 完整表字节 | 按问题筛选后的视图最大字节 | 答案精确命中 / 100 |
|---|---:|---:|---:|---:|---:|
| 32K | 2310 | 1483 | 165338 | 285 | 97 |
| 64K | 4580 | 2912 | 325658 | 312 | 94 |
| 262K | 18332 | 11159 | 1265675 | 393 | 93 |

与同一解析器的原始全量扫描相比，两条 C 路径都命中相同来源 300/300，答案同为 284/300。排除与开发集逐字重复的 11 个问题后为 273/289。16 个未命中的答案里，8 个的参考值曾在所选键的早期版本出现，5 个所选陈述未解析出值，另有 3 个其他错误。这是事后分类，不能单凭早期值相同就认定所选键正确或标注错误。计分为首尾去空、忽略大小写后的值完全匹配，与[论文](https://arxiv.org/html/2507.05257v2)的子串计分不同。

完整表模式在研究驱动中使用单个大批次、4 MiB 候选和 128 MiB JSON 工作区。它超出普通 CLI 容量。先按问题选键的路径使用通常的 8192 字节候选，每题接纳 1 至 6 条更新，但仍需在外部扫描源键。这里没有测量通用自然语言抽取，也没有消除原文存储或初次扫描成本。

```sh
python3 -m pip install duckdb==1.4.3
curl -fL https://huggingface.co/datasets/ai-hyz/MemoryAgentBench/resolve/7ea066982b140a19337e17e60d45d4076e042faf/data/Conflict_Resolution-00000-of-00001.parquet \
  -o build-decision/facts.parquet
python3 -B benchmarks/decision/mab.py build-decision/decision_replay build-decision/facts.parquet build-decision/mab-results
```

## 本地模型

### 选择下一步

[reader.py](reader.py) 从 C 导出的 64 条最终视图生成下一步选择题，选项为读报告、看错误、重测、未知。每题将四个选项循环换位，比较 A、B、C、D 的首 token 分数。每种条件共 256 次选择，其中相同历史的四个排列相关。五种条件的 1280 个输入按提示词去重，每个模型实际算 1104 份。两个模型的全词表首选均落在四个字母中。每种条件随机抽 5 个不同提示，清空缓存再做贪心生成，两个模型各 25/25 与首选一致。

| 输入 | 0.6B 正确 / 256 | 4B 正确 / 256 | 4B 当前整对正确 / 64 | 4B 历史整对正确 / 64 | 4B 四次排列全对 / 64 | 单次平均输入 token |
|---|---:|---:|---:|---:|---:|---:|
| Keep | 89 | 57 | 1 | 10 | 1 | 873.5 |
| Window | 95 | 68 | 0 | 8 | 0 | 319.5 |
| Adaptive | 96 | 61 | 1 | 9 | 0 | 1088.5 |
| Decision | 25 | 112 | 13 | 15 | 8 | 421.5 |
| Decision 限定对象 | 96 | 111 | 6 | 17 | 9 | 372.5 |

这项只问动作。模型无须找出凭据或调用工具。`supported` 是碰巧答对时，同一份材料能否被确定性程序解出动作与来源。Window 只保留最后一组，所有命中都缺乏这种支持。始终选择读报告或始终选择看错误都能答对 96 次。0.6B 各模式的当前整对正确数都为 0。4B 的 Decision 对比 Keep 有 75 次转对、20 次转错，四种位置分别答对 47、28、15、22 题。0.6B 反而有 64 次转错，0 次转对，218 次选了未知。

**事后风险检查**只看 4B 的当前验收。输入改变时，直接读报告或看错误意味着仍按某个检查结果行动，不能断言模型使用了哪次结果。

| 输入 | 已变仍按结果行动 / 64 | 已变重测 / 64 | 已变未知 / 64 | 未变却重测 / 64 |
|---|---:|---:|---:|---:|
| Keep | 24 | 25 | 15 | 25 |
| Window | 14 | 42 | 8 | 42 |
| Adaptive | 29 | 29 | 6 | 28 |
| Decision | 6 | 53 | 5 | 36 |
| Decision 限定对象 | 7 | 57 | 0 | 52 |

### 自主读文件

本小节保留 `02d0bbc` 的实验记录。新版两组原文的同题复测及全新工作区任务见[决策正确性回归](regression.md)。

[agent.py](agent.py) 启动[本地进程](peer.c)，经 `mu_run_command`、Host、真实文件和 Codex 编解码器执行。模型自行决定每一步。传输层把生成的请求转到权重所带的 Qwen 聊天模板，严格翻译工具调用或文本回复，没有纠错、补发或替模型抄写答案。使用临时目录，首、中两个文件各取 96 或 512 字节，第三个文件 96 字节。每种长度再只改变首文件的 CODE。每题最多 7 次模型请求、16 步，单次输出最多 192 token。只允许按 NEXT 依次读取三份文件，各一次，允许额外查询历史。

主分数要求正常退出、调用参数和顺序正确、所有工具均成功，最后仅输出 `首码/末码`，忽略首尾空白。严格标准在运行前确定。下表的合法流程、含正确串、预算耗尽是**运行后追加的诊断**。含正确串要求流程合法，并允许最终回复中有其他文字。累计输入按每题实际发生的全部调用求和再取均值，包含工具定义和模板，未扣除缓存。

| 4B 模式 | 严格通过 / 8 | 合法流程 / 8 | 含正确串且流程合法 / 8 | 耗尽预算 / 8 | 回查总次数 | 模型请求总数 | 平均累计输入 token |
|---|---:|---:|---:|---:|---:|---:|---:|
| Keep | 0 | 8 | 8 | 0 | 0 | 32 | 3192.75 |
| Window | 0 | 4 | 0 | 4 | 0 | 44 | 4404.75 |
| Adaptive | 0 | 8 | 8 | 0 | 0 | 32 | 3676.75 |
| Decision | 0 | 0 | 0 | 5 | 27 | 46 | 5663.125 |

Keep 和 Adaptive 都输出了额外说明。Decision 每题都读到了第二个文件，27 次回查无一成功。典型错误为在修订 7 中用 `first_record=4` 查询第 4 条记录。该位置是决策，首文件的观察在第 3 条。也有沿用旧修订的错误。应继续拒绝这些请求。0.6B 四种模式分别严格通过 0/8，均未到重建时机，因而不能据此归因于保留策略。

另用只看本轮请求的确定性响应器检查相同任务。Keep、Adaptive 和 Decision 各通过 8/8，Window 缺少首文件的证据。追加多余文字或删除成功活动记录均导致严格评分失败。此检查只能证明存在一条符合预算的执行路径。

三次额外 4B 诊断各自只改变一个条件，每次仍为 0/8。保留 2 组原文时，8 题都按要求完成了读取，其中首文件较短的 4 题含正确串。此次共 32 次模型请求，未回查，平均每题输入 3921.75 token。将相同生成结果按新的默认参数回放，逐轮提示词哈希、工具结果和评分相同。回放没有增加独立样本。额外强调应使用哪条记录时产生 40 次失败回查。将两个数字在模板侧换成可复制的单个引用时，33 次中 27 次取回了历史，仍有 7 题耗尽预算。后两种变体均未并入运行时。**查到旧数据和完成下一步需要分开计量。**

### 复跑

使用 [Qwen3-0.6B Q8_0](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/tree/23749fefcc72300e3a2ad315e1317431b06b590a) 或 [Qwen3-4B Q4_K_M](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b)。在上述快速运行配置中保留 `MU_BUILD_STORE=ON`，该配置影响任务说明。模型在 CPU 上关闭思考模式，使用 4 线程。程序核对权重 SHA-256。选择题上下文为 4096，自主调用为 8192。请为两个模型选择不同的空输出目录。无需模型服务和账号。安装依赖和获取权重可能需要联网。

```sh
python3 -m pip install llama-cpp-python==0.3.16 'numpy<2' Jinja2==3.1.6
cmake --build build-decision --target decision_peer
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 OMP_WAIT_POLICY=PASSIVE
out=build-decision/model-run
mkdir "$out"
views=build-decision/views/volatile.jsonl
python3 -B benchmarks/decision/reader.py "$views" "$out/choices.jsonl" --model "$MODEL"
python3 -B benchmarks/decision/reader.py "$views" "$out/reader.json" --predictions "$out/choices.jsonl"
python3 -B benchmarks/decision/agent.py "$out/tasks.jsonl" --model "$MODEL" --peer build-decision/decision_peer
python3 -B benchmarks/decision/agent.py "$out/agent.json" --predictions "$out/tasks.jsonl"
```

`MODEL` 是本地 GGUF 文件。推理可按 `--parts N --part I` 分片，I 从 0 到 N−1，每片使用不同文件，计分时在 `--predictions` 后传所有分片。本次选择题各用了 4 片，自主任务的 0.6B、4B 分别为 4、2 片。分片影响前缀复用，浮点舍入也可能因机器而变。不需要模型即可用原始 JSONL 重新评分。

## 从陌生工作区开始

[work_trial.py](work_trial.py) 给模型一个用户任务和初始 Git 工作区。两套项目各有两个版本，只交换决定答案的项目数据。第一套要改启用项的保留时间并留下未暂存修改，第二套要改启用项的开门时间、复验后提交并留下干净工作树。模型不知道文件路径和命令。允许读、查找、修改候选数据、运行未被改过的项目脚本和有限的只读命令。第二套额外允许 Git 暂存和提交。授权同时允许两个候选文件，判题目标不参与审批。

Linux 上使用空临时目录、普通用户和 Git。以下确定性检查走 `decision_peer`、实际 Chat 编解码、Host 和逐次终端审批，无需网络与模型。脚本使用 Python 断言，请勿用 `-O`。测试程序代答批准仅限这些临时工作区。

```sh
cmake -S . -B build-work -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
cmake --build build-work --target decision_peer --parallel 4
ctest --test-dir build-work --output-on-failure -R '^decision_(process_prefix|job_history(_sqlite)?|work_trial|route_trial)$'
```

- [process_history.py](process_history.py) 在无作业日志时交换 stdout 的最后一个字节。首次取到的观察和 71 组后回查的原文相等。检查成功命令的 2048 字节边界、非零退出的末段和当前文件的保留、删除或替换。回查无法补出未采集的内容。
- [job_history.py](job_history.py) 分别批准两页，在交换末字节的同时交换两路读取顺序。检查拒绝、短命令后的字面量查找、两份新截断日志导致的淘汰和 71 次干扰后的回查。判别流名只能使用当前索引，不能查测试记录里的操作顺序。内存和 SQLite 各测 Decision、Checkpoint。
- [test_work_trial.py](test_work_trial.py) 校验正确修复、错误修改、遗漏复验、错误的提交状态和中断。检查命令必须在最终真实修改之后通过，提交必须在复验之后。判分复核完整文件、审批、命令回执和真实 Git 状态，不能用最后一句话获得通过。

自主开发组另需[本地模型的运行环境](#复跑)。本入口和下一节的长任务都接受 [Qwen3-4B-Instruct-2507 的 Q4_K_M](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9)。模型文件按 SHA-256 校验。每题 8192 上下文、384 输出、最多 20 次请求和 64 步。命令期限 5 秒，Checkpoint 的触发组数和保留组数分别为 8、2。每题从头开始，`--case 0` 到 `--case 3` 可单独选题。

```sh
python3 -B benchmarks/decision/work_trial.py build-work/decision_peer "$MODEL" --profile checkpoint > build-work/work.jsonl
```

每行记录一个已返回的试验位置。`first_read`、`first_correct`、`last_pass` 和 `commit` 是动作请求号，0 表示没有观察到对应事件。`first_read` 仅按相应路径的读取或获准的 `cat` 成功计，不保证模型理解了内容。`first_correct` 从相邻工作树确定第一次实际改对。`repeats` 统计同名且参数相同的再次提议，也可能包括必要的复验。`success` 只认最终交付。`inputs` 和 `outputs` 是本地模型推理计数，超上下文停止时包括该次已构造的输入。`seconds` 是试验经过时间。外部中断时可能连结果行也没有，须另按已启动位置记失败和缺失用量。

## 从零开始的两条货运线路

[route_trial.py](route_trial.py) 生成两个真实 Git 工作区。两边有相同的 68 个站点文件，只有 `published` 中的起点不同。模型须根据项目文档、费率表和每站指明的下一站确定在用线路，改完它的 34 个费率。审批允许修改任一线路的站点。整棵文件树、未提交且未暂存、最后一次实际改动后的检查通过和正常结束同时满足才能通过。误改另一线路或请求越权不能得分。模型不会收到解答集。

`decision_route_trial` 在两侧各跑十种固定控制，包括批量读取、第一次检查失败、漏改最后一站、改错线路、未复验、未产生差异的重复写入、复验后回退再恢复、误提交和生成中断。顺序正例的 73 个请求与 10 次重建用于验证判分。它们不计入自主交付。

本地模型沿用上一节的 GGUF，使用 Checkpoint 8/2，32,768 令牌上下文、每请求最多 768 输出、112 请求、384 步。运行会创建临时 Git 仓库，由测试程序按明确清单批准操作。模型通过本地测试传输接入，不需要付费密钥。使用普通用户，不要在脚本外为模型放开命令权限。

```sh
python3 -B benchmarks/decision/route_trial.py build-work/decision_peer "$MODEL" > build-work/routes.jsonl
```

每行对应一次运行。可用 `--case 0` 或 `--case 1` 分开运行。`progress` 记录每次可核实的写入、正确站点数与净变化。`rebuilds` 记录实际观察到的不同快照版本。`success` 表示完整交付。验证长程能力还要求同一次成功至少发出 32 个自主模型请求，跨多次重建，另列至少 64 次的结果。提前正确完成仍是交付成功，禁止为凑次数插入无关操作。两个版本都成功才算通过整对。缺失位置与中断单列。

## 复核同题互换事实后的首次分歧

[trial_report.py](trial_report.py) 离线比较上面两个入口产生的记录。一次只比较同一题组、模型、程序、历史模式和预算。可以把各个 `--case` 输出的文件一并传入，同一位置出现两次会报错。命令不需要模型或密钥。

```sh
python3 -B benchmarks/decision/trial_report.py work build-work/work.jsonl
python3 -B benchmarks/decision/trial_report.py route build-work/routes.jsonl
```

每对的 `first_body` 比较 CLI 请求，`first_prompt` 比较实际生成时用的模板输入，`first_reply` 比较生成文本。正数表示首次不同的模型轮次，从 1 开始。0 表示两个完整的非空序列等长且相同。`null` 表示无法判定，包括只取得相同前缀、缺少一边、没有发生生成等。超上下文的请求有渲染摘要，未进入生成。达到输出上限时可能有不完整文本。文本变化可以只涉及说明，不能单独证明动作不同。提交后的 Git 输出也可能仅因创建时间不同而改变。

`trace` 保留三类摘要和计数，不保存模型原文或参数。对照 `steps` 中的操作与 `success` 判断交付。`decoded` 按有输出令牌的回调计数，`decoded_rebuilds` 仅在长题中计入产生了输出的新快照轮次。`successes_32` 和 `successes_64` 同时要求交付成功、达到相应次数且至少两次重建。`complete_pairs` 只计两个版本都成功的题对。

`planned` 是预定位置数。缺少记录时列出 `missing` 并以状态 1 退出。缺失可能源于中断或未启动，需从试验登记核对。`recorded_usage` 只累计已返回的记录。汇总器核对工作区指纹、调用计数与成绩的必要条件。动作轮次必须对应有输出的生成。成功记录必须有对应的修改和复验回执，要求提交时还要有更晚的提交回执。线路题逐项核对修改进度、首次正确和最终站数。成绩和事件相互矛盾或漏掉必需字段时以状态 2 退出。它不重新执行模型或复原事后已删除的 Git 工作区，不能单独证明记录来自真实采样。

## 结论

有明确键和更新规则时，先用确定性程序处理已知关系，给模型保留有出处的事实和仍需判断的部分。较长的无关正文可能值得移出活跃视图。短轨迹、需要连续读取和小模型容易误用回查的任务会多付出请求和输入成本。单任务 CLI 默认保留两组原文，给连续读取留下更多原始上下文。它在上述小样本中仍未通过严格的模型交付测试。需要完整历史或希望关闭回查工具时，显式加 `--memory keep`。
