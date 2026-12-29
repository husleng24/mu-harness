# R34–R41 自主试次准备

本轮已做资料核对、保留题初选封存和本地机制测试。未启动真实任务、未访问账户或账单、未预留费用。脚本不会发出模型请求，也不会通过预检取得权限。验收格式见[证据说明](schema.md)。

## 已核对的公开输入

[公开归档](https://codeload.github.com/datacurve-ai/deep-swe/tar.gz/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea)对应 [smoke.py](../../../benchmarks/harbor/smoke.py) 固定的 DeepSWE v1.1 提交。实取 3,824,406 字节。检查脚本只在内存读取固定摘要的归档，不解包或运行其中的程序。保留题资格由单独的封存脚本机械筛选。题意、测试、参考解和标识不进入公开材料。

```sh
python3 -B benchmarks/goal/inventory.py "$ARCHIVE"
python3 -B -m unittest discover -s benchmarks/goal
python3 -B benchmarks/test_verify_goal.py
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

[核对结果](../../../benchmarks/goal/source.json)包括 113 题、92 个仓库 URL、106 项功能请求、4 项缺陷和 3 项增强。D 三题均属功能请求。D 以外仅有 3 个含缺陷题的不同仓库。按下述固定口径筛出 6 个互异且与 D 不重叠的仓库，已封存初选位置。正式试验所需的输入、授权、独立判题和客户端仍待核验。

每个任务声明 Linux、2 CPU、8192 MiB 内存、20480 MiB 存储、执行和判题禁网、独立判题环境。D 三题的 agent 和 verifier 时限分别是 10800 秒和 1800 秒。对三张 D 镜像的公共 ECR 清单执行匿名只读 GET 均返回 HTTP 401，未取得层大小或实际配置摘要，未拉取镜像。20480 MiB 是环境存储要求，镜像本身另需空间。本机未找到标准匿名镜像仓库客户端。D 的 Dockerfile 未钉死 CPU 架构，Eicrud 中 amd64、arm64 仅为软件源支持范围。不能从客机架构或软件源推断实际镜像可运行的平台。准备方须先核对镜像配置摘要、CPU 架构、镜像可用后的实际剩余空间、内存、进程和打开文件限制。[历史环境说明](../../../benchmarks/harbor/long-tasks.md)还记录了 Eicrud 因打开文件上限导致原有测试失败的情况。

D 的 prompt_sha256 取 instruction.md 原始字节，start_sha256 取 metadata.base_commit_hash 字符串的规范 JSON 摘要。verifier_sha256 取二元数组的规范摘要，第一项是 task.toml 中 verifier 对象的规范摘要，第二项是 tests/ 下文件相对路径到原始字节摘要的映射。镜像摘要来自既有固定值，仍需与实际 Linux 镜像核对。任务 checksum 沿用 Harbor dirhash，独立于归档摘要和镜像摘要。尚无真实输入快照，不能用起点提交代填 input_sha256。

## 保留题初选和复核

[holdout.py](../../../benchmarks/goal/holdout.py) 按上游类别和参考补丁做静态筛选，不读取保留题判据。程序只输出[封存摘要](../../../benchmarks/goal/holdout.json)。这一步核对了六个位置的资格与顺序。manifest 中 V/T 的完整条目留空，等独立准备方取得实测材料后再补。

- 多文件缺陷要求上游 bugfix 且涉及至少两个实现文件。排除测试、示例、文档、生成代码及依赖目录。功能题要求上游 feature_request 且涉及实现文件。
- 长链定位优先从 feature_request 和 enhancement 中分出。在三个不同的实现文件中，新代码须有连续两段跨文件符号引用，目标符号在变更中仅有一个声明文件，路径须跨目录。这是可复查的文本条件，不能据此断言实际定位难度。
- 排除 D 和本地既有历史中出现过对应任务 ID、仓库 URL 或完整镜像名的仓库。对初选时本地所有 Git 引用可达的对象原始字节做匹配。只覆盖本地可见历史，不覆盖未登记的试验、压缩文件内部或远端独有记录。有新的已使用证据须报告冲突。
- 以清单种子和稳定 ID 排序，按 V、T 各三种类别建立不同仓库的一对一匹配。初选时用新的私有目录独占保存两组映射、两份独立随机盲化值和当时的 Git 引用。目录权限 0700，文件权限 0400。各项公开摘要绑定归档、所属组的盲化值、位置和私有记录。相同锁定材料可重复核对。只给调优方公开摘要，禁止把私有目录提交、打包或挂到项目执行环境中。克隆仓库不包含该目录，换机须由准备方单独保管和迁移原件，不得重抽。

独立准备方执行以下只读复核。它使用原始历史快照重新选择并核对全部六项，不展示身份、补丁或判题内容。

```sh
python3 -B benchmarks/goal/holdout.py --check docs/acceptance/r34-r41/manifest.json "$ARCHIVE" "$PRIVATE_LOCK"
```

## 取得独立授权和材料后冻结完整题单

独立准备者使用经授权的本地材料，按版本固定的完整 task 目录重新计算 dirhash，核对原始镜像、起点、实际工作树、题意、判题器、测试数和交付条件。输入是一份受保护的本地 JSON 证明清单，程序不替代其来源核验。

- source 和 revision 分别为 `datacurve-ai/deep-swe` 与 `0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea`。authorization_sha256 绑定本地任务材料的使用范围，不代表模型授权。
- tasks 数组每项给出 id、稳定 repository 标识、approved 和 used 布尔值。包含曾用于调试的仓库记录。所有获准项给出与 [manifest.json](manifest.json) 中 D 相同的任务字段，包括全部已核验摘要。D 之外另填 category，取 multi_file_bug、feature 或 long_chain。D 使用清单中的标识，V/T 授权回执使用去除 https:// 与末尾 .git 和斜杠的小写仓库 URL。历史别名须在输入阶段统一。
- [seal.py](../../../benchmarks/goal/seal.py) 固定使用原选定的六个位置。即使授权回执后来多了其他可选题，也不得换题。缺项、资格或摘要漂移、重复材料均停止。输出目录必须尚不存在。

```sh
python3 -B benchmarks/goal/seal.py --locked "$PRIVATE_LOCK" docs/acceptance/r34-r41/manifest.json "$PRIVATE_CATALOG" "$NEW_PRIVATE_DIR"
```

D.json、V.json、T.json 由独立准备者保管。草稿 manifest.json 以摘要代替 V/T 名称和仓库，assignment_sha256 绑定原始记录与材料授权。摘要可用于复核，不能代替访问控制。调优期间只给实施者展示整体摘要。冻结相应版本后才由准备者解封、复核同题同条件的空操作和参考解，并为公开判分记录使用同一匿名标识。未取得实验授权前保留 policy 和 plan_sha256 为空。

## 请求账本和停止条件

[journal.py](../../../benchmarks/goal/journal.py) 供受信驱动调用。每轮只有一个由授权记录指定的私有本机目录，权限 0700，禁止把它挂到项目环境。SQLite 文件以 0600 独占新建。事务使用 BEGIN IMMEDIATE 和同步持久化。不同进程共享一个余额，串行派发。启动时用已有文件恢复，没有自动初始化、清零或重放。账本不是执行器，外层驱动仍须绑定批准的目录、限制实际请求和时长、处理凭据、复核发票及故障证据。

1. 核对授权、版本、题单、模型、单价及硬上限后，按[格式](schema.md)锁定 plan_sha256。首次用 `journal.create(folder, manifest)`，恢复用 `journal.Journal(folder, manifest)`。先读 `status()` 检查 pending、reserved、charged 和 remaining，未决时只可对账。
2. 每次派发前执行 `reserve(position, request_id, max_input, max_output)`，参数是受传输层强制的输入和输出 token 最坏上界。按两类输入中的高价计算预留。只有预留持久化返回后才可派发一次。位置使用 order 中的字符串，计费控制使用完整的阶段、版本、平台、检查名路径。控制共用全轮余额。
3. 取得可信使用量后用 `reconcile(request_id, model=..., input=..., hit=..., miss=..., output=..., charged=...)` 核销。未知、计价不符、崩溃或写入失败均停止后续请求，保留原预留，先复核受保护记录。不得因未收到回复就把费用置零。每次请求号全轮唯一。
4. 从 `events(position)` 取得与检查器相容的计量字段，补入实际动作、观察和耗时，核对原始账本并生成脱敏文件。用 `finish(position, artifact_sha256)` 结案。正常失败也结案。外部故障须有独立证据，只有对应的已批准修订才允许指定 trial 为 2。任意新目录都不能自行恢复授权。

## 仍缺的条件

现有 [DeepSWE 工作流](../../../.github/workflows/deep-swe.yml) 只供历史的固定分支、固定仓库和无凭据预检。[旧 runner](../../../benchmarks/live/runner.py) 仅将 mu-long 分配给 DeepSWE，其他客户端使用别的题单。旧 worker 直接进入 Task。[旧桥接](../../../benchmarks/live/client.mjs) 将 Pi 的 Chat 与 Codex 的 Responses 映射到预设的 deepseek-flash/max，并依赖打包后的客户端路径。当前开发机 PATH 可找到 Pi 和 Codex，未找到这些 Linux 打包路径、Docker、Podman、Harbor 或 dirhash。旧桥接和既往统计均无法证明新版三端在相同条件下工作。

真实派发前还需满足独立客机和镜像、完整私有题单、独立验证、生产入口、三端官方构建身份、无账户双轮工具反馈、共同模型实际版本与推理方式、可强制的计费上界及实际驱动集成。外部试验另列明要发出的题意、获准文件片段、工具反馈等数据范围，指定模型、服务、客户端、请求次数和时限上界、单价、每次及全轮含控制的最坏费用、异常停止条件和明确授权。本轮后续已获得限定授权，见下文。

## 本轮授权与实际准入

2026-12-26 用户明确允许按[本轮范围](approval.json)使用现有 DeepSeek API 账户。24 个首试与全部计费控制合计最多 ¥30，每试最多 ¥10、70 个请求、3 小时，判题另限 30 分钟。禁止自动补试和使用 Pi、Codex 登录账户。只可外发公开任务、客户端指令和工具定义、获准的公开源码、差异与观察。不得把密钥写入题面或日志，不得发出私有仓库、参考解和隐藏判据。预算不沿用 R33。

[官方价目](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)于当日复核。使用 deepseek-flash（DeepSeek-V4.1-Flash-1214，high），只在预先确定的空闲时段内运行。同一请求按 1,048,576 输入和 393,216 输出、全未命中峰值费率最多预留 ¥5.24288。按服务实际返回的命中、未命中与输出计量核销。模型身份、费率或隔离发生变化，预留不足，超时未决或计费不明时停止，不把预留当作已核销。未使用完的总额也不保证能预留下一个请求。

当前无已启动的正式请求。首次检查发现控制进程不可见 MU_DEEPSEEK_API_KEY，仅检查变量存在性。保留的 policy 和 plan_sha256 空值表示输入和实际窗口尚不齐全，不能从授权摘要直接启动试验。

## D 镜像的只读预检

按 [go-containerregistry v0.20.6](https://github.com/google/go-containerregistry/releases/tag/v0.20.6) 的公开 SHA-256 校验 Darwin arm64 压缩包，使用其中的 crane。首次请求超时，续传后归档摘要为 `ae30b28498de3e1ac51a37042eab46116ec70d86aa9d10431a1fbde35b9918b9`。以下 CRANE 为已校验程序的绝对路径，CACHE 是新建的私有目录，不能使用已有登录配置。仅下载三道公开 D，V 和 T 继续封存。

```sh
set -eu
export CACHE CRANE
python3 -I - <<'PY'
from pathlib import Path
import json, os, subprocess
root = Path(os.environ['CACHE'])
for name, spec in json.load(open('benchmarks/goal/source.json'))['diagnostic'].items():
    for command in ('manifest','config'):
        raw = subprocess.check_output([os.environ['CRANE'], command, spec['image']],
            env={'PATH':'/bin:/usr/bin','HOME':str(root)})
        (root / (name+'-'+command+'.json')).write_bytes(raw)
PY
python3 -B benchmarks/goal/images.py "$CACHE" --metadata
python3 -B benchmarks/goal/images.py "$CACHE" --public-crane "$CRANE"
python3 -B benchmarks/goal/images.py "$CACHE"
```

[描述符核对](evidence/diagnostic-configs.json)匹配现有 Docker Image ID。三套镜像均为 linux/amd64，共 42 个不同压缩层，合计 1,352,347,680 字节。完整预检还须校验每层压缩内容、长度及解压摘要。架构与工程验收的 arm64 不同，另需专用客机与同条件的判题预检。仅配置摘要吻合不能授权进入首试。

### 实际下载与目录校验

42 个共享层全部通过压缩和解压双摘要检查，[统计](evidence/d-images.json)含 4,389,805,056 字节未压缩层。D 三项的 dirhash 与原有预登记 checksum 逐一匹配。只把数据当作文件，宿主不执行归档程序。首次独立校验在临时 venv 中使用以下 PyPI wheel。三题均与 catalog.checksum 的内存计算结果相同，已改用同一份内存校验，不再要求安装这些包。

| wheel | SHA-256 |
|---|---|
| dirhash 0.5.0 | 523dfd6b058c64f45b31604376926c6e2bd2ea301d0df23095d4055674e38b09 |
| scantree 0.0.4 | 7616ab65aa6b7f16fcf8e6fa1d9afaa99a27ab72bba05c61b691853b96763174 |
| attrs 26.1.0 | c647aa4a12dfbad9333ca4e71fe62ddc36f4e63b2d260a37a8b83d2f043ac309 |
| pathspec 1.1.1 | a00ce642f577bf7f473932318056212bc4f8bfdf53128c78bbd5af0b9b20b189 |

### 判题输入复核

从目标树按上文准备的本地缓存、固定题库和[客机输入](amd64.md)重建 D 的六个判题程序与 initramfs。只比较摘要，临时文件在私有目录中自动移除。此步骤没有启动客机，也没有运行题目。

```sh
set -eu
umask 077
python3 -B - "$CACHE" "$ARCHIVE" "$INPUTS_AMD64" <<'PY'
from pathlib import Path
import sys, tempfile
sys.path[:0] = ['benchmarks/goal', 'tests/guest/amd64']
import boot, grade
cache, archive, inputs = map(Path, sys.argv[1:])
root = Path('docs/acceptance/r34-r41')
v = grade.v
m = v.parse((root/'manifest.json').read_bytes())
v.registration(m, [])
for key, pin in m['diagnostic_calibration']['tasks'].items():
    prior = v.artifact(root, pin['artifact'], pin['sha256'])['details'][key]
    name = m['tasks'][key[-2:]]['id']
    for mode, job in pin['jobs'].items():
        program = grade.job(cache, archive, name, mode)
        v.require(v.sha(program) == job['job_sha256'], 'grader drift')
        with tempfile.TemporaryDirectory() as tmp:
            boot.pack(Path(tmp), inputs, program, prior['disk']['bytes']//512, False)
            image = (Path(tmp)/'initrd.cpio').read_bytes()
            v.require(v.sha(image) == job['initrd_sha256'], 'boot image drift')
        print(key, mode, 'verified inputs')
PY
```

### D 判题控制

使用[专用 amd64 客机](amd64.md)，按 D 登记次序逐题构建。下面 INPUTS_AMD64 是该客机的依赖目录。CACHE、CRANE 与 ARCHIVE 见上文。工作目录必须私有，job 内含判题材料，禁止提交。根文件系统来自已校验的 layer，经 crane export 从本地标准输入展开，QEMU 载入只读盘，客机配置 2 vCPU、8192 MiB、只有回环，判题上限 1800 秒。每组从同一个盘重新启动。仅受信装配以客机 root 准备资源。工作负载在 nosuid 挂载内以 UID/GID 1000 运行，不能获得串口或管理通道。没有与模型的数据交换。

下列命令适用于下一次在[专用 x86_64 KVM 环境](amd64.md)上的冷启动复核。原 TCG 历史执行时无 --kvm。指定 KVM 失败即停止。三题分别用新目录，以清单 D1 至 D3 的 id 设置 name。派发前还需逐项核对磁盘摘要、起点、客机回执、权限和正式计划。

```sh
set -eu
umask 077
private=$(mktemp -d)
name=httpx-streaming-json-iteration
python3 -B benchmarks/goal/rootfs.py "$CACHE" "$name" "$CRANE" "$private/input.disk" >"$private/disk.json"
for mode in nop oracle; do
  python3 -B benchmarks/goal/grade.py "$name" "$mode" "$CACHE" "$ARCHIVE" --job "$private/$mode.job"
  python3 -B tests/guest/amd64/boot.py --kvm --inputs "$INPUTS_AMD64" --disk "$private/input.disk" \
    --job "$private/$mode.job" --memory 8192 --cpus 2 --timeout 1800 >"$private/$mode.log" 2>&1
done
python3 -B benchmarks/goal/grade.py "$name" check "$private/nop.log" "$private/oracle.log"
```

check 会按清单核对日志首部的程序摘要、启动镜像、CPU 和内存。旧日志不能用于当前校准。控制只检查判题器。空操作的 Git 差异必须为空。参考解在单独克隆内提交，按 task.toml 指定起点收集二进制差异，在原始干净副本执行随题的 test.sh。对照核对起点和 Git 树相同，再交给原 verify_controls 核验测试计数。真实尝试只允许收集客户端实际提交，禁止借用此参考解路径。当前没有正式任务工作区身份或三端同条件执行证明。

### 私有准备方核对九套公开镜像

沿用[独立准备入口](preparation.md)。在旧目录外建立私有缓存或使用上文已经验证的 D 专用缓存。按首次封存的 tips.json 复算[历史使用集合](../../../benchmarks/goal/holdout.py)。以下 HISTORY 位于独立准备方的私有目录，命令只写仓库历史而不输出任何名称。不要公开 CACHE 的目录内容。每次填入实际 D 的工作盘和镜像摘要后，重新计算 PIN 并保留前一值。它绑定当前草稿，原选择不会被替换。

```sh
set -eu
umask 077
manifest=docs/acceptance/r34-r41/manifest.json
python3 -B benchmarks/goal/holdout.py --check "$manifest" "$ARCHIVE" "$PRIVATE_LOCK"
python3 -B - "$ARCHIVE" "$PRIVATE_LOCK" "$HISTORY" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, 'benchmarks/goal')
import holdout
tasks = holdout.inputs(Path(sys.argv[1]))
tips = json.loads((Path(sys.argv[2]) / 'tips.json').read_bytes())
used = holdout.seen_repositories(tasks, holdout.history(tips))
used |= {tasks[n]['repository'] for n in holdout.v.D}
with Path(sys.argv[3]).open('x') as out:
    json.dump(dict(used_repositories=sorted(used)), out)
PY
set -- "$manifest" "$ARCHIVE" "$PRIVATE_LOCK" "$HISTORY"
pin=$(python3 -B benchmarks/goal/blind.py pin "$@")
set -- "$@" "$pin" "$CACHE" "$CRANE"
python3 -B benchmarks/goal/registry.py "$@"
```

最后一条仅在首次登记时执行。它从已授权的公开镜像库取得 manifest 和 config，使用空 HOME，核对来源、架构、层清单和摘要，独占创建 index.json。后续用首次返回的 index_sha256 复验，不重新选取标签。下载前检查镜像增量与 20,480 MiB 可用容量。下载仅允许存在于固定清单的层，逐层检查压缩和还原摘要。

```sh
python3 -B benchmarks/goal/registry.py "$@" --index "$INDEX_SHA256"
python3 -B benchmarks/goal/registry.py "$@" --index "$INDEX_SHA256" --download
```

2026-12-27 按原历史核实 3 个已用仓库，6 个保留仓库的封存索引未变。D1 已登记时 PIN 为 `02d6acfe3471c474a47efefdae91540dd86a8209299f8f3293cf989805daf5b2`，D2 后为 `986d77006b25c03dc6724aabbfaff6332836737437d4cc12bc3a5a3042af2152`。9 套描述符全部为 Linux amd64，索引 SHA-256 为 `b147341f4640f0e5b47526600b4fb405434c4db0e727eb4098e729883a5e756f`，64 个不同压缩层合计 3,599,033,549 字节。D 以外还缺 2,246,685,869 字节。首次完整下载所需 23,721,522,349 字节，当时可用 15,332,519,936 字节，退出 1，未开始新层下载。元数据通过并不代表工作盘已齐、环境已获准、计量开始或保留题已解封。

容量恢复后沿用同一 PIN、缓存、原始索引再次执行上述 --download。退出 0。复核时禁用下载，仅调用 images.catalog 和 images.verify 逐层复读。[脱敏记录](evidence/registry.json)的 64 个不同层均通过长度、压缩与还原摘要核对，还原字节合计 8,306,258,944。完整层缓存不自动赋予判题或客户端权限。新客机挂载前仍须检查逐盘身份和可用容量。

## 2026-12-27 公开判题分支

用户单独批准在标准 GitHub 托管 Linux runner 上做 HTTPX、Tengo、Eicrud 三题各两次离线对照，限 `husleng24/mu-harness` 的临时分支 `bench/r34-controls-01`。本次例外只允许复用该分支的 `deep-swe.yml`、公开判题代码、公开输入摘要和脱敏结果。未授权上传模型密钥、客户记录、V/T、私有材料或启动真实模型工作流。旧的[模型账户授权](approval.json)和判题登记没有改变。

从公开 main `e141623` 的独立检出准备分支。[导出程序](../../../benchmarks/goal/runner_export.py)只写校准所需的 16 个文件，保留原有公开仓库中的 DeepSWE 判据。它从原始记录复核基线，逐项取出 D 的身份与摘要。工作流另行指定仓库、操作者、分支、前一提交及首次运行，只读检出，关闭凭据持久化。以下命令仅在临时目录检查提交中代码与本地输入的一致性，不会创建分支或触发运行。

```sh
python3 -IB - "$revision" <<'PY'
from pathlib import Path
import subprocess, sys, tempfile
def git(*args):
    return subprocess.check_output(["git", *args])
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    subprocess.run([sys.executable, "-IB", "benchmarks/goal/runner_export.py", root], check=True)
    files = {str(f.relative_to(root)) for f in root.rglob("*") if f.is_file()}
    changed = set(git("diff", "--name-only", "e141623", sys.argv[1]).decode().splitlines())
    assert changed == files | {".github/workflows/deep-swe.yml"}
    for name in files:
        assert git("show", sys.argv[1] + ":" + name) == (root / name).read_bytes()
PY
```

[下载入口](../../../benchmarks/goal/runner_fetch.py)在新的 0700 目录内校验固定的十份 Alpine 材料、上游公开归档、Linux x86_64 的 crane v0.20.6 和三题镜像。下载工具使用空 HOME。公开仓库的清单、配置、层逐个读取，间隔一秒。只有收到 TOOMANYREQUESTS 才清除未完成的下载，分别等 15、30 和 60 秒后再次读取同一对象。持续限流、其他下载错误或摘要不符时终止。此处理不适用于客机启动、判题或模型请求。受信准备步骤可访问公开来源，项目和验证脚本均只在禁网、无宿主挂载的客机内执行。Linux 导出用 zlib 级别 1，逐盘与原登记长度和 SHA-256 比对。Mac 清理前对 HTTPX 重压缩验证，按原 Unix gzip 头输出，全部 969,659,392 字节含扇区补齐与原盘相符。

[判题入口](../../../benchmarks/goal/runner_grade.py)先强制 KVM 自检。每题导出一次只读盘，按登记顺序独立冷启动两次，各 2 vCPU、8192 MiB、1800 秒。启动前核对程序与 initrd，结束后检查独立退出通道、回环网络、只读盘、起点、差异及测试计数。判据不满足的完整结果也会落盘。准备或启动失败时停止，不退回 TCG 或宿主。仅允许上传 `results/D1.json`、`D2.json`、`D3.json`，暂存期 3 天。原始判题日志、参考解及隐藏检查不出 runner。验收使用独立保存的脱敏回执，平台归档过期不影响本地复核。

## 托管 KVM 对照回执

2026-12-27，两个标准 ubuntu-24.04 托管 runner 分别启动独立的 x86_64 客机，均要求 KVM。两次 42 层校验通过，自检结果摘要相同，为 `8532059ac88c9733a56a9c2f42eb0c26b9046c9ce6d685929a7434cea732e882`。两台机器不保证物理 CPU 一致。逐题核对完整配对，未拼接跨次的两个分数。

| 题目 | 运行及回执 | 空操作，旧 / 新 | 参考解，旧 / 新 | 两次耗时，ms | 奖励 |
|---|---|---|---|---|---|
| HTTPX | [b8c4c9f](https://github.com/husleng24/mu-harness/actions/runs/52033082052) [D1](evidence/a-d1-kvm-2.json) | 1404/1404，0/108 | 1404/1404，108/108 | 30027，29325 | 0，1 |
| Tengo | 同上 [D2](evidence/a-d2-kvm-2.json) | 132/132，0/91 | 132/132，91/91 | 29931，30026 | 0，1 |
| Eicrud | [9687d58](https://github.com/husleng24/mu-harness/actions/runs/52053276395) [D3](evidence/a-d3-kvm-2.json) | 168/168，0/14 | 168/168，14/14 | 159231，166313 | 0，1 |

第一次运行在用户要求暂停时取消。D1、D2 已完成整对末尾的只读盘复核并生成文件。D3 首次空操作 181507 ms，旧 168/168、新 0/14，日志摘要 `8d3e96d25711c848dfbcb012af731133da6b442118e51430575700cca65c0ce3`。参考解于 00:52:40 UTC 启动，00:53:08 取消，无分数、无末次盘复核、无回执。恢复时用 `runner_grade.py "$private" results --only D3`，先核对完整计划，再单独重做这一对。两次均记录 nofile 65536、MongoDB 日志已写入、服务已启动。

用上述 16 文件对照命令核对两个提交。b8c4c9f 的导出器及输入取本地 b18b312，9687d58 使用增加单对选择后的导出器。两者间仅工作流和 runner_grade.py 不同。判题脚本、启动镜像、参考补丁、工作盘、CPU、内存和原时限不变。分别核对在线作业、归档 SHA-256、归档清单、上传的原始 JSON、启动及结束标记、逐次耗时、受限日志摘要和计数，再和登记材料核对。归档过期后以保留的原字节复算，原始客机日志没有公开。

| 运行 | 归档编号 | ZIP SHA-256 | 仅含 |
|---|---|---|---|
| 52033082052 | 17945946225 | `07b89a74f4e337436baffae34e671969455d782cca58ad56890f3b8b9f66d8a1` | D1.json、D2.json |
| 52053276395 | 17952823923 | `864ef8bd467bace93a0845146c39c3056fb6cdce830b2feda70b340a23b4e3f6` | D3.json |

```sh
gh api "repos/husleng24/mu-harness/actions/runs/$run" --jq '[.head_sha,.status,.conclusion,.run_attempt]'
gh api "repos/husleng24/mu-harness/actions/runs/$run/artifacts" --jq '.artifacts[]|[.id,.digest,.size_in_bytes]'
gh api "repos/husleng24/mu-harness/actions/artifacts/$artifact/zip" > "$tmp/control.zip"
shasum -a 256 "$tmp/control.zip"
unzip -Z1 "$tmp/control.zip"
unzip -p "$tmp/control.zip" "D$n.json" | cmp - "docs/acceptance/r34-r41/evidence/a-d$n-kvm-2.json"
```

`results.jsonl` 原记录逐字节保留，前缀摘要 `eb5debf48333d3806fa248a79f508de828fb757435c8c4304fd27fa8ee261569`，追加三条 trial=2 的离线控制后为 `7e7ba67a4ec6e295a4055d019b77952f44766b9978d5ab5e3c2096781eee3ce9`。这六次没有调用模型，不占用自主首试。

### 诊断题的独立判题入口

在临时分支按 `runner_export` 投影的公开输入上，`runner_workspace.diagnostic(slot)` 限定 D1–D3 的登记顺序和磁盘、提交、树与判题摘要。依次调用 `runner_workspace.prepare(project, spec)` 和 `runner_commit.prepare(project, spec)`。客户端关闭、工作盘冻结、采集通过且卸载后，才把 `collect.read` 的交付对传给 `runner_commit.evaluate`。确认没有交付时显式传两个 `None`，在新客机按原空操作作业判题，保留无交付的失败。输入损坏、缺失、未知或超时不得调用上述分支。HTTPX 无关提交的 `verify` 仍要求原测试 1404/1404、新测试 0/108 和零分。

`(cd benchmarks/goal && python3 -B -m unittest test_runner_workspace test_runner_commit)` 通过 22 项离线测试。覆盖预登记磁盘、无提交、提交、MongoDB 启动标记、异常不重试。未在此步执行新题目或调用模型。

### 一份登记镜像贯穿启动与判题

[首次映射预检](https://github.com/husleng24/mu-harness/actions/runs/52066529817/job/160991313982)在核对 187 项客户端输入后，公开 ECR 元数据读取返回 `TOOMANYREQUESTS`。按原规则等待 15、30、60 秒，仍限流。尚未启动客机，既没有执行任务也没有派发请求。此处不能认定挂载或审批成功。

检查部署发现原先准备判题时会再次按镜像标签下载 manifest、config。现在只在本次 runner 临时目录留存最初验证的这两个描述文件，删除大层缓存。判题端独立重新做 `images.catalog` 校验，缺失即停止。减少后续读取无法消除首次下载的限流。未跨作业缓存或变更镜像来源、下载等待、判题阈值。

`runner_commit.launch_input` 另核对题目压缩包、原始题面字节、镜像、任务起点、工作盘与判题摘要。只有题面原文和五项摘要可以返回试次启动方。D3 保留上游七位基线前缀的摘要，客机完整提交与树另核对。`(cd benchmarks/goal && python3 -B -m unittest test_runner_workspace test_runner_commit)` 27 项通过。

### 托管 D 试次的启动记录

用 `benchmarks/clients/hosted_job.py` 的 `render` 仅更新已验证分支上原文件的固定参数。作业总长 255 分钟，包含就绪等待和独立判题。`verify` 比较从 `2d696ea` 起每个 Git 树、工作流精确字节、前一提交、客户端和一次性桌面证书 pin。推送前另核对远端分支头，只做快进。`hosted_receipt.py` 的就绪文件只绑定本次部署。用户批准的例外见[传输范围](connection.md#正式传输范围)。所有在途和已结算费用均由 Mac 上的唯一账本决定。

| 位置 | 托管作业 | 观测 | 计费 |
|---|---|---|---|
| D1/A 准备 1 | [889ed96](https://github.com/husleng24/mu-harness/actions/runs/52070858619/job/161005126132) | 187 项固定输入通过。公开镜像清单连续限流，等待 15、30、60 秒后停止。2026-12-27 06:49:15 UTC 退出，未启动客机，未发就绪回执，桌面私钥已删除。 | 0 次，无预留 |
| D1/A 准备 2 | [420477c](https://github.com/husleng24/mu-harness/actions/runs/52071242118/job/161006341756) | 相同公开镜像 manifest 和 config 已恢复。已验证输入、构建、磁盘与启动，等待 Mac 附着超时，2026-12-27 06:59:49 UTC 已退出。Mac 的 `gh run list` 查询长时间未返回，未取就绪凭证，已确认无调用并清除未用私钥。 | 0 次，无预留 |

后续启动改为按确切 head SHA 直接读取 GitHub Actions 的公开运行信息，每次读取限制 25 秒，只取对应既有工作流、分支、触发者和首次运行。依次验证就绪归档、机器绑定、预算与服务条件。任何实际模型提交或客机效果均不重发。

### D1 A 版首试的外层传输中断

2026-12-27 [4061d4f 的正式试次](https://github.com/husleng24/mu-harness/actions/runs/52072325235/job/161009751806)在 UTC 07:06:06.162 首次预留，07:10:45.512 核销第 33 次调用，07:11:06.246 Mac 已记录终止。33 个真实调用，输入 414097 token，其中命中 83968，未命中 330129，输出 16926。按[服务单价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)每百万 token 分别 ¥0.02、¥1、¥4，合计 ¥0.39951236。无未决预留。核费与模型返回后的客机状态分开处理。

[账单和试次](evidence/trial-r34-d1-a-1.json)与[故障证据](evidence/hosted-d1-a-1.json)逐项复核。受保护账本共 130 条放行意图，含开通、33 个回复、96 个工具提议。55 个读取获准，11 个普通执行获准，30 个 Bash 提议被拒绝。前 94 个观察实际进入模型输入，63 个正常，1 个错误，30 个拒绝。最后两个读取的请求号为 128 和 129，缺少后续模型输入。没有写入工具或 Git 交付授权。普通命令可改副本，缺少最终版本观测，不能断言没有改动。

Mac 的 133 个 HTTPS 请求收到了响应头，132 个收到了完整正文。最后一项已通过状态和类型检查，读取正文时在 `channel_test.py` 的 `response.read` 抛出 TimeoutError。该位置对应本轮本地 ca23ff2 的第 272 行。托管端同一代码只有处理后才能给出正常响应头。断点位于外层 HTTP，无法认定是 Mac 代理、隧道还是上游链路丢失数据。没有收到客户端终态，不能把传输超时归给任务求解、模型或判题。未重发最后一帧。

Mac 停止放行并删除端点私钥。`gh run cancel 52072325235 -R husleng24/mu-harness` 后，`gh api repos/husleng24/mu-harness/actions/jobs/161009751806` 显示等待步骤取消、回执跳过、临时文件清理和作业收尾成功，UTC 07:12:01 已终止。[托管 runner 生命周期](https://docs.github.com/en/actions/how-tos/manage-runners/github-hosted-runners/use-github-hosted-runners)规定任务结束即释放独立虚拟机。此次清理依据为外层一次性机器终止、无对外交付和账本无预留。没有客机内部正常卸载或独立判题回执。故按第 4 节将首次标为 `external_invalid`，保留缺测，原始费用计入组别与全轮。

### 原题替代前的验证

[用户授权](evidence/authorization-d1-a-2.json)仅对应 `R34/D1/A` 的首次摘要 `f0f8b32b3e0f303ea775357bb7ddc98ad2fca6e5d11e43307928267f8046f707`。原始计划和批准文件摘要均保持。Mac 连接和头阶段各限 15 秒，已通过头校验的正文改为独立累计 60 秒，逐次收紧剩余时间。超时报告阶段和已读字节数。无重发，不改变 3 小时、70 次、¥10 和全轮 ¥30 的约束。

`python3 -B benchmarks/clients/test_channel_test.py` 共 10 项。模拟 40 秒和 19 秒分段返回、分块传输、超时、错误长度和一次发送上限。[8363db4 的作业](https://github.com/husleng24/mu-harness/actions/runs/52073699964/job/161014105460)使用相同的临时分支模板，Mac 改用 `python3 -IB benchmarks/clients/native_desktop.py "$folder" --run "$run"` 做合成控制。`mode=trial` 仅标记模板。实际使用 6 个合成回复，0 个真实模型请求。确认 20 个加密交换、编辑和回读、单独提交、卸载和独立判分，原测试 1404/1404，新测试 0/108，符合无关修改的预期。[回执摘要](evidence/transport-d1-a.json)标注为 synthetic，不能充当自主试次。该控制验证修正后的完整流程，尚不能保证长连接不再中断。

### D3 的数据库证据

`MONGO_LOG=ready` 只表明启动条件就绪。原 `runner_commit._boot` 未保留随后的 `MONGO_LOG=written` 与 `MONGO_LISTENING=yes`，即使已有分数也无法从正式材料确认数据库确实启动。离线提交回归在 D3 首次出现 `None`，而判题日志已有正向信号。现在要求 nofile 为 65536，两项信号各一次且顺序正确，在接收客机退出前完成核对。空交付与正式提交使用相同规则，缺项、重复、乱序或伪造布尔类型均不可用于判分。`python3 -B benchmarks/goal/test_runner_commit.py` 通过 20 项。真实启动仍以每次正式作业自己的回执为准。

`grade.py` 已经生成这些标记，未改变判题程序、任务、模型或客户机输入。临时分支在第一个 D3 作业才切换到包含 `benchmarks/goal/runner_commit.py` 的修订树，其余路径沿用 `2d696ea`，工作流仍按逐次固定参数核对。`git diff-tree -r --raw` 对比离线构造的树只有这一个文件变化，SHA-256 为 `490f9e3d632854c4ffd61cb000813f2bd76360d555c0cf81e2ca17c6f605db4f`。`hosted_job.py` 对替换后的整棵树按原算法重新固定，不允许回退或夹带其他修改。

### 第一次替代的独立对账

[4790af5 作业](https://github.com/husleng24/mu-harness/actions/runs/52074389450/job/161016279939)沿用登记的 D1/A 镜像、授权、判题、模型和全轮限额。UTC 07:25:43.185 首次预留，07:27:31.142 结清第 11 次，07:28:36.747 Mac 报响应正文超时。输入 77126 token，命中 24448、未命中 52678，输出 2657，费用 ¥0.06379496。两次合计 ¥0.46330732。无在途请求，剩余 ¥29.53669268。

[故障记录](evidence/hosted-d1-a-2.json)有 38 条意图，含开通、11 个模型响应和 26 项工具授权。7 个获准的读取、5 个获准的普通命令、14 个拒绝的 Bash 提议。实际进入模型后续输入的有 24 项，其中 11 个成功、13 个拒绝。末两项为 36 号读取与 37 号拒绝，均没有下一次模型输入可核。无 Git 放行。不能从缺失的终态推断工作树、内部清理或评分。

发出 41 次外层 HTTPS 请求，41 次收到响应头，40 次取得完整正文。最后一次已读 18711 字节，在正文累计 60 秒期限内未读完。另一次连接在应用提交前遇到 TLS EOF，没有发出重复审批。延长等待后仍发生局部传输中断，不能以容量溢出、动作拒绝或特定网络服务解释故障。Mac 已停止放行，凭据未上传，临时私钥已删除。`gh run cancel 52074389450 -R husleng24/mu-harness` 后，用 `gh api repos/husleng24/mu-harness/actions/jobs/161016279939` 核对等待步骤取消、回执跳过、清理成功、07:29:00 作业已结束。与首试相同，外层回收已确认。

[第二条记录](evidence/trial-r34-d1-a-2.json)按批准关联首试，保留外部故障及完整费用。总检当前为 2 次启动、2 次无效、0 有效、24 缺测。`results.jsonl` 的 SHA-256 是 `e4ce0bce93f594afde43032ef2bfae15116a1dbd44231917afc5a0fe6d0ee967`。原替代批准已用完，不得自动派发或越过该位置。

### 追加替代派发前的客机超时

[52083607443](https://github.com/husleng24/mu-harness/actions/runs/52083607443/job/161045839372) 在 08:52:13 UTC 准备完成。`pmset -g log` 显示 Mac 于 08:52:10 已空闲休眠。受信服务只记录就绪和停止，没有建立连接。`gh api repos/husleng24/mu-harness/actions/jobs/161045839372` 核实 08:57:12 等待失败、无结果回执、清理成功。私有目录没有 ready、started 或运行记录。`Journal.events` 与 `native_intents` 核实 D1/A 的 trial 3 均为空，无预留、未决或新增费用。已销毁该次未使用的临时私钥。按目标第 4 节属于派发前设施失败，不新增尝试次数。后续连接只在本地进程存续期间抑制空闲休眠。

### D1 A 版追加替代的有效失败

[托管作业 52091390920](https://github.com/husleng24/mu-harness/actions/runs/52091390920/job/161070800049)使用 `2b7c6f6`，实际产品 A 仍是 `0735d53`。比对[授权](evidence/authorization-d1-a-3.json)、[长报文预检](evidence/transport-d1-a-3.json)与[连接回执](evidence/hosted-d1-a-3.json)，Mac 与客机记录相符，259 次应用层交接，654 次外层请求均取得完整正文。工作区已卸载，客机退出 0，临时文件清理成功。宿主未运行题目。

**独立复核**　[轨迹](evidence/trace-r34-d1-a-3.json)与私有记录逐轮对应。70 次调度，67 次受限视图。179 项工具结果中 121 成功、57 拒绝、1 失败，177 项有下一次输入的可见证据。末轮两项读取没有后续模型输入。对 121 项放行逐项核对，93 项读取、28 项普通命令。命令涉及目录、搜索和 Git 状态或历史，无测试运行，28 次前后工作区摘要均未变化。无写入或交付授权，无人工干预。54 次提议与已见提议完全相同，不能据此断定拒绝或上下文变化导致了失败。

**判定**　会话在 70 次模型派发后触发预算边界，第 250 号内部请求未执行。客户端退出 3，无待定效果，无实际提交。全新 KVM 判题客机用同一只读基线复验，2 vCPU、8192 MiB，耗时 33.725 秒。原有 1404/1404，新增 0/108，得分 0。无实质修改，首次修改前请求数和末次修改后复测率不适用。此为[有效失败](evidence/trial-r34-d1-a-3.json)，不能再替换。

**核销与分母**　客户端总计 640.590 秒，其中模型预留至核销合计 139.107 秒，输入 886444 token，其中命中 268416、未命中 618028，输出 26472。本次 ¥0.72928432。只看首试，33 次请求 ¥0.39951236，1 次无效、0 有效，成功率无法计算。含两次获准替代，D1/A 共 114 个请求、¥1.19259164，2 无效、1 有效、0 成功，每成功成本无法计算。全轮尚缺 23 个位置，余额 ¥28.80740836，预留为零。总检查返回 PARTIAL，结果文件摘要 `3b546bcc75fe860ba66fe773e289b0442ba300a0fc061b6c762a8f7befdc702d`。

按[正常结束后的本地记录](meter.md#正常结束后的本地记录)对 `r34-d1-a-replacement-02b` 的 `R34/D1/A 3` 执行 assemble，核对后以 `1ae7ec6657dccff63901dec420c4c06d2eb25a0c57a5a448a4ace30b0c53f689` 执行 diagnostic_record，关闭 3 条。复验只用 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 和 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"`。不要重复派发或重复落账。

### D2 A 版首试

首次准备 [52099450037](https://github.com/husleng24/mu-harness/actions/runs/52099450037/job/161096690673) 受镜像源限流，按 15、30、60 秒等待仍不可用。未连接桌面、无意图、无模型请求，回收成功，销毁未使用的身份。随后 [52099817368](https://github.com/husleng24/mu-harness/actions/runs/52099817368/job/161097865812) 的 `bcbddf8` 完成唯一首试。产品 `0735d53`，按[连接回执](evidence/hosted-d2-a-1.json)核对 328 次应用交接、965 次完整外层收发，客机退出 0，工作区卸载、临时身份销毁与外层清理成功。

[原生轨迹](evidence/trace-r34-d2-a-1.json)的 70 轮投票与可见结果均核对，受限视图 67 次。243 项观察中成功 191、拒绝 48、错误 4，241 项有下轮可见证据。193 项放行中 155 次读文件、12 次读证据、1 次读日志、25 次普通命令。逐一复查命令及回执，只列目录、查 Git 状态与历史，未执行测试，25 项工作区摘要均未变化。无实质修改、Git 交付或人工干预。末轮两项没有后续模型输入。

[首试判定](evidence/trial-r34-d2-a-1.json)为有效失败。请求预算耗尽，314 号内部请求未执行，客户端退出 3，无待定效果。独立 KVM 客机在未交付情况下复核原盘，2 vCPU、8192 MiB，32.111 秒，原有 132/132，新增 0/91，奖励 0。首次修改前请求数及末次修改后复测率不适用。

以 `r34-d2-a-02`、`R34/D2/A 1` 执行[核对和记录](meter.md#正常结束后的本地记录)，核对提案文件 SHA-256 `fd3ba0697e0a3d0b311872636bc25d6a7c707baa49f3efb99528db68b8b32899`。输入 1682881，其中命中 238080、未命中 1444801，输出 46241。本次 70 次 ¥1.63452660。全轮 184 次 ¥2.82711824，4 条关账，余额 ¥27.17288176，预留 0。只看原始首试，1 无效、1 有效、0 成功。合并替代后 2 无效、2 有效、0 成功，缺 22 个位置，每成功成本无法计算。总检 PARTIAL，`results.jsonl` 的 SHA-256 为 `43d41ae7e47d2edf7134bf4e8ee159f747f9d2044ade51787eddad6b7638fc76`。

### D3 A 版首试

[作业 52102502007](https://github.com/husleng24/mu-harness/actions/runs/52102502007/job/161106485238) 对应 `99de4e9`，产品 `0735d53`。[首次填充及合成断线](connection.md#d3-首次填充与分段预检)先于正式准入，[连接回执](evidence/hosted-d3-a-1.json)双方一致。340 次应用交接。外层 882 次请求中 1 次是预检中有意切断，只对该段补读，其他 881 次正文读取成功。工作区卸载，临时身份销毁，客机退出 0，外层清理成功。

[轨迹](evidence/trace-r34-d3-a-1.json)与 70 轮私有检查逐项对上。67 次受限视图。232 项工具结果中 178 成功、53 拒绝、1 错误，均有后续输入可见证据。179 次放行包含 149 次读文件、7 次读证据和 23 次普通命令。逐项复查普通命令的参数和结果，范围为查看目录、源码、清单和 Git 状态。列表管道有一次退出 141。无测试执行、无工作区变化、无 Git 交付或人工干预。

[有效失败](evidence/trial-r34-d3-a-1.json)的实际停止原因为 `action_limit`。第 70 次模型请求对应内部请求 302，适配器报告本批动作越限，未向工具派发，客户端退出 1，未决效果为零。判题 KVM 客机 2 vCPU、8192 MiB，NOFILE 65536、MongoDB 日志和监听均确认，149.255 秒。未交付情况下原有 168/168，新增 0/14，奖励 0。首次修改前请求数、改后复测率均不适用。

`r34-d3-a-01` 的 `R34/D3/A 1` 按[原流程](meter.md#正常结束后的本地记录)核对并记录。提案文件 SHA-256 为 `2cd92406a9d2f992895850db93cdcfd282e35ff12c92e9cd3e695a7de6e6d681`。输入 1254716，其中命中 242304、未命中 1012412，输出 24269，本次 ¥1.11433408。5 条均关账，剩余 ¥26.05854768，无预留和未决请求。总检 PARTIAL，3 有效、2 无效、21 缺测，结果 SHA-256 `8adf5da6c584f46e639a4b1f1f4bbc70c611717bb642e7cbe2e8d2befa84c629`。

## D1 B 版首试

[临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52104726309/job/161113685088)，[关闭回执](evidence/hosted-d1-b-1.json)，[正式结果](evidence/trial-r39-d1-b-1.json)，[轨迹](evidence/trace-r39-d1-b-1.json)。按原入口用 `r39-d1-b-01`、`R39/D1/B`、`--trial 1`。启动、权限、模型和时限由同一登记及唯一账本核对，双向 TLS 265 次交换，客机退出、卸载、外部回收及密钥销毁均确认。

核对全部 70 个请求与 184 项工具观察。每个可见结果按请求号、状态和输出摘要对齐。前 182 项有下一轮展示，最后两项没有下一轮。112 项允许、71 项拒绝，另有 1 项本地错误。允许读取 92 次、普通命令 20 次，无编辑、提交或未决效果。20 条普通命令只列目录、查询版本和查看文本，均返回 0。请求号 `7 13 15 16 20 27 32 42 44 47 54 67 70 94 100 134 148 159 175 200` 逐一核对修订前后摘要相同，均不计复测。

客户端因请求预算停止。独立 KVM 判题 24462 毫秒，无提交，旧测 1404/1404，新增 0/108，奖励 0。有效失败。输入 1075059（命中 287360，未命中 787699），输出 116973。按三项单价复算 ¥1.26133820。离线 `diagnostic_driver.py assemble` 结果摘要 `96b4acf3f3a421a18a98392ef5a3feb079e6c38e9c1e11e1d5095a5e6bd86cdc` 经复核后用 `diagnostic_record.py` 登记。含前两次中断共 324 次请求 ¥5.20279052，关账时预留 0，剩余 ¥24.79720948。

## D2 B 版首试

[临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52108091911/job/161124485428)，[结束回执](evidence/hosted-d2-b-1.json)，[结果](evidence/trial-r39-d2-b-1.json)，[轨迹](evidence/trace-r39-d2-b-1.json)。按原入口用 `r39-d2-b-02`、`R39/D2/B`、`--trial 1`。前一个作业在任何派发前取消，未占首试。276 次应用层交换，客机退出、卸载、密钥销毁和作业清理均确认。

逐轮将 70 次派发与提议、审批、下一轮展示对应。195 项观察中 126 项正常、67 项拒绝、2 项错误，193 项有下一轮展示。98 项获准读文件。29 项普通命令 `6 17 19 20 24 27 28 44 66 84 107 109 125 132 136 138 147 150 153 154 167 168 171 173 177 186 192 198 265` 只查看路径、文件、历史与状态，均未改动修订，不计复测。前 28 项均有退出 0 的回显，265 无后续展示。

请求预算耗尽，未提交，独立 KVM 判题 23484 毫秒，原有 132/132，新增 0/91，有效失败。输入 1205718（命中 242432，未命中 963286），输出 37526，¥1.11823864。`diagnostic_driver.py assemble` 生成材料核对摘要 `00cee58db2942b62c6aa893b87440e5ed84a69ebeed3709c41cc184233293d25`，`diagnostic_record.py` 关账。含两次外部中断共 394 请求，¥6.32102916，剩余 ¥23.67897084，预留 0。

## D3 B 版首试

[临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52109831572/job/161130014018)，[结束回执](evidence/hosted-d3-b-1.json)，[结果](evidence/trial-r39-d3-b-1.json)，[轨迹](evidence/trace-r39-d3-b-1.json)。用 `r39-d3-b-01`、`R39/D3/B`、`--trial 1`。初始连接出现 TLS EOF，后续读取使用原分段。317 次应用交换，客机退出、卸载、密钥销毁、外部回收均确认。

70 轮派发与审批、提议、展示逐一核对。214 个工具结果中 158 项正常、55 项拒绝、1 项错误，212 项有后续展示。批准 134 次读文件、2 次查历史、23 次普通命令。命令号 `4 10 12 18 27 31 37 59 60 61 106 112 135 155 187 193 207 217 233 234 243 248 273` 仅读取路径、状态、历史与文件，无修订变化。106 列目录退出 2，其余退出 0，不计复测。

请求预算耗尽，未提交。独立判题用时 135555 毫秒，数据库检查通过，原有 168/168，新增 0/14，有效失败。输入 1083881（命中 226560，未命中 857321）、输出 25610，¥0.96429220。核对 `diagnostic_driver.py assemble` 摘要 `910e3bfb261f8ccab283eaee790985f50d818549fde25f9290748393473f4a85` 后用 `diagnostic_record.py` 关账。累计 464 请求，¥7.28532136，剩余 ¥22.71467864，预留 0。

## D1 C 首试的外部校验中断

[原作业](https://github.com/husleng24/mu-harness/actions/runs/52113641931/job/161142107724)与[停点](evidence/hosted-d1-c-1.json)对应 [R40/D1/C 第 1 次](evidence/trial-r40-d1-c-1.json)。Mac 收到第 8 包，`attempt.py:133` 调用 `native_feedback.py:128` 抛错，尚未提交第 8 次授权审查或扣费。46 次发送、响应头和接收齐全，没有 A 两次中断的正文缺失。桌面主动中止，核实临时身份销毁、托管作业取消、清理成功。此前的两次普通执行均有反馈。最后拒绝一次 Bash，仅批准两次文件读取，无 Git 授权。末批观察、客户端终态、交付与独立判分不可用。不能把缺失的活动测量写成零。

**独立核对**　原外层校验器（`96a34bd`）在重建后要求恰好两组，决策 10 至决策 20 的差值减一为 9，大于它允许的 8。同批宽 `1,1,1,2,4,4,3` 在冻结 B 和 C 的序列化实测中，前七包起点与修订号同历史记录，末包 B 为 `24,40`，C 为 `15,40`。旧校验器只在 C 第 8 包拒绝，未重建的三组短例在第 4 包拒绝。保留[固定两组与扩展两种核验](evidence/feedback-window.json)。候选、提示、审批、动作、计量、判据都没改。两个桌面观察点使用同一逻辑，按登记版本逐组核对请求号、动作顺序、观察、UTF-8 输出字节数和末组授权。只有 C 对超过 8192 字节且三组共不超过 65536 字节的输入接受第三组。

用受保护的 `review-07.json`、唯一账本和 HTTPX `b5addb64` 的公开归档，按 `adapters/actions/file_ops.c` 的页字段重新编码，四个授权和四个观察摘要逐一吻合，决策 10 的观察共 17344 字节。决策 15 的 298 字节由已留档的同摘要观察复核。末两次授权对应同一公开版本上的分页读取，按未改动、未裁短内容估计三组合计 51707 字节。实际限页可能更短，未保存原第 8 包，不能据估计声称重建了确切载荷或排除其他字段异常。外层停点、校验契约错误和同形输入误拒均可核对。保留为外部中断，不能用于评价 C 能力。

```sh
python3 -IB benchmarks/diagnosis/feedback_control.py "$B_BUILD/decision_peer" "$C_BUILD/decision_peer"
python3 -IB benchmarks/diagnosis/feedback_pages.py "$PRIVATE/r40-d1-c-01" "$PUBLIC_HTTPX_ARCHIVE"
python3 -B benchmarks/goal/test_native_feedback.py
python3 -B benchmarks/goal/test_hosted_proof.py
```

第二条需要有权只读原始账本和本次私有审查摘要的 Mac。归档 SHA-256 见停点，程序只从归档读取公开页，不解包、不运行项目。`recent_rehearsal.py` 使用新的一次性身份，不能重放旧连接。[独立托管预检](https://github.com/husleng24/mu-harness/actions/runs/52115235816/job/161147191149)使用相同二进制，固定只读数据、相同批宽和拒绝位置。8 次合成回复，9 次读取成功，7 次拒绝，真实三组投影贯通双重校验，退出与卸载确认。未提交对照原有 1404/1404，新增 0/108，符合预期。[双端核对](evidence/transport-d1-c-2.json)确认连接关闭与清理。零付费请求，无自主试次分数。

原首试 46.597 秒，7 次，输入 30432（命中 13696、未命中 16736），输出 1984，¥0.02494592。仅原首试口径 1 次启动、无效 1、有效 0，成功率与每成功成本不可计算。累计 471 次 ¥7.31026728，剩余 ¥22.68973272，预留 0。未获该项单独授权前不得登记或派发替代。

### 冻结 C 的首次上下文快照与终态

在等待 D1/C 单项替代期间发现另一个独立的桌面检查错误。它发生在收到终态后，与首试第 8 包前的中断分开记录。`host/session.c` 在 `MU_MEMORY_KEEP` 时不安装候选上下文。`host/host.c` 只在激活候选后增加代数。旧 `native_result.py` 以第 4 次请求必有候选为前提。C 在前三组观察中，若首组超过 8192 字节、总计不超过 65536 字节，第 4 次仍保留完整历史，不会增加代数。第 5 次起至多保留最近三组，每次重新投影。失败的决策不会激活候选。

用无凭据的 Darwin arm64 Release `decision_peer`，逐个核对两套构建目录内的 `app`、`host` 和 `benchmarks/decision/peer.c` 共各 118 份源码，均与 586636e、378b267 对应。B 程序 SHA-256 `c694b76340074faaa060821f9178960d21686cb5cd8d1b32036d768af0e41d6f`，C 为 `bb2d73701e97b5ab9a21e39d789d5a397ae8b30ae576c5a3324b69026c00cd41`。测试只在临时目录中读取合成文本。下表数字来自应用实际打印的 `generation`，不是托管客机的正式成绩。

| 每轮一次读取的文件长度，字节 | 总请求数（含完成） | B | C |
|---|---:|---:|---:|
| 10000、40、40 | 4 | 1 | 0 |
| 10000、40、40、40 | 5 | 2 | 1 |
| 40、40、40 | 4 | 1 | 1 |

复现第一行和 8 轮投影控制使用上节 `feedback_control.py` 命令，另两行向该模块的 `run` 传入对应的 `[(长度, 1), ...]`，最后一项参数在 C 时为真。程序对照实际序列化出的投影次数与终态计数。`python3 -IB benchmarks/clients/test_native_result.py`、`python3 -IB benchmarks/clients/test_attempt_capture.py` 核对同长度的合成元数据、两条字节边界、70 轮每轮 8 个动作的非首组变化、C 与选中不同策略的 F。修复前拒绝了应为 0 的回执，修复后逐组累计客机 `OBS` 的实际大小，错误加一或减一仍拒绝。此次未改冻结产品、原有记录、授权或远端。

### 从已关闭的私有回执独立复核

在保存唯一账本、原始回执和既有公开 Git 对象的 Mac 上执行。`audit` 要求试次已经有效关闭，严格匹配试次号、账本和已核验的公开历史。复用实际的启动测量、授权、披露、工具反馈、终态和判题复核，再与本地归档提案和公开试次摘要比较。只读本地文件，不调用提供商或发起作业。试次准入仍要求 `next_trial`，不能用审计重开试次。三份无终态的外部中断由总检查的中断链另行验证。

```sh
set -eu
p="$(git rev-parse --git-common-dir)/mu-r34-r41-private"
for name in r34-d1-a-replacement-02b r34-d2-a-02 r34-d3-a-01 r39-d1-b-01 r39-d2-b-02 r39-d3-b-01
do
  python3 -IB benchmarks/goal/diagnostic_driver.py audit "$p" --folder "$p/$name"
done
python3 -IB benchmarks/goal/diagnostic_driver.py status "$p"
```

| 有效位置 | 实际试次号 | 请求 | 授权决定，含打开 | 复测判断 | 终止原因 | 复算试次 SHA-256 前 10 位 |
|---|---:|---:|---:|---:|---|---|
| R34/D1/A | 3 | 70 | 179 | 28 | budget | 237233a35e |
| R34/D2/A | 1 | 70 | 242 | 25 | budget | 68118be744 |
| R34/D3/A | 1 | 70 | 233 | 23 | action_limit | 7873bdc43b |
| R39/D1/B | 1 | 70 | 184 | 20 | budget | 5f9394801a |
| R39/D2/B | 1 | 70 | 195 | 29 | budget | 78fc0b7c5a |
| R39/D3/B | 1 | 70 | 215 | 23 | budget | 9e40112845 |

共 420 次已核销模型请求，1248 条授权决定（含自动批准和拒绝），148 条普通命令的复测判断（含否定判断）。三条中断另有 51 次请求。复核前后公共记录 SHA-256 `52eda5820ee72c6b2e9bce6941d63356dd7ca1c241362061fd92dd9cc4b140a8`，账本关闭 9 条、预留 0、待核销 0、费用 ¥7.31026728。

## D1 C 单次替代

[明确授权](evidence/authorization-d1-c-2.json)后只运行一次 [KVM 作业](https://github.com/husleng24/mu-harness/actions/runs/52122247008/job/161169568036)。[正式结果](evidence/trial-r40-d1-c-2.json)关联第一次中断摘要 `c9689fd1`。[轨迹](evidence/trace-r40-d1-c-2.json)和[关闭回执](evidence/hosted-d1-c-2.json)核对 275 次交换、70 次模型派发、一次打开与 193 次动作审批。服务版本与原登记一致，仍为冻结 C、同一题盘和判题器、单次 70 请求、3 小时及 ¥10，全轮 ¥30。原第 8 份报文没有捕获，本次新请求无法重建它。

- 138 次允许，含 110 次文件读取、5 次证据读取和 23 次普通命令。结果 136 次正常、2 次错误、55 次拒绝。189 项在后续请求核对对应观察，末批 4 项没有下一轮。命令编号 `4 32 59 61 62 84 90 91 95 97 99 101 108 137 143 144 184 187 208 213 215 235 252`。逐项核对目录、文本、状态和提交历史查询，均退出 0，修订前后无变化，无测试、编辑或提交。
- 终止于请求预算，客户端退出 3，客机退出 0，收集器 `no_commit`，独立 KVM 判分耗时 30373 ms，原有 1404/1404、目标 0/108，奖励 0。审批、临时密钥销毁、卸载、作业回收都已确认。无未决效果。本次为有效失败，不可再替换。
- [缓存](evidence/cache-d1-c-2.json)与[步骤](evidence/runner-d1-c-2.json)核对公共客户端与 D1 盘各恢复 5 秒，核验 1 秒，至等待 134 秒。作业总计 1087 秒。[任务用时](evidence/timing-d1-c-2.json) 892005 ms，其中模型 266135 ms、读取审批往返 316925 ms、拒绝往返 135684 ms、普通命令往返 101486 ms，其他 71775 ms。模型时长不能解释所有等待。
- 原始口径为一次无效、七次请求、¥0.02494592，缺终态及判分。替代口径为一次有效失败、70 次请求、¥1.29258592，合计 77 次、¥1.31753184。全轮已关账 10 条，541 次、¥8.60285320，余 ¥21.39714680。复查提案 SHA-256 `2f0e90f4225d01dca0b0e58721fc5a8f22aa8c818462a80d630c45252ca4d1d0`。

```sh
p="$(git rev-parse --git-common-dir)/mu-r34-r41-private"
folder="$p/r40-d1-c-replacement-01"
python3 -IB benchmarks/goal/diagnostic_driver.py audit "$p" --folder "$folder"
python3 -IB benchmarks/diagnosis/timing.py "$folder"
python3 -IB benchmarks/diagnosis/repetition.py "$folder"
python3 -IB benchmarks/diagnosis/repetition.py --windows "$folder"
```

## D2 C 首试

[临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52124622863/job/161177189542)，[关闭回执](evidence/hosted-d2-c-1.json)，[正式结果](evidence/trial-r40-d2-c-1.json)，[轨迹](evidence/trace-r40-d2-c-1.json)。沿用 D1 C 复查命令，`folder="$p/r40-d2-c-01"`，位置 `R40/D2/C` 第 1 次，提案摘要 `08d96d1ba3b66dadb6752b9643f714f7e1256c169c7b882b91783e01b366e51a`。完整核对 309 次交换、70 次模型请求、224 项审批含打开。确认卸载、临时密钥销毁、回收和无待定效果。

225 项工具观察，168 次正常、6 次错误、51 次拒绝。221 项有下一轮确证，最后 4 项没有下一轮。172 次获准中 143 次读文件、9 次读证据、20 条普通命令。另有 2 项未进入审批。核对 `5 12 15 27 29 30 33 45 48 58 72 94 110 118 130 156 165 258 259 273`，包括目录、Git 状态、历史、文本和行数。15、72、94 退出 2，其余返回 0。没有测试、修订变化或提交。请求上限停止，客户端退出 3，客机退出 0，收集器 `no_commit`。独立 KVM 用时 33376 ms，原有 132/132、目标 0/91，奖励 0。有效失败。

[缓存](evidence/cache-d2-c-1.json)和[作业](evidence/runner-d2-c-1.json)显示公共依赖和原盘分别恢复 5、9 秒，至等待 132 秒。任务 [904814 ms](evidence/timing-d2-c-1.json)，模型 219073 ms、读取审批往返 426184 ms、拒绝往返 121123 ms、普通命令往返 73748 ms、其他 64686 ms。本次 ¥1.73364968。累计关闭 11 条，611 次请求共 ¥10.33650288。关账时余 ¥19.66349712，无预留。

## D3 C 首试

[临时分支作业](https://github.com/husleng24/mu-harness/actions/runs/52150435251/job/161259853583)，[关闭回执](evidence/hosted-d3-c-1.json)，[正式结果](evidence/trial-r40-d3-c-1.json)，[轨迹](evidence/trace-r40-d3-c-1.json)。按 D1 C 的复核命令用 `folder="$p/r40-d3-c-02"`。第一次准备没有派发，位置 `R40/D3/C` 仍为第 1 次。提案 `f7aba362cb2eac0eb8a5b91fafb4aaeb3333b20973e269c6b287f21fca4f80a3`。核对 310 次交换、70 次请求、200 项授权决定含打开，客机退出、卸载、密钥销毁与清理确认，未决为零。

199 项结果中 146 项正常、50 次拒绝、3 项错误。198 项经后续模型请求确认，末轮 1 项无下一轮。获准读取文件 102 次、读取证据 11 次，普通命令 36 条。逐一核对 `6 11 15 28 30 37 38 39 41 42 47 49 50 78 79 83 84 97 105 107 109 133 139 147 148 167 184 190 191 199 211 219 238 251 252 267`。仅查看目录、文本和 Git 状态、历史。42 与 47 列目录退出 2，其余退出 0。无修订变化、测试或提交。到 70 次停止，客户端退出 3、客机退出 0，`no_commit`。独立判题 162559 ms，原有 168/168、目标 0/14，有效失败。

[依赖与原盘](evidence/cache-d3-c-1.json)分别恢复 4、13 秒，[作业](evidence/runner-d3-c-1.json)至等待 146 秒。[任务](evidence/timing-d3-c-1.json) 554274 ms，模型 143372 ms，读、拒绝、命令分别 168041、95162、101316 ms，余 46383 ms。费用 ¥1.04054312，累计 12 条关闭，681 次请求共 ¥11.37704600，余 ¥18.62295400。

## V 判题控制

按[单题校准](connection.md#mac-单题校准与复核)与[落账](connection.md#从人工复核的校准回执写入本地证据)执行。只取本轮已放行的单个位置，空操作和参考解各起一个独立 KVM 客机。下表分数按空操作、参考解顺序。正式 B/C 准入要求三道题均校准通过。

| 位置 | 原有通过 | 目标通过 | 结论 |
|---|---|---|---|
| [V1](https://github.com/husleng24/mu-harness/actions/runs/52170302317) | 0/165，0/165 | 0/14，0/14 | [拒绝](evidence/rejected-v1-1.json)，[作业](evidence/runner-v1-rejected-1.json)已清理 |
| [V1 复核](https://github.com/husleng24/mu-harness/actions/runs/52172927323) | 165/165，165/165 | 0/14，14/14 | [通过](evidence/calibration-v1.json)，[作业](evidence/runner-v1-cal-1.json)已清理 |
| [V2](https://github.com/husleng24/mu-harness/actions/runs/52170973769) | 295/295，295/295 | 0/24，24/24 | [通过](evidence/calibration-v2.json)，[作业](evidence/runner-v2-cal-1.json)已清理 |
| [V3](https://github.com/husleng24/mu-harness/actions/runs/52170499230) | 2/2，2/2 | 0/78，78/78 | [通过](evidence/calibration-v3.json)，[作业](evidence/runner-v3-cal-1.json)已清理 |

V1 第三台客机已收到单题描述，`r40-v1-grade-03` 认证关闭，独立取得 linked。判题 17488、18139 ms，两个客机均退出 0。`catalog.grader_result` 拒绝 `incorrect nop/oracle`，仅以 `check_control(..., rejected=True)` 复核身份、计数和失败条件。保留原结果及回执摘要，不写通过记录。V3 `r40-v3-grade-01` 通过后复核原始回执与 `proposal.json`，判题 26806、29158 ms，34 次应用交换。

V2 [首次准备](https://github.com/husleng24/mu-harness/actions/runs/52170457468)已有三次 HTTPS 收发，随后外层建立连接连续 3 次 EOF。在下一次发送前停止，不重放原连接。清理日志另显示镜像源限流，无法据此推定 EOF 原因。[取消和回收](evidence/runner-v2-cal-connect.json)已确认，无校准回执和付费请求。

V2 `r40-v2-grade-02` 在其他两台客机结束后单独准备。判题分别 18200、19656 ms，28 次应用交换。三台实际判题作业均恢复公共工具，未缓存验证题，均无模型请求。

V1 `r40-v1-grade-06` 在[两个独立判题根中提供相同的回环地址](connection.md#v1-回环解析对照)后重新对照。两台 KVM 客机均退出 0，判题 39726、34820 ms，原判据复核通过。附着前等待 75 秒，52 次完整 HTTPS 收发，50 次应用交换，未再观察到握手 EOF。任务开销 374 秒，其中恢复公共依赖 4 秒。核对 `proposal.json` 与 `pair.json`、远端回执、清理和本地私钥删除后，按 `05d949bc3af05563ebd519ecbb3ef80636d571dc740c7a48eabc1c2dc3e55e66` 登记。三道题均通过校准，早期无效对照保留，不计入 B/C 得分。

## V1 B 首试

[第一次准备](https://github.com/husleng24/mu-harness/actions/runs/52173783890)未消耗首试。`r40-v1-b-01` 的本地连接第 25 次未得到符合约定的响应。远端 `gh api repos/husleng24/mu-harness/actions/jobs/161334816289/logs` 固定记录为 `Verifying public image manifest`，依次限流等待 15、30、60 秒，`server_stopped`、`Study stages none`。未启动项目，未派发模型请求，`native_intents` 空，私钥已删除，[清理成功](evidence/runner-v1-b-precheck-1.json)。12 条关闭，费用和预留不变。按原匿名访问规则冷却后再准备同一位置。

[正式首试](https://github.com/husleng24/mu-harness/actions/runs/52174510413/job/161337183029)在 `r40-v1-b-02` 运行。[独立判题](evidence/trial-r40-v1-b-1.json)原测试 165/165，目标 0/14，未交付。70 次派发后达到请求预算，客户端退出 3。判题客机退出 0，耗时 30819 ms。[托管回执](evidence/hosted-v1-b-1.json)核对 374 次应用交换，[作业](evidence/runner-v1-b-1.json)恢复依赖 3 秒，共 978 秒。已核对关闭、挂载回收、临时文件清理和密钥删除。

[轨迹](evidence/trace-r40-v1-b-1.json)中，打开许可之外核对 253 次决策。160 次读取、12 次证据读取和 29 条前台命令均已执行，52 条命令拒绝。单独复核全部命令及输出，无改动、复测或 Git 授权。250 条观察进入后续请求，末批 3 条未能进入下一轮。[用时](evidence/timing-v1-b-1.json) 641138 ms，模型 146531 ms，读取 282237 ms，拒绝 86580 ms，命令 75410 ms，其余 50380 ms。输入 1639749，缓存命中 282752，输出 34001。核销 ¥1.49865604，累计 751 次请求、¥12.87570204。按 `6a481aa16acab235e2a84b9ab18405a42d0cd9a50eee6b82fb97ed171784e5e9` 登记并复跑 `diagnostic_driver.py audit`。无未决。总检查 PARTIAL，剩 14 次。

### V1 C 首试

[作业](https://github.com/husleng24/mu-harness/actions/runs/52176540940/job/161343801575)在 `r40-v1-c-01` 运行。[第 35 次请求](evidence/trial-r40-v1-c-1.json)在第 164 号决策触发 `action_limit`，退出 1。没有编辑、提交或未决效果。独立判题原测试 165/165，目标 0/14，耗时 31944 ms。[托管回执](evidence/hosted-v1-c-1.json) 218 次应用交换，[作业](evidence/runner-v1-c-1.json) 701 秒，依赖恢复 2 秒。核实客机退出、卸载、临时清理及密钥删除。

[轨迹](evidence/trace-r40-v1-c-1.json)共 129 条观察，103 成功、3 出错、23 拒绝，全部进入后续请求。83 次读取、5 次证据读取、18 条执行命令均已复核，无正向复测或 Git 授权。[用时](evidence/timing-v1-c-1.json) 341993 ms，模型 78862 ms，读取 170587 ms，命令 41895 ms，拒绝 23468 ms，其余 27181 ms。输入 777787，命中 96256，输出 16805。核销 ¥0.75067612。按 `28c59ef6efe31fe3df838fdefd24f8815660a467877fc7c5080bdb36163522e1` 登记，复跑 `diagnostic_driver.py audit` 通过。累计 786 次请求、¥13.62637816，预留 0。总检查 PARTIAL，剩 13 次。

### V2 C 首试

[作业](https://github.com/husleng24/mu-harness/actions/runs/52178085595/job/161348803554)在 `r40-v2-c-01` 运行。[70 次派发](evidence/trial-r40-v2-c-1.json)达到预算，退出 3，无编辑、提交、复测或未决效果。独立判题原测试 295/295，目标 0/24，耗时 20337 ms。[托管回执](evidence/hosted-v2-c-1.json) 319 次应用交换，[作业](evidence/runner-v2-c-1.json) 1067 秒，依赖恢复 5 秒，确认退出、回收、临时清理和密钥删除。

[轨迹](evidence/trace-r40-v2-c-1.json) 197 条观察，159 成功、35 拒绝、3 出错。第 2 号请求在审批前本地报错，故除打开许可外是 196 次审批。128 次读取、7 次证据读取、26 条前台命令获准。35 项拒绝含两次读取，195 条观察进入后续请求。复核 26 条命令和工作区，无 Git 写入许可。[用时](evidence/timing-v2-c-1.json) 717046 ms，模型 330510 ms，读取 196646 ms，拒绝 80216 ms，命令 55147 ms，其余 54527 ms。输入 1259625，缓存命中 259072，输出 75479。核销 ¥1.30765044。按 `5f438f05b4860e29e29441930332e4cacce89f9e47e3c680138c467b8a76baf9` 登记。闭账后 `diagnostic_driver.py audit` 复核 V1/C、V2/C 均通过。累计 856 次请求、¥14.93402860，预留 0，剩余 ¥15.06597140。总检查 PARTIAL，剩 12 次。

### V2 B 首试

[作业](https://github.com/husleng24/mu-harness/actions/runs/52180409579/job/161356248277)在 `r40-v2-b-01` 运行。[70 次请求](evidence/trial-r40-v2-b-1.json)达到上限，退出 3。没有修改、提交、改后复测或未决效果。独立判题 15653 ms，原测试 295/295，目标 0/24。[托管回执](evidence/hosted-v2-b-1.json)确认 321 次应用交换和清理，[作业记录](evidence/runner-v2-b-1.json)耗时 1292 秒，依赖恢复 3 秒，核验 1 秒。客机退出 0、已卸载，核实临时密钥已删除。

[轨迹](evidence/trace-r40-v2-b-1.json)有 206 条观察，162 成功、41 拒绝、3 出错。203 条进入后续请求。131 次文件读取、4 次证据读取、30 次命令执行获准，拒绝含 40 次命令和 1 次文件读取。逐项复核已执行的命令，均为查询，未授权 Git 写入。[用时](evidence/timing-v2-b-1.json) 993189 ms，模型 590000 ms，读取 168628 ms，拒绝 81766 ms，命令 78868 ms，其他 73927 ms。输入 983046，命中 257152，输出 136824。核销 ¥1.27833304。按 `25934fa9db6dbec4ebc810b5841c9047f9360ca2755eb99b63b188687cb51464` 登记。`diagnostic_driver.py audit` 重审 70 次请求和 30 条命令通过。累计 926 次请求 ¥16.21236164，预留零。

### V3 B 首试

[作业](https://github.com/husleng24/mu-harness/actions/runs/52183031066/job/161364739229)在 `r40-v3-b-01` 运行。[70 次请求](evidence/trial-r40-v3-b-1.json)达到上限，退出 3。无改动、提交或未决效果。独立判题 32877 ms，原测试 2/2，目标 0/78。[托管回执](evidence/hosted-v3-b-1.json)确认 345 次应用交换和清理。[作业](evidence/runner-v3-b-1.json)共 917 秒，恢复公共依赖 6 秒。已核对客机退出、卸载、临时清理与密钥删除。

[轨迹](evidence/trace-r40-v3-b-1.json) 217 条观察，163 成功、45 拒绝、9 出错，213 条进入后续请求。获准的 116 次文件读取、13 次证据读取和 43 条已复核命令均未改动工作区，45 次拒绝均为命令。无改后复测或 Git 写入许可。[用时](evidence/timing-v3-b-1.json) 547074 ms，模型 171537 ms，读取 124340 ms，命令 128533 ms，拒绝 76971 ms，其余 45693 ms。输入 752001，命中 356352，输出 36435。核销 ¥0.54851604。按 `2148feada6cae4e615ac3cc873e38933337ad55e7738286066565145cf9257ef` 登记，`diagnostic_driver.py audit` 复核 70 次请求和 43 条命令通过。累计核销 996 次 ¥16.76087768，预留为零。

### V3 C 首试

[作业](https://github.com/husleng24/mu-harness/actions/runs/52184863734/job/161370718017)在 `r40-v3-c-01` 运行。[70 次请求](evidence/trial-r40-v3-c-1.json)用尽上限，退出 3。未编辑、提交，未留下未决效果。独立判题 36977 ms，原测试 2/2，目标 0/78。[托管回执](evidence/hosted-v3-c-1.json)确认 300 次应用交换及关停。[作业](evidence/runner-v3-c-1.json)共 1079 秒，依赖恢复 3 秒。核实客机退出、卸载、临时清理和密钥删除。

[轨迹](evidence/trace-r40-v3-c-1.json) 174 条观察，120 成功、51 拒绝、3 出错，170 条进入后续请求。101 次文件读取、7 次证据读取和 15 条前台命令获准。第 134 号目录查询退出 2，其他命令退出 0，均未修改，无改后复测。拒绝 51 条命令，未授权 Git 写入。[用时](evidence/timing-v3-c-1.json) 699185 ms，模型 309562 ms，读取 146036 ms，拒绝 118303 ms，命令 60138 ms，其他 65146 ms。输入 751626，命中 229504，输出 67908，核销 ¥0.79834408。按 `50fdf4b07170a2773167ad42d19efd5b01fdb258838285c7c8eb3a4d4bb7b663` 登记，`diagnostic_driver.py audit` 重审 70 次请求及 15 条命令通过。累计 1066 次请求 ¥17.55922176，预留零。

## T 判题控制

[三端接线](report.md#r41-两轮接线)齐备以后，采用与 V 相同的[单题校准](connection.md#mac-单题校准与复核)。每题一项作业，独立客机分别校验原始版本及参考修复，仅缓存公共工具，未缓存 T 任务盘。所有校准均无外部推理，不消耗正式首试。

[T1 首次准备](https://github.com/husleng24/mu-harness/actions/runs/52201332710/job/161423575520)在公开镜像清单读取时被限流。原 15、30、60 秒退避后仍然失败，Mac 端未收到判题对，没有登记得分。已核实[托管清理](evidence/runner-t1-calibration-1.json)和本地端点私钥移除。保持相同判题输入及限额，另起[独立校准](https://github.com/husleng24/mu-harness/actions/runs/52202105649/job/161426043164)。

下表按回执复核顺序记录，每格依次是原始仓库、参考修复。

| 位置 | 原有通过 | 目标通过 | 独立判题及作业 |
|---|---|---|---|
| [T2](https://github.com/husleng24/mu-harness/actions/runs/52201396136/job/161423778433) | 44/44，44/44 | 0/59，59/59 | [通过](evidence/calibration-t2.json) · [414 秒，含准备和清理](evidence/runner-t2-calibration.json) |
| [T3](https://github.com/husleng24/mu-harness/actions/runs/52201462983/job/161423987299) | 12/12，12/12 | 0/47，47/47 | [通过](evidence/calibration-t3.json) · [536 秒，含准备和清理](evidence/runner-t3-calibration.json) |
| [T1](https://github.com/husleng24/mu-harness/actions/runs/52202105649/job/161426043164) | 4/4，0/4 | 0/5，4/5 | [拒绝](evidence/rejected-t1-1.json) · [402 秒，含准备和清理](evidence/runner-t1-cal-rejected-1.json) |

`r41-t1-calibration-02` 两次独立 KVM 均退出 0，原盘与判题输入通过核验。两个判题分别用 64416 和 79487 毫秒。Mac 收到并校验完整判题对 `b49e9fa0` 后由 `catalog.grader_result` 拒绝，复查 `calibration_driver.review` 仍为 `incorrect nop/oracle`。另取同一已关闭作业的 `hosted_receipt.py … linked` 核实清理。GitHub 端的作业成功只确认传输、退出及清理。没有登记为通过，T 的正式模型请求均未放行。缺口定位见[参考修复检查](connection.md#t1-参考修复检查)。

### T1 重新校准

[只释放临时收集克隆](connection.md#t1-收集副本的生存期)后在[新的托管作业](https://github.com/husleng24/mu-harness/actions/runs/52212920108/job/161460763997)开两台独立 KVM。[校准对](evidence/calibration-t1.json)空操作原有 4/4、目标 0/5，参考原有 4/4、目标 5/5，分别用 100742 和 137995 毫秒。均退出 0。[作业共 553 秒](evidence/runner-t1-calibration.json)，95 次通道交换，确认临时文件与端点私钥已清理。

将 `r41-t1-calibration-02` 与 `r41-t1-calibration-03` 的 `pair.json` 逐键核对。`disk`、`identity`、`verifier_sha256` 相同。空操作除时间和日志外全部相同。参考行除时间、日志、组装程序和初始盘摘要、评分外均相同，特别是参考差异、判题输入、基线版本、CPU 和内存。新判题要求释放后剩余块数严格增加。和诊断结果合看，清理足以使本次冷启动通过，尚不能把原来所有错误分别归因。旧拒绝记录完整保留，诊断不计分。

重新执行 `calibration_driver.py review T1` 和带 `--digest 8d6bfd38a5a5b13bd674c365f2bb71d4f5baa8599a536ee80fb19966cc758d00` 的 `record T1`。截至此处三题六项校准全部通过。总检返回 1，仍缺 9 次自主首试及最终汇总。未派发 T 的模型请求。

### T1/F 准备中断

[首次准备](https://github.com/husleng24/mu-harness/actions/runs/52220970635/job/161486555359)的客户端已核验公开输入。Mac 端收完 52 个响应，下一次读取已保存分段时记录 `client_system_proxy,client_connecting,client_http_closed,ConnectionRefusedError`，本次连接未发出请求。观察点是系统本地代理连接，不能推断其拒绝原因。Mac 已释放私钥，`gh run cancel 52220970635 -R husleng24/mu-harness` 后复核[作业已取消和回收](evidence/runner-t1-f-prepare-1.json)。`Journal.native_intents("R41/T1/F",trial=1)` 为空，计量保持 1066 请求、¥17.55922176、预留 0，无未决，未消耗首试。经同一本地代理访问公开 GitHub API 恢复 HTTP 200。沿用相同执行树、判题和传输逻辑，仅更新公开前序与一次性身份后[再准备](https://github.com/husleng24/mu-harness/actions/runs/52221860858/job/161489421034)。

### T1/F 首试

[托管运行](https://github.com/husleng24/mu-harness/actions/runs/52221860858/job/161489421034)计 [1124 秒](evidence/runner-t1-f-1.json)，[独立判题](evidence/trial-r41-t1-f-1.json)原有 4/4，目标 0/5。停止原因 `budget`，交付 `none`，记为有效失败。共 70 个模型请求，¥0.33855476，[客户端用时](evidence/timing-t1-f-1.json) 598216 毫秒，重复提议 55 次，人工审批 0 次。[动作与审核](evidence/trace-r41-t1-f-1.json)和[托管回执](evidence/hosted-t1-f-1.json)已与独立账本复核，临时环境已回收。

61 条在授权范围内的前台命令未改变工作树。154 个提议中 58 次拒绝，3 次执行出错，包括一次找不到 `rg`。最后一项没有回到后续模型输入。未观察到实质修改或提交，末次修改后复测不适用。模型请求占 127800 毫秒，执行提议至确认占 204856 毫秒，拒绝至确认占 147655 毫秒。区间包括传输和处理。

### T1/Pi 首试

[托管运行](https://github.com/husleng24/mu-harness/actions/runs/52228511055/job/161510652260)计 [1825 秒](evidence/runner-t1-pi-1.json)，[独立判题](evidence/trial-r41-t1-pi-1.json)原有 4/4，目标 0/5。停止原因 `budget`，交付 `none`，记为有效失败。共 70 个模型请求，¥0.27578796，[客户端用时](evidence/timing-t1-pi-1.json) 1305315 毫秒，重复提议 14 次，人工审批 0 次。[动作与审核](evidence/trace-r41-t1-pi-1.json)和[托管回执](evidence/hosted-t1-pi-1.json)已与独立账本复核，临时环境已回收。

190 条工具记录中 187 条有后续展示，73 条被拒绝。复核 96 条普通命令、19 次写入和 2 次读取。13 次请求后第一次修改，距首个预留 69666 毫秒。19 次写入和 2 次前台命令共观察到 21 次修订变化。第 51 号 `go test` 在测试运行前出错，退出 2。后面的 `make` 结果用于诊断工具版本、模块和环境，没有测试执行依据。最后一次修改之后仅查找和查看文件，不计为复测。没有提交，判题使用空操作基线，不能推断临时修改的正确性。

### T1/Codex 准备中断

[首次准备](https://github.com/husleng24/mu-harness/actions/runs/52271454614/job/161649236468)读到公开镜像配置，Mac 端有 13 次完整收发，随后连续 3 次 `client_tls_eof`，均在外层握手时结束，未写入下一条报文，最外层报告 `ValueError`。没有 `boot.json` 和模型预留。确认私钥清除后 `gh run cancel 52271454614 -R husleng24/mu-harness`，[清理成功](evidence/runner-t1-codex-prepare-1.json)。账本该位置无放行记录，无扣费。不把准备中断归因于 Codex。使用相同配置[更换临时连接](https://github.com/husleng24/mu-harness/actions/runs/52272242168/job/161651838639)。

### T1/Codex 首次派发中断

[原作业](https://github.com/husleng24/mu-harness/actions/runs/52272242168/job/161651838639)存在[托管失败及清理记录](evidence/runner-t1-codex-1.json)和[原始计量及停点摘要](evidence/interrupted-t1-codex-1.json)。2026-12-28 UTC 10:12:00 已核销单次 5556 未命中输入、426 输出，计 ¥0.00726000。Mac 对首包与计量匹配。审批记录表明同批第 1 个提议获准普通执行，随后第 3 个提议需审查，已拒绝。两者均为 `exec_command`，没有 Git 授权。Mac 有 61 次响应头、60 次完整正文，最后收到 `ValueError`。客机阶段为 `built,disks,failed,prepared,source,view,work`，未到 `end,collection,exit`。GitHub 等待步骤失败，发布终态跳过，清理成功。专用客机停止，私钥已清除。没有收到普通执行的最终效果、第二轮观察、退出或判题。不能推断工作区是否改变。

首个派发已消耗，付费账本合计 1207 请求、¥18.18082448，剩 ¥11.81917552，无预留和在途扣费。有效结果仍为 17，关账统计暂不含这笔。实际回调次序证实至少三提议，先前合成预检仅覆盖两项。后续只用 D1 合成输入验证外层监督程序，不重发真实请求。

### T1/Codex 中断复核

首次响应和每次授权都在发送前持久登记。独立读取 `Journal.native_intents` 和 `Journal.events`、受保护首轮审批及启动摘要，核对 `R41-T1-Codex-1-1`、原部署源码和二进制、许可范围、同一轮 1 与 3 的提议号、两次决策、作业和清理。首个预留到本地停止日志最后写入间隔 8538 毫秒，非正常客户端耗时。外部可见效果只涉及核销的模型请求和已清理的一次性作业。获准普通执行仅限断网一次性工作区，未授权提交或导出。不能排除临时副本发生更改，不将未观察的动作计零。

[外层失败记录](evidence/hosted-t1-codex-1.json)与[原始费用](evidence/trial-r41-t1-codex-1.json)登记为未取得有效结果。依据是客机监督程序在终态之前失败，公开对照能以相同决策次序复现独立于模型的调度错误，且[修正单处后通过](connection.md#codex-同批回调)。只在 D1 观测到细分类。无法确定原作业恰好在哪两个事件上停止。这是外部故障的归类依据及其局限。保留原派发和未知结果，不能据此计 Codex 得分或正常任务失败。

`python3 -B benchmarks/goal/test_batch_fault.py` 检查三份不同作业、审批、计量和实际合成回执，并拒绝变更费用、交付、位置、替代编号、重算摘要后的改票或无关对照。暂存重验及落盘后均校验账本；`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 退出 1，缺 T1/Codex、T2 与 T3 各三项以及汇总。未经唯一替代授权时，`next_position` 拒绝替代和跳题。

### T1/Codex 恢复入口

`25458c8` 后发现外部客户端的 `review` 和 `replay` 只接受 1 号尝试，无法复核获准的替代。纯合成测试先在 `unsupported CLI trial` 失败。现在与 μ 复用 `check_replacement`，核对原无效工件、修订链接、尝试号、请求号、轨迹和行摘要。提交证据前仍须验证对应的授权及原判题条件。伪造轨迹前序、审批缺失、旧调度树或错用其他题判题树均拒绝。授权登记与模型调用数量不变。

- 独立检查 `python3 -IB benchmarks/goal/diagnostic_driver.py status "$private"` 与 `python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41`，复核最后一个已关账试次 `R41/T1/Codex` 第 1 次。真实清单仍只有 D1/A 两条、D1/C 一条修订。实际 `next_position` 拒绝 T1/Codex 第 2 次和直接 T2/Pi。
- 仅在收到明确批准后，才可按目标第 4 节登记本位置一次修订，绑定原始 [d65ad886](evidence/trial-r41-t1-codex-1.json) 与预检 [84a64839](evidence/transport-t1-codex-2.json)。保留原始结果和全额计量。复核分支 `bench/r34-controls-01` 的最后提交 `270def65b93b06a1f959b4cfc725606fb1631da2`，以及当时的模型、费率、服务时间和剩余预算。
- 导出 `python3 -IB benchmarks/goal/runner_export.py clients-t1 B "$overlay" --batch` 仅用于拟议的 T1/Codex 替代；T2、T3 的 Codex 使用 `clients B` 加 `--batch`。相同题目的 F、Pi 仍使用原树。`hosted_job` 锁定实际执行树，`hosted_proof` 复核摘要。产品、工具范围、原生模型协议、时限和判分不变。这里只核验过离线证据通路与公开 D1 的修复，尚未进行新的付费试次。
- 两基线差异、暂存和未暂存的 `git diff --check` 通过。`python3 -B benchmarks/test_verify_goal.py` 与 `python3 -B -m unittest discover -s "$suite"` 依次对 `benchmarks/goal`、`benchmarks/clients`、`benchmarks/diagnosis`、`tests/guest`、`tests/restricted` 执行，分别通过 34、414、392、27、19、3 项。

### T1/Codex 第二次中断

[第 2 次作业](https://github.com/husleng24/mu-harness/actions/runs/52316953438/job/161801536353)的[取消与清理](evidence/runner-t1-codex-2.json)、[本地停点](evidence/interrupted-t1-codex-2.json)、[审批顺序摘要](evidence/hosted-t1-codex-2.json)和[计量](evidence/trial-r41-t1-codex-2.json)已相互核对。保留原试次关联。Mac 发出 1 个请求，命中 4352、未命中 1202、输出 471，核销 ¥0.00317304。首个预留至停止日志最后写入为 11814 毫秒。工具顺序为提议 3 拒绝、1 普通执行、2 拒绝，没有 Git 授权，临时私钥已删除。客机内改动未知，没有客户端终态、提交或判题回执。无未决费用或对外写入。

依据 `ba04054` 的 `attempt.py:141–142`，反馈关联已通过，Mac 随后进入 `exchange.py:52`。此处只转换 `ValueError`，服务计量阶段自己的错误会转为 `Stopped`。请求编号由本地生成。只有首笔预留及首包审批，因而排除第二次服务返回后的转流错误。53 次通信均有完整正文。定位到外层将第二轮原生请求转换到上游格式时停止。没有留原报文，无法仅凭此栈确定字段。按外部中断关账，仍缺有效结果，不用合成检查代替成绩。

本地复核 `python3 -B benchmarks/goal/test_batch_fault.py` 四项通过，去掉费用、变更审批、补写交付或更换前序均拒绝。总检查退出 1，22 次尝试、17 有效、5 无效，缺 7 项。只在合成协议检查和同一客户端的公开 D1 预检验证修复后才可登记追加替代。

### T1/Codex 格式预检

`d461e37` 对应的 [D1 合成作业](https://github.com/husleng24/mu-harness/actions/runs/52320847605/job/161814968646)使用原协议、实际 Codex 和固定示例。Mac 的 `codex_batch.py` 首轮发送与[真实格式观察](evidence/protocol.json)一致的双字段示例及三个合成调用，比较第二轮原生条目摘要和上游投影。原生客户端带回了非空附加字段，原转换条件会在此处拒绝。修正后明文逐字保留，上游没有附加字段，实际三项反馈均完整。仍无法重建中断原包，因此只能将外层故障定位到转换阶段，不能确定原报文的具体字段值。

[预检回执](evidence/transport-t1-codex-3.json)含两轮、两个读取版本号的普通执行和一次拒绝。按回调顺序 2、1、3 核实，写入前后摘要不变。独立空操作判分原有 1404/1404，目标 0/108。16 次加密往返，终态、卸载、零遗留进程、[托管清理](evidence/runner-codex-batch-3.json)及端点私钥删除均已核对。预检使用了缓存的公共依赖与 D1 原始盘，未调用模型。

登记[追加替代](evidence/authorization-t1-codex-3.json)只关联首试 `d65ad886`、第 2 次 `050efce9`、协议控制 `649fd323` 和本次预检 `34594e61`。`verify_goal.py` 和 `diagnostic_driver.py` 按位置区分原始无效记录与中间的协议控制，保留账本顺序和总费用。`test_protocol_check.py` 五项通过。正式条件沿用 T1 的判题树、试次上限和全部审批规则。

### T1/Codex 第三次中断

[准备](evidence/runner-t1-codex-3-prepare.json)遇清单限流，无模型派发。后续[同一编号作业](https://github.com/husleng24/mu-harness/actions/runs/52323266943/job/161823136700)已通过格式转换，累计 [12 笔](evidence/trial-r41-t1-codex-3.json) ¥0.03048272。对照受保护的每轮审批、ID、请求摘要、服务截止时间及[放行意图](evidence/hosted-t1-codex-3.json)，包括一次开始、7 次普通执行、9 次需审查及 4 次其他拒绝，没有 Git 授权。首笔预留至中断日志最后写入为 154548 毫秒。

[Mac 现场](evidence/interrupted-t1-codex-3.json)显示 `cli_frames.py:182` 正在交回第 12 个回复。一次空握手断开后 POST 已发送，随后等待响应头超时。仅尝试读取刚才响应的保存分段，三次 GET 握手连续提前结束。156 次发送，155 次响应头和正文，最后一次操作没有收到对应确认。不能推断该回复已抵达或有多少客机内改动。禁止重发 POST，终态、提交和判题留空。[取消与回收成功](evidence/runner-t1-codex-3.json)，Mac 端点私钥已删除。23 次正式尝试、17 有效、6 外部无效。含协议检查 1221 个请求，¥18.21557224，未决和预留为零。

通过本地回环 `python3 -B -m unittest discover -s benchmarks/clients -p 'test_channel*.py'` 对同一个应用帧模拟一次握手断开、已发 POST 的响应丢失和补读的三次握手断开，两条新增检查先在 `study_tls.py:44` 报同样的错误。旧实现把未发出 GET 的提前断开当成整个操作结束，当时三次共享补读中只使用了一次。现在只有已保存的只读分段遇到这种情况时才可消耗剩余次数，始终不补发 POST，不增加次数或改变证书验证。26 项通过，含连续 9 次握手断开后禁止继续、原应用只执行一次、旧分段和错误标识拒绝。五项中断证据测试通过。

### T1/Codex 保存分段预检

[52326047205](https://github.com/husleng24/mu-harness/actions/runs/52326047205/job/161832711519) 在原 D1 公开判题树运行 `codex_batch.py`。本地固定注入在首个 `begin` 之后的合成应用帧，读取并丢弃一份已生成响应，模拟等待响应头超时，在仅取回保存分段时连续三次模拟握手 EOF。丢弃与收到的分段 SHA-256 同为 `f1c80773` 开头的[同一值](evidence/transport-t1-codex-4.json)。该帧没有重发。完整两轮有两个普通执行和一次拒绝，三项反馈齐，双字段投影与前次相同。独立空操作为 1404/1404、0/108，终态和[清理](evidence/runner-codex-batch-4.json)符合要求，外部模型请求 0。真实中断的响应是否曾被保存无法从原记录确定，预检只覆盖仍有可取分段的情形。

[授权](evidence/authorization-t1-codex-4.json)仅允许第 4 次，绑定第 3 次的 `7215ca17`、首次的 `d65ad886` 和本次预检 `940de34d`。原题、客户端、模型、预算、权限、判题和通道内层不变。提交前六组套件依次通过 34、423、394、27、19、3 项。登记后 `python3 -B benchmarks/goal/test_protocol_check.py` 六项通过，复核无授权、错误前序、缺少握手故障、不同分段和未授权第 5 次均拒绝。

### T1/Codex 尾部分段中断

[第四次作业](https://github.com/husleng24/mu-harness/actions/runs/52328670780/job/161841750299)的 [107 条意图](evidence/hosted-t1-codex-4.json)含开场、46 次模型响应、40 次受限执行批准、20 次拒绝。前 59 条工具反馈可核对。最后一条批准为请求 106，未获得观察，不能推定执行与否。Git 批准为零。没有客户终态、提交差异和独立判题，保留为外部无效。[计量](evidence/trial-r41-t1-codex-4.json)从首次预留到本机停止 689824 毫秒，输入 1470634（命中 1417344），输出 14822，¥0.14092488。

[末轮传输](evidence/interrupted-t1-codex-4.json)在 36 次握手中成功 14 次，14 次均完整收发。其余 22 次握手 EOF，尾部分段的三个补读名额全部耗尽。此前一次响应头超时已恢复。终止时调用栈在 `fde2a47:benchmarks/clients/cli_frames.py` 第 168 行 `reply(decision)`。最后一条受限执行许可发出后，本机等待下一帧，`channel_test.post` 的并发读取在已保存分段 GET 握手时停止。没有证据确认该动作的执行结果。此时本机连 GitHub API 也一度报 TLS EOF，尚无证据归因到具体代理或限流策略。未重发模型、批准或动作。

Mac 临时密钥已删除。[托管作业](evidence/runner-t1-codex-4.json)已取消，清理成功，未发布终态。受限执行的未知效果只关联已销毁的该次客机。`python3 -B benchmarks/goal/test_batch_fault.py` 检查四条不同中断路径，拒绝跨次引用、漏记费用或授权、伪造交付和未清理的记录。总检计入全部费用，不用中断补足分母。

### 并发握手对照

`python3 -B -m unittest discover -s benchmarks/clients -p 'test_channel*.py'` 在 `39f9434` 的传输实现上加入四路尾部同时握手 EOF 的测试。27 项中 1 项失败，能复现本机四路同时退避并再次抢占同一路由。每个 TLS 报文共用一把锁，只串行化握手失败后的等待与连接，正常握手、GET 收发及四路顺序拼接仍并发。普通连接最多三次，首次连接最多六次，整份报文的额外读取仍为三次。不重复 POST，不改变判题、客户端、模型或审批。

修改后 27 项全部通过，包含同步触发 EOF、并发接收、单次应用处理、耗尽即停、分段错序和截断。`benchmarks/test_verify_goal.py` 与 `unittest discover` 的 goal、clients、diagnosis、guest、restricted 六组分别通过 34、425、395、27、19、3 项。该对照只说明去除了同步重连，不证明长时间路由中断时仍可恢复。

### 第四次中断后的独立预检

新预检在 `begin` 前只发送固定合成数据。`codex_batch.check_parallel_read` 对同一份 262144 字节回复的第 3、4、5、6 段同时注入首次握手 EOF。Mac 回环对照收到完整回复，摘要为 `2312394bd99545d9de131c24efb781e765ac1aec243f2ed9347597a793a415e9`。后续还须在真实外层连接上通过相同对照、保存分段重读和原 D1 合成两轮控制。以下三次准备都没有抵达该步骤。

| 合成准备 | 已证实的停止位置 | 后果 |
|---|---|---|
| [37b49ce](evidence/runner-codex-batch-5-attach.json) | 托管端就绪，Mac 外层 TLS 五次握手 EOF | 启动控制前取消，清理成功 |
| [0f88609](evidence/runner-codex-batch-5-endpoint.json) | 托管端 `endpoint_deadline`，未发布地址 | 准备失败，清理成功 |
| [772750c](evidence/runner-codex-batch-5-attach2.json) | 托管端就绪，Mac 五次握手在约 156 秒内均 EOF | 启动控制前取消，清理成功 |

逐项核对了作业编号、提交、清理步骤、首轮运行和本地临时密钥移除状态。三次均未进入客户端控制，未使用模型或产生新预留。避免反复启动同一故障配置。下一次先核对 `python3 -IB benchmarks/goal/codex_batch.py status "$private"`。仅在通道恢复后复验，不能把本地回环代替真实路径，也不能依次跳过 T1/Codex 来启动 T2。

### 合并后复验

2026-12-29 在 `main` 的 `642d82e` 核对共享账本、冻结清单和前四次中断。实际试次顺序、研究版 F、授权和计费记录均未变动。Mac 按原网络设置与 GitHub 恢复 TLS 连接后，在同一临时分支发起[公开 D1 合成作业](https://github.com/husleng24/mu-harness/actions/runs/52421100902/job/162156985987)。从 `772750c` 到 `3a05cb5` 仅替换前序提交与一次性公开身份，客户端依赖和 D1 原始盘均命中缓存且校验通过。

1. `hosted_receipt.py` 核对作业与 ready 回执，Mac 首次外层握手约 0.2 秒。以无模型凭据的环境运行 `python3 -IB benchmarks/goal/codex_batch.py "$private" "$folder"`。对第 3–6 段并发注入握手 EOF 后，完整恢复 262144 字节，摘要与预期相符。另一次模拟响应头丢失，在保存分段读取时注入三次握手 EOF，丢弃与读回分段摘要均以 `7924469a` 开头，未重发原提交。
2. 在一次性 Linux x86_64 KVM 客机运行冻结的 Codex 和两轮合成回复。两次只读执行和一次拒绝的反馈都进入下一轮，客户端正常退出。独立空操作判题符合预期，原有测试 1404/1404，目标测试 0/108。双方对上 20 次交换和 TLS 关闭回执，客机退出码和剩余进程数均为零，卸载、临时文件清理与 Mac 临时私钥删除均已核对。
3. [预检回执](evidence/transport-t1-codex-5.json)和[作业摘要](evidence/runner-codex-batch-5.json)的文件 SHA-256 分别以 `0ba64d9b` 和 `0bb11a6f` 开头。重算了临时分支完整树、工作流及三份本地源码摘要。执行 `python3 -B benchmarks/goal/test_batch_fault.py` 与 `python3 -B benchmarks/goal/test_protocol_check.py`，7 项和 6 项均通过。可由仓库内的脱敏文件复核分段、反馈、判题、回收与未授权拒绝。

本次只验证已保存响应的恢复和合成控制路径。此前握手 EOF 的外部原因仍未确定，也不能推断长程实测中断时均能恢复。编号 5 标识拟使用此次预检的位置。实际模型请求为零，未登记第五次替代，未改变正式结果。全轮仍为 1267 个请求、¥18.35649712，未决扣费为零。`python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41` 退出 1，仍缺七个有效结果和最终汇总。

### 第五次替代的条件检查

在 `8ec4f60` 上离线测试，原检查器拒绝第五次索引和对应的 T1 判题树。修改后仅该位置可识别第五次，且必须单独核对新批准、原始试次、第四次已关账中断、合成预检及托管作业。第四次后有多次准备失败与交付构建，预检的 Git 父提交为 `772750c`。计费前序仍是[第四次中断](evidence/trial-r41-t1-codex-4.json)，摘要以 `5470ae18` 开头。没有修改授权范围、费用上限、判题条件或实际登记记录。

运行 `python3 -B benchmarks/goal/test_protocol_check.py`、`python3 -B benchmarks/goal/test_hosted_proof.py` 和 `python3 -B benchmarks/goal/test_batch_fault.py`，分别通过 7、10、7 项。用内存夹具验证匹配的链条，并拒绝复用旧预检、错误前序、金额变化和超出范围的试次。再用原始清单只读检查 `next_position`，T1/Codex 第五次返回 `no approved replacement`，第六次返回 `invalid attempt`，T2/Pi 和 T3/Codex 均返回 `not the next first attempt`。未读取或发送后续题面。

### 第五次替代登记

2026-12-29 用户明确回复“授权，继续”。[本次批准](evidence/authorization-t1-codex-5.json)仅限 T1/Codex 第五次，绑定原始首试 `d65ad886`、紧邻的第四次中断 `5470ae18`、新预检 `0ba64d9b` 和清理回执 `0bb11a6f`。所有尝试均保留。沿用原始计划 `0b6691e0`，每次最多 70 个请求、3 小时、¥10，整轮含此前所有开销最多 ¥30。禁止重放旧授权、模型请求或工具操作，不能据此进行第六次。

先在独立临时副本核对实际修订、预检和完整历史，再写入登记表并复读。`python3 -IB benchmarks/goal/codex_batch.py status "$private"` 确认原账本与四次中断一致。`verify_goal.next_position` 允许本位置的第五次，且仍拒绝提前进入 T2/T3 各项。再次核对了正式客户端、T1 已校准的任务身份和公开执行树。第五次无计量事件或释放记录。登记时处于冻结窗口之外，等待窗口开放后才可派发。
