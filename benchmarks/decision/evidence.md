# 依据是否仍然有效

给同一个用户要求和两份配置，交换决定修改对象的一行订单。两边的正确答案必须随之交换。删除这份资料后，两边的请求逐字节相同，无法唯一决定该改哪一份。给出只有旧戳的订单，又可以检验决策者会不会使用已经失效的依据。完整订单和当前文件都正确时应保留原样。

这组实验用来定位失败最早发生在哪里。各阶段有独立分母。任务和原文直接给模型的单步实验不测工具发现。工具与审批的确定性回归没有调用模型。两种结果都不能换算为真实项目解决率。计划与取舍见[第 105 节起的登记](../../docs/implementation-plan.md#105-先判断能否行动再验证真实修改)。

## 确定性回归

在 Linux 上从仓库根目录用普通用户运行。使用 CMake、C99 编译器、Git、shell、awk 和 Python 3.10 或更高版本。启用参考应用的已有依赖，不需要账号、网络或模型。

```sh
cmake -S . -B build-evidence -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
cmake --build build-evidence --parallel 4 --target decision_peer test_task test_mutations
ctest --test-dir build-evidence --no-tests=error --output-on-failure -R '^(task|mutations|decision_evidence_(trial|workspace))$'
```

- [输入构造](evidence_cases.py)每个项目生成 9 个位置。当前、混合、已满足、过期各交换两次，缺失后合并成一次。原始文件按路径排序。`expected`、类型与方向不放进模型消息。项目检查脚本从项目数据读取实际值，判题还要核对完整文件和其他文件。
- [单步测试](test_evidence_trial.py)在临时 Git 树核对原始输入、互斥答案、错误目标、缺失来源、重复字段、预算和选择条件。计分器只看最终答复，既不执行它，也不修复格式。
- [工作区测试](test_evidence_workspace.py)通过真实 Chat、Host、终端、逐次审批和工具执行。固定决策器只从说明和回执中解析下一步。交换订单、用户保存文件、人工拒绝和步数耗尽都在同一条路径上发生。40 个 256 KiB 文件各做一次唯一替换，逐个核对磁盘字节。
- [文件工具测试](../../tests/test_task.c)覆盖审批前后、取消和日志阶段的变化。[分配失败测试](../../tests/test_mutations.c)在重新读取、准备审批与替换时逐处注入分配失败。有效依据和用户原文都应得到保留。
- [观察与冲突](test_observations.py)覆盖首次审批失败后的再提案、只重读头部、空读、重叠和缺口、不同版本的分段拼接与同批提案。使用已构建的 `decision_peer`，分别有无 SQLite 存储运行。

```sh
ctest --test-dir build-evidence --no-tests=error --output-on-failure -R '^decision_observations(_sqlite)?$'
```

## 如何判工作区

[工作区入口](evidence_workspace.py)在 [work_trial.run_workspace](work_trial.py) 中启用 `capture=True`。受控任务使用空白会话和临时仓库。只有原始题面、允许的工具与执行结果送入模型。审批只知道允许的候选路径、命令和原脚本。原始请求只在本机本次判定期间使用。

| 输出 | 判断依据 |
|---|---|
| `outcome` | 需要修改时，实际改动、完整目标树、改后复验、授权范围、结束原因和是否应提交都要通过。无需修改时，工作区及提交没有改变，相关检查成功。资料不足时不动文件、不做检查，按题面请求指定来源。 |
| `evidence` | 按工具调用标识或历史投影中的回执号，把动作绑定到下一条实际请求。每次提案前，说明、订单和目标的完整内容已经送达。缺失时核对指定来源的打开错误并独立确认初始树确实没有该文件。允许分段读取与批准的 `cat`。同批结果无法影响本批决定。 |
| `success` | 结果与依据同时通过，且没有人工拒绝。收到资料和根据它行动是两个问题，后者还要结合交换事实的两边判断。 |
| `fixed` | 通过的任务确实需要修改。正确保留和请求新资料分别计数。 |
| `writes` | 逐项关联模型请求、批内动作、工具请求、终端授权和已发布回执。只供诊断，不改变上述分数。 |

这里每次写入都须逐次审批。若 `status=denied`，`review` 为空、假、真依次表示未进入终端、终端未授权、授权后仍被拒绝，均未执行。阶段不能说明变动是否影响正确答案。未发布回执时标作 `uncommitted`，即使终端已有授权也不能假定没有副作用。实际应用情况看 `applied`，为空表示未知。已生效但持久化失败的动作仍是一次实际修改。核对 [34 站线路](route_trial.py) 时请保留原口径，该线路的 `denied` 包括所有拒绝，短工作区同名字段只计终端拒绝。

四个盲答反例只猜来源、只运行检查或直接给正确改动。它们可以得到正确的结果，均不能通过依据验收。反过来，收到全部材料但缺少复验也不通过。模型提案、摘要和脚本文本中的文件名不能充当工具观察。普通的 `read_open` 错误在真实项目上也可能表示权限或路径问题。

## 如何区分命令许可和实际批准

[本实验的命令规则](command_scope.py)由临时 Git 工作区的审批器持有。模型通常只看到 `bash` 的通用说明。这组实验只批准明确列出且符合规定写法的命令。需要比较许可可见性时，用 `work_trial.with_command_scope(case)` 生成带公开命令形式的题面副本。只把是否准许提交这一项用于选择命令范围，不展示项目文件名、工单事实或参考答案。仍用 `work_trial.run_workspace` 与原始终端逐次审批。该许可只适用于这些合成任务，没有给一般 CLI 用户添加命令限制。

- `commands` 只含进入实际终端审阅的进程请求。每条的 `family` 是固定命令类别，`policy` 给出命令形式是否符合当前范围，`approved` 是本次实际批准。仅 `eligible` 表示符合范围。人工可以继续拒绝。是否执行和成功还要核对同一请求的 `receipts`。未进入终端的无效参数和没有回执的动作不能计为执行成功。
- 在需改题中，`passed_checks` 按执行顺序列出工作区完整匹配且项目检查通过的请求号。`verified_before_commit` 要求有真实提交，且最后一次可能修改之后、提交之前存在有效通过。`verified_after_commit` 单独反映提交之后是否也检查通过。两者都不解除范围、授权、最终 Git 和正常结束要求。
- 为维持早期实验的可比性，原 `success` 仍按提交晚于最后一次有效通过计分。修改、检查、提交、再检查的控制会同时满足两个新字段，原判据依然标作 `delivery` 失败。修改、提交、才首次检查只能满足后一个字段。研究时应报告两种证据。

```sh
ctest --test-dir build-evidence --no-tests=error --output-on-failure -R '^decision_(command_scope|evidence_workspace|work_trial)$'
```

## 离线核对 DeepSeek Flash 低思考档

[第 123 节版本声明](../../docs/tool-delivery-research.md#flash-低思考档能做对什么)及[第 125 节许可对照](../../docs/tool-delivery-research.md#提前看到命令许可会改变什么)使用各自的一次性传输。仓库保留了两份原始脱敏附件 [123.zip](evidence/flash-low/123.zip) 与 [125.zip](evidence/flash-low/125.zip)。在仓库根目录使用 Python 3.10 或以上版本，复算和反例测试均不需要密钥、编译或模型。

```sh
python3 -B benchmarks/decision/flash_report.py
python3 -B benchmarks/decision/test_flash_report.py
```

[复算程序](flash_report.py)先对照两个压缩包的 SHA-256 和对应提交，再关联每次发送、响应、模型决定、工具审批和回执。计价沿用实验的全高峰估算，`peak_units` 除以 100,000,000 得到元。两批共 412 次，估算 0.74506384 元，实际扣费以服务账单为准。封存回执仅用于复算，程序不会启动工作区或重新发送。

`success` 为原严格分。`verified_commit` 另查最终文件、干净提交和最后修改至提交之间的项目检查。`rechecked` 记录提交之后的有效复验。`after_first_check` 按工具请求号计其后的拒绝。许可对照按模型轮次区分同批的 `same_turn` 和之后才决定的 `later_turn`。`gained` 与 `lost` 为严格通过变化的原始题号，从 0 开始。第 125 节多通过 6 题，新增有提交前复验的正确提交 1 个。未保留原始对话、命令参数或完整仓库快照，不能从摘要重跑推理或独立检查原始答复的解析。

## 可选单步推理

原始两个模式使用同一份 Qwen3-4B-Q4_K_M，文件 SHA-256 为 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`。隔离环境使用 `llama-cpp-python==0.3.16` 与 `Jinja2==3.1.6`，CPU 4 线程，温度 0，种子 31，重复惩罚 1。上下文 8192 个令牌，每次最多生成 4096 个，含原生思考。推理只接收只读消息。设置 `MODEL` 指向本地权重，使用新的记录目录。

```sh
mkdir run-evidence
python3 -B benchmarks/decision/evidence_trial.py run-evidence --model "$MODEL" --mode direct
python3 -B benchmarks/decision/evidence_trial.py run-evidence --model "$MODEL" --mode thinking
python3 -B benchmarks/decision/evidence_trial.py run-evidence
```

以上命令串行运行。原始采样按位置对 6 取余分片，使用 `--indices` 指定互不交叉的编号。同一位置先写启动记录，再写结果。已存在的文件不会覆盖。仅运行最后一条命令可以离线复算。判分检查实际模板、任务及材料摘要、用量和选中字段的摘要。原始答复和思考不保留，摘要不能恢复原文，也无法独立证明一段原文是如何解析的。

两个模式均完成后，开发 18 个位置全部正确的候选才有资格开启独立留出。两个都通过时按生成总量少者优先，平手选直接模式。缺失、中断、截断、拒绝、错误和无效 JSON 不能计为正确。留出还要独立通过 18 个位置。未经准入不运行自主工作区推理。冻结的其他模型、订单范围对照和两步引用试验另见[研究记录](../../docs/tool-delivery-research.md)。
