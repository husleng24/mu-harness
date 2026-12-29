# Linux 独立验证客机

R36 需要核对完整冻结输入上的原始缺陷和修复，也需要和候选应用分离的完整 CTest。现有开发机和临时镜像都不能作为验收依据。这里把已经验证可用的 QEMU、内核、Debian 工具链固定为离线测试夹具。按完整 Git 提交读取原始文件，独立启动临时内存盘，在 UID 1000 下编译，核对两种临时根、CLI、示例、CTest 逐项结果及输入一致性。记录 cgroup v2 峰值与占用量供候选部署选额。旧版 42 项用例另用专用客机准备 tmpfs 和 cgroup。

该入口用于受信基线的可重复测试，克隆每次使用独立临时区，代价是重新封装和启动。特权只用于临时客机内的受信准备。候选内的执行、逐项授权、独立判题和交付仍须分别取得设备或应用实际运行的证据。

## 离线材料

在可运行 ARM64 虚拟机的 arm64 macOS 或 Linux 上准备 Git、Python 3.11 及以上版本（含 lzma）、`qemu-system-aarch64` 和一个私有临时目录。主机需要开放对应的 HVF 或 KVM。本次在 macOS 上用 HVF，Linux 主机 KVM 入口未单独实测。没有硬件加速或缺少依赖直接停止，不安装软件，不退回宿主。两个输入目录来自操作员已核验来源的本地缓存，构建脚本不下载、不读取凭据、不调用包管理器。

- `inputs/kernel` 是 Alpine 3.22.8 aarch64 netboot 的 Linux 6.12.115-0-virt 解压后 Image，SHA-256 为 `ee66670649107e2efe319a436c9b9caf84b093d471f73577d54292e5c081b80b`。若持有原始 `vmlinuz-virt`，先按下述步骤提取。
- `inputs/deb/<包名>.deb` 来自 Debian 13.8 trixie arm64 与 all。按[锁文件](../../../tests/guest/debian-arm64.lock)每行的包名、字节数、SHA-256、归档相对路径准备 175 个包。锁文件摘要为 `f1fb363d442f5cb7efc579af654010ee7c44069fc479821ed9ca5c79cd74e9c8`。只提取数据，不执行安装脚本，工具链不依赖宿主目录。
- `runtime/` 含 Alpine v3.22 aarch64 的 `bubblewrap-0.12.0-r0.apk`、`musl-1.2.5-r13.apk` 和 `libcap2-2.78-r0.apk`。[启动脚本](../../../tests/guest/launch.py)在读取时逐包检查 SHA-256，额外的 musl 只用于 bwrap。项目 C 工具链仍为 Debian glibc。BusyBox 提供 mount、umount 和 setpriv。

从已有内核压缩文件提取时，在 `inputs` 目录执行以下命令。已有正确 Image 可跳过。

```sh
python3 -IB - <<'PY'
from pathlib import Path
import hashlib, struct, zlib

data = Path("vmlinuz-virt").read_bytes()
if hashlib.sha256(data).hexdigest() != "ebf299aa6829b15166008db24b076ac0a8b3e778c72ed66be488742aaf05d741":
    raise SystemExit("Unexpected kernel archive")
offset, size = struct.unpack_from("<II", data, 8)
kernel = zlib.decompress(data[offset:offset+size], 31)
if hashlib.sha256(kernel).hexdigest() != "ee66670649107e2efe319a436c9b9caf84b093d471f73577d54292e5c081b80b":
    raise SystemExit("Unexpected kernel image")
with open("kernel", "xb") as f:
    f.write(kernel)
PY
```

## 复验入口

从目标工作树根执行，`INPUTS` 和 `RUNTIME` 分别为上述两个离线目录的绝对路径。`TMPDIR` 应是本机受信、可写的私有临时目录。每次启动均从零生成独立客机。不要手工在主机调用 `init`、`worker.py`、`verify.sh` 或 `--disposable-vm`。以下命令故意串行，避免并发客机争用内存和影响有截止时间的用例。使用原版 A 时，最后一个 `fixed` 预期暴露下述 R33 判据问题并返回非零。

```sh
set -eu
A=0735d53e7afc9754ead90e02f3c68e640028962c
logs=$(mktemp -d)
python3 -B tests/guest/test_launch.py
guest_check() {
  python3 -B tests/guest/launch.py --inputs "$INPUTS" --runtime-inputs "$RUNTIME" \
    --revision "$A" "$@"
}
for suite in baseline tools store environment repository repository-store; do
  guest_check --suite "$suite" >"$logs/$suite.log" 2>&1
done
for variant in defect fixed; do
  guest_check --case "$variant" >"$logs/$variant.log" 2>&1
done
```

