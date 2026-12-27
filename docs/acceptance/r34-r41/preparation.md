# 独立准备方的离线题单核对

[seal.py](../../../benchmarks/goal/seal.py) 接受已经核验的 catalog，单独调用时不读取归档、镜像和工作盘。[catalog.py](../../../benchmarks/goal/catalog.py) 在内存中构造 catalog 并调用同一个 `seal.prepare`。默认只输出题数与 `tasks_sha256`。仅独立准备方可在隔离的私有目录内运行。不得向实施者、候选程序或模型开放归档、缓存、回执、映射和目录明文。

## 按位置预锁与装盘

新准备工作使用 [blind.py](../../../benchmarks/goal/blind.py)。预锁不需要镜像、已有试次或客机。独立脚本核对原始六个封存承诺、D 清单、归档和统一授权，按原位置计算题意、判题器、目录、起点和两类测例总数。HISTORY 为准备方私有的 JSON 对象，`used_repositories` 列出已知调试仓库和历史别名。新增冲突直接停止，不重新选题。命令只显示绑定两组原私有盲化值的整体承诺。由准备方保留首次输出，后续核对不得以重新生成的值替代。

```sh
set -eu
umask 077
manifest=docs/acceptance/r34-r41/manifest.json
set -- "$manifest" "$ARCHIVE" "$PRIVATE_LOCK" "$HISTORY"
python3 -B benchmarks/goal/blind.py pin "$@"
```

按位置导出需已有受信本地镜像缓存和校验过的 crane 绝对路径。受信归档程序可在私有进程中用 `blind.registered(*paths)` 核对第一个返回值等于 PIN，再从第四个返回值按位置取 `item['row']['id']` 和 `item['image']`。仅供内部查找，禁止打印。CACHE 使用下文文件布局。获取工具须在取得镜像描述符时保留 `CACHE/index.json`，以完整镜像名为键，对应原始 manifest 文件 SHA-256 小写十六进制。INDEX_SHA256 从独立保存的获取记录取得。事后手填映射或仅对当前文件取摘要无法证明原始标签来源。本工具无获取或登录路径。

```sh
store=$(mktemp -d)
python3 -B benchmarks/goal/blind.py export "$@" "$PIN" "$CACHE" "$INDEX_SHA256" "$CRANE" "$store" V1
```

导出只显示位置。缓存须在核验期间保持只读。原始镜像名、配置、架构和压缩层通过检查后，crane 仅从标准输入读取本地镜像。新位置目录包含 input.disk 与 disk.json，重复位置拒绝覆盖。单位置装盘不能证明实际工作区初态。

### 独立脚本生成草稿

受信准备脚本在私有进程内调用 `blind.freeze(manifest, archive, locked, history, pin, cache, index_sha256, crane, store, probe)`。路径参数用 pathlib.Path，两个摘要用字符串。store 必须是当前用户的空私有目录。此路径重新装盘，拒绝导入旧手填回执。默认保留九个位置的工作盘，分配足够存储后再执行。发生失败时保留已产生的私有材料，使用新目录恢复核验。

`probe(disk_path, job_bytes)` 由独立准备方的受信驱动提供。它必须给每盘使用全新[离线 amd64 客机](amd64.md)，将第二个参数的原始字节作为唯一任务，不把任务放到宿主执行。使用 2 vCPU 和 8192 MiB，限制时长，仅在启动程序通过独立退出通道核验并成功退出后返回完整标准输出字节。驱动必须私有保存诊断，禁止透传任何异常或原始输出。脚本不构造客机连接，不装入判题材料或执行参考解。缺少受信观测端时停留在预锁和导出阶段。

每次观测绑定新的随机值、JOB 和整盘摘要。核对只读设备、网络、干净状态、完整 HEAD 与 Git 树，最后重新读取全部盘。私有目录保留 probe.job 与 probe.log。只在全部完成后调用 seal.prepare 并写入 draft，外部只接收题数和整体摘要。回调属于信任边界，解析器无法证明伪造回调的真实性。此草稿仍没有 plan_sha256，不能启动正式请求。实际控制、相应版本冻结与解封顺序保持不变。

### 通过受信启动器观测九个初始工作区

[observe.py](../../../benchmarks/goal/observe.py) 为上面的 freeze 接入现有 [amd64 启动器](../../../tests/guest/amd64/boot.py)。命令会实际依次启动九台全新离线客机。仅独立准备方在核验过本地镜像、crane、PATH 中的 qemu-system-x86_64 和 [Alpine 输入](amd64.md)后运行。沿用首次预锁步骤的四个位置参数，使用固定的 PIN 和镜像获取时保存的 INDEX_SHA256。

