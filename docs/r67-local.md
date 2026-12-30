# R69–R71 本地客机

macOS 负责审批、模型、计量和归档。QEMU 以普通用户运行，使用 TCG、2 个虚拟 CPU 和 8192 MiB 内存。Linux x86_64 客机无网卡、共享目录、磁盘和宿主凭据。客户程序与独立验收各自启动一次。前者收到任务输入，后者在客户端关机并核实回执后才得到验收包和修改记录。两次都要求退出状态、cgroup 回收、串口闭合和部署目录删除可证。启动失败时停止，禁止在宿主执行任务。

## 重建临时工具

本轮[附加授权](acceptance/r67-r71/local-consent.json)限定临时目录与 4 GiB 上限，主[授权](acceptance/r67-r71/consent.json)中的模型费用和材料范围不变。以下在仓库根目录的独立 shell 中执行。仅用于全新准备。已有目录先只读核验，勿覆盖。使用 Homebrew 发布的 [arm64_golden_gate QEMU](https://formulae.brew.sh/api/formula/qemu.json) 和机器上已有的 18 个只读库，保留四份 x86 固件。公共 GHCR 匿名下载头不使用账户。库内容或工具摘要变化都会阻止本轮使用。

```sh
set -eu
unset MU_DEEPSEEK_API_KEY
umask 077
Q="$HOME/.mu-r67-private/qemu"
mkdir -m 700 "$Q" "$Q/tool" "$Q/linux" "$Q/tool/lib"
(
  cd "$Q/tool"
  pin=f021f1c5ffab0b7c6807167bfea9a8a40f1fc9ade54e41abb0f911d88af4432c
  curl -qfsSL --proto '=https' --max-filesize 220000000 --max-time 300 \
    -H 'Authorization: Bearer QQ==' "https://ghcr.io/v2/homebrew/core/qemu/blobs/sha256:$pin" -o qemu.tar.gz
  echo "$pin  qemu.tar.gz" | shasum -a 256 -c -
  path=qemu/11.2.0
  bin="$path/bin/qemu-system-x86_64"
  fw="$path/share/qemu"
  tar xzf qemu.tar.gz "$bin" "$fw/bios-256k.bin" "$fw/kvmvapic.bin" \
    "$fw/linuxboot_dma.bin" "$fw/vgabios-stdvga.bin"
  rm qemu.tar.gz
  otool -L "$bin" | awk '/@@HOMEBREW_PREFIX@@/ {print $1}' | sed 's|@@HOMEBREW_PREFIX@@|/opt/homebrew|g' |
    while read -r file
    do
      test -f "$file"
      ln -s "$file" lib/
    done
)
python3 -IBS benchmarks/r67_r71/local_inputs.py --prepare "$Q/linux"
```

无 `--prepare` 时仅核对缓存。Linux 安装器从同一 Debian 索引对应的归档中提取为字节，只有客机执行。每份 initrd 和内核合计限定在 1535 MiB 内，同时只允许一个 `run` 目录。每个包重新启动客机，批内仅复用已校验的系统前缀。运行和判断日志留在受限内存中，临时镜像随执行退出删除。残存 `run` 或未确认的批次会阻止新执行。先核对在途进程和待确认回执，不可手动删除占位后重试。全轮结束核对没有在途和待核实效果，再移除本轮专用的 `$Q/tool` 和 `$Q/linux`，不得删除上一级的题集、回执或账本。
