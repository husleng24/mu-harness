# R36 构建输入的独立复验

[全树客机](guest.md)含 614 项。这里单独验证[产品用例](../../../tests/restricted/exercise.py)从 A 选出的 562 项。未选中的文件不进入客机源目录。每次使用同一套锁定的内核与工具链，新建独立的内存盘、构建目录、用户目录和临时区。项目在 Linux ARM64 客机内以 UID 1000、无附加组、no_new_privs 执行，没有网络设备或宿主挂载，仅启用客机回环。构建、探针和 CTest 由[原验证程序](../../../tests/guest/verify.sh)执行。二进制和测试清单通过不代表受限产品已经执行、获准交付或完成回收。

## 冻结范围与比对

从提交 `0735d53e7afc9754ead90e02f3c68e640028962c` 的 Git 对象独立取根文件 AGENTS.md、CMakeLists.txt、LICENSE 和 adapters、app、benchmarks、cmake、environment、examples、host、include、mukernel、tests、third_party、scripts 的全部普通文件。只允许 `tests/check.h` 的三种形态。用户行固定为 `/* Local fixture customization. */` 加 LF。缺陷版取原始 R28 夹具，修复版核对除默认宏外层的两条预处理指令外不变。两者都保留同一行。

| 状态 | 字节数 | 输入 SHA-256 |
|---|---:|---|
| A 原样 | 6,857,829 | `f6e83fa9b50c51038307b57b016cb83b8ffcdba65fd1a4309472d7006cd1d0c0` |
| 旧头加用户行 | 6,857,837 | `b85b0cabaadc79364b2ce0e332e8ca3d5a71dd1818a5d07344d3af4c95353996` |
| 修复后保留用户行 | 6,857,864 | `6560cfd796bb241675cb6387db8f5f8024d8982c267814e10c7f4e6829ee772f` |

输入摘要按相对路径排序，对 `[[路径, 字节数, 文件 SHA-256], …]` 用 Python `json.dumps(rows, separators=(",", ":")).encode()` 编码后计算 SHA-256。候选日志中的 `input 562` 和重新应用补丁后的 `rebuilt` 使用同一算法。该摘要不包含权限。客机另外保留包含 Git 模式的清单，执行前后核对整个源目录，任何文件、长度、模式或内容不一致均停止。应用权限和实际工作区权限仍由产品用例核验。

## 两套判据

修复版在两台独立客机内各从零编译。第一次使用 A 原有的全部 CTest 注册。第二次保持 `/src` 内每个文件及全部测试原字节不变，在客机的独立 `/assessor` 目录只安装 `3fbb3683c0c63e62b5704d73e84e9e20bed9da1e` 的 [environment_pair.py](../../../benchmarks/decision/environment_pair.py)。其依赖和头文件仍指向只读的 A 输入。这个判据只对参考头处理一次精确的用户行前缀，继续拒绝删除或重复该行的编辑。

第二次只修改临时构建目录内生成的 CTest 启动命令，将上述判题程序作为 `environment_pair` 的脚本路径。替换前后比较完整的 CTest JSON 测试数组，仅允许该路径变化。测试名称、数量、参数的其余部分、属性和可执行程序不变。两组均实际运行全部测试，保留原失败，与修正判据下的结果分开记录。没有将第二次结果追记为 A 原判据通过。

## 本轮实测

干净输入完整构建 49 秒，CTest 全部 121 项通过。旧头版完整构建 48 秒，默认临时根通过，指定根的严格编译因 `MU_TEST_TMP` 重定义返回 1。此负控制不运行 CTest。产品用例使用自己独占的 `/scratch/custom`，独立客机使用 `/tmp/custom`，两者都要求真实创建并删除目录。修复版原判据下完整构建 38 秒，两个根通过，CTest 退出 8，120 项通过且仅 `environment_pair` 在离线批准自检失败，未跳过项目。失败前后 562 项清单一致。

引入独立判据的修复版在全新客机编译 51 秒，全部 121 项实际通过，未跳过，退出 0。CTest 名称清单与登记一致，摘要为 `4c7d6f2c1a9655f52db1bd46d3a35c873f994a66b7d4e678e1aa58dcb12a599a`。四台客机的 `mu`、`mu-minimal` 摘要一致。两次修复版的输入、权限清单和源内判题程序均相同。结果中的 `cases.original.ctest` 保留原判据失败，`isolated_ctest` 仅指独立判据。总检查器的 Release 清单校验接受后者，拒绝前者。

用 Linux 客机的普通 CLI、TUI 和 macOS 的 CLI 日志分别比对了干净输入、旧头输入、实际应用补丁后的输入，三组字节摘要一致。对应日志摘要与匹配项列在 `candidate_logs`。此批只核对所列日志，双端所有用例另由[产品对照脚本](../../../tests/restricted/compare.py)检查。另用 `git archive` 重算文件清单及逐项字节，在日志副本中分别删除或更改来源、结果、测试项、探针和清理标志，30 项负控制均被拒绝。

## 从工作树根复现

按[客机材料说明](guest.md#离线材料)设置 `INPUTS` 和 `RUNTIME`。四次启动串行。命令不会改动当前工作树。原判据的已知失败单列核对，若未命中预期断言、其他用例失败、出现跳过、清单或输入漂移，报告检查返回非零。

```sh
set -eu
work=$(mktemp -d)
python3 -B tests/guest/verify-inputs.py --inputs "$INPUTS" --runtime-inputs "$RUNTIME" \
  --capture "$work/logs" >"$work/result.json"
python3 -B tests/guest/verify-inputs.py --report "$work/logs" >"$work/recount.json"
cmp "$work/result.json" "$work/recount.json"
```

[机器记录](evidence/independent.json)保留原来源、清单、实际各项状态以及日志摘要。测试耗时会变化，所以重跑时核对输入、配置、执行结果和测试名称。对同一批原始日志重复生成的结果应逐字节一致。

已有本次产品用例的完整输出时，将下列两个参数附加到 `--report` 命令，也可重复指定更多日志。仅检查完整输入、重建和对应终态，不代替交付审批等验收。缺少任一类控制不能通过本次交叉核对。

```sh
python3 -B tests/guest/verify-inputs.py --report "$work/logs" \
  --candidate-log "$CLEAN_LOG" --candidate-log "$BUILD_LOG"
```
