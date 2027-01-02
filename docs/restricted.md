# 受限仓库的一次性入口

当前实现面向操作员预装的专用离线 Linux 客机。macOS 启动同一 Linux 后端。普通执行选项不变。显式 `--runtime restricted` 必须紧跟 `run` 或 `tui`。入口会在打开模型前检查选择，缺少客机或握手失败就停止。此路径不读取项目中的启动配置、服务、模型密钥、持久会话和技能，也不回退到本机命令。调用期间不得有竞争写入者。

## 运行一次

以下例子使用受信部署目录和项目之外的绝对清单，工作区是无符号链接的规范绝对路径。需要构建一种 Chat 适配器，工作台另需 `MU_BUILD_TUI=ON`。部署和来源不能相互别名，交付到项目与部署目录以外的已有目录。

```sh
mu run --runtime restricted --deployment "$DEPLOYMENT" --manifest "$MANIFEST" \
  --provider stdio --model "$MODEL" --workspace "$SOURCE" --allow-read \
  --allow-write --allow-exec --command-timeout-ms 30000 \
  --requests 8 --steps 24 -- "Build the example, correct the regression and retest."
```

将 `run` 换成 `tui` 打开一次性工作台。窗口太小时只能取消或退出。放大后待草稿重新显示再输入，小窗期间排队的按键不能提交草稿。审批需要前台终端，开始前展示参数、全部输入、路径变化、执行位置、期限和目标。允许读取后，指定模型可收到任务、清单中的 AGENTS.md、工具参数和公开观察。搜索还需 `--allow-search`。写入和执行只能同时启用，每次修改、进程和日志操作仍要确认。日志披露必须检查参数中的来源、流和区间。只读任务去掉写、执行和命令期限，清单中可编辑标志全为 false，变化与核验参数为 []，目标为 null。一次任务使用一次租约，没有自动续做。

最小清单示例假设当前只需要读取和编辑 main.c，核验程序在独立临时区重新编译，按退出码、完整标准输出和空错误流核对。

```json
{
  "files": [["main.c", true]],
  "changes": [],
  "verify": ["/bin/sh", "-ec", "cc -Werror main.c -o /scratch/demo && /scratch/demo"],
  "expected": "ok\n",
  "destination": "/absolute/out/change.patch"
}
```

`files` 指定每项的相对路径和内容编辑权限。`changes` 可列出 `[null,"new"]`、`["old",null]`、`["from","to"]`，分别允许新增、删除和改名。清单只授权已选文本或依赖。运行中的命令可写候选副本，所有未经允许的最终变化均使审阅失败。二进制和大依赖只按字节核对，不能进入补丁。详见[仓库契约](repository-runtime.md)。

小任务每版 512 KiB，最多 64 个路径，盘 32 MiB、2048 个 inode、内存 256 MiB、1 CPU，命令至多 30 秒。在清单选项后指定 `--full-build` 才能启用[完整构建配置](acceptance/r34-r41/report.md)，每版至多 16 MiB 和 1024 个路径，每条命令至多 180 秒，单独批准的检查也为 180 秒。此时 `/tmp` 与 `/scratch` 指向同一份私有临时盘，核验另用新目录。两者均限制为 64 个进程或线程，禁交换。监督进程每租约总限 900 秒，含交互等待，每个终端问题限 300 秒。主机控制器包含启动在内总限 3600 秒。

`--provider stdio` 指向部署目录下由操作员提供的受信 `model` 可执行程序。每次派发新建进程，标准输入为一条 Chat Completions JSON 加 LF 并关闭，标准输出只允许一个完整的非流式 Chat 回复加 LF，至多 1 MiB，成功时退出 0。不透传用户环境变量和密钥。操作员负责在项目和客机之外绑定真实模型传输、身份及费用限制。单次请求的输出上限 `--max-tokens` 默认为 4096。启动授权显示生效值，执行端使用同一值。默认 Decision 保留两组，支持显式选择 `--memory-keep-groups`。`--requests` 约束派发次数，不能代替计费账本。

任务结果与回收结果分别报告。请求额度耗尽时，`result` 和 `stopped` 中的原因是 `request_budget`，步骤耗尽为 `step_budget`，模型拒绝为 `model_refused`。`cleanup.ok` 只表示回收是否成功。准备失败或租约到期可能先收到 `cleanup`，此时展示监督进程的原因并停止，不会导出。未收到回执时不能推定已回收。

### 清理回执

受限入口和[隔离开发](isolated.md)共用 `cleanup` 回执。`ok` 须为布尔值，`exit` 为整数，`reason` 为字符串。旧版回执可省略全部明细。一旦给出 `empty`、`removed`、`unmounted`、`errors` 中任意一项，就须给出全部四项。前三项为布尔值，`errors` 为字符串数组。仅当前三项都为真且错误数组为空时，`ok` 才为真。控制器拒绝含重复键（包括嵌套字段）、类型错误或自相矛盾的回执。合法回执只发布一次，保留扩展字段。工作进程退出码与清理是否成功分开判断。

