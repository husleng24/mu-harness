# R36、R37 仓库接口复验

[机器记录](evidence/repository-components.json)列出全部用例名、输入与日志摘要、软件包和未通过的开发轮次。以下结果仅核实仓库接口，未写入正式结果表。

| 实测入口 | 结果 | 覆盖范围 |
|---|---:|---|
| Linux arm64，Release，Store 关 | 66/66 | 既有 40 项、18 项混合变更、8 项完整构建配置 |
| Linux arm64，Release，Store 开 | 72/72 | 同上，另含 6 项记录与故障控制 |
| Darwin arm64，Debug，ASan 和 UBSan | 5/5 | environment、repository_guard、mukernel、task、submission |

## 证据能回答什么

- R37 的 [C 驱动](../../../tests/coding/test_repository.c)通过 Submission 发起一次离线任务。策略先读取未提交的用户行，再按观察结果申请命令，确认输出后才完成。审阅逐对检查原名和新名，独立检查要求完整字节、无 stderr、退出成功。[外部判据](../../../tests/coding/repository.py)另持整份预期补丁，在带原索引和用户行的全新副本上先运行 `git apply --check`，再实际应用。逐路径比对两个编辑、两个新增、两个删除、两个改名以及未修改文件。其中有空文件、无尾换行、同内容改名和改名后编辑。未授权文件保持原样，索引未变。`mixed-unknown` 注入丢失回执后，在新进程只读核对批准字节与目标，确认文件身份和修改时间未变。拒绝、取消、漂移、已有目标、路径冲突、链接、未授权操作和超限用例单列。
- R36 的 `build-*` 检查 66 项输入，其中 64 项为空文件、一项恰为 1 MiB 且含 NUL 和非法 UTF-8，一项为可编辑文本。核对全量配置的 180000 毫秒准入与 180001 毫秒拒绝、总量和单文件越界、源漂移、缺失依赖，以及 NUL 后单字节变化。`build-clean` 无差异，仍在冻结副本运行私有检查，通过后没有可发布补丁。`build-edit` 只导出文本差异。Darwin 准入测试另检查 1024 与 1025 个路径、16 MiB 与多一个字节的边界，不为真实构建的资源使用量作证。
- 两个客机都运行了原 42 项自构建。旧头输入 328205 字节，5 次决策、4 次动作批准、770 字节补丁。已修复输入 328232 字节，2 次决策、1 次动作批准、零补丁。这组控制与基线 A 的 562 文件完整构建分开计量。
- 这些测试未启动正式 CLI、TUI 和线上模型，未执行完整 A 产品构建、全量 CTest、Linux glibc 复验或 macOS 宿主与客机间的交接。两份 Linux 日志中的关机秒数包括启动与构建，不能当成单任务耗时。Darwin 结果来自并行开发时的本地工作树，只覆盖表中具名目标。

## 版本和输入

路径变更实现为 `b21f60f`，完整构建清单实现为 `a7e8840`，运行时配置为 `7986124`。为隔离同一工作树中尚未完成的 CLI 改动，开发镜像采用第一版路径表，更新 coding、environment 和对应测试。之后读取实际 initramfs 的 345 个输入，逐一比对 `7986124` 的 Git 对象，全部字节相等。Store 关闭的最终轮次使用同一份已取出的输入重新打包。

下面命令只在本地读取 Git，复算输入摘要。对每个路径按字典序拼接文件 SHA-256、两个 ASCII 空格、相对名和换行，再求 SHA-256。

~~~sh
python3 -IB - <<'PY'
from hashlib import sha256
import io, json, subprocess, tarfile
from pathlib import Path

meta = json.loads(Path('docs/acceptance/r34-r41/evidence/repository-components.json').read_bytes())
roots = 'AGENTS.md CMakeLists.txt adapters app benchmarks cmake environment examples host include mukernel tests third_party'.split()
raw = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', meta['paths_from'], '--', *roots])
names = [p for p in raw.decode().splitlines() if not p.startswith('benchmarks/') or p.endswith(('.c', '.h', '.sh'))]
data = subprocess.check_output(['git', 'archive', meta['commit'], '--', *names])
with tarfile.open(fileobj=io.BytesIO(data)) as archive:
    rows = {p.name: sha256(archive.extractfile(p).read()).hexdigest() for p in archive if p.isfile()}
digest = sha256(''.join(f'{rows[p]}  {p}\n' for p in sorted(rows)).encode()).hexdigest()
assert len(rows) == meta['input_files'] and digest == meta['input_sha256']
print(len(rows), digest)
PY
~~~

## 复验入口

本次使用 QEMU 10.0.0、HVF、Alpine 3.22.8、Linux 6.12.115-0-virt、4 核和 2048 MiB 内存，禁用网卡、主机目录挂载和凭据转入。客机从本地输入构成的 initramfs 启动，切换到 tmpfs 根，启用 cgroup v2。Store 组使用独立头文件目录和客机自带动态库，具体版本及摘要见机器记录。两组各自从新客机启动。原始构建与测试命令仅限上述专用 Linux 客机内，不能直接在开发机执行。以下两组共用的命令用 `STORE` 选择，分别置为 `off` 与 `on`。

~~~sh
set -eu
cd /src
set --
if [ "$STORE" = on ]; then
  set -- -DMU_BUILD_STORE=ON -DSQLite3_INCLUDE_DIR=/headers \
    -DSQLite3_LIBRARY=/usr/lib/libsqlite3.so.0 -DZLIB_INCLUDE_DIR=/headers \
    -DZLIB_LIBRARY=/usr/lib/libz.so.1
fi
cmake -S . -B /tmp/build -DMU_BUILD_TOOLS=ON -DCMAKE_BUILD_TYPE=Release "$@"
cmake --build /tmp/build -j4 --target test_repository
set --
if [ "$STORE" = on ]; then set -- --store; fi
python3 -IB tests/coding/repository.py --disposable-vm /tmp/build/test_repository "$@"
~~~

仓库另有[固定 Debian 客机](guest.md)入口。按该文档准备离线目录，串行运行下列命令可在该工具链上交叉检查。与本记录的 Alpine 客机分开报告。

~~~sh
set -eu
for suite in repository repository-store; do
  python3 -B tests/guest/launch.py --inputs "$INPUTS" --runtime-inputs "$RUNTIME" \
    --revision 7986124201cc752c75d2509ede8594a18d129803 --suite "$suite"
done
~~~

Darwin 在仓库根执行下列命令。

~~~sh
set -eu
build=$(mktemp -d)
cmake -S . -B "$build" -DMU_BUILD_TOOLS=ON -DMU_ENABLE_SANITIZERS=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build "$build" -j3 --target test_submission test_task test_repository_guard test_environment test_mukernel
ASAN_OPTIONS=halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir "$build" -j2 --no-tests=error --output-on-failure \
  -R '^(submission|task|environment|repository_guard|mukernel)$'
~~~

## 失败和修正

新增路径配置与完整构建配置时，各自先观察到缺少接口的编译失败。补上路径声明后，旧实现仍接受无效变更并进入目录准入，回归断言失败。首次 Linux 编译因测试局部变量遮蔽同名全局而失败，已更名。开发时仅运行混合子集的两次尝试都在准入阶段停止。第二次补充诊断确认运行时不可用，子集跳过了将临时盘从故障控制用的 33 MiB 调回 32 MiB 的步骤。恢复完整顺序后原阈值生效，未改变既有故障用例。调试轮次和按相同输入重跑的成功结果不累计。
