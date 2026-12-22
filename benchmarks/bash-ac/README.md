# 最新 main 与单 Bash：A/C Flash 配对

**本批已结束。** [实际结果与验证范围](results.md)保留全部 12 个位置；[脱敏证据](evidence/)与 `audit.py` 可离线复算，不触发模型。以下为推理前冻结的范围和契约。

## 推理前冻结

用户选择只比较 A 和 C，不运行 B 或完整帮助组 D。12 个位置：3 个新合成工作区 × 2 臂 × 2 次重复；同题顺序 A→C、C→A。总模型估算费用上限为本批独立的 ¥10，不复用 E0 的剩余额度，不自动重试或追加位置。Actions 额度另计。

- 源码：`70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea`，即实施时本地和远端的最新 main。
- A：原有七个声明：`find_paths`、`search_text`、`read_file`、`write_file`、`apply_edits`、`bash`、`read_job`。
- C：同一份生产库，只在实验可执行文件链接 `bash_only.c`，通过 GNU ld 的选择器包装仅注册 Bash，替换为简短场景指引。不存在隐藏的原生文件执行入口；Host 会拒绝未注册名称。原型依赖固定版本选择对象的私有声明存储，不是生产扩展 API。
- C 不装入完整 `--help`，不新增日志桥接。它不能调用 `read_job`；需要完整输出时自行先保存到临时文件。原生编辑前提、目录逐路径规则和日志回查的损失是方案差异，不声称语义完全等价。
- 两侧共同使用 Keep、20 请求、64 步、8192 输出 token、每个命令 10 秒；没有 Store、后台作业、MCP 或委派。Keep 是本轮控制条件，结果不代表默认 Decision 的表现。每流 2048 字节等生产输出限制保持原样。
- 官方 `api.deepseek.com`，`deepseek-flash` / `high`；这是服务别名，不是冻结权重。费率按缓存输入／未缓存输入／输出每百万 token ¥0.04／¥2／¥8 冻结，统计是估算，不是账单。

这是 **原工具集合 vs 单 Bash 加简短指引** 的整体方案对比，无法单独归因于工具数量、声明长度或指引。没有把 A 的 Bash 禁掉，也不强迫 A 使用低效的文件操作。

## 工作区与判据

| 工作区 | 目标 | 关注点 |
|---|---|---|
| `csv_roundtrip` | 修复有引用、分隔符、Unicode 和换行的 CSV 双向转换 | 找到活动代码，保持无关模块 |
| `backoff_config` | 修复退避序列并同步配置，保留无关字段 | 两个文件的关联修改 |
| `release_selection` | 从超过普通读取页长的事件文件选择正确发布记录 | 大输入筛选、实际数据与到达顺序的区别 |

它们是新构造的公开合成任务，不是未见真实仓库，也不是 E0 三个小题。任务与根规则不提供答案；相关事实要从实际文件取得。README 与项目检查器对模型可见。独立 oracle 和控制器解法不进入 Agent 镜像；付费时不把固定解法传给模型。

主判据 `accepted`：实际目标文件通过独立新容器中的终验、其余工作区内容保持、CLI 与 Host 正常完成、没有 Memory 错误及审批拒绝。允许 `.scratch/`、`/tmp` 和 Python 缓存作为临时产物。没有用模型的最终声明作为判据。

本批不把 shell 脚本外层的退出 0 等同于实际运行过项目检查。`process_exits` 仅记录任意 Bash 的退出，不称为测试通过；本批主判据不证明 Agent 的内部“先失败、修改后复测”顺序。这与 E0 的严格检查顺序判据不同，不能合并通过率。固定响应预检另验证了真实的非零检查、取得原文、修改、零退出复检和独立终验，后续固定动作受到实际观察约束。

模型请求、用量、动作数、终端批准次数、观察字节和截断均分别记账。批准由实验驱动器在同一生产终端确认路径逐次输入，不是实际人工审阅；次数不能换算成人的审阅时间。

## 隔离、授权和停止

运行于 GitHub Actions runner。两侧都有相同的读、检索、写与通用执行许可；受限容器内允许 Bash 脚本和原生写入，不按脚本首词假装判定只读。修改范围由独立判题核对。容器断网、非 root、只读根文件系统、无宿主目录或 Docker socket 挂载，移除 capabilities，启用 no-new-privileges，限制为 512 MiB／2 CPU／64 PID；工作区与临时目录分别为 16 MiB／32 MiB tmpfs。工作树本身不是沙箱。

凭证只在容器外的父进程，发送前从继承环境移除。Agent 镜像不含凭证和 oracle。全部模型响应原样交还生产 Chat 适配器，不删除私有协议历史。只归档统计、状态、摘要和公开控制材料，不保存请求、响应、工具参数、模型文本或私有推理。

这是对合作式编码模型的功能实验，不声称同 UID 的容器内驱动器能抵抗恶意 Agent 篡改证据。外部终验运行于另一个新容器，模型不能接触控制器凭证或宿主工作区。

每次发送前保守预留费用并落盘，核验 usage 后才换成实际估算。未知费用保留预留；传输、用量、隔离或控制器异常停止全批。运行错误和预算耗尽不自动重试。Agent 容器 360 秒、HTTP 90 秒、付费阶段 40 分钟、工作流 60 分钟。独立小型 oracle 另有 20 秒执行上限，防止错误目标代码无限执行；超时视为终验失败。容器中的 timeout 在宽限 5 秒后强制终止，父进程仍会清理容器。

只有新建 `bench/bash-only-ac-spend-01` 分支的首次 Actions 执行可以发模型请求。普通提交、工作流 rerun 不会再次付费。先发布无密钥分支 `bench/bash-only-ac-01`，通过后才创建付费分支。

## 复现入口

```sh
python3 -B -m unittest discover -s benchmarks/bash-ac -p 'test_*.py'
# source-runtime must be a clean checkout of the frozen main commit.
bash benchmarks/bash-ac/build.sh source-runtime /tmp/mu-bash-ac
python3 -I benchmarks/bash-ac/suite.py preflight /tmp/mu-bash-ac/results/preflight.json
```

无 Docker 的本地环境可用 `AC_NO_DOCKER=1` 构建，再运行下面的固定指令探针；它不是付费运行的隔离替代品，不接受真实模型输出。

```sh
python3 -B benchmarks/bash-ac/local_probe.py /tmp/mu-bash-ac/build
```

生产 `mu_run_command`、Task、Host、工具、Chat 适配器与终端审批均实际执行。实验 transport 代替主 CLI 的服务装配，由容器外父进程发送 HTTP，因此不是完整主 CLI／直连 HTTP／TUI／日志持久化的全路径验收。本轮不会修改或合入 main，也不以小样本通过率决定移除生产工具。
