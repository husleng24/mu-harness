# Environment First 重构实施计划

基线 `e141623` · 独立工作树 `../mu-environment` · 分支 `refactor/environment-first`。先在此分支验收，不直接改主线。

**进度：R0–R4 已实现；R5 已实测，任务判据通过，原自动验收作业失败（见末尾）。后续见[第二轮 R6–R16](environment-boundaries.md)。** 续做时读 [AGENTS.md](../AGENTS.md)、[架构](design.md)、本页当前阶段及相关头文件和测试。只更新这一行和末尾的验收摘要。旧 `implementation-plan.md` 是按需查阅的历史资料，不是本轮前置阅读；大段日志、样本、账本分开存放。

## 目标和边界

从调用者出发：同一编码任务可从 CLI 或工作台进入；普通 C 程序可以不用模型、Host、内核请求或工具 JSON 操作环境。模型只是经 Host 授权的调用途径之一。新增一个获准运行的项目程序不需要注册新动作。切换模型表达不改执行机制。

```text
mu-harness/
├── include/                 # Existing public contracts
├── mukernel/                # Portable state machine
├── host/                    # Generic Host and optional context coordination
├── environment/             # Local resources and OS enforcement
│   ├── workspace/
│   ├── execution/
│   ├── evidence/
│   └── platform/
├── adapters/                # Protocol boundaries
│   ├── actions/
│   ├── models/
│   ├── mcp/
│   ├── store/
│   └── shared/
├── app/                     # Reference application
│   ├── main.c
│   ├── cli/
│   ├── tui/
│   ├── coding/
│   └── update/
├── tests/                   # Module tests and integration tests
├── examples/
├── benchmarks/
└── docs/
```

- `app` 选择模型、环境、可用动作、审批和验收条件。任务持有长期资源，每轮只借用已授权范围。正常追问可复用资源，冻结或取消时停止，借用结束后释放。清理失败保留所有者，不重放效果。
- `host → mukernel`。沿用串行请求、容量预留、前置检查、逐项授权和已提交观察；单任务上下文协调与多轮会话保持各自语义。不改公开 C 接口，不让通用循环依赖本地环境。
- `app/coding → adapters/actions → environment → OS`。受信任本地调用可直接使用环境，但不能代替模型审批。动作层解码提案、编码有界结果；环境使用类型化参数和真实回执，不制造模型请求。历史回查、执行原件与当前快照不可互换。
- 受限任务区分候选工作副本、私有临时区和获准运行时。证据原件、验收参照和交付目标不借给候选写入者。路径叫 `/workspace` 或使用工作树不构成隔离。保留现有 macOS 单文件限制；后端不能实施必要条件时拒绝，不承诺通用仓库沙箱。

## 分层实施

每层先写调用和测试，完成同层各分支的实际控制流、所有权与错误路径，再确定下一层必要的签名和契约。能用已有实现就不用占位；临时占位只能显式失败，不能交付。按依赖拆文件，不整目录换名，不另建 Agent 循环。

| 阶段 | 本层交付 | 进入下一层的依据 |
|---|---|---|
| R0 架构 | 确认上面的目录、依赖和验收，检查构建入口及已有回归 | 确定不动的公共边界、行为对照和首个真实任务 |
| R1 入口 | 主入口、CLI、TUI 分工；前端负责参数、展示、交互、取消及返回码 | 正常、拒绝、取消与报告失败各有明确结果；不以终答代替验收 |
| R2 任务 | `app/coding` 共享任务准备、上下文、资源借用、运行、清理和验收；分离通用 Host | Fake 反馈改变决策；正常追问保留资源，失败追问回收；审批、预算、持久化无回退 |
| R3 协作者 | 横向界定工作区、执行、证据、约束、动作编解码和服务协议。先由真实调用确定边界 | 上下层无循环依赖；不再为后台执行或本地交付构造假请求；生产声明与历史格式兼容 |
| R4 机制 | 接通现有文件、进程、缓冲与系统限制，隔离平台差异 | 环境直接测试能独立链接；验证冲突、输出缺口、过期、取消、拒绝及清理 |
| R5 集成 | 按[构建说明](build.md)验证最小、完整、sanitizer、真实终端和回归；同版本无密钥演练后才实测 | 下方判据独立通过才报告真实编码成功，失败与未知不能记作成功 |

## 首次实测和停止条件

使用隔离的合成 C 项目修复已知二分查找边界错误。先证明原测试失败；模型须取得源码和失败依据，提出受审修改并在修改后执行检查。独立检查最终文件集、未授权变化、编译和额外边界输入；测试通过、Host 完成、交付事实分别核对。审批不运行任意模型脚本，不把密钥或私有判据放进项目。

一次新授权，仅此任务。GitHub Actions 父进程持有 Secret，子进程用占位凭据。`deepseek-flash / low`，最多 8 次，每次输出不超过 2,048 token；按每百万缓存命中／未命中／输出 ¥0.04／2／8 估算，累计达到 ¥1 停止下一次派发（非账单硬上限）。失败、用量不明或到期停发，不自动重试。计量步骤早于作业截止；预留独立复核及上传时间。只保存脱敏记录。不上报原始请求、回复、凭据或私有推理。

## 验收摘要

- R0：独立工作树，基线最小 sanitizer 4/4，`mu-minimal` 的两次反馈为 7→8、9→10。
- R1：`app/main.c` 分派，`app/options.c` 供 CLI/TUI 解析；入口回归 7/7。
- R2：`host/` 保持通用；`app/coding/` 一次性绑定动作视图，负责固定验收参照并复查结果。会话协调不再编入 TUI worker；修正 Store 编译标志外泄后，任务、会话、授权、取消等 13/13。
- R3–R4：`mu_environment` 从动作层独立；[入口](../environment/environment.h)、[原件](../environment/evidence/log.h)、[受限执行区](../environment/workspace/stage.h)、[直接调用](../tests/environment/test_environment.c)。取消描述符原样独立成头文件。动作适配器只借执行区，应用独占参照和发布路径。本地转移直接使用环境的条件写入，共用回执编码。原有 JSON、审批、证据格式不变；MCP 仍使用 `tools/list`、`tools/call`。
- R5 离线：macOS 七提供方 Release 56/56；sanitizer 工作台含／不含 Store 52/52、41/41，本地动作 14/14，最小 Host、独立环境、内核、Store 分别 4/4、2/2、1/1、16/16。独立环境测试只链接环境与时钟库；原接口研究 8 项控制和 12 个离线位置通过。Linux [同版无密钥预检](https://github.com/husleng24/mu-harness/actions/runs/51907323687) Release 与 sanitizer 各 114/114，另含 10 项验收控制。
- R5 实测：`bb2d049` 加实验文件，`78d5b04` 上仅跑一次。DeepSeek 取得源码和失败断言，受审修复后原测试通过；现场私有判据错误 630→0/1,764，临时交付回读一致。5/8 次请求，估算 ¥0.01120288。[原作业失败](https://github.com/husleng24/mu-harness/actions/runs/51907823594)：一次额外读取报错，后置步骤要求所有动作成功，未再次编译交付副本。独立离线复核了原账本和同摘要预检文件，未重跑模型。[证据、复核命令及限制](../benchmarks/decision/evidence/refactor/README.md)。
