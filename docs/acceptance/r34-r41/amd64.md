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
