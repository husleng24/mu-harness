# R34 客户端提交采集

[collect.py](../../../benchmarks/goal/collect.py) 生成一次性 Linux 客机内运行的 Bash 脚本，并读回供[独立判题](schema.md#独立核对客户端提交)使用的交付物。驱动必须先确认客户进程及其子进程全部退出、仓库快照已独占且只读，起点 `identity["head"]` 来自事先核验的干净磁盘。任一条件未证实就停止。脚本不能自行证明这些条件。

在无网络、无凭据的采集客机内，由驱动以非特权用户、空环境、关闭的标准输入运行下列 `argv`。使用可信的 Bash、Git 和含 sha256sum 的系统工具。驱动执行任务规定的采集时限（当前 D 为 300 秒）及客机资源限制。快照挂载到 `/app`，在快照外为这次调用新建仅采集者可用的 `/private-out`（0700）。目录不可复用。

```python
base = identity["head"]
argv = ["/bin/bash", "-eu", "-c", collect.script(base), "collect", "/app", "/private-out"]
```

只支持完整的 SHA-1 普通仓库，要求本地 `.git/objects`，不支持链接工作树或共享对象库。采集脚本从客户仓库读取实际 HEAD，在私有临时裸仓库中直接读取对象，核对起点和 HEAD 的类型、祖先关系与树。它不暂存文件、不签入、不创建提交，也不采用客户暂存区或工作树计算差异。通过后只为 `base..HEAD` 建包，核对包和唯一 HEAD，再对两个已确认的提交运行二进制差异并取 SHA-256。写回执前重读 HEAD，变化即停止。

仅从受信通道接收已确认的脚本退出码，以及本次输出中的 `collection/receipt.json`（最多 1024 字节）和成功时的 `collection/candidate.bundle`（最多 8 MiB）。传输端也要执行上述长度限制，保留这两条相对路径，将文件放入全新的私有目录 `private`。不传输临时裸仓库、日志或 `partial`。临时包最多写入上限加一个字节以识别溢出。脚本退出码为零只说明有可解析的结果。

```python
delivery, bundle = collect.read(base, confirmed_returncode, private)
program = grade.job(cache, archive, name, "commit", delivery=delivery, bundle=bundle)
# Run program in a fresh independent grader with its pinned input disk to obtain raw.
proof = grade.commit_receipt(raw, cache, archive, name, delivery, bundle, identity)
```

`collect.read` 按 `grade.commit_script` 的入参合同校验包长、摘要和标识。只有独立判题客机重建差异并核对成绩后才能形成证据。遇到 `collect.Unavailable` 时记录 `str(exc)`，停止交付，不改用工作树或代为提交。

| 原因 | 含义 |
| --- | --- |
| `no_commit` | HEAD 等于起点，暂存和未跟踪文件不计入 |
| `empty_commit` | 有新的后代提交，但最终树等于起点，包括完全回退 |
| `non_ancestor` | 起点不是最终提交的祖先 |
| `bundle_capacity` | 完整提交包超出上限，禁止截断交付 |
| `execution_failed` | 退出未确认、命令失败、对象缺失、传输不完整或回执不一致 |

超时、采集进程异常退出或没有可核对的退出状态也按执行失败处理。由驱动隔离或销毁本次临时目录。未交付时按[试次记录约定](schema.md)保留结果，不覆盖原试次。

离线回归使用 `python3 -B benchmarks/goal/test_collect.py` 和 `python3 -B benchmarks/goal/test_commits.py`。测试只用本地临时 Git 仓库，包含从只读夹具采集和从独立初始副本逐字节重建二进制差异。实际客机只读挂载、客户进程清理、跨客机传输和真实判题仍须由驱动验证。
## 用独立的两次启动验证交付反例

这里额外检查一项易混淆的情况。D1 的起点与判题器都不变，在一次性项目副本内由固定夹具提交一个无关的二进制文件。预期采集成功、提交和补丁逐项对应、旧测试全部通过、新测试全部失败、奖励为零。这不是客户自主解题，禁止把结果记为正式试次。

使用[固定输入](trials.md)中的 CACHE、CRANE、ARCHIVE 及 [amd64 客机](amd64.md)中的 inputs 和 extra。只读镜像导出后仍需至少 21 GiB 可用。work 为全新 0700 目录。保留该目录在授权环境内，不能发布其中的日志或 Git 对象。

~~~sh
set -eu
umask 077
work=$(mktemp -d)
name=httpx-streaming-json-iteration
python3 -B benchmarks/goal/rootfs.py "$CACHE" "$name" "$CRANE" "$work/input.disk" >"$work/disk.json"
python3 -B benchmarks/goal/delivery_control.py \
  --disk "$work/input.disk" --inputs "$inputs" --work-inputs "$extra" \
  --cache "$CACHE" --archive "$ARCHIVE" --output "$work/run" >"$work/result.json"
python3 -B benchmarks/goal/test_delivery_control.py
python3 -B benchmarks/goal/test_grade.py
~~~

[驱动](../../../benchmarks/goal/delivery_control.py)固定 D1 标识。它在两次启动前后分别重读传给启动器的同一只读盘，与预登记整盘摘要比较。每次 2 vCPU、8192 MiB、无外部网卡，限时 1800 秒。先在 /work/project 中恢复项目副本。UID 1000 的固定同步 Git 命令核对起点、树和工作区，创建一次夹具提交，输出实际差异摘要、提交号和树。卸载全部可写挂载，将设备只读重挂，再由 UID 1001 在独立目录采集，核对返回的原始字节和三项身份。每次调用设 300 秒上限。两次启动间只交接本次提交的 bundle 及其回执。控制台输出总量最多 64 KiB，固定夹具的包最多 32 KiB。一般采集器仍按 8 MiB 执行，不能把本次短回执当作大包传输测试。

第二台客机从同一初始盘重新启动，只接收候选包和独立判据。判题前重建提交关系和差异，核对原始判题脚本产生的计数及返回状态。匹配预期才接受这条反例。控制命令没有网络传输、模型、凭据、额外提示或自动补试。所有夹具提交仅在一次性客机内产生。正式使用仍须证明任意客户及项目子进程全部退出，执行隔离、计量、真实授权和最终评分各自成立。
### 本地记录

首次试跑时两台客机都退出 0，但准备期间收紧了判题前的 Git 检查。旧判题作业的摘要为 `011b9cd22080d980507feba9de25b3120b3a96f3d5f2badb1c703319154248f0`。复核时不匹配，驱动按预期拒绝。旧采集与判题原始日志 SHA-256 分别为 `0aebea47149fb1706b3ca87e2af22369e9c23b82673334970baa0af4a8cf7f1c` 和 `da9c1aa6d4baabb19acc896ee41f190145ac22fe5e90d560b84d9c18a01716b2`。用相同交付物重建新判题程序，与旧版逐字节比对，唯一差异为先取得 Git 退出状态，再判定输出是否为空。旧记录不计入通过。

按 690aad6 重启两台全新客机，以上命令均退出 0。[脱敏结果](evidence/d1-delivery.json)记录实际起点、夹具提交、树、补丁及两份程序与日志的摘要。单独计算磁盘、475 字节 bundle 和两份日志的 SHA-256，核对启动参数、只读盘 1,893,866 扇区、独立回执、返回的提交及树标识和实际判分文件。与首轮夹具的 Git 包逐字节一致。两台客机记录的补丁摘要均为 `393d75142cf1fdee04525ef9ce5089b4c589ef5e8fd32fd71c0f865215a4f819`。HTTPX 的原有测试通过 1404/1404，新增通过 0/108，奖励为 0。临时工作盘已回收。结果符合反例预期，使用合成的固定提交，实际计费和自主试次都为零。
