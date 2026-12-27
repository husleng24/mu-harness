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
