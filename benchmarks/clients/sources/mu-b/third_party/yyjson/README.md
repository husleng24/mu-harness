# yyjson 0.12.0

仅用于可选认证、模型协议和文件工具组件；不进入 mukernel 或共用 Host。三个上游文件原样纳入仓库，许可证为 MIT（见 [LICENSE](LICENSE)）。构建不下载依赖。

来源：<https://github.com/ibireme/yyjson/tree/0.12.0>，2026-12-09 获取。

| 文件 | SHA-256 |
| --- | --- |
| `yyjson.c` | `ac2e9bbb2e2d9149d90878d40506a1d624fa0b33c979a11b61075c54782c6d6a` |
| `yyjson.h` | `175867c5493a5df648cec566717fa1c29aa2f6096f5f0cf1efad0b65e1f6d7b3` |
| `LICENSE` | `45e384d3d52c73cba3a64d6e6c25d47cd738cd8a55c30629e3201046eda62947` |

选择依据：严格 UTF-8／JSON 解析、显式输入长度和调用者提供的内存池，便于限制认证响应的解析内存；不自建 JSON 解析器，也不引入全局 allocator hook。未做性能对比，不宣称优于其他库。

认证组件使用默认严格读标志，不接受注释、尾随垃圾、非法 UTF-8、NaN 或 Infinity。关键字段重复及字符串内嵌 NUL 由适配层额外拒绝。读取池依据 `yyjson_read_max_memory_usage(size, 0)` 分配；64 KiB 输入的上界为 852224 字节。写入器使用同样大小的独立固定池，仅构造有限字段的认证对象；池不足明确失败。不使用动态 allocator 或无界文件读取接口。

M2 新增协议／工具的有界 JSON helper，不改变认证实现。Codex 单事件／历史／请求上限为 256 KiB，读取池仍由输入长度计算；构造器使用独立固定 8 MiB 池，文件结果使用 128 KiB 池。被解释的小协议对象最多 64 个键，以限制重复键检查成本。资源不足明确失败，不静默裁剪。

后续 Anthropic 使用同一严格 reader／对象检查 helper；完整非流式响应上限 1 MiB，请求／历史各 256 KiB，writer 固定 8 MiB。未知协议块明确失败，thinking／签名块的 JSON 值和顺序在私有投影中保留。没有修改上游三个文件或引入第二个 JSON 库。

Chat Completions 和 Gemini 使用相同的响应／请求／历史及 writer 上界，新增 `mu_json_tree` 对参数／schema 递归校验：最多 64 层、每对象最多 64 个唯一键，拒绝字符串 NUL。限制来自有界对象检查和 C 递归栈预算，不是服务端 schema 能力承诺；超限明确失败。既有对象检查函数与上游文件未改。

系统依赖另为 libcurl（HTTPS、证书校验、取消）与 OpenSSL Crypto（随机数、SHA-256、Base64 和私有缓冲区清理）。已测试版本分别为 7.81.0 和 3.0.2，未将其源码纳入仓库。
