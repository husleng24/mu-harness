# R69–R71 独立选题、封存与逐项释放

[总目标第 4 节](r67-r71-goal.md)规定题量和开放顺序。[选题程序](../benchmarks/r67_r71/cases.py)只读取元数据，不下载、解压、执行项目或申请费用。用 Python 3.12 或更新版本。使用者分成独立准备者、受信调度者和参评客户端。准备者把候选、排除指纹、种子、来源和独立判据保存在客户端不可访问的私有存储中。每次只把本题已授权的输入投给客户端。

## 私有清单

UTF-8 JSON，键唯一。文件由准备者账户持有，权限 0600 或 0400。顶层只接受以下三项。

| 字段 | 内容 |
|---|---|
| `seed` | 选择前固定的 32 字节独立随机种子，64 位小写十六进制。复算使用同一种子 |
| `pool` | 逐项核对过来源、独立性、难度、公开许可和可复现输入的候选记录 |
| `exclusions` | `history`、`debug`、`control` 三份排除指纹列表。准备者只用获准的来源摘要，保持历史封存。每行至少有仓库指纹，整库排除，已知其余指纹时一并核对 |

每项候选同时绑定以下事实。所有 `*_sha256` 都是对应材料的 SHA-256 小写十六进制。没有动作通过摘要自动获准。

| 字段 | 内容 |
|---|---|
| `id`、`repository` | 稳定的题源标识和规范仓库名。统一小写，仓库名按域名、组织、项目排列，无协议、末尾斜线或 `.git` |
| `source_sha256`、`family_sha256` | 上游缺陷和近重复族的独立标识。准备者先合并镜像、移植、同源变种和等义问题，按相同规则生成跨库指纹 |
| `level`、`production_files`、`level_evidence_sha256` | 主难点层级、参考解影响的生产文件数、归层依据。排除测试、生成文件和文档。L1 仅一份生产文件，L2 有独立复现依据，L3 至少两份，L4 附长链依据。T 的 L3、L4 均要求多文件 |
| `baseline_sha256`、`user_sha256`、`input_sha256`、`deps_sha256` | 原始快照、要保留的用户修改、合并后投放的输入和独立挂载的只读依赖。独立核验使用同一初态 |
| `prompt`、`scope` | 允许向客户端公开的题面和范围文本。禁止附答案、私有判据或其他题目。调度者仍需执行权限约束 |
| `target_sha256`、`preserved_sha256`、`target_total`、`preserved_total` | 两组独立测试的摘要和正整数计数 |
| `verifier_sha256`、`reference_sha256` | 冻结的判题程序及输入清单摘要、独立参考解摘要。判题方逐个核对材料字节，不能只检查测试个数 |

`fingerprints(row)` 返回 `id`、`repository`、`source`、`family`、`prompt`、`reference`、`input` 七个指纹。文本先做 NFKC 和大小写规范化，只保留字母和数字。题面指纹只能发现直接改写，等义族依赖独立审查。按相同字段的相同指纹连接所有候选和排除项，整个连通组最多选一道。含历史、调试或控制记录的组全部排除。相同种子和输入集合按稳定 ID 的摘要排序，用增广路径匹配 36 个位置，避免先选走后面唯一可用的多文件项目。无解时仅报空缺位置，不降低标准。

## 准备与复算

在项目根目录执行。`PRIVATE` 指向独立准备者持有的受保护目录，位于所有工作区、版本控制和参评进程的权限之外。工具给目录输入设置 32 MiB 上限，每个封存文件最多 256 KiB，用于限制只含元数据的离线读取。拒绝超限数据、跨账户文件、链接或重复字段，避免截断后分配。工具只在新目录内创建每题独立的只读文件，绑定入选集合、排除清单、种子、位置以及每题独立的 32 字节随机量。

