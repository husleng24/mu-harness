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

## 预筛与登记

只读状态不发外部请求。启动类操作明确指定 `--local`。省略参数不会在本机失败后转向远端。下面的启动操作各自独立，成功的作业和已经交付的审批均不可重复。

```sh
python3 -IBS benchmarks/r67_r71/desktop.py --local status
python3 -IBS benchmarks/r67_r71/desktop.py --local demo
python3 -IBS benchmarks/r67_r71/desktop.py --local batch --limit 1
```

先核对合成控制、机型、预检回执和每层不足的数量。对仍有缺额的层按冻结队列分批继续，直到满足 36 题。已收到整批回执但未归档时仅执行 `--local reconcile`。没有收到完整结果就停下核对。严禁将不明结果记为负例。登记前单独执行 `--local build-control`。在已测部署和合成构建匹配时，依次执行 `--local seal`、`--local register`、`--local freeze`、`--local create-ledger`，再按[单步顺序](r67-r71-service.md#r69-单步操作)逐条核对，均在操作名之前加 `--local`。每次正式执行需另有已核销的同一时窗与端点的合成身份验证。收到客户机最终字节后独立确认原始投票和净差，再向判题机开放该题的验收包。原始包、差异和逐项决定始终留在本机私有目录。

## 复用经核对的构建产物

一次完整的本地合成修复和独立判分需 321.62 秒，其中每次启动 μ 都会执行相同的 Release 构建。为消除重复编译，`build-control` 先在无任务客机中编译，只允许第二串口返回两个定长标识的 x86_64 ELF。桌面复核编译前后的来源清单、返回字节、正常退出和清理，对照既有干净构建的生产版及传输版摘要，再将字节写到临时 `$Q/products`，限制两个版本。Mac 上文件无执行权限。任务客机中的 `--installed` 加载路径独立入清单，仍需逐次核对实际启动、配置、文件和通道。正式派发前发现缺失、来源变化或替换立即停止。只有显式准备操作能创建缓存。缓存不包含工作区、Store、审批、模型材料或判题信息。与临时工具一起清除。

## 按冻结位置选择输入

`desktop.py --local` 由当前回执顺序确定下一位置。D 仅有 B。V 交替 B、C。T 轮换 F、Pi、Codex。只有当前题校准完成且对应版本已冻结才可申请正式派发。R71 三项控制之前可以核对该端的合成协议，不能借此打开试题。Pi 和 μ 使用 Chat，Codex 使用 Responses。身份核对与正式操作仍适用[同一时窗、账本和审批](r67-r71-service.md)。

μ 构建与装配按登记的完整 Git 提交读取原始对象。执行器只允许产品文件随版本变化，支持文件和判题共用文件需同时符合受信版本及其磁盘实物。基线控制的 commit 标识当时同时包含 B 的执行器提交。C 另用产品提交，保留相同的执行器代码。两份来源清单分别与缓存的生产 μ 和传输版程序核对，打开题目前核对一次，装入客机时再查实际字节。缺少任何一项就停止。不要通过切换工作树、修改全局配置或覆盖已有缓存选择参评版本。

Pi 和 Codex 的安装包摘要与进入客机的源码清单分开核对。向本地派发时，先以相同装配程序只读核实缓存、入口程序和适配器，再核对执行器摘要。装入客机时还要匹配实际返回的身份，才可写入单题输入。启动回执最后核对实际配置与请求关联。任一步失败均不允许转到其他执行端。
