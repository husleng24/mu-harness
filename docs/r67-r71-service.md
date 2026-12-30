# R67–R71 桌面模型服务

只在 Mac 受信控制器上导入 `r67_r71.service`。它复用 `goal.transport` 的 HTTPS POST 和 `goal.meter` 的协议计量，全部收费请求由本轮 [Ledger](r67-r71-verifier.md) 预留、登记派发意图和核销。导入模块、构造会话及检查本地账本不会自动访问账户。离线测试专用临时目录和合成回包，不提供真实服务通过证据。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_service r67_r71.test_ledger r67_r71.test_verify r67_r71.test_native)
```

## 接线顺序

1. 独立确认本轮已批准计划、校准及阶段放行、价格来源、服务时窗、本地唯一账本、清理状态和撤销入口。先核对 `book.audit()`。提供当时重新核验的 `observed`，包含 `model, api_model, effort, rates, reserve_rates, checked_ms, expires_ms`。费率用本轮整数单位，时间是 UTC 毫秒。不能把复制清单或旧轮的价格当作最新核验。截止时刻取本次时限、服务时窗结束和价格证明失效三者的最早值。
2. 在支持 spawn 的受信脚本入口构造下方对象。凭据只由调用方从已获准的本地账户提供，禁止出现在参数列表、日志、任务和远端。仅在 `if __name__ == '__main__'` 内启动受信脚本，避免子进程重复进入。撤销回调须同步返回明确 False 才可继续。首个协议控制取 `position='protocol-01'`、`trial=1`、`task=None`。正式题面由已经校准并按序开启的 `cases.release` 提供，转换成原始 UTF-8 字节。μ、Pi 使用 chat，Codex 使用 responses。
3. 先完成本地及客机预检，包括相同执行器的合成控制、版本复核和已关闭的独立校准。随后在为本次试验创建托管作业前调用 `session.account()`。每个会话只允许一次，每次依次向固定 DeepSeek API 主机 GET `/models` 和 `/user/balance`，单个请求总时限最多 30 秒。禁止跟随跳转或重试，两次都不发送任务正文。要求 API 别名明确可用、唯一人民币余额足以覆盖本次预留。调用结果仅含确认状态和时间。之后每个模型请求还要校验本轮余额、本试次已用费用和账户余额快照扣除本次核销量后的可用额。账户其他并发支出无法由此快照识别。
4. 协议控制只用 `session.exchange(1, service.probe(protocol, policy))`。固定公开文字、无工具、无题目，无需声称已有判题器或已核实服务版本。它必须经逐包审批、预留、派发、核销和回复解析。验证版本后在私下核对 `session.identity` 和 `session.receipts`，将脱敏回执、账本明细和独立核验结果按总检格式登记，调用 `book.close_reviewed()`。每个端点在同一计划和有效窗口内至少要有一个已关账的版本控制，之后才可使用正式材料。协议检查合计最多 12 个模型请求，每次控制限一个，无自动重试。
5. 正式工作中把 `session.exchange` 交给 `link.desktop`。对于 μ，用下方 `authorize` 逐项复核。Pi、Codex 在受信客机的 `native_console` 中先按原生调用 ID 和工具提议匹配，再向 Mac 请求逐项审批。验证完成和交付审批仍由独立控制器负责。所有试次必须核对原始判断依据和私有回执后关账。

```python
session = service.DeepSeek(
    book, position, trial=trial, protocol=protocol, task=task,
    key=credential, started_ms=started_ms, observed=observed,
    approve_body=review_body, revoked=revoked,
)
authorize = functools.partial(session.authorize, review=review_action)
```

`review_body(position, seq, body)` 确认受信客机和任务来源、公开范围、工具与指令来源、独立判题就绪、无隐藏判据、无账户或私有材料后，才可返回该项完整原始字节的 SHA-256 小写十六进制字符串。没有默认批准。协议探针必须匹配固定完整字节。正式 μ 首包核对原始任务与工具，后续核对稳定指令及上一批真实提议和观察。客户端编码和格式校验不会替代逐包来源判断。`review_action(item, digest)` 接受完整工具项与当时任务副本摘要。明确 False 由 Host 发布为拒绝，下一次请求须保留对应观察。缺票、错配、异常、重复审批或审批超时均停止。

## 身份与中断

版本证据只接受预登记版本的明确名称、回复中明确版本字段，或同一别名的直接版本映射。大小写差异可规范化。仅有别名、无关列表项或不透明指纹不能建立身份。上一份协议回执只绑定相同端点。计量事件中的 `model` 是计划身份，`model_identity` 区分 version、mapped、alias、mismatch。保留 `protocol, body_sha256, reply_sha256` 供独立核对。若回复版本冲突但有完整有效的用量，先按登记价格记录已观察用量和费用，再拒绝释放并阻断通过。遇到缺失用量、断线、发送结果不明或无法核销的情况保留预留，禁止自动补发。任何异常后都要检查 `book.status()` 和已核销事件。账户响应格式、版本字段、实际价格、在线模型身份及全链路必须由获准的真实验证另行确认。

## R69 单步操作

[desktop.py](../benchmarks/r67_r71/desktop.py) 每次只处理一个操作，默认 `status`。在仓库根目录运行。私有目录位于 `~/.mu-r67-private`，本轮账本另存于 `~/.mu-r67-r71`。启动时从进程环境移除模型凭据，不把它传给子进程或写入记录。私有目录中的 `STOP` 文件用于阻止新外发。正式撤回另按清单记录。必须核实远端是否已结束，不得把停止指令当成清理证明。

```sh
python3 -IBS benchmarks/r67_r71/desktop.py --local status
python3 -B benchmarks/verify_r67_r71.py docs/acceptance/r67-r71
```

`--local status` 只读本地。只有清单中出现核实过的 D 修订才算冻结 B。总检还会核对后续阶段，不完整的材料必须保持 WAITING。

本轮使用[本地断网客机](r67-local.md)，下表入口统一为 `python3 -IBS benchmarks/r67_r71/desktop.py --local`。每行都是单独操作，仅在对应条件成立且本轮批准有效时执行。下表中的位置和编号只演示 D 的首试。V、T 需要分别冻结，按[当前回执顺序](r67-local.md#按冻结位置选择输入)分配客户端。不得省略本地参数切换到历史托管入口。此前[临时分支与连接](r67-r71-link.md)的作业中止与清理证据独立存档。

| 参数 | 前提和效果 |
|---|---|
| `demo` | 用固定合成包验证无网客机、判题和回收。缺少完整回执保留现场 |
| `batch --limit 6` | 合成链路已核实后，按已承诺队列最多选六份尚未校准的候选。逐批检查余量和清理 |
| `reconcile` | 只核对已接收的预校准或校准回执与清理，不再派发 |
| `build-control` | 尚未登记且没有现行构建回执时，对照已测二进制、读取对应 Git 提交的输入，在独立客机实测启动和交付 |
| `seal` | 有完整的 36 份可用题与独立回执后，按队列复核并封存 |
| `register` | 复核封存、范围、执行器和授权，生成计划与授权绑定 |
| `freeze` | 再核对题库及构建、传输、启动配置和独立判题器，冻结 D 的 B |
| `create-ledger` | 只对无历史且没有本轮账本的已冻结计划建立一次正式账本。已存在则停止 |
| `calibrate D01` | 为已释放的 D01 重新独立校准空操作与参考解。预筛结果不能替代 |
| `file-calibration D01` | 复核两个测量结果、对应题包和关闭回执，写入当前正式校准 |
| `probe protocol-01 --plan "$PLAN" --terms "$TERMS"` | 首次付费协议观察。只发固定合成用例。别名无法证明版本时如实核销并停下 |
| `trial D01/B 1 --plan "$PLAN" --terms "$TERMS"` | 只派发已核准的一个位置，初始版本、请求内容、每个动作与最终导出单独判断。客户端关闭后才能发送给独立判题器 |
| `confirm D01-B-1` | 仅在已完整接收、等待托管端清理确认时使用。复查已有回执，绝不补发请求 |

`PLAN` 是本轮已核实的清单 `plan_sha256`，`TERMS` 指向用户独占的私有 JSON 文件。按本页接线顺序记录独立复核的 `observed`，文件中不含密钥。协议检查需与正式试次处在相同有效时窗。上表的编号示例只适用于首个位置及首次协议检查。

若 `status` 显示 `unfiled_calibration`，先登记该次正式校准，禁止插入付费探针破坏计时顺序。未收到回执时，只有控制器确证该次连接在第一个包交给传输层之前中止，且准确的作业、提交、取消与清理均核对后，才允许另行归档中止的预筛。仅凭超时、空目录或未看到计费都不能推断没有外发。

私有试次原件存放在 `~/.mu-r67-private/attempts/<id>/`。每次审批前持久保存判断，导出和判题分开。若在外发、确认、判题或清理环节中断，先核对 `status`、私有意图与回执、实际作业和账本。缺失关闭回执时禁止记为有效成绩。原件闭合后按[离线归档说明](r67-r71-verifier.md)独立核对观察与实际终态，才能发布脱敏记录并关账。
