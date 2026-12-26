# R41 · 将已核销的完整回复交还 Pi 和 Codex

[streaming.frames](../../../benchmarks/goal/streaming.py) 在受信驱动内完成一次 JSON 到 SSE 的封装。协议来自当前试次。驱动先通过[计量器](meter.md)取得原始回复，再构造完整事件流，成功后才能向同一客户端写入 `text/event-stream`。

```python
from benchmarks.goal.streaming import frames

reply = gate.exchange(request_id, body_bytes)
stream = frames(gate.protocol, reply)
```

封装函数只接收不可变的 UTF-8 JSON 字节。它复核用量字段的一致性，无法仅凭字节确认账本已核销、模型已获准或客户端有动作权限。上游最多 1 MiB，与受信传输一致。SSE 最多 4 MiB，给单项在开始、结束和整条回复中最多出现三次及事件头留出空间。大量小项仍可能超过限制。封装失败抛出 `ValueError`，不返回流前缀，不撤销核销。驱动须停止试次，禁止重发。SSE 可含私有推理文本与工具参数，不能作为验收日志保存。

## 两种事件序列

依据[既有客户端](../../../benchmarks/live/client.mjs)、[离线预检样例](../../../benchmarks/live/preflight.py)和[客机夹具](../../../benchmarks/clients/guest.py)支持以下子集。

- `chat` 用于 Pi。仅处理单个 `index=0` 的助手选择。第一块携带完整 `delta`，保留文本、推理、工具标识与原参数字符串。函数调用按原顺序从 0 编号，已有序号必须正确。第二块携带空 `delta`、`stop` 或 `tool_calls` 及原始用量，最后发送 `[DONE]`。
- `responses` 用于 Codex。先发送 `response.created`，按输出顺序逐项发送 `response.output_item.added` 和 `response.output_item.done`，最后用 `response.completed` 传回完整原生回复及用量。事件序号和输出位置各自从 0 开始。支持文本消息、推理项、函数调用和文本输入的 `custom_tool_call`。开始项将正文、函数参数或自定义输入置空，结束项保留全部原值。保留 `id` 和 `call_id`，不在协议间转换。
- 两种协议都要求非空回复标识及模型名。拒绝截断、显式拒答、重复的同类标识、错误的函数参数 JSON、未知输出类型或缺少最终文本和工具调用的回复。标识唯一性仅在单次回复内检查。函数参数须为完整 JSON 对象，工具是否允许、参数是否符合工具要求及跨轮对应关系仍由客户端与宿主检查。
- 上游先完成、核销，再一次性封装。事件时序不能用于测量首 token 延迟。没有逐 token 增量、推理过程计时、流中恢复或本模块内的网络请求。

## 离线复验

```sh
python3 -B benchmarks/goal/test_streaming.py -v
python3 -B benchmarks/goal/test_meter.py
```

封装测试用合成 JSON 独立解析 SSE，核对事件顺序、原始用量、中文和换行、推理项、函数与自定义调用、标识和错误边界。1 MiB 的完整输入可通过，增加一个字节即拒绝。另用 12000 个小项构造不足 1 MiB 的回复，验证超出输出容量时整条停止。计量测试另用临时 SQLite 及合成传输。两组单测均未启动客户端、项目、账户或网络。实际客户端和客机证据另见[客户端控制](clients.md)。
