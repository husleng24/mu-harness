# μ A、B 的原生文件写入与拒绝预检

[只读回执](joint.md)不能证明文件修改已经获得批准或落到了工作盘。这个单独的控制只在一次性、无网络、无凭据的 Linux x86_64 客机内使用固定 HTTPX 输入。每次启动都重新生成题外的测试数据。不涉及实际解题，不授予命令、Git 提交和真实交付权限。

[工作盘脚本](../../../benchmarks/clients/edit_work.sh)先从只读输入盘恢复项目，将原始目录单独挂成只读。A 和 B 各自使用两份全新的副本，先拒绝后批准。不同副本拥有各自的目录，命令入口只能退出失败。只有受信驱动可以对任务启动、写入新文件和读取文件分别给出决定。客户以普通 UID 运行相同的 [Submission 程序](../../../benchmarks/clients/attempt.c)。客户端不持有脚本、凭据或目录管理权限。

[合成回复](../../../benchmarks/clients/edit_fixture.py)第一轮只给出用 `write_file` 独占创建 `.mu-control-note` 的请求。内容包含该次控制的随机值。写入投票必须对应原始参数。第二轮根据实际反馈核对拒绝或修改的内容及持久化标志，才请求 `read_file`。第三轮分别核对读取失败的错误码或完整读回内容。三轮均要求正确的请求关联。受信端逐次核对观察、原生终止和关闭状态。只有独立的磁盘检查能够证实确实没有新增文件。

[冻结检查](../../../benchmarks/clients/edit_job.py)在客户退出、写入别名卸载、工作盘同步、卸载并以只读方式重新挂载后比较全部相对路径、类型、模式、链接目标和文件摘要，覆盖 `.git`。拒绝组应无差异，批准组只允许增加预期的单链接普通文件，内容必须完全相同。此控制未启动项目程序、提交改动、重跑判题器或进入付费计量。不能由此推断三端实际执行权限一致。

## 复现

[托管作业](https://github.com/husleng24/mu-harness/actions/runs/52059270742/job/160968257494)使用临时分支 2b68564。仅在标准 GitHub 托管 runner 使用专用的临时目录，不在 Mac 或开发宿主直接执行客机程序。

```sh
set -eu
umask 077
private=$(mktemp -d "$RUNNER_TEMP/control.XXXXXXXX")
trap 'rm -rf -- "$private"' EXIT
mkdir results
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/clients/runner_joint.py --edits "$private" results/edits.json
```

本地纯离线入口 `(cd benchmarks/clients && python3 -B -m unittest test_edit_job test_edit_fixture)`。包括拒绝组误写、批准组漏写、内容和权限漂移、软链接、特殊文件、审批关联、错误反馈、缺少冻结和清理标志。工作盘脚本通过 `sh -n benchmarks/clients/edit_work.sh`。