```sh
set -eu
umask 077
store=$(mktemp -d)
python3 -B benchmarks/goal/observe.py "$manifest" "$ARCHIVE" "$PRIVATE_LOCK" "$HISTORY" \
  "$PIN" "$CACHE" "$INDEX_SHA256" "$CRANE" "$store" --inputs "$INPUTS_AMD64"
```

PIN 包含清单中 tasks 的完整内容。补全 D2 或 D3 的 image_sha256、input_sha256 会改变 PIN。保留原始清单及预锁值，核对仅补入同一题的实测摘要，并确认原六个位置、归档、授权和历史材料未变。按原命令另存新版本的预锁值与变更依据。不得覆盖旧值或在本命令中自动重算替换。

启动前仅核验已有本地索引、镜像描述和层是否齐备，不下载缺失项。每次装盘再核验各层内容。每台客机 2 vCPU、8192 MiB，QEMU 限时 1800 秒，启动及回收另留 60 秒。启动器的合并输出最多 64 KiB。超时或超量时终止进程组，启动器返回非零即停止。boot.failed 可能只保存失败输出的前缀。成功退出的完整合并输出保存在对应位置的 boot.raw。仅允许在 INITRD 后、首行串口输出前移除 QEMU 已知的 HT 和 cmp-legacy 两种提示，每种最多两行。其余内容仍按完整协议核对。

外部成功输出仅含题数和整体摘要。保留整个私有目录供独立复验，失败时不发布任何草稿。该步骤没有执行参考解、判题或模型任务。使用 `python3 -B -m unittest discover -s benchmarks/goal -p test_observe.py` 仅运行合成进程回归，不启动实际客机。

### 逐盘复验，减少临时空间

在上面的 observe.py 命令末尾显式加 `--discard-reproducible-disks`，对应 Python 关键字参数 `discard_reproducible_disks=True`。本模式增加一次完整导出和字节比较。每个位置只做一次客机观测。只保留一张现场只读盘。首次装盘后、再次导出前及完成比对后，均要求至少 20480 MiB 可用空间。观测成功后重读原盘核对摘要，再从同一固定索引和镜像层独立导出。使用相同 gzip 参数，按最多 1 MiB 分块读取压缩流，补齐到 512 字节扇区，计算完整 SHA-256 并逐字节对照原盘。第二次导出的压缩流不另存为盘。

供给镜像层与读取压缩流并行进行。第二次生成管道限时 1800 秒。两端都须读到文件结尾，导出和压缩进程都须成功退出。只有配置、摘要、字节数、全部内容及原文件身份一致，且空间余量仍足够，才移除本次生成的原盘。

每个位置保留 disk.json、probe.job、probe.log、boot.raw 和 rebuild.json。最后一项记录第二次导出信息、补零字节数 padding_bytes、比较结果及前四个文件的摘要。compared_bytes 是从起点起连续完全匹配的块的字节数，成功时须等于整盘长度。写草稿前重新核对全部位置的记录。任意位置失败立即停止，保留已完成证据和未通过验证的原盘，不自动补试、不接续旧目录。再次验证必须另建空目录，重新生成每个位置的观测和导出证据。

实验使用前，独立准备方须用 `restore` 从同一来源重新装盘。传入预锁时的原清单、私有草稿和成功观测时单独留存的 tasks_sha256。工具先核对题单及位置，再比对镜像配置，重读新盘核对冻结时的 input_sha256。失败时不会给出可用位置。普通 export 仅供预检。

```sh
trial_store=$(mktemp -d)
python3 -B benchmarks/goal/blind.py restore "$manifest" "$ARCHIVE" "$PRIVATE_LOCK" "$HISTORY" \
  "$PIN" "$CACHE" "$INDEX_SHA256" "$CRANE" "$trial_store" V1 "$store/draft/manifest.json" "$TASKS_SHA256"
```

## 既有独立回执的只读复核

沿用[本轮授权](approval.json)和[原封存索引](../../../benchmarks/goal/holdout.json)。按[准备说明](trials.md)先核对本地归档和原始历史，取得独立的实测材料，不重抽。输入保持只读且核验期间没有并行写入者。

