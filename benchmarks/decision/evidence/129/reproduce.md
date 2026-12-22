# 复现与验证

[回到评估](README.md)　·　[工具选择说明](guide.md)

## 离线重放

在 Linux 上以普通用户运行。需要已有的 μ Git 仓库，包含提交 `70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea`。还需项目的[构建依赖](https://github.com/husleng24/mu-harness/blob/70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea/docs/build.md)、CMake 的 Unix Makefiles 生成器、Git、Python 3.10 或以上和 `jq`。脚本使用 `/usr/bin:/bin` 中的程序。需要支持执行的 `/tmp` 目录，优先用 `/dev/shm` 存放临时测试数据。

从仓库根目录执行。浅克隆须先确认本地包含上述提交。脚本始终从该提交导出源码，复测不会把工作区中较新的代码或文档计入样本。

```bash
bash benchmarks/decision/evidence/129/run.sh "$PWD"
```

脚本从指定提交导出临时副本，打印临时目录的位置。所有试验写入临时目录，运行结束后保留输出便于复核。工作区、用户改动、命令和权限判断均为合成数据。使用真实的 CLI、工具执行、Git、终端审批与 Checkpoint 或 Decision。模型传输由仓库已有 `decision_peer` 离线替代，未访问模型服务。不要把这些只审查固定测试脚本的函数用于外部命令。

两行 `Chat request exceeds byte capacity before transmission` 来自预期的批量读取失败。汇总程序核对失败位置和原因。临时目录下的 `out` 有六份结果文件。[data](data/) 保存了本次运行的参照。不同环境的可执行文件清单和报错文字可能不同。对照时把下面的 `scratch` 换成运行时首行打印的临时目录。

```bash
study=benchmarks/decision/evidence/129
scratch=/tmp/mu-one-shell.XXXXXXXX
for file in "$study"/data/*; do
    cmp "$file" "$scratch/out/${file##*/}" || exit 1
done
```

只复核归档的交付判定和配对关系时，可以跳过编译，直接重算统计表。最后一条命令另从仓库历史记录核对旧版付费实验，全程离线。

```bash
study=benchmarks/decision/evidence/129
python3 -B "$study/summarize.py" "$study/data/records.jsonl" | cmp - "$study/data/totals.csv"
bash benchmarks/live/verify.sh
```

## 数据与适用范围

| 文件 | 条目 | 读法 |
|---|---:|---|
| [records.jsonl](data/records.jsonl) | 110 | 72 个常规位置、24 个用户中途修改、6 个故意拒绝验证、8 个默认 Decision 长任务位置。这些位置复用题目。 |
| [totals.csv](data/totals.csv) | 31 组 | 基于上一文件重算。`base` 的主要对照固定 `checkpoint`、`guide=True`、`search=False`。 |
| [needs.jsonl](data/needs.jsonl) | 18 | 文件、记忆、权限、回查与读取方式的分项检查。 |
| [targets.jsonl](data/targets.jsonl) | 48 | 6 种方法 × 4 种文件状态 × 2 个方向。`expected_tree` 只核对文件树。 |
| [capacity.jsonl](data/capacity.jsonl) | 192 | 2 个预检，8 种策略各 23 项本地测量，以及 6 条仓库旧实验汇总。 |
| [boundaries.jsonl](data/boundaries.jsonl) | 66 | 仓库文件估算、编码、阈值、批量请求、过期句柄和 3 组各 6 个工作区复验。 |

`stream` 是逐个原生读取，`batched` 把多个原生读取放在一条回复，`hybrid` 就地计算后成组原生编辑。`script`、`lean`、`only` 依次使用五、三、一个工具声明，执行同一套脚本。打开搜索时增加两个声明。`checked` 对脚本表示 Python 核对旧串后写入，对文件工具表示成组编辑。`patch` 用带上下文的补丁，`zero` 用不带上下文的补丁。把写入脚本交给 Bash 并不会得到原生修改工具的完整文件系统契约。

[第 128 节](../128/README.md)题面规定只能用原生工具读写。新对照保留项目、方向和预期文件，统一修改可用命令与题面，并新增与脚本实际回执关联的判题。每个模型回复最多 8 个动作，单工作区 128 次请求、384 步、单命令 5 秒。终端的单行传输限制保持 4,096 字节。固定决策器无需推理或生成令牌，不能验证真实模型的生成上限和选择质量。

容量实验的 `host` 允许用 `read_job` 取同一次输出，`only` 只能通过 Bash 再读未变化的夹具。数值后缀是每路原文字节上限，单位 KiB。每路至少保留原 2 KiB 可容纳最坏编码的空间，共享剩余编码预算。`auto` 对长度不超过 12 KiB 的流尝试完整显示，超长流回到 2 KiB。`text` 另对符合条件的多字节文本直接返回 UTF-8。`group` 在此基础上每批最多允许一个动作超过默认可见量。这个实验按一次 Run 使用独立日志实例。`complete` 只表示固定交互能够走完。`full_observations` 单列实际完整返回的结果数。

## 用过的实现和测试

- [one_tool.py](one_tool.py) 在有离线副本标志的目录里调整注册与不再适用的说明。只供离线实验使用。请勿直接应用到生产或交互环境。
- [compile_pages.py](compile_pages.py) 在副本中依次应用 [wider.patch](wider.patch)、[utf8.patch](utf8.patch) 和 [group.patch](group.patch)，生成对照二进制。脚本还会设置相应的试验上限和描述，因此各补丁本身不能单独作为发布版使用。原有文件、内核、模型传输和总回执上限均未改动。
- 扩容的首个尝试只改常量，预检失败。第二个尝试把 `output_bytes` 加为可选字段，与 [Codex 严格结构](https://github.com/husleng24/mu-harness/blob/70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea/adapters/models/codex/codex.c#L71-L90)及现有断言冲突，Release 75 项有 7 项失败，Clang ASan/UBSan 定向测试 10 项有 2 项失败。舍弃这两个方案。重放保留第一个预检反例，其余对照使用原有两个必填参数。下面的 CTest 和 ASan/UBSan 结果是当时的验证记录，`run.sh` 只重建 Release 离线对照。
- 保留 2 KiB 默认值的共享编码预算版本在 GCC Release 下做 75 项 CTest。首次 `tool_loop` 在 30 秒超时，同盘同配置单独重跑 10.47 秒通过，随后全量 75/75，233.06 秒。Clang 14 ASan/UBSan 定向 11 项中第一次 `tool_loop` 和 `decision_coding_tools` 超时。测试时限未改，改用内存临时目录后 11/11，50.32 秒。不能仅据此确定超时根因。
- 扩容和文本变体单独运行 [capacity.py](capacity.py) 和 [boundaries.py](boundaries.py)。Release 与 ASan/UBSan 两组输出文件分别逐字节相同。历史汇总和静态估算也在文件中。各变体没有分别跑完整产品矩阵。新的 UTF-8 表示仍需 TUI、历史投影、协议和持久化调用方共同验收。
- 对照包从远端主线干净克隆重新构建，六份文件均逐字节复现。该结果与此前对主线运行的 [Linux 矩阵](https://github.com/husleng24/mu-harness/actions/runs/51058952346)和 [Harbor 回归](https://github.com/husleng24/mu-harness/actions/runs/51058958983)分别记录。

## 需要继续验证的约束

真实模型能否根据文字正确选择指令、生成复杂脚本并处理冲突尚未知。任务材料集中在小报告和表格。当前临时实现改变了缓冲区占用，尚未量化线程栈的额外开销。在同一批里先到先用的大回执可能压缩后续关键结果。模型协议中的累计输入还受既有上下文、其他工具、转义及任务说明影响。预览成功不能保证下一轮必定装得下。更长输出须先有可回查的授权原件和明确的留存边界。
