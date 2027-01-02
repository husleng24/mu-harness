# R67 生产 CLI 的试验传输

正式试次不能给客机真实模型凭据。生产版 `mu run` 的 [DeepSeek 绑定](../adapters/models/deepseek/deepseek_http.c)只有一个 HTTP POST 函数。[模型通道构建器](../benchmarks/r67_r71/model_wire.py)使用同一次构建的链接参数，将 `libmu_deepseek.a` 单独替换为[本地单次传输](../benchmarks/r67_r71/model_post.c)，另生成 `mu-study`。它保留生产入口、选项解析、审批、模型配置、Chat 编解码、Submission、Task、Host、Environment 和 Store。原始 `mu` 保持不变。试验报告须列出这种传输差异以及两份可执行文件、重用对象和替换代码的摘要。

## 离线构建与核对

使用受信的 Unix Makefiles 构建目录，只开启 DeepSeek 和 Store。不得使用题目目录中的构建规则重链客户端。下列本地控制只用合成请求和临时文件，未测试隔离客机或远端服务。

```sh
set -eu
d=$(mktemp -d)
cmake -S . -B "$d" -G 'Unix Makefiles' -DCMAKE_BUILD_TYPE=Release \
    -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON -DMU_BUILD_TESTS=OFF
cmake --build "$d" --target mu --parallel 4
python3 -IBS benchmarks/r67_r71/model_wire.py "$d" >"$d/proof.json"
python3 -IBS benchmarks/r67_r71/test_model_wire.py "$d/mu-study" -v
```

内存与未定义行为检查使用另一目录，并以 `-DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON` 替换 Release 参数。两份不同输入须通过实际原生读取进入下一次模型请求，最终内容随之变化。控制同时核对 1 MiB 完整回复、预算、到期、取消、断连、状态 500、越界、乱序、提前排队和错误后的禁止重发。

## 启动与事件

### 原生单任务对照

保留上面 `mus1` 的输入边界。新的日常对照在同一可信构建目录中单独重链，输出文件为 `mu-study-native`。两种版本可以同时存在。下列命令只在本地运行合成请求。

```sh
python3 -IBS benchmarks/r67_r71/model_wire.py "$d" --native >"$d/proof-native.json"
python3 -IBS benchmarks/r67_r71/test_model_wire.py "$d/mu-study-native" --native -v
```

启动器以 `model_wire.step(sock, exchange, events, deadline=deadline, native=True)` 选择新协议。帧头标记为 `mus2`，请求上限 1,048,576 字节，与客机外层通道相同。响应仍限 1 MiB，序号、截止、关联和禁止重发的要求保持不变。两端都需预先选择版本，拒绝收到其他版本的帧。二进制中的标记和上限在重链时确定，不读取运行期参数协商。试验报告记录 `wire`、`request_bytes` 和重链摘要，不能把试验通道上限当作[模型窗口或产品内存预算](native-chat.md)。

### 原始 mus1 通道

仅由受信启动器在断网专用客机内运行试验版。每个 Run 新建私有 Unix 流套接字对，启动器持有服务端，CLI 只继承对端。审批终端和[隔离检查通道](check-supervisor.md)始终分开。CLI 子进程的环境只传递受信启动器允许的固定变量与下面两个值，禁用真实密钥。示例中 `deadline` 为本轮获准截止时间转换后的单调秒。

```python
from r67_r71 import model_wire

events = []

def model_channel(fd):
    env = dict(MU_DEEPSEEK_API_KEY='mu-r67-synthetic', MU_R67_MODEL_FD=str(fd))
    return env, lambda sock: model_wire.step(sock, exchange, events, deadline=deadline)
```

传给启动器 `model_channel=model_channel` 和 `observe=events.append`。启动器确认可读、测量上一项效果后再调用 `step`。每次调用至多消费一条模型请求，返回 `False` 表示帧间 EOF。任一异常均结束本次执行，核对既有请求和费用。客户端仅接受固定无效占位值，在连接独占的套接字上收发。普通推理入口不会自动切换至该传输，传输故障也不会回到本机网络。

帧头为 16 字节，依次为 ASCII `mus1`、从 1 开始的序号、状态和正文长度，三个数均为网络序无符号 32 位整数。请求状态为 0，正文最多 262144 字节。回复必须匹配序号，携带 200 至 599 的 HTTP 状态，正文最多 1048576 字节。序号只关联本通道的一次请求。CLI 保留原模型请求上限和 120 秒传输时限，每次 Run 限 70 次。完整的非 200 回复交给原 Chat 适配器判别。无确认、超时或中断均不可推断为未派发。

`exchange(seq, body)` 必须由调用方提供，接受一次序号和原始请求字节，返回 `(status, reply_bytes)`。它必须先校验本次授权、请求内容、模型、材料、时间和预算，在唯一账本中预留后方可发出请求，并按真实回执核销。服务身份校验和 TLS 留在持有账户的受信端。该模块没有独立的外发、重试、缓存回复或审批能力。业务截止时间也须在 `exchange` 内强制执行。

原始事件仅留在授权环境内。一份 `events` 对应一个 Run。以之前已获适配器接纳的批次长度推导下一次请求号，结束后用 [R68](r68-trace.md) 对照 Store 逐条确认。通道尝试数、远端实际请求数和收费记录分别核对。未通过这些检查的轨迹不计实测。
