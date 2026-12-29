# 诊断集 D 的一次性 amd64 客机

D 的镜像面向 Linux x86_64。这里单独验证 arm64 宿主上的 QEMU TCG 启动、只读盘和客机内降权。项目程序只能在客机内运行。这个自检不接触任务仓库、参考解或保留题，也不计作任何自主试次。

## 固定输入

[alpine.lock](../../../tests/guest/amd64/alpine.lock) 记录十个文件的 SHA-256。把原文件放在同一个私有目录 `$inputs`，无需安装或在宿主解包。可从批准的本地缓存复制，也可在独立准备阶段从以下公开来源按文件名获取。

| 文件 | Alpine v3.22 上游目录 |
| --- | --- |
| `vmlinuz-virt`、`initramfs-virt` | [3.22.8 netboot](https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/netboot-3.22.8/) |
| `alpine-minirootfs-3.22.8-x86_64.tar.gz` | [3.22.8 releases](https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/) |
| 锁定的 7 个 APK | [main x86_64](https://dl-cdn.alpinelinux.org/alpine/v3.22/main/x86_64/) |

摘要绑定本轮取得的字节，未做独立发行签名核验。如果上游滚动更新，应使用同摘要的留存副本。启动器逐项核对，缺失或不匹配即停。它从内核对应的归档选取 virtio_blk 模块，复用 [Initramfs](../../../tests/guest/launch.py) 写入最小工具和受信脚本。全过程无需宿主特权或网络，运行后销毁临时目录。

## 复验

从工作树根目录运行，使用 Python 3.11+ 和 PATH 中的 `qemu-system-x86_64`。未提供脚本和磁盘时，仅生成一份合成 tar.gz 在同一轮自检中使用。

```sh
python3 -B tests/guest/amd64/boot.py --inputs "$inputs"
python3 -B tests/guest/amd64/check.py --inputs "$inputs"
```

2026-12-26 在 macOS arm64、Python 3.12.5、QEMU 10.0.0 TCG 上实测。单机串行，每台 384 MiB。默认 1 vCPU 的自检输出去除空行后如下。

```text
JOB 0c598448cbb776dc2f69ecdd29a259f5a3d29971fcc3b4bbd3091fb57c2f25ed MEMORY_MIB 384 CPUS 1
INITRD a5f9264624b7f14f013ff68de9fb1d7aadeb368b4c499906f9a10ef127ae60e5
ARCH=x86_64 KERNEL=6.12.115-0-virt NET=lo
DISK=/dev/vda RO=1 SECTORS=1
tar (GNU tar) 1.35
gzip 1.14
PAX_TAR_GZ=verified
uid=1000 gid=1000
CHROOT=verified
GUEST_EXIT=0
```

[check.py](../../../tests/guest/amd64/check.py) 六组检查通过。未对齐的盘和摘要错误的内核在启动前被拒绝。自检恢复 PAX 长路径及绝对符号链接，在 chroot 内以 UID/GID 1000 经该链接读到载荷，写入授权工作目录。另一轮挂载 512 字节外置只读盘，在客机内比对摘要，在宿主复核原文件未变，同时验证 `base64`、`sha256sum`、`timeout` 和 CPU 0、1 在线。双 vCPU 时 TCG 报告不支持 HT 和 cmp-legacy 特性。最后两轮分别让脚本在控制台输出成功字样后退出 17，以及让脚本等待超过 5 秒期限。两轮启动器均返回非零，后一轮无完成回执。

## 接入受信准备脚本

```sh
python3 -B tests/guest/amd64/boot.py --inputs "$inputs" \
  --disk "$payload" --job "$setup" --memory 8192 --cpus 2 --timeout 1800
```

此命令给出大型载荷的参数示例。内存单位为 MiB，期限为 QEMU 墙钟秒数。上述小型自检未验证 8192 MiB 的任务容量和正式判题结果。

- `--disk` 仅接收非空普通文件，不跟随末级符号链接。若 tar.gz 末尾不足整扇区，准备方在私有副本尾部补零至 512 字节的整数倍，保留原长及原摘要。调用方单独核验任务身份、归档路径、内容和摘要，运行时保持副本不变。QEMU 使用只读 raw 格式，禁用默认设备、网络、监视器和共享目录。客机复查 `/dev/vda` 只读标志和扇区数。
- [init](../../../tests/guest/amd64/init) 挂载 proc、sysfs、devtmpfs、devpts 和临时文件系统，确认只有 lo 后启用回环。显式指定的 `--job` 仅接受受信准备脚本，以客机 root 执行 `/bin/sh -e /job`。用户提供的磁盘不会自动解包或执行。脚本可在空的 `/mnt` 挂载 nosuid,nodev 的 tmpfs，使用 `tar -xzf /dev/vda -C /mnt` 恢复核验过的归档。处理绝对链接时只在对应根内解析。用 `chroot --userspec=1000:1000 --groups= /mnt ...` 降权后才能执行项目命令。脚本还须隔离项目进程、判题数据和设备，约束输出、清理并检查每一步的结果。
- 控制台实时透传。独立的受限串口传送脚本退出码。启动器要求 QEMU 正常退出且回执恰为 0，才返回成功。调用方检查进程退出码和单独的判题证据。超时会终止并回收 QEMU，启动或执行失败不会在宿主重试项目命令。

## 复核计时敏感的题目

Eicrud 原有测试在跨架构 TCG 上有不稳定超时。保留原始测试时限。现在可在另行核准的、支持 KVM 的 Linux x86_64 部署上，按相同输入启动全新的一次性判题客机。只由专用环境中的受信部署者启动。普通 CLI、项目和模型不得访问虚拟化设备。这个选项不为当前任务授予机器访问权限。

```sh
python3 -B tests/guest/amd64/check.py --inputs "$inputs" --kvm
python3 -B tests/guest/amd64/boot.py --inputs "$inputs" --disk "$disk" \
  --job "$job" --memory 8192 --cpus 2 --timeout 1800 --kvm
```

显式要求 KVM 只设置 `-accel kvm -cpu host`，没有第二种加速器。非 Linux x86_64 会在打包前停止。设备、能力或启动失败也必须终止。保留 ACCEL_REQUEST=kvm 和独立退出回执。默认 TCG 的命令在加盘与不加盘时均和 2ed1182 相同。Mac 原生执行 --kvm 返回 1，未启动，不能据此推断 KVM 可用。`python3 -B tests/guest/test_amd64.py` 的三项测试只核对参数和拒绝，不访问 KVM。

若实际更换执行平台，须在首个请求前登记新平台、固定工具链、policy.accelerator 和计划摘要，并在同一平台重新核对判题、各端权限、预算和完整客户端工作区。保留本次失败，不跨平台拼接合格记录。总检查要求每对判题、已核验提交和冻结策略的加速器一致。早期只支持 TCG 的日志按 tcg 解释。密封准备方读盘核对身份继续沿用 TCG，不对保留题运行判题或模型。
## 显式的一次性工作盘

只读镜像盘无法容纳用户工作区写入。已有判题启动脚本在 RAM 中展开镜像，继续增大 tmpfs 会消耗声明的 8192 MiB 内存。新增可选 `--work-inputs`，只对同时给出 `--disk` 和 `--job` 的专用启动生效。没有选项时保持原链路。该项为 R34 预检，尚未给正式试次放行。

另备目录 `$extra`，按 [work.lock](../../../tests/guest/amd64/work.lock) 取得同一 Alpine 3.22.8 的 [modloop-virt](https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/netboot-3.22.8/modloop-virt) 及锁中七个 [Alpine v3.22 main x86_64](https://dl-cdn.alpinelinux.org/alpine/v3.22/main/x86_64/) 包，按原文件名保存。沿用上面的 `$inputs`。不在宿主安装或运行这些工具。启动器复核全部新增文件的 SHA-256。下载校验范围同前，未另验发行签名。

~~~sh
python3 -B -m unittest discover -s tests/guest
python3 -B tests/guest/amd64/check.py --inputs "$inputs" --work-inputs "$extra"
~~~

- [启动器](../../../tests/guest/amd64/boot.py)只会以排他创建的临时文件作为 vdb。vda 为既有只读输入，vdc 为只读模块盘。固定内核的原始 initramfs 只有所需的块设备及 squashfs 驱动，ext4 相关模块由同版本 vdc 提供。实测未加载 crc32c_generic 时内核仍注册 ext4，挂载却失败，无法把注册作为可用证据。
- [准备脚本](../../../tests/guest/amd64/work.sh)只在客机内格式化新盘。初测 20 GiB 的盘仅有 20,447,800 KiB 可用。改用 21 GiB 原始盘并在首次挂载后按实际元数据开销预留多余块。再挂载，普通用户可用 5,242,880 个 4096 字节块，恰为 20,480 MiB。空工作目录为 `/work/project`，UID/GID 1000。目录写入及日后的项目文件会占用这份额度。宿主创建的是稀疏盘，检查当时可用空间大于等于整盘大小，不表示宿主物理空间已锁定。
- [合成检查](../../../tests/guest/amd64/work-smoke.sh)在 2 vCPU 与 8192 MiB 的无网卡 TCG 客机中复核 UID、非特权容量、大小写、硬链接、符号链接、权限、重命名、卸载与只读重挂后的字节。首轮读取和链接检查一致，最后的 Shell `test ! -w` 因原文件的所有者写位仍存在而失败，回收成功，客机退出 1。改为验证实际挂载为 ro、同一身份追加写失败且复读字节未变。没有放宽写入约束。
- 扩展的 check.py 保留原 6 组，另验缺少先决条件、模块摘要不符、作业退出 17 后卸载回收、作业中途超时、全新启动与正常复读。11 组均通过。正常和失败作业单独检查作业码、卸载和独立退出回执。超时测试要求确认进入作业且无回收或完成回执，只确认宿主销毁临时目录。首次失败和复验见[原始计数及摘要](evidence/workspace.json)。这只证明合成工作盘。原题判题仍使用原入口。正式执行还需核对项目初态与工作盘映射、可信驱动和项目进程的分离、实际主机容量及判题稳定性。

## 托管 runner 上的 KVM 权限

两次 0400 判题盘启动均在 HTTPX 空操作开始前中断，早于客机内网络检查。不能从这个错误推断题目或客户端失败。两次 KVM 自检通过，第二次自检盘也设为 0400。将已知的启动头部和标准错误按当时版本还原，分别复现 [0cf8109](https://github.com/husleng24/mu-harness/actions/runs/52031920263) 和 [a9d2703](https://github.com/husleng24/mu-harness/actions/runs/52032582021) 的完整失败摘要。两次都在打开 KVM 设备时被拒绝。原日志没有记录引发权限变化的具体系统事件。

```sh
python3 -IB - <<'PY'
from pathlib import Path
import hashlib, json
pin = json.loads(Path("docs/acceptance/r34-r41/manifest.json").read_text())["diagnostic_calibration"]["tasks"]["grade_D1"]["jobs"]["nop"]
start = (f"JOB {pin['job_sha256']} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\nINITRD {pin['initrd_sha256']}\n"
         "Could not access KVM kernel module: Permission denied\n"
         "qemu-system-x86_64: -accel kvm: failed to initialize kvm: Permission denied\n")
for reason in ("Guest failed or stopped without a receipt", "QEMU exit 1"):
    print(hashlib.sha256((start + reason + "\n").encode()).hexdigest())
PY
```

一次性 runner 上的单次 ACL 不能证明每次冷启动均有访问权。切换到 kvm 组的预检要求密码，停止该次准备。b8c4c9f 在 GitHub 托管 Linux 虚拟机内给 kvm 设备应用 udev 规则，所有者 runner，组 kvm，权限 0660。安装依赖和设备准备与判题分开。启动器拒绝 root 身份，逐次检查设备可读写，客机无宿主设备映射。自检、受测程序和回执均需分别成功。

## HTTPX 全仓工作盘及进程回收

2026-12-27 在[公开分支 2fecacd 的工作盘作业](https://github.com/husleng24/mu-harness/actions/runs/52055068890/job/160954857996)独立运行。该批的客户端作业因依赖地址错误失败。这里仅采纳已完成的工作盘控制。[专用入口](../../../benchmarks/goal/runner_workspace.py)只读 D1 的公开镜像和固定的 Alpine 组件，无模型端点、参考解或任务判据。复现需使用与此次对应的独立公开检出，在一次性 Ubuntu x86_64 runner 上执行，普通用户须有 KVM 设备权限。

```sh
set -eu
umask 077
private=$(mktemp -d "$RUNNER_TEMP/control.XXXXXXXX")
mkdir results
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/goal/runner_workspace.py "$private" results/workspace.json
rmdir "$private"
```

[回执](evidence/d1-kvm-workspace.json)来自归档 17954465330，ZIP SHA-256 为 `ac891b761265d9a6e6452688b36548be32d643fc6e25777d17486d014772b277`，单文件 SHA-256 为 `def47c5d09fe12f73506a800a1f9233a58239d472266e1a4349268b8c05ceaa7`。独立从 [D1 判题回执](evidence/a-d1-kvm-2.json)复核只读盘、起点、树和固定探针的程序摘要。受信准备、回收及独立退出通道位于同一个无网客机。仅给固定项目程序 UID/GID 1000，要求可写副本初始干净。实测可用 21474836480 字节，故意遗留一个 sleep，核对其 UID，终止资源组，读回 populated 0，卸载、只读重挂，实际写入被拒绝，重验干净起点，删除资源组并卸载工作盘，退出 0。该固定程序的峰值为 2 个进程和 6406144 字节，CPU 用量 41429 微秒。

控制程序使用 64 进程、512 MiB 和 2 CPU 上限。这只测清退与冻结流程，未验证正式编译预算、一般项目进程及客户端同机隔离。它没有改动 D1 初始仓库，没有交付或评分。
