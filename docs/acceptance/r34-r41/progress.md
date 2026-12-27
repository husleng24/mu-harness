# R34–R41 执行进度

工作树 `mu-environment`，分支 `refactor/environment-first`。起点 d499d13，首次核对时工作树干净，无本轮历史。A 固定在 0735d53e7afc9754ead90e02f3c68e640028962c。目标见[验收约定](../../r34-r41-goal.md)，命令与限制见[报告](report.md)。

| 项目 | 状态 | 最后验证的产品 | 证据 | 尚缺 | 下一步 |
|---|---|---|---|---|---|
| R34 | WAITING | 0735d53 | [双平台与观察对照](results.jsonl)、[原生写入](edits.md#回执复核) | 正式执行条件和 3 次首试 | [KVM 判题通过](trials.md#托管-kvm-对照回执)，核对全仓隔离和生产启动条件 |
| R35 | PASS | 586636e | [24 次 Linux 入口](evidence/b-entries.json)、[监督故障](evidence/b-guest-suites.json) | 无 | F 复测 |
| R36 | PASS | 586636e | [构建控制](evidence/b-r36.json)、[独立复验及原判据失败](independent.md) | 无 | F 保持输入对应 |
| R37 | PASS | 586636e | [交付控制](evidence/b-r37.json)、[组件](repository.md) | 无 | F 复测 |
| R38 | PASS | 586636e | [跨平台核对](evidence/b-r38.json)、[双端清单](evidence/b-matrix.json) | 无 | F 复测 |
| R39 | WAITING | 370b252 轨迹核对 | [离线定位](diagnosis.md) | D 的 A/B 自主记录 | 在 D 完成后定位首个偏差 |
| R40 | WAITING | — | [预登记](manifest.json) | 真实归因、单一候选、D/V 首试 | 根据 R39 选择一个因素 |
| R41 | WAITING | 0916d06 离线 | [客户端](clients.md#托管-kvm-客户端实测)、[只读核验](joint.md#只读文件控制) | F、正式三端预检、T、终验 | 核实正式同条件权限映射 |

## 恢复检查

- 2026-12-27 [文件写入和拒绝](edits.md#回执复核)4/4，已与[四端读取](joint.md#只读文件控制)8/8 交叉核对，程序、源码、HTTPX 输入和 Git 身份一致。`python3 -IB benchmarks/clients/check_joint.py` 通过。六组本地回归 31、208、99、12、15、3 共 368 项通过。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 退出 1，PARTIAL，正式 0/24，未决请求、预留和支出均为 0。最新公开分支 2b68564，main 仍为 e141623。未部署正式传输，未建立正式账本。

- 2026-12-27 新增[原生授权写入与拒绝](edits.md)，只用全新 HTTPX 副本和合成响应。公开分支 2b68564 仅启动这组预检。六组本地回归 31、208、98、12、15、3 共 367 项通过。无客机完整回执前不计实测通过。

- 2026-12-27 [托管 KVM 只读文件控制](joint.md#只读文件控制)8/8，本地 `python3 -IB benchmarks/clients/check_joint.py` 独立核验 12 个模拟交换，未决 0。新控制不解决主动连接被拒，未验证通用执行或写入交付。用户确认保留公开临时分支，不改 main。未创建私有仓库，未获正式试次远端传输授权。总检查 PARTIAL，真实消耗及预留 ¥0，24 个首试均缺失。

- 2026-12-27 [0916d06](joint.md#只读文件控制)独立进行项目核验、四端读取及原生 μ 审批预检。旧套接字结果保留失败。公共分支没有私有模型传输，正式账本、V/T 未外发。

- 2026-12-27 [跨时段结算](meter.md#跨时段共用一个账本)保留单窗口兼容性，支持预登记同价时段，测试覆盖跨段延长、改序和不正确的费用归属。六组本地回归 31、208、87、12、15、3 共 356 项通过。总检查仍为 PARTIAL。真实窗口未登记，未派发。

- 2026-12-27 [453538c](joint.md#首次联验与诊断)仍在 Codex 因连接拒绝而停止。未放宽权限。新增[通用 μ 入口](clients.md#独立审批的-submission-入口)，本地 A/B 导出源码分别编译链接通过，未启动项目。六组本地回归 31、207、86、12、15、3 共 354 项通过。尚缺真实任务隔离和交付验证。

- 2026-12-27 [首试准入和关账](meter.md#正式首试的证据与账本)复用总检查与唯一账本。`python3 -B benchmarks/test_verify_goal.py` 31 项，`(cd benchmarks && python3 -B -m unittest goal.test_goal.JournalTests goal.test_attempt)` 17 项通过。临时账本模拟不代表已部署服务。本地仍无正式账本，首试 0/24。

- 2026-12-27 [同机诊断](joint.md#首次联验与诊断)确认工具入口在用户命名空间中误判文件所有者。453538c 在同一公开临时分支复核，保持 Codex 原只读配置。仅合成控制，未产生正式事件。

- 2026-12-27 [派发审核](meter.md)改为在预留之前传入待外发的不可变字节，须带回对应摘要。先复现仅传摘要导致审核看不到尾部变化，再跑 `(cd benchmarks && python3 -B -m unittest goal.test_meter goal.test_transport goal.test_mu_chat)` 和客户套件，37 + 73 项通过。未据此授予出站权限。

- 2026-12-27 [试次原始时限](meter.md#试次原始时限)在预留事务中核对，重开账本不能延长试次。六组本地回归 30、201、73、12、15、3 共 334 项通过。合成账本与正式预算隔离，真实支付和预留仍为 0。总检查 PARTIAL，24 项首试缺失。

- 2026-12-27 工作盘与客户预检已分别完成并保存至 f9c6b99、ca93e2f。新增[同机只读联验](joint.md)，本地 6 组离线测试共 330 项通过，其中 71 项客户控制。GitHub 在 [f97a0e1](https://github.com/husleng24/mu-harness/actions/runs/52056129958) 使用同一个临时分支，仅运行一次新的 D1 联验。前六个项目检查完成，第七项 Codex 未生成回执，整组失败。改用固定分类定位，在 [e648ff5](https://github.com/husleng24/mu-harness/actions/runs/52057005864) 复核。总检查 PARTIAL，未登记正式二进制，未派发。

- 2026-12-27 [51dda96 受控客户端](clients.md#托管-kvm-客户端实测)通过 8/8，12 次虚构核销均相符。[全仓独立控制](amd64.md#httpx-全仓工作盘及进程回收)本地 f9c6b99。六组离线回归 309 项通过。已核对[公开费率](meter.md#2026-12-27-服务复核)，没有正式服务调用。还须在同一环境中联合核对客户端、项目程序、受信控制及交付权限。用户批准的 GitHub Actions 仅限离线预检。

- [D1 全仓工作盘和清退](amd64.md#httpx-全仓工作盘及进程回收)在 2fecacd 的独立 KVM 作业实测通过。该批客户端预检因 bubblewrap 下载地址失败，未启动客户进程。原因和独立复测见[客户端记录](clients.md)。尚无同客机端到端结果。

- 2026-12-27 [私有题单恢复](preparation.md#恢复时只取已核对的题单)只读核对 9/9，未读取 V/T 映射。当前判题回执在 907a9ea，授权、计划和模型计量无变化。新增客户端与全仓预检在本地准备，未改变已验收产品版本。

- 2026-12-27 用户暂停时取消了 b8c4c9f 的任务，保留前两题完整回执。恢复时 9687d58 仅重做 Eicrud 对照。[六项 KVM 结果](trials.md#托管-kvm-对照回执)全部符合预期。当前校准 3/3，正式派发 0/24，未决 0。用户又批准同一公开临时分支的必要 A/B 构建源码、无凭据客户端与公开 D 题项目隔离预检，不含正式账本、私有材料、V/T 或付费。

- 2026-12-27 [单试次传输](clients.md#单次试验的客户端传输)离线测试 40 项通过。账务检查版本 43d46fc。当前客机帧已变更，历史 ARM 结果只适用于旧探针。此时尚未将客户端或产品代码加入判题分支。

- 2026-12-27 恢复后按[授权和预留复算](meter.md#授权和预留的独立复算)修正总检查，89 项离线回归通过。未建立正式请求账本，余额 ¥30。工作树内各层 .DS_Store 属于本轮工作之外的未跟踪文件，保留不动。

- [临时分支和复验说明](trials.md#2026-12-27-公开判题分支)。[首个 runner](https://github.com/husleng24/mu-harness/actions/runs/52031551461) 和[第二个 runner](https://github.com/husleng24/mu-harness/actions/runs/52031735508) 均在镜像元数据下载时停止，没有启动题目。第二次在约 1.5 秒内尝试第五次读取，下载工具退出 1，未取得 HTTP 状态码。依据 [ECR Public 配额](https://docs.aws.amazon.com/AmazonECR/latest/public/public-service-quotas.html)将匿名读取改为串行间隔一秒，无法据此断定前两次的失败原因。[第三次运行](https://github.com/husleng24/mu-harness/actions/runs/52031920263)使用 0cf8109，16 个导出文件已与本地逐字节核对。核对 42 个层、KVM 自检及 D1 原盘成功。D1 空操作启动在客机报告网络前退出，未取得计数。失败日志摘要 58b9a1bd771a55f858a313324b87c06c9f90231b005a29696730c48ab5aa1846。
- [bcb7da5](https://github.com/husleng24/mu-harness/actions/runs/52032388192) 令自检盘使用与判题相同的 0400 权限。诊断区分模拟器错误、退出通道和计分，禁止输出客机原始文本。没有放宽启动串、时限或计数。此次在第一项公开镜像元数据读取时收到 TOOMANYREQUESTS，未启动客机。[后续运行](https://github.com/husleng24/mu-harness/actions/runs/52032582021)使用 a9d2703。下载、自检和 D1 工作盘复核通过。D1 空操作启动期间出现 Permission denied，QEMU 退出 1，没有客机网络或判题回执。失败日志摘要 0443c3b028084b806764b42c569c88ba9da31c6d5a1ddcbaa0cf2606f3e18ba2。
- [0b5cc62](https://github.com/husleng24/mu-harness/actions/runs/52032982073) 尝试按 kvm 组运行，sudo 在切换身份的预检中要求密码，未启动题目。后续使用[现有用户与设备所有权规则](https://github.com/husleng24/mu-harness/actions/runs/52033082052)。两次启动失败的已知错误文本按当时启动器复算均与登记摘要一致，见[故障核对](amd64.md#托管-runner-上的-kvm-权限)。

- 本地已停止判题并卸载 QEMU 10.0.0，清理镜像、虚拟盘、系统包和客户端缓存。现有双平台证据是卸载前取得的。不要在 Mac 自动恢复客机或在宿主执行题目。当前 amd64 客户端预检见[记录](clients.md#linux-x86_64-客户端准备和本机停止记录)。

- 本轮[授权](approval.json)总上限 ¥30，已用 ¥0，余额 ¥30。派发、预留、待核销、未决交付均为 0。R33 不沿用。控制进程未继承 MU_DEEPSEEK_API_KEY，交互式登录 shell 可见，仅检查是否存在。未建立正式请求账本。2026-12-27 用户另准临时分支 bench/r34-controls-01 上的三题六次离线判题，复用 deep-swe.yml。不含密钥、保留题、私有记录、模型调用或产品分支推送。
- 受限入口 B 为 586636e，双平台共 38 个真实场景通过。A、B、Pi、Codex 的合成模型传输再验 8/8。μ 原生传输先单独模拟 6 次，再接入 Pi、Codex 后共同模拟 12 次，逐次预留和核销均相符。690aad6 已核对[提交采集与独立重建](collection.md)。首次试跑的旧脚本回执已因摘要不符被拒绝。两台新客机复验 [HTTPX 无关提交](evidence/d1-delivery.json)，原测试 1404/1404、新增 0/108、奖励 0，符合预期，不计为自主试次。f347310 的六组离线回归 239 项通过。当前产品路径和正式客户评测的边界见[报告](report.md)与[传输记录](clients.md)。
- [九套镜像](evidence/registry.json)的 64 个不同层均完成双摘要校验。[九题工作盘复核](evidence/observations.json)9/9。首次第 7 项因同时保留两份盘空间不足中止，30611a0 改为完整流式比对并从空目录复验成功。V/T 继续密封，准备方保留私有草稿，公开清单只登记总摘要。
- [D1](evidence/a-d1.json) 和 [D2](evidence/a-d2.json) 空操作、参考解均为 0/1，旧测试 1404/1404 与 132/132。[D3](evidence/a-d3-rejected.json)解决 MongoDB 日志轮换后仍为 0/0，旧测试分别为 94/168、161/168。[追加诊断](evidence/d3-diagnostic.json)为 167/168、155/168，最后一次发现 13 项超时。保留原始时限和计数，不替换首试。当前 Mac 的 x86 模拟器仅支持 TCG，显式 KVM 已验证拒绝，当时未验证正向。[显式工作盘](amd64.md)已在 TCG 合成夹具确认初始可用 20 GiB，11 项启动检查通过，尚未验证完整题库任务挂载。
- 5a09796 将工程 Release 与正式试次启动程序分列。A、B 已验证 aarch64 发行程序，x86_64 试次程序和驱动尚未部署。f347310 按 690aad6 重新生成并核对三题各两份判题程序及启动镜像。六份原始日志按历史程序可复算，按现程序全部被拒绝。D1、D2 原通过只作历史，D3 原失败保留。当时三题合格校准为 0/3，本机 TCG 复核只完成 D1 空操作，参考解阶段按用户要求中断。[中断记录](evidence/local-tcg-stop.json)不计入完整控制。见[复核记录](report.md#正式试次启动程序和判题校准复核)。
- 总检查返回 1，PARTIAL。24 个首试均缺失。没有可做采纳判断的候选，不得从旧失败推断当前原因。产品改动保留在本地。临时验证分支从公开 main e141623 单独准备，之后按新增授权扩展无凭据预检。

先执行 `git status --short --branch`、`git worktree list`、`git rev-parse HEAD`，再核对受保护的审批、试次与待定请求。下一条安全命令为 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`。继续核对真实工具的权限映射、独立批准的提交、只读采集及新客机判分。不能把文件读写或独立采集控制视为已经覆盖自主提交。正式运行还需同端权限、生产传输、身份、工作盘和时限证明。核实本地账户、费率、服务窗口与执行位置后方可冻结计划与唯一账本。任何条件不足不得派发。
