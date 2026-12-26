# R34–R41 单次模型请求的计量与放行

[计量模块](../../../benchmarks/goal/meter.py)只连接受信驱动提供的两个回调与[本地账本](../../../benchmarks/goal/journal.py)。它没有网络客户端、付款操作、登录或环境变量读取逻辑。当前验证只用了临时 SQLite 数据库、合成报文和内存回调。此结果不能证明真实模型、判题器、账户或平台已准入。

## 离线复验

从仓库根目录运行，无需外部材料、账户或凭据。

```sh
python3 -B benchmarks/goal/test_meter.py
python3 -B benchmarks/test_verify_goal.py
```

覆盖两种协议的缓存计量、响应原样放行、身份或权限不符、发送前额度不足、跨时段、实际用量超限、传输中断、核销写入失败、重复键、重启时旧预留和不可用的已计费响应。预留已持久化才调用传输。不会自动重试或切换协议。

## 驱动接入

下例说明函数边界。book 是已按[证据契约](schema.md)冻结并打开的唯一账本。每次试次或计费控制只使用一个 Meter，位置来自清单。只有受信驱动持有 book、preflight 和 send_once，客户端与项目进程无法自行签发准入结果。

```python
from benchmarks.goal.meter import Meter

gate = Meter(book, position, protocol, preflight, send_once)
reply_bytes = gate.exchange(request_id, body_bytes)
```

1. 使用[本轮授权记录](approval.json)原始字节的 SHA-256 作为 policy.authorization_sha256。policy.model 记录冻结的实际版本，policy.effort、rates、reserve_rates 与获准条件一致，window 为已核验的连续服务时段。API 请求使用记录中的 api_model。仅看到服务别名不能证明实际版本。
2. protocol 取 chat 或 responses。body_bytes 是已由适配器准备好的单条非流式上游 JSON 请求，只含协议数据。传输层的认证与请求头不进入这个接口。Chat 须明确 reasoning_effort 和 max_tokens，Responses 须给出 reasoning.effort 与 max_output_tokens。客户端如需流式界面，只能在完整响应核销并放行后重新封装。
3. preflight(position, protocol, request_id, body_sha256) 按当前平台和本次请求独立复核授权。返回映射中的 position、protocol、id、body_sha256 与实参相同，plan_sha256、model、effort、service 与冻结条件相同。authorized、isolated、grader_ready、price_current 须均为真。input_bound 是可靠的输入 token 上界。deadline_ms 为从试次原始起点计算的 UTC Unix 毫秒截止，不能晚于服务时段结束。未验证数据披露范围、真实模型版本、单价、隔离、独立判题或计量上界时不得给出肯定标记。身份与权限的核实由受信驱动完成，计量模块只核对绑定关系。
4. 按本轮批准的输入、输出最坏上界和高档单价持久预留 524288000 个单位，即 ¥5.24288。任何一个上界无法强制时不得派发。send_once(protocol, body_bytes, deadline_ms) 只允许对已指定服务发送一次，负责强制超时、报文容量和传输权限，禁用重试和重定向。它返回 HTTP 状态整数和未改写的响应体 bytes。只有受信进程持有传输能力。
5. Chat 使用 prompt_tokens、completion_tokens、prompt_cache_hit_tokens 和 prompt_cache_miss_tokens。Responses 使用 input_tokens、output_tokens 和 input_tokens_details.cached_tokens，未命中量由输入减命中得到。若有 total_tokens 则须等于输入加输出。输出含推理消耗，不叠加明细。按已冻结的低档单价和响应计量计算费用并核销。账本仅保留核对所需的计量字段，试次材料使用 verify_goal.meter_digest 复算对应摘要。服务端账单仍需独立核对。
6. 只有响应完整、模型一致、核销成功且仍在期限内才返回原始响应体。调用方继续做完整的协议、动作和授权检查。响应因长度中断等原因不可用，但计量明确时仍先核销。HTTP 错误、未知用量、身份变化、超过预留硬上界或跨窗会阻止放行。收到 Stopped 或进程中断后停止该试次，先从 book.status() 核对未决请求和余额。禁止以新账本、重复发送或把未知费用记零来继续。

此处没有对外调用入口。正式接入仍依赖独立判题环境、受信预检、现有账户可用性和限时传输实现。任何一项缺失均不得派发。
