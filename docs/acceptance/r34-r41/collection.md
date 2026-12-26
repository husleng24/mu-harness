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