## 核验与导出

1. 将程序输出和模型答复视为未验证信息。单独批准核验命令。无核验及目标时只能结束，不交付。
2. 核验通过后复核目标、所有变化和完整补丁，以转义文本展示。拒绝则关闭。批准一次只允许创建一个新文件。无差异完整构建在通过核验后直接关闭。
3. 受信客机在冻结版本上再次比对并暂存导出物。主机先核对回执、摘要和资源回收，重读授权输入、路径和交付目录身份，再以不可覆盖方式发布，检查同步与回读。原工作区没有被应用补丁或提交。回执缺失时不得盲目重试，保留独立批准材料，只读核对目标。
4. 需要应用时另行授权，在相同初态的新副本上先用 `git apply --check` 检查，应用后逐文件复核。提交需再次单独决定。

## 安装受信部署与离线自检

此版本的受信部署依赖系统 `/usr/bin/python3`、[固定的 arm64 客机](acceptance/r34-r41/guest.md)与 Linux bubblewrap。生产模型程序须由使用者选择并安装在受信目录内，不能从任务工作区发现或执行。以下自检使用离线决策程序，不会发送网络请求。普通 CLI 仍可在没有部署组件时使用原有能力。新入口不采用可复用的后台会话。

从干净的 mu-environment 工作树执行。先按[完整构建](r34-r41-goal.md#5-复验入口)准备本机 `b`。设置 `INPUTS` 和 `RUNTIME` 为[固定离线依赖](acceptance/r34-r41/guest.md)的两个绝对路径。Linux 客机中的 `/job` 只限启动器运行，严禁在开发机直接运行。

```sh
set -eu
rev=$(git rev-parse HEAD)
A=0735d53e7afc9754ead90e02f3c68e640028962c
python3 -B tests/guest/launch.py --revision "$rev" --inputs "$INPUTS" \
  --runtime-inputs "$RUNTIME" --job "$PWD/tests/restricted/linux.py" \
  --guest-root --baseline-source "$A" --timeout 1500
```

Linux 部署在一次性客机启动时用 `app/runtime/boot.py` 的 prepare 编译受信程序。监督进程以 `--listen` 管理 `/run/mu.sock`，只允许 UID 1000 的本地前端。客户程序为 `/tmp/build/mu`。受信目录包含 `client.py` 和 `model`。监督进程为每次连接分配独立盘和控制组，运行 UID 1001 的 relay 及 `mu-repository-worker`，后者通过一般 Submission 运行任务。关闭租约由监督进程确认，清理失败令该服务失效。部署程序由客机所有者安装，不需要用户逐次创建资源。`tests/restricted/linux.py` 自动安装离线模型并以前台终端复验 CLI 和工作台。

macOS 安装和自检使用新建的私有目录。每个任务启动新客机，仅在匿名化的文件名下交接一次获准输入。模型请求、确认和结果通过有序串口交互，进程内的租约不会离开客机。主机不挂入项目目录。确认客机没有额外网络或共享目录。任务开始前确保模板和部署程序不受项目控制。

```sh
d=$(mktemp -d)
d=$(cd "$d" && pwd -P)
mkdir -m 700 "$d/control" "$d/source"
git archive "$A" | tar -xf - -C "$d/source"
cp app/runtime/client.py tests/restricted/build.sh "$d/control/"
cp tests/restricted/model.py "$d/control/model"
chmod 700 "$d/control/model"
ln -s "$(command -v qemu-system-aarch64)" "$d/control/qemu-system-aarch64"
python3 -B tests/guest/launch.py --revision "$rev" --inputs "$INPUTS" \
  --runtime-inputs "$RUNTIME" --job "$PWD/app/runtime/boot.py" \
  --guest-root --stdio --image "$d/control/image"
python3 -B tests/restricted/exercise.py "$b/mu" "$d/control" run mixed
python3 -B tests/restricted/exercise.py "$b/mu" "$d/control" run repair
python3 -B tests/restricted/exercise.py "$b/mu" "$d/control" run full-repair
python3 -B tests/restricted/exercise.py "$b/mu" "$d/control" tui build --source "$d/source"
```

一次性工作台需要 UTF-8 区域设置，允许省略 `-- TASK` 后输入草稿。Enter 进入审阅，Esc 取消。编辑器关闭后才在同一前台终端请求逐项确认。该入口无自动登录、自动升级、后台任务或跨轮租约。CLI 和工作台自检均使用真正的终端和离线传输，不能计为付费试次。
