# R5：单次编码验收（仅实验分支）

在本实验提交的仓库根目录复现**离线**检查，无需账户；使用标准本地构建依赖、Python 3 和 `/usr/bin/cc`，不使用 `-O`。不要设置 `BENCH_MODEL_API_KEY`。本实验不授权重跑付费请求。

```sh
out=$(mktemp -d)
p=benchmarks/refactor
cmake -S "$p" -B "$out/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$out/build" --target mu --parallel 3
bin="$out/build/runtime/mu"
python3 -IB "$p/verify.py" "$bin" offline "$out/offline.jsonl"
python3 -IB "$p/judge.py" "$out/offline.jsonl" offline
python3 -IB "$p/gates.py" "$bin" "$out/offline.jsonl"
```

`project.py` 定义合成工作区和独立线性判据。`verify.py` 经 PTY 调用生产 `mu run`（DeepSeek Chat、Keep、SQLite、原有五项声明和审批）；只有 `mu_deepseek_post` 被 [本地套接字](post.c) 替换。离线策略依据实际观察生成提案，线上由父进程单次转发。不测生产 libcurl 和真实凭据加载。

- 原始 `sh check.sh` 在错误版本上退出 1。Store 对失败的副作用命令要求人工核对，故获准命令仅为 `sh report.sh`：运行原测试，验证结果和退出码组合，明确报告 `test_exit` 和原始断言。异常结果令报告失败。无论报告状态如何，独立验收都直接执行原测试。
- 只接受当前任务中已读源码、已见原始失败后的单处 `apply_edits`。仅允许比较运算符变化，不限定唯一正确解，不运行任意提案程序。每次审批与线上提案、磁盘记录和后续反馈按请求和动作身份核对。报告、测试、其他源码字节和文件集必须不变。临时工作区和白名单不是通用沙箱。
- 在线一次，`deepseek-flash / low`，8 次、每次最多 2,048 输出 token、36 步。费用单位为 1 亿分之 1 元，命中、未命中、输出每 token 分别计 4、200、800 单位。累计达到 ¥1 不再派发；非硬费用上限。失败、未知用量、截止均不重试。派发期 210 秒，进程闹钟 245 秒，计量步骤 5 分钟，作业 16 分钟。
- `judge.py` 不接收任何密钥或模型原文。按账本重算费用和顺序，重新编译临时交付副本，核验原测试与长度 0–5、取值 −2…2、查找键 −3…3 的 1,764 个边界输入。只上传脱敏账本与结果，不上传交付文件、数据库、原始消息、推理或终端内容。工作区交付不代表真实仓库发布。