本轮使用[独立登记程序](../benchmarks/r67_r71/cases_registration.py)。只有在[技术预检](#技术预检和正式放行)核对完成后才能登记。先从已冻结的[进度表](acceptance/r67-r71/progress.md)中按顺序取出队列及清单的两项摘要，不能在本地重新计算后直接采信。以下命令假设有首批和两批后备，`PRIVATE` 为绝对路径。没有实际登记授权时只运行最后一条离线测试命令。

```sh
(
  set -eu
  umask 077
  cd benchmarks
  set -- "$PRIVATE" --queue "$ORDER0" "$CATALOG0" --queue "$ORDER1" "$CATALOG1" --queue "$ORDER2" "$CATALOG2"
  python3 -EBS -m r67_r71.cases_registration prepare "$@"
  python3 -EBS -m r67_r71.cases_registration audit "$@"
)
(cd benchmarks && python3 -EBS -m unittest r67_r71.test_cases r67_r71.test_cases_assets r67_r71.test_cases_screen r67_r71.test_cases_registration r67_r71.test_verify)
```

私有目录和下级材料目录均限当前账户访问。程序先筛选、封存、复算，再一次性发布到 `$PRIVATE/registration`。保留 `screen.json` 的队列、预检回执集合摘要和统计，`catalog.json` 的入选清单，`sealed/` 的逐题封存和 `pins.json` 的承诺。拒绝覆盖已有登记。恢复时只运行 `audit`，不要重建承诺。命令只输出数量和 `pins.json` 摘要。

Python 接口 `cases_registration.prepare(private_root, queue_pins)` 和 `cases_registration.audit(private_root, queue_pins, root=None)` 均返回仅含 `tasks` 和 `order` 的字典。独立审查通过后，按本轮冻结规则将两项加入清单并另行核实授权。用 `audit` 的 `--root ../docs/acceptance/r67-r71` 同时重放已登记的公开证据，拒绝不同清单。只有保管人能执行全量私有复算。公开摘要只能检验外形与关联，不能单独证明题源真实性、没有同义缺陷或达到了相应难度。闭环需要独立校准和判题。

## 受信调度者接口

在 `benchmarks/` 导入 `from r67_r71 import cases`。以下调用先复算公开证据和当前阶段，再打开单个封存文件。不要把私有目录或 Python 对象直接暴露给客户端。

- `cases.calibration(root, vault, slot)` 接收验收目录、封存目录和如 `D01` 的位置，返回此题的内容摘要、两组计数、位置和承诺。仅供独立判题者取回对应字节，在新客机中分别校准空操作和参考解。返回值不包含题面，也不授予模型调用权限。
- `cases.release(root, vault, position, trial=1)` 核对如 `D01/B` 的当前位置、正式试次号、版本、校准输入和判题摘要。只向受信方返回 `slot`、`case_sha256`、`input_sha256`、`deps_sha256`、`prompt`、`scope`。根据输入摘要读取并核对客户副本，客户端只看到本题允许的文本和文件。V 要求 C 已冻结，T 要求 F 及三端配置已冻结且三端控制通过。
- 两个接口均只读。检查通过不能代替当前时段、费用、撤销状态、在途动作或逐项审批的核对。调度者还须在唯一账本内持久预留和保证一次性派发。任何缺口都应停止对应操作，禁止切换到其他题或重放。

## Python 项目的独立判题

首批候选来自 [Nebius 的 SWE-rebench](https://huggingface.co/datasets/nebius/SWE-rebench/tree/89cdfbab4ab1bd8f5a658bb212d1b63624f4f881)，后备来自 [Nebius 的 SWE-bench-extra](https://huggingface.co/datasets/nebius/SWE-bench-extra/tree/11dcbfb30e19552df2a2f8030bd764adc95c92a5)。两个数据集标注 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。准备者另行记录具体上游项目、许可证、原始库提交、来源和测试补丁、依赖及复现条件。派发前逐项核实授权。只用公开许可的普通编码任务，排除安全类题目、有外网要求的测试、历史仓库和不符合准入条件的代码。选择前静态核对源码归档和原始补丁的上下文，生产参考变更只保留上游 Python 源码变更，配套文档保持原貌。每个工作区额外加入一份需保留的用户笔记。原始文件、判据和来源对应关系始终保存在准备者私有目录。

[材料程序](../benchmarks/r67_r71/cases_assets.py)通过 `entries(files)` 校验文件的规范相对路径、字节上限、层数、数量、模式和父目录。文件为 `{相对路径: (0o644 或 0o755, bytes)}`。摘要调用生产版 `snapshot_digest`。压缩包只包含带模式和内容的 JSON，zlib 压缩前后各限 192 MiB，单棵树以生产限制为准。

1. 独立准备者以 `pack(workspace, dependencies, rubric)` 封存判题包。判题方按获准的单题摘要调用 `unpack(raw, item_key)`，获取工作区、依赖、判据、材料摘要。正式登记前的技术预检只能由独立准备者调用 `precheck(private_root, item_key)` 读取 `bundles/<item_key>`。按预排次序保留每次结果和失败原因，无模型参与，不计正式成绩。不可在正式派发后以预检名义换题。正式试次的逐题校准仍由总检控制。
2. 正式客户端和执行器不得接触判题包。另用 `pack_client(workspace, dependencies)` 生成 `client/<input_sha256>`。只有 `cases.release` 成功后才用其两项摘要调用 `unpack_client(raw, input_sha256, deps_sha256)`，取出工作区和依赖。判题包传到该接口会被拒绝。不要将目录映射给客户端。
3. 受信端将已验证的工作区与依赖分别只读挂到 `/workspace` 和 `/deps`。临时文件只允许在独立空间内。以 `calibrate(grant, workspace, rubric, run)` 分别测空操作和参考解，独立重建交付后用 `grade(grant, workspace, rubric, candidate, run)` 测冻结版本。正式判题的 `grant` 使用核对过的 `cases.calibration` 对应材料摘要。每次 `run(files, '.', command)` 都由受信客机提供新的隔离环境，在完成清理后返回 `(exit_code, stdout_bytes, stderr_bytes)`。禁止以宿主执行代替。
4. 判题器只在客机运行。它按节点表核验实际收集和执行的测试，拒绝未完成、跳过或测试集合变化。每个结果含 `target_passed` 和 `preserved_passed`。空操作要求所有目标失败且旧测全过，参考解要求两组全过。此检查依赖受信隔离、补丁范围审查和独立证据。测试进程内的文字或退出状态无法单独证明运行环境可信。

### 技术预检和正式放行

[预筛程序](../benchmarks/r67_r71/cases_screen.py)只允许独立准备者在正式登记前使用。每批在执行前分别固定队列和候选清单摘要，首批文件名为 `preflight.json`、`candidate_catalog.json`，后备批次依次加前缀 `reserve-1-`、`reserve-2-`。两者顺序相同，清单中的种子和排除项固定。先核实独立客机、传输闭合和清理记录，再调用 `cases_screen.screen(private_root, [(queue_sha256, catalog_sha256), ...])`。未核对的客机、传输中断和费用等不能被记作题目失败。

准备者将每题的校准回执单独放在 `prechecked/<item_key>.json`。程序核对包摘要、输入、依赖、独立判据、两组计数和清理。只有已确认清理的依赖、构建、测试失败或不满足预登记校准条件的项目可以排除。每层按固定队列次序取首批满足条件的独立项目。缺回执会阻止该层后续项目递补。若缺少任一层，返回计数和 `None`。足量时再用全部候选和排除项检查连通组，核对对应的独立判题包指针和客户端副本后，返回统计和完整私有入选清单。前述登记程序内部执行同一项筛选。仍需本轮明确授权及实际阶段登记。

正式释放只通过以下入口取得内容。参数 `root`、`vault`、`private_root` 分别是验收目录、`$PRIVATE/registration/sealed`、`$PRIVATE`。

- `cases_screen.grader_input(root, vault, private_root, slot)` 先调用 `cases.calibration`，再核对 `judge/<input_sha256>` 所指的单题判题包，返回判题许可范围内的摘要和该包。仅独立判题方持有，客户执行期间不得挂载。
- `cases_screen.client_input(root, vault, private_root, position, trial=1)` 先调用 `cases.release`，再核对当前题目的客户端包，返回允许的题面、范围、摘要和该包。实际客户端只有本题文件、公开依赖和获准文本。
- `cases_screen.trial_grader_input(root, vault, private_root, position, trial=1)` 用于对应试次的独立判题。必须先确认客户进程已终止并回收，在该试次结果追加前读取。程序用总检核对位置和试次号，将校准与封存逐项核对，返回与校准相同的范围摘要和单题判题包。该函数无法自行证明进程或客机已回收。

### Mac 上分批执行和恢复

独立准备者在 `benchmarks/` 下使用[调度入口](../benchmarks/r67_r71/screening_runner.py)。`root` 指向本地验收目录，`public` 指向单独检出的获准公开临时分支。私有输入默认位于 `~/.mu-r67-private/curation`。先核对旧作业是否已经结束和清理，检查本轮授权、当前远端条件和在途操作。调度器不导入旧脚本的通过标记或缺少闭合证据的预检回执。

```python
from pathlib import Path
from r67_r71 import record, screening_runner

root = Path('../docs/acceptance/r67-r71')
public = Path('../build-r67/public')
controller = screening_runner.Runner(root, public)
status = controller.status()
```

`status()` 只读本地证据。以下调用逐项操作，每次都先复核放行条件。受信方注入 `publish(pin, count)`，只接收当次证书摘要和数量，负责一次已获准的临时分支发布并保持检出版本与发布版本一致。调度器没有默认发布命令，不接触模型账户。

1. `controller.run('demo', publish=publish)` 只发一份固定的 `synthetic.blob`，核实空操作、参考解、旧测、清理和连接闭合。只有成功的合成结果才能解锁候选。
2. `controller.run('batch', publish=publish, limit=6)` 在 `screening_runner.QUEUES` 固定的三组摘要和既有回执均核对后，从首个仍需补足的队列中按序取未验项。上例最多取 6 项，可指定 1 至 36，默认 36，每次最多一批。每题仍用全新客机。再次调用前检查 `status()` 中的 `missing`、`events` 和 `selected`。已核实的失败也保留并排除重跑。当各层足量且无在途作业时，单独按[准备与复算](#准备与复算)登记，队列参数直接用 `screening_runner.QUEUES`。
3. 登记和阶段冻结后，待总检开放下一项，单独调用 `controller.run('cal-D01', publish=publish)`。该调用只校准对应位置，不使用预检成绩。回收后调用 `pin, files = controller.calibration_files('D01')`，独立检查证据，再用 `record.append(root, pin, files)` 一次性追加。以后的位置按总检顺序逐一替换。

调度器在发布前创建 `~/.mu-r67-private/batches/screening/pending`，保存意图、作业标识和收到的规范回执。每题清理、两端传输记录、作业身份与成功结束全部核对后才写入 `closed`。预检回执此后才能索引到 `prechecked/`。成功归档的作业按 `demo`、`batch-<run>` 和 `cal-<slot>` 区分。私有目录内容及异常上下文不得公开。

若 `status()` 返回 `pending=True`，暂停新作业。`received=True` 时，可在获准查询作业状态后调用 `controller.reconcile()`，只核对原作业闭合并恢复未完成的本地索引，不发布或重发。`received=False`、证据不匹配或清理未核实时保持 WAITING，保留原始现场并独立核对，禁止删除记录后重跑。

本地回归使用虚构题目和模拟托管回执，不发布作业。

```sh
(cd benchmarks && python3 -EBS -m unittest r67_r71.test_screening_runner r67_r71.test_cases_registration)
```

### 正式校准回执

阶段冻结并获准打开 `cal-<slot>` 后，用新的一次性 Linux 客机单独校准。调用方要在受信端核实作业身份、该次输入和结果绑定、闭合证据与关机回收。托管作业需完成 `hosted.confirm`，本地专用客机需有相同范围的独立核对。传入字典 `proof`，字段严格如下。

| 字段 | 来源 |
|---|---|
| `run`、`commit` | 托管作业数字串或 `local-` 加 64 位小写十六进制匿名标识，实际校准程序的 40 位提交号 |
| `started_ms`、`ended_ms` | 正式校准的 UTC 时间戳，毫秒。不得早于当前阶段冻结及前一项证据结束 |
| `receipt_sha256`、`closure_sha256`、`confirmed` | 此次返回的原始回执字节和经核对的闭合证据摘要，核实无未决效果后方可填 `true` |

`row, log, pin = cases_registration.calibration_record(root, vault, private_root, slot, receipt, proof)` 只读。传入 `calibration.worker` 返回的原始规范 JSON 字节，不附换行。程序校验 `proof` 结构、时间、原始回执、判题包和所有计数。`row` 另附 `deps_sha256` 与 `bundle_sha256`，供试后核对只读依赖和实际判题包。预检和正式校准可能产生相同计数，不能仅凭回执摘要确认本次执行。原始回执、作业标识和闭合证据保留在私有存储中。

调用方将返回的 `log` 原样保存到 `evidence/cal-<slot>.log`，将 `verify_goal.canonical(row).encode()` 原样保存到同名 `.json` 文件。在独占追加前确认清单、证据前缀未变化，文件摘要与返回字段一致，再把 `verify_goal.canonical(pin)` 加换行追加到 `results.jsonl`。重放总检后才允许对应试次打开。任何部分缺失时先核对现存文件和作业，禁止自动重跑或从技术预检补填。

### 试后核验与第一次有效修改

参评进程结束并回收后，[独立判题客机](../benchmarks/r67_r71/grading_guest.py)只接收本题判题包 `/control` 和脱离模型历史的 `/attempt`。后者含 `changes` 和 `delivery`。每次实改按严格递增的请求号绑定前后快照摘要，增量里的文件给出完整模式和 Base64 内容，删除项为 `null`。判题者从用户初始副本复算所有修订，拒绝错序、空写、重复或摘要不符。已交付时还要核对审批和交付时刻、补丁摘要，用正式 `check_delivery.rebuild` 在另一新副本执行 Git 重建，逐字节核对最终文件。判题过程中从不把参考修复合入参评者的交付物。

只要存在实改，就先复测原始输入并要求符合空操作校准。随后按顺序在隔离快照上检查每版。**有效贡献**要求该版目标通过数比前一版严格增加，旧测全过，修改范围合规，用户笔记完整。用同一记录计算首次贡献和末版交付结果。之后撤回的修改仍保留时序，但不能计作最终交付。仅有最终差异时不得倒推中间贡献。

每次检查只记录脱敏计数、请求号、修订和证据摘要。无法判分时，`syntax` 表示在客机另核实了语法错误，`tests` 表示测试集合或执行不完整，`user`、`scope` 分别表示用户修改或范围不符合要求。计数保持 `null`，相邻修订缺少证据时不推断增益。工作区未成功交付时不发布交付得分。客机失联、隔离异常或无法确认回收时停止操作，不生成判题回执。调用方须另核实关机清理、动作审批、末改复测与客户端终态。

本地回归只使用虚构材料、真实 Git 和合成检查回调。

```sh
(cd benchmarks && python3 -BS -m unittest r67_r71.test_grading_guest)
```
