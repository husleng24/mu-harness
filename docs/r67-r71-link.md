# R67–R71 单次连接

连接只运送受信控制器已经授权的数据。题目放行、计费预留、响应核销、逐动作和导出审批、工作区约束和独立判题各自由对应控制器负责。连接关闭不代表题目通过。

## 离线回归与一次性身份

在仓库根目录用 Python 3.11 或更新版本和 OpenSSL 运行。测试只使用临时身份、内存及本机回环。

```sh
(cd benchmarks && python3 -BS -m unittest -v r67_r71.test_link)
(cd benchmarks/clients && python3 -BS -m unittest test_channel_fixture test_study_tls test_channel_test test_channel_segments)
```

Mac 以 `umask 077` 创建全新 0700 目录后导出证书摘要，私钥留在 Mac。

```sh
(cd benchmarks && python3 -BS -c 'from r67_r71.link import identity; from pathlib import Path; import sys; print(identity(Path(sys.argv[1])))' "$private")
```

经授权的工作流只接收这个公开摘要。Linux 非 root runner 需要同样的 Python 和 OpenSSL、`benchmarks/r67_r71/link.py`、`benchmarks/clients/{channel_fixture,channel_test,study_tls}.py` 及受信 worker。runner 使用另一全新 0700 目录，里面先只放可执行的 `cloudflared`。复用 `channel_test.serve` 校验长度与 SHA-256 并启动临时 Quick Tunnel。传输层可见连接元数据。

`link.runner(folder, run, pin, worker, count=n)` 原子生成 `ready.json`。只将这个文件作为短期就绪工件，禁止上传目录、私钥、隧道日志或题目。Mac 独立核对仓库、受信的工作流和提交、触发者、作业身份、唯一运行编号及首次尝试，再将就绪文件放入本次私有目录。两端使用同一十进制运行编号字符串。Mac 的 `linked_host.connection` 校验就绪记录，内层 `study_tls` 双向验证证书，校验运行编号、方向、序号和双端关闭。退出后双方删除本次目录，包括被中断的作业。

## 接线与停止条件

- `link.calibrations(folder, run, bundles)` 返回有序私有回执列表和关闭证明。输入是 1 到 36 个不同的单题 bytes 或按顺序各调用一次的无参读取函数。一个 worker 必须先回收该题独立客机才能返回，校准禁止模型和审批事件。
- `link.desktop(folder, run, kind, bundle, **callbacks)` 返回单份私有回执和关闭证明。两种调用只允许在一条新连接上选其一。worker 签名为 `worker(kind, bundle, session) -> bytes`。仅 `trial` 在 `session.admit(launch)` 获准后进入模型和审批阶段。按顺序调用 `session.exchange(seq, body)`、`session.authorize(item, digest)`，需要导出时再单独调用一次 `session.export(diff)`。
- Mac 回调 `admit(launch)`、`authorize(item, digest)`、`export(diff)` 须返回明确布尔决定。`exchange(seq, body)` 仅在真实上游成功且已核账时返回原始响应 bytes。不得将凭据或账本传入 runner。传输最多容纳 70 次模型请求和 560 条动作审批，具体限额由客户端和受信账本独立执行。
- 单包上限 192 MiB，导出 64 MiB，回执 16 MiB，按 1 MiB 分片并核对总长和摘要。单次模型消息和审批记录各至多 1 MiB。旧端点仅允许对已保存密文分段补读，不得重放应用事件。工作期间每 4 秒允许一次空轮询，300 秒无通信或 5 小时连接到期终止。单题时限和费用上限另计。
- 双方须取得一致的关闭证明。中断、异序、重复、未知审批、越界、回收失败或无法核对时，停下并保留独立核账所需记录。不得从本模块自动重启试次。

## 校准客机

以下命令只允许在已授权的非 root Linux x86_64 KVM runner 使用。CLIENT 目录须提供已锁定的内核、Debian 包和隔离工具。需要 QEMU、patchelf 和 `tests/guest/amd64` 的安装支持。在开始任何候选之前，用无私有材料的 `cases_demo.example` 包验证同一入口。

```sh
python3 -IBS benchmarks/r67_r71/calibration.py "$client" --synthetic "$fixture"
python3 -IBS benchmarks/r67_r71/calibration.py "$client" --link "$folder" "$run" "$pin" "$count"
```

内核和工具链校验一次。匿名内存镜像每题附加一个只允许 root 读取的包，启动独立无网客机，退出即清除后缀。客机先核对依赖版本，普通工作区与参考改动各用两个新租约检查目标测试与旧测试。每次检查最多 120 秒，整次启动上限 900 秒，控制台上限 1 MiB。单题回执包含 `bundle_sha256`、`pins`、`cleanup` 与 `controls`。导入、构建或测试无有效结果时，在确认租约和客机已回收后仅以 `error` 代替计数。既不采纳该题，也不假定下一题失效。隔离、清理、绑定或通信未确认则终止作业。

## 正式 μ 客机

`trial_console.SOURCES` 列出除产品与运行时外的源文件。沿用 `matrix.base_image(..., install=True)` 与 `boot.command(..., kvm=True)`。镜像装入 `/job` 的 `trial_console.JOB`、`/suite` 的 `r67-trial\n`、`/privileged` 及 root 独读的 `/trial`。禁止加入判据、参考解或真实模型凭据。第一串口仅供 runner 在私有内存中确认 `matrix.complete`，第二串口使用独立无缓冲管道。不要启用 `/stdio`。runner 在总截止时刻前调用 `trial_console.serve(proc.stdout, proc.stdin, session, deadline)`，核实退出、清理及回执后才允许把私有结果送回 Mac。

`/trial` 是 `cases._encode` 编码的单个对象，字段为 `case_sha256`、`input_sha256`、`deps_sha256`、`task`、`requests`、`max_tokens` 和 `payload`。最后一个字段是 `cases_assets.pack_client` 的标准 Base64 编码。只读依赖位于 `/deps`，隔离检查提供 `PYTHONPATH=/deps`。三端需要相同的项目说明。授权前检查启动配置、输入、安装产品、接线后的二进制和源码清单。客机只在外部审批通过后以 `mu run` 启动本题，最长三小时，账本可进一步缩短。

回执是最多 16 MiB 的私有 JSON，包含 `launch`、`exit`、脱敏的 `trace`、已发布的原始 `observations`、逐次修改的 `changes` 和 `delivery`。每次增量携带请求号、前后工作区摘要与变更文件，文件值为模式和 Base64 内容的二元数组，删除值为 null。导出另行审阅，只在复原确认后返回补丁。审批和交付时刻使用自启动记录起的单调纳秒。没有裁判复核时 `trace.review` 为空，禁止据此认定完成。原始回执禁止公开或发给客户端，独立判题只接收所需增量及交付记录。

在本地可无权限复查控制流、短写与错误路径。这些测试不代替 KVM 实测。

```sh
(cd benchmarks && python3 -BS -m unittest -v r67_r71.test_calibration r67_r71.test_trial_guest)
```
