# R67–R71 桌面模型服务

只在 Mac 受信控制器上导入 `r67_r71.service`。它复用 `goal.transport` 的 HTTPS POST 和 `goal.meter` 的协议计量，全部收费请求由本轮 [Ledger](r67-r71-verifier.md) 预留、登记派发意图和核销。导入模块、构造会话及检查本地账本不会自动访问账户。离线测试专用临时目录和合成回包，不提供真实服务通过证据。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_service r67_r71.test_ledger r67_r71.test_verify r67_r71.test_native)
```

## 接线顺序

1. 独立确认本轮已批准计划、校准及阶段放行、价格来源、服务时窗、本地唯一账本、清理状态和撤销入口。先核对 `book.audit()`。提供当时重新核验的 `observed`，包含 `model, api_model, effort, rates, reserve_rates, checked_ms, expires_ms`。费率用本轮整数单位，时间是 UTC 毫秒。不能把复制清单或旧轮的价格当作最新核验。截止时刻取本次时限、服务时窗结束和价格证明失效三者的最早值。
2. 在支持 spawn 的受信脚本入口构造下方对象。凭据只由调用方从已获准的本地账户提供，禁止出现在参数列表、日志、任务和远端。仅在 `if __name__ == '__main__'` 内启动受信脚本，避免子进程重复进入。撤销回调须同步返回明确 False 才可继续。首个协议控制取 `position='protocol-01'`、`trial=1`、`task=None`。正式题面由已经校准并按序开启的 `cases.release` 提供，转换成原始 UTF-8 字节。μ、Pi 使用 chat，Codex 使用 responses。
3. 先安全完成本地及客机预检，才可主动调用 `session.account()`。每个会话只允许一次，每次依次向固定 DeepSeek API 主机 GET `/models` 和 `/user/balance`，单个请求总时限最多 30 秒。禁止跟随跳转或重试，两次都不发送任务正文。要求 API 别名明确可用、唯一人民币余额足以覆盖本次预留。调用结果仅含确认状态和时间。之后每个模型请求还要校验本轮余额、本试次已用费用和账户余额快照扣除本次核销量后的可用额。账户其他并发支出无法由此快照识别。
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
