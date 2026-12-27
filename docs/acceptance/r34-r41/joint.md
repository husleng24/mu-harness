# D1 同机只读工具预检

[两组分开的控制](clients.md#托管-kvm-客户端实测)没有覆盖项目进程与模型传输在同一个客户操作系统中同时运行的情形。本项验证一个更窄的结论。给定客户端收到的指定只读命令，执行它的进程能否读取完整的 D1 仓库，同时看不到受信模型端点、凭据、外层命令选择和回收设施。真实客户端和真实 Git 配合合成模型。没有题意输入、推理服务或解题成绩。

## 输入与分工

1. [启动器](../../../benchmarks/clients/runner_joint.py)依次核对公开的 187 份客户端材料和一个 HTTPX 镜像。两边锁定同一 Linux x86_64 内核。镜像层用完移除。D1 只读输入盘需与[校准盘](evidence/a-d1-kvm-2.json)的长度和 SHA-256 相同，启动前后均核对。工作盘只在临时目录新建。KVM 不可用就退出。
2. [装配](../../../benchmarks/clients/joint_image.py)复用 Debian 客户环境和 Alpine 的磁盘模块与 ext4 工具。驱动、探针和依赖先从各自固定输入装入内存，不挂载宿主目录。单一客机设 2 个 vCPU 和 8192 MiB。模型、资源和客户控制只传递受信数据。确认 ext4 可用 20 GiB 后，复制 Git 项目，卸载并只读重挂。客户入口 `/src` 与项目的 `/app` 指向同一只读副本。
3. [客户端工具入口](../../../benchmarks/clients/joint_shell.py)只在这台客机内为合成命令配置。由实际客户进程发起一次 `git status --porcelain && cat /proof`。仅接受预先约定的命令和参数形式。入口通过本地套接字请求一次固定检查。协议只传递单字节请求，不能指定程序、参数或身份。监督者检查内核提供的进程身份。客户端的原有只读配置和请求数限制仍生效。
4. [项目执行](../../../benchmarks/clients/joint_project.py)在单独的资源组使用独立 PID、挂载和网络命名空间。检查命名空间标识、项目根、只读工作盘、普通 UID/GID 1010、无附加组、空能力集和 no_new_privs。看不到模型驱动、指令文件、客户目录、回收设施或控制台。先核对提交与树，再用项目镜像的 Bash 和 Git 执行固定命令。输出须正好是已登记的两个对象标识和本次的随机观察。资源组清空并删除后才能返回观察。
5. [监督者](../../../benchmarks/clients/joint.py)逐个启动 A、B、Pi 和 Codex。两次额度时，客户需将本次执行的随机观察带回下一次请求。一次额度时，每端都要有执行证据且不能多一次上游请求。结束时核对挂载、工作盘、客机进程组、模拟账务和输入盘。输出原文不进入公开日志。任一环节失败不能记录整组通过。

临时分支复现命令仅适用于已批准的专用 Linux x86_64 托管 runner。不得在宿主直接执行工作盘脚本。

```sh
set -eu
umask 077
private=$(mktemp -d "$RUNNER_TEMP/control.XXXXXXXX")
trap 'rm -rf -- "$private"' EXIT
mkdir results
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/clients/runner_joint.py "$private" results/joint.json
```

## 结论边界

固定命令是事先批准的反馈夹具。独立的项目身份、只读输入和固定动作可以在不代理任意命令的条件下复核。客户并未获得通用命令通道、可写项目、Git 提交或交付许可。本控制不证明外部客户端的一般工具权限等价。正式试次仍须验证实际授权映射、同条件写入、提交、冻结和独立判分。

## 首次联验与诊断

[首次作业](https://github.com/husleng24/mu-harness/actions/runs/52056129958/job/160958258007)（公开 f97a0e1，本地 af32a5c）在两份构建和六个项目检查后退出 1。输入 HTTPX 盘摘要为 `f0634a7cb17bef7c742b003fc1e501a267bbdf1bc26bde680c2ab12e892a09d4`。只见 6 条 CONTROL、6 条 PROJECT_OK、1 次 JOINT_DETACHED 和 1 次 WORKSPACE_UNMOUNTED。没有第七条 Codex 回执，整组无效。失败原始流摘要 `f4a32abe87c1b34f127aec091e706d0530dfa154a3578c97e8f60a4729b1a084`。没有依据从这个摘要倒推具体失败环节。

[诊断作业](https://github.com/husleng24/mu-harness/actions/runs/52057005864/job/160961054450)（公开 e648ff5）增加工具信号、项目核验后送出观察和请求转发的标记。只公布预定错误类别的计数和原始流摘要。条件与上次相同。测试先复现三处错误分类缺失，修正后 `python3 -B -m unittest discover -s benchmarks/clients` 通过 73 项。独立工作盘、客户和判题对照均不重跑。

[诊断结果](https://github.com/husleng24/mu-harness/actions/runs/52057005864/job/160961054450)确认第七项在收到第一条模拟回复后停止。客机有 6 次经身份核对的信号、6 次送出观察、6 条成功记录，Codex 返回 `proof_unmapped` 和退出码 1，故第二轮未提交。原始流摘要 `acfaefcd102babd67856b38dbbfab6ee94319135b9fa7a48df1c891463312f3a`。原测试在嵌套只读环境里要求文件所有者 UID 仍为 0，该进程实际读到的是未映射值 65534。直接把 65534 当作可信身份将使所有者判定失去意义。

[修复复验](https://github.com/husleng24/mu-harness/actions/runs/52057625795/job/160962993300)把所有者核对放回初始命名空间。在客户启动前、收到经核对的工具信号后，监督者都以不跟随链接的方式核对客机 root 所有、普通文件、0444、内容相等和无多余字节。工具入口仍逐字比对，拒绝自身所有的文件。相同权限和原时限不变。`(cd benchmarks/clients && python3 -B -m unittest test_joint test_joint_shell)` 先复现旧断言误拒和外层检查缺失，修改后 12 项通过。公开运行只改变这一因素和必要的触发条件，保持 e648ff5 的合成账本与计费实现。

[453538c 结果](https://github.com/husleng24/mu-harness/actions/runs/52057625795/job/160962993300)仍失败，原始流摘要 `168e4dc5d0c8c5a8a3768d8c72d7c79f3533ac340c06b4f9a9b9f1f3392d0295`。第七项越过所有者核对，返回 `proof_connect_denied`，没有第七个已认证请求。保持 Codex 只读模式，停止该连接。先前六次均有请求、送出和完成标记，不能核准整组。当前不具备四端共用的主动命令通道。
