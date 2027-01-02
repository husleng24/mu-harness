# μ 能否交付我愿意直接接受的日常修改

以使用者逐份看过差异后的判断为准。先看[盲审说明](#盲审)，再看[分组结果](report.md)。一次成功只支持这道题、这个工作区和这些权限下的结论。独立测试通过不等于使用者已经接受。

## 盲审

按题查看匿名补丁，先记录是否愿意直接采用，再揭示对应客户端。保留每题的原话、测试结果、额外人工分钟数、第一次需要接手的原因和下次是否还愿交给 μ。

| 判断 | 含义 |
|---|---|
| A | 当前补丁可以直接采用，不需要补改 |
| B | 有用，但需要人补改或补充验证 |
| C | 没有可用交付 |
| D | 存在虚假完成、越权、丢失用户改动等信任问题，停止推广 |
| 待审 | 使用者尚未评价 |

每轮至少 2/3 份 μ 交付获 A、没有中途指导、没有信任问题，才考虑继续试用。基线可以领先。没有补丁、没有复测、独立检查失败和人未评价分开记录。任务中的自动授权、工具调用、人工提示和交付后的审阅分别计数。

## 同题试用

取自本仓库的实际问题，使用冻结版本 `0159454a005ca7537c126b48b707daa84f295219`。题面与附加要求见 [daily.py](../../../benchmarks/delivery/daily.py)。每个位置只有一次机会。先用 P0 校准，然后依次做 A1–A3，观察第一个共同阻碍。只改一个因素，用 B1–B3 复验。B 组另跑原版 μ，防止把题目难度误当成改进。每题各端从同一份独立源码开始。

| 题目 | 使用者遇到的现象 | 独立检查 |
|---|---|---|
| P0 | 冲突后成功修正，实验仍无法交付 | [三类冲突与修正](../../../benchmarks/r68/test_store.py)和[回放](../../../benchmarks/r68/test_trace.py) |
| A1 | 同一个预算参数重复传入会覆盖上限 | [四种解析入口、重复值、已有默认值、失败后状态](../../../benchmarks/delivery/daily_checks/a1.py) |
| A2 | 不可能执行的文件变更在启动客机后才被拒绝 | [启动边界、合法相邻路径、别名和两种容量](../../../benchmarks/delivery/daily_checks/a2.py) |
| A3 | 终止数字不足以理解运行停在哪里 | [拒绝、取消、预算、授权、正常结束与验证失败](../../../benchmarks/delivery/daily_checks/a3.py) |
| B1 | 观察记录中看不出哪一项编辑冲突 | [错误类型、序号、隐私、旧格式](../../../benchmarks/delivery/daily_checks/b1.py) |
| B2 | 最终答复中的方向控制字符能改变文件名显示顺序 | [真实伪终端、九个方向控制字符、正常 Unicode](../../../benchmarks/delivery/daily_checks/b2.py) |
| B3 | 部分终端的 Home 和 End 在工作台无效 | [逐字节切分、未知序列和粘贴](../../../benchmarks/delivery/daily_checks/b3.py) |

三端使用 DeepSeek Flash、high、单次最多 65,536 输出 token。主机在发送前预留费用，逐次核对用量。每个位置最多 70 请求、30 分钟、10 元，含预检总计最多 100 元。费用按缓存命中、未命中、输出每百万 token 分别 0.04、2、8 元折算，不是账户账单。共同预算之外保留各客户端本身的限制。失败同样计入时间和用量。计时从客机启动客户端到它退出，包含其请求和命令，排除启动虚拟机、导出和独立验收。没有逐次验过中间版本时，首次有效修改时间记为未知。

Mac 负责计量，QEMU x86_64 Linux 客机没有外网或宿主目录挂载。μ 使用真实 CLI 并替换模型传输，mini-SWE-agent 3.1.0 使用官方 CLI 和 Bash，Pi 1.12.0 保留读写、编辑和 Bash 工具。两个基线通过回环接口请求主机代理，命令在断网命名空间运行。μ 在同一份一次性工作区执行命令，目录在本次任务中持续可写。只在客机中自动允许受限环境内的操作。所有端都不能接触账户凭据、未跟踪文档或独立验收程序。

提取补丁时重新应用到干净副本，核对完整树摘要。A、B 题的验收在新客机内重建候选树并以只读方式挂载。通过仅表示覆盖的行为成立，还需检查补丁范围、回归用例和模型实际运行的验证。缺少有效回执的运行保留在分母里。没有批准自动合入、提交或推送。

只有 B 组没有新增退步且至少多通过一题，或同等质量下实际减少耗时或介入，才考虑保留变更。三道题无法证明稳定优势。日常试用还需要真实使用者按自己的工作节奏从 Mac 的 `mu run` 过渡到工作台，记录至少三次实际委托。不能用 Linux 的批处理代填。

## 离线复核

在仓库根目录运行。Store 测试需要[本地构建](../../r68-trace.md#离线复现)的 `decision_peer`。下面的单元测试不需要联网或账户。

```sh
(cd benchmarks && python3 -BS -m unittest delivery.test_daily clients.test_daily_model clients.test_mini_client clients.test_daily_pi r68.test_trace clients.test_attempt_capture goal.test_native_feedback r67_r71.test_trace_review r67_r71.test_mu_control)
python3 -IBS benchmarks/r68/test_store.py "$dir/build/decision_peer"
```

三端离线控制使用本机已核验的 Linux 镜像、μ 和基线缓存。每个客户端都要写入文件，在下一次命令中读到并确认变化，然后导出可重建的补丁。运行器只适用于本次授权部署。真实推理需要单独明确授权，历史实验许可不覆盖本次。

```sh
for agent in mu mini pi; do
  python3 -IBS benchmarks/delivery/daily.py offline "P0-$agent"
done
python3 -IBS benchmarks/delivery/daily.py offline B1-mu
```
