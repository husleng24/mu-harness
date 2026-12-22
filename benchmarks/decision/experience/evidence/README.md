# Experience 实验数据

[研究结论](../RESULTS.md)和[实验协议](../README.md)说明各组的判分和限制。以下 CSV 便于直接查看，仅将归档内的 CRLF 换行转为 LF。四份 ZIP 保留 GitHub Actions 下载时的原始字节。[来源清单](manifest.json)记录采集版本、运行链接、产物编号和校验值。

|结果|数据行|用途|原始归档|
|---|---:|---|---|
|[scores.csv](scores.csv)|3,300|主试验、历史选择、提示时机与源码任务|[主试验及补充数据](mu-experience-evidence.zip)|
|[contrasts.csv](contrasts.csv)|144|同题挽回、损失和整组通过数|[主试验及补充数据](mu-experience-evidence.zip)|
|[acquisition.csv](acquisition.csv)|24|比较工具说明对采集经验的影响|[主试验及补充数据](mu-experience-evidence.zip)|
|[matched.csv](matched.csv)|216|三种模型从相同的 24 段历史接续，含复用的 72 条 Flash 评分|[共用历史](mu-experience-matched.zip)|
|[edits.csv](edits.csv)|96|从 48 个相同起点比较 DM 和 Checkpoint|[清单编辑](mu-experience-edits.zip)|
|[order.csv](order.csv)|1,154|对上述评分中的编辑任务另行核对批内执行顺序|[回读复核](mu-experience-order.zip)|

行数包含同一轨迹的不同判分，不能相加作为独立任务数。`order.csv` 的 `study` 指向 scores、matched 或 edits，再按 `panel`、`model`、`case`、`seed`、`arm` 关联。原始 `passed` 保留跨轮回读要求，`ordered_passed` 另计最后一次修改生效后同一批内有完整正确回读的交付。

在本目录运行 `sha256sum --check SHA256SUMS` 可核对归档、来源清单和表格。若要按[同批回读复核流程](../README.md#同批中先修改再回读)验证判分，在 GitHub 托管机上把前三份归档分别解开到 `$ARCHIVES/study`、`$ARCHIVES/matched`、`$ARCHIVES/edits`。用第四份归档内的 `order.csv` 逐字节比较，不需要模型或密钥。