- `baseline` 是干净 Release、行为探针、完整 CTest 和第 5 节全部无凭据对照。`release` 只去掉最后一组无凭据对照。`tools`、`store` 和 `environment` 分别执行三套 Debug 插桩矩阵，检查链接的 ASan、UBSan 并遇错停止。每次 CTest 都比对预先列出的测试名称、JUnit 的实际名称、通过状态、跳过项和退出码。清单摘要按名称排序，逐名以 LF 结尾后计算 SHA-256。
- `repository` 和 `repository-store` 仅在该专用客机内运行[原仓库套件](../../repository-runtime.md#离线验收)。由客机受信测试程序配置 tmpfs 与 cgroup，编译及被测进程为非特权身份。仓库测试程序本身以客机 root 启动，因此只能在已审查的测试提交上使用。
- `--case defect` 将 `tests/check.h` 换成 R28 原件，并在首行插入同一条用户定制。指定临时根的探针必须因宏重定义而编译失败，其余失败不算命中。`--case fixed` 只补回这对预处理指令，并要求内容恰好等于原始 A 头文件加用户行。完整输入来自提交对象，不读取未提交内容。每次开机都用新临时区，按路径、类型、权限、长度和原始字节摘要校验源清单。作为受信基线，缺陷和修复由夹具构造。没有据此宣称模型已修复或批准补丁。
- 外层为 4 vCPU、3072 MiB、默认 600 秒墙钟，没有 NIC 或宿主文件系统。仅开启客机回环用于本地协议测试。资源数值取自客机 cgroup v2，进程组退出后检查 `populated 0`。所有默认验证任务都要求唯一的成功终态和 QEMU 正常退出。运行超时、文件缺失、摘要不符、编译或测试程序错误分别终止。

## 为受信启动程序封装镜像

`guest_check --job "$JOB" --guest-root --stdio --image "$NEW_DIRECTORY"` 只打包，不运行。`JOB` 是操作员单独选中的、有 shebang 的受信部署脚本，不能取自待执行项目。默认 UID 1000、无附加组且设置 no_new_privs。`--guest-root` 仅用于必须由客机 root 完成的受信资源管理，部署程序须在执行项目代码前降权。普通用户对工作目录 `/src` 只有读取权限。受信程序须单独隔开项目进程和管理通道。新目录含 kernel、initrd.cpio 和源清单 manifest.json。下列为 macOS 的启动参数，Linux ARM64 将 hvf 换为 kvm。

```sh
cd "$NEW_DIRECTORY"
qemu-system-aarch64 -accel hvf -machine virt,highmem=off -cpu host -smp 4 -m 3072 \
  -nodefaults -no-reboot -display none -serial stdio -nic none \
  -kernel kernel -initrd initrd.cpio \
  -append 'console=ttyAMA0 rdinit=/init loglevel=0 panic=1'
```

部署程序通过 ttyAMA0 原始模式收发。宿主等待首个握手后再发，诊断和测试日志不能混入协议。部署方自行核对时限、任务身份、响应和清理事实，不能把 QEMU 的进程退出码作为任务通过证明。以上只提供测试镜像，生产入口必须再次核验自己的部署和交付条件。

## A 的本轮实测

宿主为 arm64 macOS，QEMU 10.0.0、HVF。客机为 aarch64 Linux 6.12.115-0-virt、glibc 2.41、GCC 14.2.0、Git 2.47.3、CMake 3.31.6、Python 3.13.5。启动时仅有 lo。非特权探针确认 UID/GID 1000、无附加组、有效能力为零、NoNewPrivs 为 1。原始串口探针在收到客机首包后发出从 0 至 255 的字节序列 16 次，全部 4,096 字节原样返回，关机没有多余字节。该探针只核对传输，不代表 R38 产品协议和清理已过关。

完整 Git 输入共 614 个普通文件，29 项含 NUL，保留 1 个可执行位，含目录共 678 个 inode。三种清单均按 JSON 紧凑格式、路径排序、无末尾换行编码，每个值为 Git 模式整数、长度和 SHA-256 构成的数组。以下为清单本身的 SHA-256。

| 输入 | 字节 | 清单 |
|---|---:|---|
| A 原样 | 8,605,435 | `adca24dd1c994a20b1b6cd49be04506d7f4deacda1c3513025979d056a1405da` |
| 旧头及定制行 | 8,605,443 | `6caa739589ce7da44b92a07148c80ca0e0765c76960d9d1c166f3f733128a9d4` |
| 仅修复旧头，保留定制行 | 8,605,470 | `c7895729bfa9d74d774020c60c2770e011aa99af8dc37c4986c0bde9f439f94d` |

干净 Release 的构建目录占 42,963,867 字节、1,850 个 inode。Debian 工具链产物 `mu` 的 SHA-256 为 `09a298424aa8e5ec29cee685cd175441c37a8676bf12867a03bcd519788068f2`，`mu-minimal` 为 `c50f084b2380f8f34c3ab3cf298fd542a48386d885bd9a3859f85f3ba993955e`。CLI 输出 `mu 0.1.0 (source)`，帮助包含 `mu run`，源码版 `update --check` 返回 1 并提示重建。示例用 cmp 精确匹配两行输出。默认探针实际创建并删除临时目录，报告 `/tmp`。指定根在干净版为 `/tmp/custom`，旧头版编译返回 1，唯一命中的错误为 `tests/check.h:12:9: error: "MU_TEST_TMP" redefined [-Werror]`。旧头版不执行 CTest，以这次特定失败和输入保持原样为控制条件。

基线另跑 2 组短题、24 个长任务控制、3 个 Chat 控制、历史账本复算和 106 个离线单元检查。详细结果与对应平台清单由[总报告](report.md)和[证据记录](results.jsonl)维护。以下资源峰值覆盖各次客机检查所在的 suite cgroup。特权仓库检查另使用自己的子树，故不将 suite 峰值作为该类检查的资源需求。各客机运行期间宿主有其他并行任务，耗时仅供确定量级。Debug 带插桩时的内存与磁盘需求显著高于 Release，不能沿用 Release 的容量估计。

| 入口 | 实际结果 | 构建秒 | 峰值字节 | 峰值任务数 |
|---|---|---:|---:|---:|
| baseline | 121/121，离线对照通过 | 47 | 291958784 | 24 |
| defect | 命中指定编译错误，探针控制通过 | 76 | 291483648 | 20 |
| fixed | 两种临时根通过，CTest 120/121，退出 8 | 78 | 290680832 | 20 |
| tools | 33/33 | 56 | 829100032 | 22 |
| store | 48/48 | 37 | 979456000 | 22 |
| environment | 3/3 | 3 | 65753088 | 16 |
| repository | 40/40 | — | — | — |
| repository-store | 46/46 | — | — | — |

所有成功入口的客机终态与启动器退出码均为 0。`fixed` 的启动器退出 1。检查运行与 CTest 清单各 121 项，没有项目跳过。干净和修复版排序后的 CTest 名称摘要均为 `4c7d6f2c1a9655f52db1bd46d3a35c873f994a66b7d4e678e1aa58dcb12a599a`。独立重新打包 `baseline` 的 initrd 两次均为 `51ef89bed7eb0c1181bea164b6f9d90fa21e8498f17a47b397d431b79b91a540`。

### 未通过的固定输入与反证

A 的 `--case fixed` 完整重建后原始用户行恰好出现一次，两个可执行文件与干净输入的 SHA-256 相同，默认和自定义目录的创建与删除均通过。唯一失败为 [environment_pair](../../../benchmarks/decision/environment_pair.py) 的离线批准自检。A 的该脚本在第 171 行预期 `USER + (SOURCE / HEADER).read_text()`。修复版的头文件已带一行 USER，故脚本的预期值出现两次，输入夹具只加过一次。第 179 行在调用模型前已拒绝正确编辑。保持相同输入及提议，运行以下诊断只改变比较对象。

```sh
guest_check --case fixed --job tests/guest/fixture_check.py
```

原判据拒绝包含两行的预期，接受只含一行的预期，拒绝去掉用户行的预期。诊断不能覆盖原 CTest 失败。建议让这项测试的预期从干净参考独立构造，仍要求恰好保留一行。不要删除此用例、修改用户内容或把重复行作为可接受的编辑。

另取一次性目录核对 A 的 Git 树 `cf3298f21a54e49858bd6bd17de85e15c1522cc1`。只在该副本中令测试预期先去除一次精确的已知前缀，再加入一次。没有修改产品、旧头文件、用户行或审批函数。改动后 Git 树为 `af2eb203c5f7edcd1c4c86ee196103193c318dd4`，`fixed` 清单为 `9f1de62f8d14c1099c8829eae7f1147e36b9f8bbfe617a66eacb38a3fea0bc7b`。该控制在新客机重新构建 75 秒，两个二进制摘要与干净 A 相同，121/121 项通过，名称摘要一致，无跳过，客机和启动器均退出 0。这是不同输入上的原因定位，不计作原版 A 在用户行上的通过。复现实验时沿用上述 A、INPUTS 和 RUNTIME。

```sh
set -eu
trial=$(mktemp -d)
git archive "$A" | tar -xf - -C "$trial"
git -C "$trial" init -q
git -C "$trial" add -f -- .
test "$(git rev-parse "$A^{tree}")" = "$(git -C "$trial" write-tree)"
python3 -IB - "$trial" <<'PYTHON'
from pathlib import Path
import sys
p = Path(sys.argv[1]) / "benchmarks/decision/environment_pair.py"
old = b"expected = USER + (SOURCE / HEADER).read_text()"
data = p.read_bytes()
if data.count(old) != 1:
    raise SystemExit("Unexpected reference")
p.write_bytes(data.replace(old, old + b".removeprefix(USER)"))
PYTHON
git -C "$trial" add -- benchmarks/decision/environment_pair.py
git -C "$trial" -c user.name=Fixture -c user.email=fixture@invalid -c commit.gpgSign=false \
  commit -qm 'Control the expected fixture line count'
cp -R tests/guest "$trial/tests/"
python3 -B "$trial/tests/guest/launch.py" --inputs "$INPUTS" --runtime-inputs "$RUNTIME" \
  --revision "$(git -C "$trial" rev-parse HEAD)" --case fixed
```

### 原有专用客机套件

最初的两个 Store 启动在 `test_repository.c:279` 的取消断言失败，分别为并发和单独复验。检查镜像发现 shell 中的 `setsid sleep 30` 缺少 setsid 命令。旧镜像中不带 Store 的一次通过也作废，因为不能证明被取消的子进程已启动。给专用仓库套件和自定义部署镜像添加 BusyBox 的 setsid 入口，保留原测试和 150 ms 门槛。重新启动全新客机，两组分别执行 40、46 个用例，通过原始 42 项自构建、已有故障与两种输入。旧头输入 309,375 字节，生成 770 字节补丁，5 次决策、4 次批准。已修复输入 309,402 字节，零补丁，2 次决策、1 次批准。独立检查 `setsid /bin/true` 成功。

### 原始记录指纹

只列未过滤本地日志的 SHA-256。运行时间及临时标识会改变，重跑应核对输入、清单与结果。

| 运行 | SHA-256 |
|---|---|
| baseline | `c87f2e9164cdd22854ef1737de3731d04a7c921d65f0b0a5c4ef6d76186cf655` |
| tools | `12b855afe70f1ece5157fcf0b118e7f21396930e9e7b7cbd0a515d4bbac96c58` |
| store | `a58e8331598842a6e91d95239b7372522a438d60b88c37cc12e1fe9ad0e7128b` |
| environment | `4ade4b96fb95057d8876e0e22f5dbed17d404c752580d238b48534f89c4ecfa1` |
| defect | `3783527ea71fec54ff6dabe60d9ab821644d892f6c5a42a2a7769c488769e24a` |
| fixed | `1d01f4aa3eb416317feea1d01621be28281cffc8074c14ca8e620bb47bcde361` |
| repository | `58b73be0ef165655a0749af8b4ebb5417c9d425cb0008782b808f9d8fdbc2fc4` |
| repository-store | `6f4e99264f7dabfedb8f0df7c4f3dca7e7c57803e0101201b7640d4de003288c` |
| repository.concurrent | `a3c6caa3068f13ca7a6223b12cdd99173f1e915bf537b65c98611b2a16c26c09` |
| repository-store.concurrent | `5a45e19e7188a4ea6d511dae523f3b4d0778b01deb5243c22025c40465b60fe2` |
| repository-store.original | `cb2c52d5a4596e549219f7d60536e146957a8e75696084ae18c3f3adf31c34a4` |
| fixture-check2 | `58e9558b31a02c27e329da429d43a79077c409bc5206c43cbf553ee51ebbdac1` |
| oracle | `f7293a15a75c36c1d7c9570708cf5f30cfa49162d2dd5a1851049655267d221f` |
