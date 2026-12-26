# R34–R41 验收报告

按[实施目标](../../r34-r41-goal.md)判定。[进度](progress.md)随实测更新。无真实试次时成功率、每成功成本、三端胜平负和采纳决定均未定。

## R34 基线

从干净 d499d13 启动。用 `git archive 0735d53e7afc9754ead90e02f3c68e640028962c` 解到新目录，独立设置绝对 TMPDIR，不使用模型凭据，执行目标第 5 节。开发机为 macOS 27.3 arm64，Apple clang 21.0.0，CMake 4.0.1，Python 3.12.5，QEMU 10.0.0。系统可找到 macOS 的 Pi 和 Codex 可执行文件，没有找到 Docker 或 Podman 命令。能找到文件不证明 Linux 隔离预检、授权或模型条件成立。已有长任务压缩记录仅用于离线复算。

## R35–R38 设计与验证顺序

现有 Submission 能接收预先准备的租约，普通入口没有部署方。部署需要比项目程序更多的权限。Linux 的受信监督进程只在专用客机内创建一次性 tmpfs 和 cgroup，在独占的非特权身份中运行同一 Submission。运行时仍逐次准入，监督方独立清理，不复用部分成功或清理未确认的资源。macOS 启动同一离线客机，通过单独受信通道交接一次任务，不挂载宿主目录。无后端、断线、审批取消、身份或版本漂移必须停止。

受限选项为显式选择，旧选项默认保持原状。CLI 和工作台共用一次性装配，主机持有交互审批、模型传输和最后的创建式导出。使用有界清单、精确的原始内容和路径变化授权，单独批准核验和发布。候选程序只获得受限副本与独立构建区。只读任务不因部署获得执行权。用同一入口上的确定性模型反馈、故障和拒绝验证次序与清理，另列真实模型试验。

完整构建需提供超过旧文本上限的依赖和非文本测试夹具。保留小清单默认值，另以实测确定完整构建配置，分别核对原始输入、实际可编辑文件、冻结结果、独立验证和应用重建。R37 的路径变化合同见[仓库运行时](../../repository-runtime.md)。不以客机外构建替代受限构建。

### A · macOS 原生实测

[测试名称与各场景输出](evidence/a-darwin.json)由 CTest 实际通过名称与 `ctest --test-dir "$b" --show-only=json-v1` 对齐。完整 Release 64/64，示例逐行匹配。另开新目录，`-DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON`，导出 `ASAN_OPTIONS=halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1`。按第 5 节配置 tools 无 Store、tools 加 Store、独立 Environment，分别 21/21、32/32、3/3。每组用 `otool -L` 和 `nm -u` 抽查实际链接的 ASan 和 UBSan 符号，无跳过。

离线短题两种模式均 4 次决策、一次批准、两次独立检查。200 文件的 24 个用例均符合预期，包含预期耗尽。Chat 8/2 窄记录和 3/1 转义记录均 73 次恢复成功。8/2 转义压力在第 15 次派发触及 request_capacity，实际 14 次传输。历史表复算一致，106 个单元检查通过。此处没有真实模型调用。总检查返回 1，当前 0/24 启动。已见容量差异仅用于 R39 排查，不能据此选定优化。

### R35 入口反例与装配

用 A 的 `mu run --runtime restricted --deployment /no-image --manifest /no-inputs --provider stdio --model controlled --workspace /missing --allow-read --requests 1 -- inspect` 仅收到通用用法。新增显式受限入口需要在模型打开前验证选择，关闭额外服务，绝不转回默认执行。部署目录由操作员直接指定，属于受信软件，禁止从项目读取部署命令。部署组件使用系统 Python 3 处理文件清单、离线 Linux 客机生命周期和通道。C 端重用选项、终端审批与 Submission，保持普通运行无此依赖。受限首版使用显式 stdio 模型传输，模型驱动在客机外，可对同一 Chat 协议注入确定性反馈，测试不需要凭据。候选、核验、批准和导出各有独立结果。
