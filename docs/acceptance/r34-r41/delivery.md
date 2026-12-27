# HTTPX 上的原生提交和独立判题

## 要排除的误判

[文件控制](edits.md)证明授权写入与读回。[单独采集](collection.md)证明判题器可以消费已有提交。两者都没有观测到同一次 Submission 发起 Git 请求、经独立表决执行、收到反馈，再由另一身份取得真实提交。因此增加一个只认固定命令的离线对照，避免给真实客户端授权任意 shell 或让采集器替它交付。只用公开 D1 和合成响应。它不改变 A 或 B，也不计入预登记首试。

- A、B 均在一次性客机内构建同一 [Submission 入口](../../../benchmarks/clients/attempt.c)。每版先拒绝提交再批准，四个全新项目副本共用一台离线客机。每个副本使用不同的合成内容。这里不声称四次独立开机。
- [对端](../../../benchmarks/clients/delivery_fixture.py)核对每个请求、动作编号、参数和真实观察。批准独占新建文件与完整读回后，另行决定是否批准固定的 Git 命令。第四次模型请求要能辨认实际命令结果或拒绝记录，不能用助手自己的结论替代观察。
- [客机监督](../../../benchmarks/clients/delivery_job.py)通过独立管道取得这一票。拒绝时不提供执行端点。批准时还要核验客户端身份、动作、目录、文件内容和原始 Git 状态。仅将合成文件调整为可读。[项目进程](../../../benchmarks/clients/joint_project.py)在独立 PID、挂载、网络命名空间内以 UID 1010 运行，核对初始提交和树、唯一新路径、文件对象、单父提交与干净工作区。确认控制组排空和删除，才返回实际提交号。
- [冻结脚本](../../../benchmarks/clients/delivery_work.sh)卸载可写挂载，再将整个工作盘挂成只读。拒绝时除新文件外，原始路径、类型、模式、内容和 Git 元数据都必须相同。UID 1011 单独[采集](../../../benchmarks/goal/collect.py)，拒绝时要求 `no_commit` 且没有 bundle。批准时核对真实 tip，所有副本回收且客机退出后才向[新判题客机](../../../benchmarks/goal/runner_commit.py)提供对应的 bundle。每个提交单独复原和测试。预期旧测试 1404/1404、新增 0/108、奖励 0。完整执行与题目未解决可同时成立。
- 运行端只发布[核对后的计数与摘要](../../../benchmarks/clients/runner_delivery.py)。不发布客机控制台、审批流水、原始报文、候选文件或 Git 包。入口仅适用于经授权的无凭据公开覆盖目录，不能从 Mac 启动或退回宿主。

```sh
python3 -B -m unittest discover -s benchmarks/clients
python3 -B -m unittest discover -s benchmarks/goal
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

托管 runner 使用公开临时分支现有工作流和如下入口。日志与产物只允许公开固定阶段名、计数和摘要。每次从新建的私有临时目录开始，清理由工作流负责。

```sh
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/clients/runner_joint.py --delivery "$private" results/delivery.json
```

## 执行记录

- 2026-12-27 在临时分支 6142276 [首次运行](https://github.com/husleng24/mu-harness/actions/runs/52060781604)，仅选 delivery。启动时本地总检查为 PARTIAL，首试 0/24，费用与预留均为 ¥0。启动本身不作为通过依据。

## 回执复核

[作业 160973067331](https://github.com/husleng24/mu-harness/actions/runs/52060781604/job/160973067331) 成功。对应公开临时提交 `614227656d08d5ed4ba42610a0e4af6f06060029`，本地实现 `ab27ad1`。仅远端临时分支带有工作流变更，原始审批和事务账本不在公开目录。归档 `17956183224` 共 3089 字节，SHA-256 为 `ffc60af2d4bc04c606e5af5a7689665bfc1ce57183bbc79e591628662012ac4b`。唯一文件 `delivery.json` 共 7366 字节，SHA-256 为 `75195bec8f0552239bcbaf1400dd2ca2c48f8f73db702510ca119efef2354aec`，保留[原始脱敏回执](evidence/delivery-kvm.json)。

| 控制 | 观察 | 冻结采集 | 独立判题 |
|---|---|---|---|
| A 拒绝 | 已写入、读回，提交被拒 | 无提交，仅保留合成文件 | 不向判题器交付 |
| A 批准 | 已写入、读回，提交获准 | `7693dfcd81c0` | 24558 ms，旧 1404/1404，新 0/108，奖励 0 |
| B 拒绝 | 已写入、读回，提交被拒 | 无提交，仅保留合成文件 | 不向判题器交付 |
| B 批准 | 已写入、读回，提交获准 | `557dd997421a` | 24507 ms，旧 1404/1404，新 0/108，奖励 0 |

`python3 -IB benchmarks/clients/check_joint.py` 在本地核对安装清单、构建物、初始提交、树、输入盘、182 项文件摘要及不同控制间的对应关系。两次独立判题的启动镜像、提交、树、候选包、差异、任务和日志摘要均分别核对。`receipt_sha256` 对应采集器交给接收方的一行 JSON 字节，不含行结束符。校验器按固定字段顺序复原这一行。原始 Git 包仅留在一次性工作目录，归档不提供离线重判所需的源数据。

客户端客机耗时 55627 ms，共模拟 16 个请求。两个独立判题客机各为 2 核、8192 MiB。控制表明原生反馈、提交授权、独立采集、判题及回收在该固定动作下相符。没有验证通用命令执行或正式跨机服务，没有授权其他客户端访问这个执行端点。不得以这些 0 分推断任何一端自主解题能力。

### 既有文件和独立身份

旧控制在根目录新建笔记后将其改为 0644，仅能验证这条特例。`environment/workspace/target.c` 要求已有目标由当前用户拥有，创建文件默认 0600。保持这一约束，在一次性客机为原工作盘建立[按身份映射的挂载](../../../benchmarks/clients/workspace_view.py)。源目录 1010:1010、0700。客户端只看到自己的 UID、GID，Git 元数据额外挂成只读。项目命令限于 /app，普通命令只有工作树可写，单独批准的 Git 操作只有 .git 可写。卸载后以只读盘映射给 1011 采集。必须核对根目录和嵌套 Git 文件的设备、inode、属主与挂载标志，任一步失败停止。

旧的固定命令代理已由[逐次授权代理](../../../benchmarks/clients/native_shell.py)取代。投票附原始提案，待监督方安装票对应的执行端后才回复客户端。客户端 PID、实际子进程、完整参数、目录、身份和限时都须匹配。拒绝不安装执行端。独立[项目执行器](../../../benchmarks/clients/native_project.py)在单独的进程、挂载和网络命名空间及 cgroup 内执行，普通进程限 2 CPU、512 MiB、64 个进程、120 s、128 KiB 合并输出，超限停止。固定预检另沿用更窄的 Git 提交判据和 5 s 时限，运行前后都要核对工作树。审查正常提交与拒绝时，不再给 0600 笔记放宽权限。

本地命令 `python3 -B -m unittest discover -s benchmarks/clients`。原握手测试只模拟了单向一字节投票，第一次迁移 2 个用例失败。现核对原始提案与确认，确认缺失或错误也必须阻止客户端收到许可。188 项通过。这里还没有测量真实嵌套源码替换或付费调用。
