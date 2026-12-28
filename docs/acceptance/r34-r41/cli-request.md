# R34 的 Pi 与 Codex 请求转换

[cli_request.py](../../../benchmarks/goal/cli_request.py) 只转换一次本地 CLI 请求。它不启动客户端、不访问账户、不调用模型。驱动按入口分别选择 Pi 的 Chat 计量器和 Codex 的 Responses 计量器。转换后的完整字节串是预检、计量和传输共同使用的请求体。

```python
from goal.cli_request import upstream

body = upstream(client, raw_bytes, max_tokens=4096)
reply = gate.exchange(request_id, body)
```

这里的 4096 是隔离控制给定的输出上限。正式试次从受信配置取得该值。Pi 的 `max_completion_tokens` 必须与它相等，Codex 由驱动设置 `max_output_tokens`。[meter.request_limit](../../../benchmarks/goal/meter.py) 按本轮 approval.json 检查上限，实际派发前仍须通过 `Meter.exchange` 的授权、预算与预检。转换成功不产生预留或试次记录。驱动须在转换失败时立即停止，不能转发原请求或重试。

## 保留和移除的内容

两个入口都要求 `deepseek-flash`、`high`、流式客户端请求，且只接收文本历史。原样保留历史条目顺序、角色、消息、工具参数字符串、调用标识、工具反馈、已允许的工具描述和参数结构。有 `parallel_tool_calls` 时保留其布尔值。上游统一 `stream=false` 和 `tool_choice=auto`。客户端流事件仅能从已核销的回复生成。

- Pi 保留 `messages`、启用的 `thinking` 和四个原生函数 `read`、`write`、`edit`、`bash`。将 `max_completion_tokens` 映射为 `max_tokens`。可选的 `stream_options` 仅接受 `include_usage=true`，上游不发送该选项。
- Codex 保留 `input`、可选的文本 `instructions`、`exec_command` 和 `write_stdin`。只有客户端已声明时才接收原生 custom `apply_patch` 及其历史。移除操作员消息命名空间 `message_user`。不转发 `client_metadata`、`prompt_cache_key`、`include`。只接受空 include 或仅请求 `reasoning.encrypted_content` 的选项，历史含非空 `encrypted_content` 时，只有同一条推理还含完整的非空明文和空摘要才接收。客户端仍见原包，发给服务时仅移除该附加字段。没有明文则拒绝。见[协议检查](connection.md#codex-返回格式核对)。`reasoning.summary=auto` 不转发，仅保留 effort。固定 `store=false`。
- 原始请求和转换结果分别最多 1 MiB，与隔离客户端的 HTTP 正文限制一致。按 UTF-8 字节计数，不能据此推断 token 数。遇到超限、重复 JSON 键、未支持的字段、工具或内容格式，转换器抛出不含请求内容的 `ValueError`，不截短或重写历史。

早期只读夹具未声明 `apply_patch`。正式 [Codex 入口](../../../benchmarks/clients/codex_job.py) 使用 `workspace-write`、`shell_snapshot=false`。可选工具的合成测试不证明客户具有写权限，也不构成正式试次准入。代码只检查请求结构，历史来源、任务材料可否外发、工具执行权限和目标是否完成仍须由独立驱动核实。

在仓库根目录运行 `python3 -B benchmarks/goal/test_cli_request.py` 可复核合成请求和计量器的输入合同。测试不启动客机，也不使用真实请求正文。