- `ARCHIVE` 为已锁定的完整公开压缩包。只读内存中选中九题的文件，按 dirhash 0.5.0 默认协议计算目录摘要。核对原仓库、镜像名、交付命令、题意原始字节、verifier 配置和 tests 文件摘要。D 与既有目录、题意、起点、判题器和镜像固定值逐项比较。V/T 核对原锁定的身份、仓库、镜像和分类。仅处理现有 Git 提交交付格式。
- `CACHE` 按 [images.py](../../../benchmarks/goal/images.py) 的文件命名存放对应九套本地 Linux amd64 镜像描述、配置及全部压缩层。逐层核对长度、压缩与解压摘要，无下载路径。
- `MATERIALS/materials.json` 是一次独立准备回执。记录 `authorization_sha256` 与 `archive_sha256`，取本轮 approval.json 和原归档文件的原始字节摘要。另有 `used_repositories` 数组，纳入已知调试仓库和历史别名。保留题与其中任一重复即停止。回执的 `tasks` 对象须覆盖 D1 至 T3 九个位置。每项仅填实测 `id`、`repository`、`image`、`head`、`tree`、`f2p_total`、`p2p_total`。仓库用去除 https://、末尾斜杠和 .git 的小写路径，D 也要含主机与组织。镜像用完整上游名。两类测例数须与 tests/config.json 的两个 node_ids 数组长度相符。
- 每个位置如 `MATERIALS/D1/` 下保存 [rootfs.py](../../../benchmarks/goal/rootfs.py) 格式的 `disk.json`、完整只读 `input.disk` 和独立启动核验的 `identity.json`。disk.json 保存 `config_sha256`、`disk_sha256` 和 `bytes`。identity.json 记录所挂只读盘的 `disk_sha256`、干净初态 `clean: true`、完整 40 位 `head` 和 `tree`。独立读取的 HEAD 和树须与准备回执一致，HEAD 还须匹配任务及测试配置的起点。Eicrud 的归档起点仅 7 位。对整盘重新计算 SHA-256 作为 input_sha256，原盘需保留至复验结束。

独立准备方负责确认来源、装盘过程和客机实测记录真实对应。工具不运行项目程序，无法从两个相同的自填值证明这些事实。rootfs.py 的直接命令仅覆盖公开 D。V/T 使用上面的独立装盘路径，不能借用 D 的材料。这里不执行判题控制或解封。

### 已有回执的执行与交接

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

离线回归命令为 `python3 -B -m unittest discover -s benchmarks/goal -p test_blind.py` 和 `python3 -B -m unittest discover -s benchmarks/goal -p test_catalog.py`。仅使用合成归档、镜像流、导出程序和观测，未据此读取或验证真实 V/T，未运行客机。

## 恢复时只取已核对的题单

观测时的草稿早于新版判题登记。直接用草稿替换清单会丢失后续验证配置。[seal.resume](../../../benchmarks/goal/seal.py)只从独立准备方的脱敏草稿取出九项题单。检查当前清单尚未冻结或填入保留位置、种子相同、题单规范摘要与公开承诺相同、D 的现有字段未变、V/T 的仓库和名称为摘要。合入当前清单的内存副本后再走原登记检查。它不读取真实位置映射，不写文件，不冻结计划，也不初始化请求账本。

2026-12-27 在准备方保存的草稿上执行以下检查，总摘要为 `51db1c6cb6c4cc35d0644cc23485ba51a4a97ed9508c6999b255d15f421e9974`。最新的判题登记与批准记录保留，策略、计划摘要仍均为空。`DRAFT` 指向脱敏草稿 manifest.json。不是 V.json、T.json 或包含材料的目录。

```sh
python3 -IB - "$DRAFT" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, "benchmarks")
from goal import seal
from goal.seal import v
m = v.parse(Path("docs/acceptance/r34-r41/manifest.json").read_bytes())
resumed = seal.resume(m, v.parse(Path(sys.argv[1]).read_bytes()))
assert resumed == dict(m, tasks=resumed["tasks"])
print(v.object_digest(resumed["tasks"]))
PY
python3 -B benchmarks/goal/test_goal.py PreparationTests.test_resume_restores_only_committed_assignments
```

### 封存和镜像回执的交叉核对

`python3 -B benchmarks/goal/test_registered_inputs.py` 只读取公开登记。原总检查在复制的证据目录里未拒绝删除获取回执、改动封存位置或替换已重新计算文件摘要的镜像信息。回归用例修复前有 9 个失败项，修复后三组全部通过。`verify_goal` 和 `next_trial` 均要求封存承诺与[独立准备方的公开索引](../../../benchmarks/goal/holdout.json)相同，九题观测对应的镜像索引与[获取回执](evidence/registry.json)相同，且与归档、授权、架构、完整性和题数一致。两个阶段的 pin 分别由各自输入决定。未读保留题内容，未重新下载镜像。

### 在正式判题前核对一个保留位置

