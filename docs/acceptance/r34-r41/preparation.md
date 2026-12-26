# 独立准备方的离线题单核对

[seal.py](../../../benchmarks/goal/seal.py) 接受已经核验的 catalog，单独调用时不读取归档、镜像和工作盘。[catalog.py](../../../benchmarks/goal/catalog.py) 在内存中构造 catalog 并调用同一个 `seal.prepare`。默认只输出题数与 `tasks_sha256`。仅独立准备方可在隔离的私有目录内运行。不得向实施者、候选程序或模型开放归档、缓存、回执、映射和目录明文。

## 需要的现有事实

沿用[本轮授权](approval.json)和[原封存索引](../../../benchmarks/goal/holdout.json)。按[准备说明](trials.md)先核对本地归档和原始历史，取得独立的实测材料，不重抽。输入保持只读且核验期间没有并行写入者。

- `ARCHIVE` 为已锁定的完整公开压缩包。只读内存中选中九题的文件，按 dirhash 0.5.0 默认协议计算目录摘要。核对原仓库、镜像名、交付命令、题意原始字节、verifier 配置和 tests 文件摘要。D 与既有目录、题意、起点、判题器和镜像固定值逐项比较。V/T 核对原锁定的身份、仓库、镜像和分类。仅处理现有 Git 提交交付格式。
- `CACHE` 按 [images.py](../../../benchmarks/goal/images.py) 的文件命名存放对应九套本地 Linux amd64 镜像描述、配置及全部压缩层。逐层核对长度、压缩与解压摘要，无下载路径。
- `MATERIALS/materials.json` 是一次独立准备回执。记录 `authorization_sha256` 与 `archive_sha256`，取本轮 approval.json 和原归档文件的原始字节摘要。另有 `used_repositories` 数组，纳入已知调试仓库和历史别名。保留题与其中任一重复即停止。回执的 `tasks` 对象须覆盖 D1 至 T3 九个位置。每项仅填实测 `id`、`repository`、`image`、`head`、`tree`、`f2p_total`、`p2p_total`。仓库用去除 https://、末尾斜杠和 .git 的小写路径，D 也要含主机与组织。镜像用完整上游名。两类测例数须与 tests/config.json 的两个 node_ids 数组长度相符。
- 每个位置如 `MATERIALS/D1/` 下保存 [rootfs.py](../../../benchmarks/goal/rootfs.py) 格式的 `disk.json`、完整只读 `input.disk` 和独立启动核验的 `identity.json`。disk.json 保存 `config_sha256`、`disk_sha256` 和 `bytes`。identity.json 记录所挂只读盘的 `disk_sha256`、干净初态 `clean: true`、完整 40 位 `head` 和 `tree`。独立读取的 HEAD 和树须与准备回执一致，HEAD 还须匹配任务及测试配置的起点。Eicrud 的归档起点仅 7 位。对整盘重新计算 SHA-256 作为 input_sha256，原盘需保留至复验结束。

独立准备方负责确认来源、装盘过程和客机实测记录真实对应。工具不运行项目程序，无法从两个相同的自填值证明这些事实。现有 rootfs.py 的导出命令仅覆盖公开 D。V/T 仍须独立装盘并取得同格式回执，不能借用 D 的材料。这里不执行判题控制或解封。

## 执行与交接

使用 Python 3.11 或以上。默认路径不创建文件。下列第一条命令成功后，独立准备方才可按需导出给 seal.py。重定向使用私有临时目录中新建的普通文件。工具拒绝向终端、管道、其他人可访问或非空的文件输出明文。

```sh
set -eu
set -o noclobber
umask 077
manifest=docs/acceptance/r34-r41/manifest.json
set -- "$manifest" "$ARCHIVE" "$PRIVATE_LOCK" "$MATERIALS" "$CACHE"
python3 -B benchmarks/goal/catalog.py "$@"
work=$(mktemp -d)
python3 -B benchmarks/goal/catalog.py --private "$@" >"$work/catalog.json"
python3 -B benchmarks/goal/seal.py --locked "$PRIVATE_LOCK" "$manifest" "$work/catalog.json" "$work/draft"
```

两次公开摘要必须完全相同。缺项、授权不匹配、测例或工作盘变化均须停止。直接向 seal.py 传手填文件跳过了此核验。产物仅是候选草稿，不设置 plan_sha256，不授权模型请求。后续仍需独立核验环境、控制和版本，按原有顺序解封。

离线回归命令为 `python3 -B -m unittest discover -s benchmarks/goal -p test_catalog.py`。仅使用合成材料，未据此读取或验证真实 V/T。
