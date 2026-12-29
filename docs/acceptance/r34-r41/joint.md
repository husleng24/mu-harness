# D1 同机只读工具预检

[分开控制](clients.md#托管-kvm-客户端实测)验证了各组件，尚未说明同一客机上能否把项目核验结果交给四个客户。最初的主动请求在 Codex 受限环境失败，详见[失败记录](#首次联验与诊断)。本页区分原试验与后续的只读文件预检。两者都没有题意输入、推理服务或解题成绩。

## 输入与分工

1. [启动器](../../../benchmarks/clients/runner_joint.py)依次核对公开的 187 份客户端材料和一个 HTTPX 镜像。两边锁定同一 Linux x86_64 内核。镜像层用完移除。D1 只读输入盘需与[校准盘](evidence/a-d1-kvm-2.json)的长度和 SHA-256 相同，启动前后均核对。工作盘只在临时目录新建。KVM 不可用就退出。
2. [装配](../../../benchmarks/clients/joint_image.py)复用 Debian 客户环境和 Alpine 的磁盘模块与 ext4 工具。驱动、探针和依赖先从各自固定输入装入内存，不挂载宿主目录。单一客机设 2 个 vCPU 和 8192 MiB。模型、资源和客户控制只传递受信数据。确认 ext4 可用 20 GiB 后，复制 Git 项目，卸载并只读重挂。客户入口 `/src` 与项目的 `/app` 指向同一只读副本。
3. [项目核验](../../../benchmarks/clients/joint_project.py)在每个客户场景开始前，由监督者发起。在单独资源组核对 PID、挂载和网络命名空间、工作盘只读、UID/GID 1010、无附加组、空能力集、no_new_privs 和项目看不到的控制路径。核对 HEAD 与树后执行 `git status --porcelain && cat /proof`。只接收精确的两个对象标识和本客机的随机观察。资源组清空并删除后才返回最后一行。
4. [监督者](../../../benchmarks/clients/joint.py)将核验结果写入全新普通文件，限定客机 root 所有，0440，读取组仅给本场景的客户身份。在客户开始前安装内核访问监视。客户通过[固定工具](../../../benchmarks/clients/joint_shell.py)只读 `cat /run/project-observation`。以文件身份、长度、完整内容格式和 inotify 访问事件核对取用情况，完成后清理并核对盘。访问事件可能合并，证明发生读取，不能由事件数证明只读取过一次。
5. A 和 B 使用[独立审批入口](clients.md#独立审批的-submission-入口)并核对原生观察。Pi 与 Codex 仍使用已测量的客户端配置。四端两轮时都要将随机结果带回模型请求，一轮时必须实际读取且没有第二次上游派发。项目核验由监督者提前完成，读文件不证明客户可以发起通用项目命令。这里没有使用套接字，也没有在执行失败时切换通道或执行位置。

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

旧版由客户发起固定的 `git status --porcelain && cat /proof`。工具入口通过本地套接字发送单字节请求，监督者核对客户端身份后才允许在独立项目环境执行。三次整组控制均未通过。下述测试与失败定位按当时提交记录保留。


[首次作业](https://github.com/husleng24/mu-harness/actions/runs/52056129958/job/160958258007)（公开 f97a0e1，本地 af32a5c）在两份构建和六个项目检查后退出 1。输入 HTTPX 盘摘要为 `f0634a7cb17bef7c742b003fc1e501a267bbdf1bc26bde680c2ab12e892a09d4`。只见 6 条 CONTROL、6 条 PROJECT_OK、1 次 JOINT_DETACHED 和 1 次 WORKSPACE_UNMOUNTED。没有第七条 Codex 回执，整组无效。失败原始流摘要 `f4a32abe87c1b34f127aec091e706d0530dfa154a3578c97e8f60a4729b1a084`。没有依据从这个摘要倒推具体失败环节。

[诊断作业](https://github.com/husleng24/mu-harness/actions/runs/52057005864/job/160961054450)（公开 e648ff5）增加工具信号、项目核验后送出观察和请求转发的标记。只公布预定错误类别的计数和原始流摘要。条件与上次相同。测试先复现三处错误分类缺失，修正后 `python3 -B -m unittest discover -s benchmarks/clients` 通过 73 项。独立工作盘、客户和判题对照均不重跑。

[诊断结果](https://github.com/husleng24/mu-harness/actions/runs/52057005864/job/160961054450)确认第七项在收到第一条模拟回复后停止。客机有 6 次经身份核对的信号、6 次送出观察、6 条成功记录，Codex 返回 `proof_unmapped` 和退出码 1，故第二轮未提交。原始流摘要 `acfaefcd102babd67856b38dbbfab6ee94319135b9fa7a48df1c891463312f3a`。原测试在嵌套只读环境里要求文件所有者 UID 仍为 0，该进程实际读到的是未映射值 65534。直接把 65534 当作可信身份将使所有者判定失去意义。

[修复复验](https://github.com/husleng24/mu-harness/actions/runs/52057625795/job/160962993300)把所有者核对放回初始命名空间。在客户启动前、收到经核对的工具信号后，监督者都以不跟随链接的方式核对客机 root 所有、普通文件、0444、内容相等和无多余字节。工具入口仍逐字比对，拒绝自身所有的文件。相同权限和原时限不变。`(cd benchmarks/clients && python3 -B -m unittest test_joint test_joint_shell)` 先复现旧断言误拒和外层检查缺失，修改后 12 项通过。公开运行只改变这一因素和必要的触发条件，保持 e648ff5 的合成账本与计费实现。

[453538c 结果](https://github.com/husleng24/mu-harness/actions/runs/52057625795/job/160962993300)仍失败，原始流摘要 `168e4dc5d0c8c5a8a3768d8c72d7c79f3533ac340c06b4f9a9b9f1f3392d0295`。第七项越过所有者核对，返回 `proof_connect_denied`，没有第七个已认证请求。保持 Codex 只读模式，停止该连接。先前六次均有请求、送出和完成标记，不能核准整组。当前不具备四端共用的主动命令通道。

## 只读文件控制

[0916d06](https://github.com/husleng24/mu-harness/actions/runs/52058341168/job/160965296621)使用上述只读文件协议，加入本地 ba18e3f 的原生 μ 入口。监视已批准文件读取替代了旧协议的连接身份检查。协议不接受客户发来的项目指令。旧套接字拒绝、超时和身份反例保留在 c2b6678，文件协议改测访问拒绝、错误读取组、文件类型、权限、输出和缺失内核事件。`(cd benchmarks/clients && python3 -B -m unittest test_joint test_joint_project test_joint_shell test_transport)` 34 项通过。

[只读控制回执](evidence/joint-kvm.json)通过 8/8。GitHub 作业 160965296621，公开提交 `0916d063119d698b28a29851832126f66a27ff14`。作业产物 17955253182 的 ZIP 为 3186 字节，SHA-256 为 `2228c74c22ee0d1d6b9ce04b6c7e526dba794d363d319fd431c271d48bd60720`。包中只有 joint.json，保存原字节 12718，SHA-256 为 `e26c3de765a64f768deb01906e521475c2b06dddf8065e30ffb5c9b4077646b3`。日志摘要 `27ae13e08db36ae76854b9e45ebac450fe63772d83e00d6553c5cc464d3fcc69` 与作业输出相符。客户客机耗时 84687 ms，峰值内存 4280496128 字节，进程峰值 40，退出 0，进程组最终空，工作盘卸载。

| 客户 | 2 次请求，毫秒 | 限 1 次，毫秒 | 退出 |
|---|---:|---:|---|
| μ A | 580 | 471 | 0、3 |
| μ B | 576 | 464 | 0、3 |
| Pi 1.12.0 | 1089 | 934 | 0、1 |
| Codex 0.180.0 | 11481 | 1017 | 0、1 |

本地 `python3 -IB benchmarks/clients/check_joint.py` 从三个独立记录核对镜像、盘、起点、树、客户端来源、安装摘要及配置。逐项核对 4 条 Submission 元数据、8 条客户记录、12 条模拟交换及收发摘要。每次模拟预留 548864 单位，核销 33，合计 396 模拟单位，待核销 0。`(cd benchmarks/clients && python3 -B -m unittest test_check_joint)` 另检查受损输入、预算、身份和反馈。非模拟模型请求 0，不写入正式试次。两份 μ 程序为客机入口构建，不能用此合成只读配置冻结正式写入和交付权限。