`catalog.grader_input(root, locked, store, archive, slot)` 仅在受信 Mac 内调用。root 为验收目录，locked 为原封存目录，store 指向独立观测生成的目录，archive 是已固定摘要的原始任务归档。先执行[解封条件检查](schema.md#保留题的解封顺序)，再从同组草案取该位置，核对原盘、配置、Git 起点和树、题目目录、题面、授权及判题器摘要。返回选中任务的私有元数据，不能直接写入公开分支、日志或结果。实际判题前还要重建并核对磁盘字节与客机观测。

`python3 -B benchmarks/goal/test_catalog.py -k single_grader` 仅用合成的三个验证位置，删去模拟最终题单后仍能核对 V1。改变 HEAD、树、判题器、输入或磁盘摘要会失败。未读取实际 V、T 题单，也未用此检查替代空操作和参考解。

### 保留题的独立判题程序

`heldout_grade.job` 接收上节已核对的单题信息和同一归档，再核对实际镜像配置、任务材料、测试规模和交付方式。与 D 共用 `grade.program` 生成程序。参考解只进入独立的 oracle 程序，真正的候选只接受特定基线上的提交包。`heldout_grade.receipt` 与 D 共用对结果、启动头的解析，并检查 KVM、CPU、内存、只读盘扇区、起点、树、程序和启动摘要、交付补丁与测试分母。回执用已登记的题号摘要。

`python3 -B benchmarks/goal/test_heldout_grade.py` 只检查合成输入、程序内容及虚构的三种启动记录。未运行真实保留题。对照 `ccb6a4f` 的生成器，从解析任务 TOML 到返回程序，除传入 image 参数外模板内容相同。D 远端继续使用先前固定的代码。本地接口还需接入受信传输、按题重建和真实客机，不能把这些单元测试记入 V 或 T。

### 双控制在同一份只读盘上的边界

`runner_holdout.measure(folder, spec)` 是单题连接的受信端回调。仅接受非 root 的 Linux x86_64 KVM runner，复用 `runner_workspace.prepare_disk` 生成只读盘，逐次以不同的程序和新打包的启动镜像启动客机。空操作和参考解各限 1800 秒、2 vCPU、8192 MiB。每次正常或异常退出都复查盘摘要。输入不符、超时或启动失败直接停止，先回收临时区再返回私有结果。由 Mac 对照封存清单核验测试分母和正反控制。

`python3 -B benchmarks/goal/test_heldout_grade.py -k kvm_pair` 用虚构任务与替身启动器验证正常路径、无客机、启动失败、期限边界及回收。`python3 -B benchmarks/goal/test_runner_workspace.py` 复查 D 原有准备路径。真实启动、同题材料和关闭回执仍待正式执行。

### 在隔离导出目录核对判题程序

先用 `python3 -B benchmarks/goal/test_heldout_grade.py Heldout.test_exported_helpers_match_without_private_catalog_or_desktop_imports` 复现导出包缺少 fingerprint。仅用合成题，在空环境中以 `python3 -IB` 导入导出目录的实际辅助代码，逐项比较空操作、参考解判题脚本 SHA-256。桌面保留题单、分类和解封逻辑，导出包仅含单题归档描述和所需摘要函数。校验分类的步骤仍在桌面，对分类丢失的封存任务拒绝放行。

`for name in catalog heldout_grade runner_grade runner_commit grade; do python3 -B benchmarks/goal/test_$name.py || exit; done` 合计 51 项通过，未更改运行中的公开作业。此对照未启动 Linux，也未解封或判定真实 V/T。以后在已有试次分支只更新需要的文件，不用校准版的精简 verify_goal.py 覆盖完整试次的核对逻辑。

### 受信端的双控制判定

仅对经 `catalog.grader_input` 释放的单一位置，受信端把该描述、当前登记和认证连接返回的字节交给 `catalog.grader_result`。核对规范 JSON、位置承诺、只读盘、原始提交和树、题面与判据摘要、测例数与两次独立 KVM 的时限。白名单以外的明文字段即使嵌套在分数内也不得进入材料。最后使用总检同一个 `check_control` 验证空操作和参考解的先后、原有全过、新增全败与全过。此函数本身不打开题目、不启动客机、不发布或登记结果。程序和启动镜像摘要由受信 runner 在实际开始前生成并与每次启动日志对应，桌面只复核回执，不能证明未观察到的启动。

`for name in heldout_grade catalog calibration; do python3 -B benchmarks/goal/test_$name.py || exit; done` 共 28 项通过。合成题覆盖成功、两个模式互换、跨位置、测试回归、错误树、复用启动材料、超时、额外私有字段和非 KVM。真实保留题尚未解封。
