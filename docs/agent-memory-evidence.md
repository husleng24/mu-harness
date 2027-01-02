# Agent 记忆调研 · 复核附录

[返回调研](agent-memory-survey.md) · 2026-12-15

从仓库根目录在**同一个 Bash 会话**中顺序执行以下代码块。A 节建立独立的临时目录并打印路径，B、C 节使用其中的 Release 产物。D 节可单独运行。全部使用合成输入或归档元数据，无需联网或模型密钥。

- 本次使用 Linux、GCC 11.4.0、CMake 3.22.1、Python 3.10.12、SQLite 开发库和仓库自带依赖。基线为 `db2cbc04e484fb4b2420c9dcc481335dd78873d2` 加当时工作树。工作树已有对 `tests/test_tool_loop.c` 和基准脚本的修改，未更改这些文件。另对同一提交的干净源码导出运行了附录的所有代码块，测试和核算结论一致。未构建在线服务装配。
- 外部实现按 2026-12-15 查阅的公开资料记录。Pi、Codex、Hermes 的源码链接锁定提交，下载文件与该提交的 Git 树对象逐一比对。Claude 产品行为只据官方文档。动态页面以后可能变化。论文按链接中的 arXiv 版本，报告的分数取自原文，未复跑论文或第三方产品。
- 可复核范围分三层。A 检查固定决策器能否拿到证据。B、C 直接探测已有接口。D 复算过去的请求计量和外部评分。后者无法重新判定答案语义、所做修改或模型意图，因为归档没有这些正文。

## A. 库存任务，四种策略与两种存储

[原测试](../tests/test_memory_eval.c)在同一决策与工具路径上核对答案及来源。两次第 7 日提问分别使用不同更正，来源下标相同，正确值不同。所有策略每题都做 10 次主决策、9 次工具调用。下列结果在两种存储下相同，不能将两份重复输入算作双倍样本。

| 策略 | 可答题答对且引用正确 | 缺失题正确拒答 | 每题辅助调用 | 每题归档记录，易失 / SQLite |
| --- | ---: | ---: | ---: | ---: |
| Keep | 4/4 | 1/1 | 0 | 0 / 0 |
| Window | 1/4 | 1/1 | 0 | 0 / 24 |
| Summary | 4/4 | 1/1 | 2 | 0 / 24 |
| Adaptive | 4/4 | 1/1 | 0 | 0 / 24 |

Release 与开启 ASan、UBSan 的 Debug 分别通过 25/25 项 CTest。另逐行检查 8 份 JSONL，共 40 条。Window 对其余三道可答题给出了未知，未给错值。Adaptive 在这些短输入上走原文保留路径。摘要由确定性代码生成，这里不能估计真实模型准确率或耗时。

```bash
set -euo pipefail
w=$(mktemp -d /tmp/mu-memory-XXXXXX)
printf 'Work directory %s\n' "$w"
for build in eval san; do
  if [[ $build == eval ]]; then
    flags=(-DCMAKE_BUILD_TYPE=Release)
  else
    flags=(-DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON)
  fi
  cmake -S . -B "$w/$build" -DMU_BUILD_STORE=ON -DMU_BUILD_TOOLS=ON "${flags[@]}"
  cmake --build "$w/$build" --parallel 6
  ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 \
    ctest --test-dir "$w/$build" --output-on-failure
done
for policy in keep window summary adaptive; do
  for mode in volatile sqlite; do
    "$w/eval/test_memory_eval" "$policy" "$mode" > "$w/$policy-$mode.jsonl"
  done
done
```

下一个代码块检查每题的来源下标、是否作答、调用量与归档量。答案文本由 C 测试在写出 JSONL 之前校验。

```bash
python3 -B - "$w" <<'PY'
import itertools
import json
from pathlib import Path
import sys

for policy, mode in itertools.product(["keep", "window", "summary", "adaptive"],
                                      ["volatile", "sqlite"]):
    path = Path(sys.argv[1]) / f"{policy}-{mode}.jsonl"
    rows = list(map(json.loads, path.read_text().splitlines()))
    assert [r["answerable"] for r in rows] == [1, 1, 1, 1, 0]
    expected = [0, 0, 0, 27, 0] if policy == "window" else [21, 21, 9, 27, 0]
    assert [r["citation"] for r in rows] == expected
    assert [r["answered"] for r in rows] == [int(c > 0) for c in expected]
    aux = 2 if policy == "summary" else 0
    archived = 24 if mode == "sqlite" and policy != "keep" else 0
    assert all((r["main"], r["tools"], r["aux"], r["archived"]) ==
               (10, 9, aux, archived) for r in rows)
    print(policy, mode, sum(r["answered"] for r in rows), "/ 4", expected)
PY
```

## B. 笔记查找、版本替换与撤销

使用临时空库和独立工作区。首版正文见下，键为 `test`。前三对查询分别改变大小写或中文用词，每对都得到 1、0。版本不适用、替换后搜旧版、撤销后搜新版均为 0，新版在撤销前命中 1 次。用退出码区分空结果和 CLI 错误。没有让模型推断用户需要哪个键。

```bash
(
  cd "$w"
  python3 -B - <<'PY'
import json
from pathlib import Path
import subprocess
import tempfile

with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
    store, work = [Path(root) / name for name in ("db", "project")]
    store.mkdir(mode=0o700)
    work.mkdir(mode=0o700)

    def cli(action, *args):
        command = ["./eval/mu", "memory", action, store, work, *args]
        output = subprocess.check_output(command, encoding="utf-8")
        return list(map(json.loads, output.splitlines()))

    def check(version, query, expected):
        results = cli("find", version, query)
        print(version, query, len(results))
        assert len(results) == expected

    cli("enable")
    cli("remember", "test", "v1", "0", "0", "--", "本项目用 CTest 跑回归，先看失败项。")
    for q, n in [("CTest", 1), ("ctest", 0), ("回归", 1), ("测试", 0),
                 ("失败项", 1), ("报错", 0)]:
        check("v1", q, n)
    check("v2", "CTest", 0)
    cli("remember", "test", "v2", "1", "0", "--", "新版改用 pytest。")
    check("v1", "CTest", 0)
    check("v2", "pytest", 1)
    cli("forget", "test", "2", "--confirm")
    check("v2", "pytest", 0)
PY
)
```

## C. 把正确的引用配给错误的数值

下方规划调用使用当前接口。复核 2026-12-15 的旧源码时，去掉新增的 `MU_MODEL_UNMEASURED` 实参。

构造原始 USER 和两个完整组。第 3 号观察为 `count=17`，第 6 号为 `unit=items`。下标从 0 开始，覆盖范围为 `[1,7)`。以下四项依次为正确内容、只改数值、只改为界外引用、只改为旧修订。实际返回依次为接受、接受、拒绝、拒绝。该结果符合[公开策略契约](../include/mu_session.h)。该探针只调用规划和校验，不请求模型。

```bash
cat >"$w/check-summary.c" <<'C'
#include "mu_session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static mu_bytes_t text(const char *s)
{
    return (mu_bytes_t){(const unsigned char *)s, strlen(s)};
}

int main(void)
{
    mu_record_t rows[7] = {{0}};
    mu_context_t source = {rows, 7};
    mu_memory_options_t options = {MU_MEMORY_SUMMARY, 1, 0};
    mu_memory_policy_t policy = mu_summary_policy(&options);
    mu_memory_plan_t plan = {0};
    const char *samples[] = {
        "{\"source_revision\":7,\"through_record\":7,\"text\":\"count=17\",\"evidence\":[3]}",
        "{\"source_revision\":7,\"through_record\":7,\"text\":\"count=99\",\"evidence\":[3]}",
        "{\"source_revision\":7,\"through_record\":7,\"text\":\"count=17\",\"evidence\":[7]}",
        "{\"source_revision\":6,\"through_record\":7,\"text\":\"count=17\",\"evidence\":[3]}"
    };
    size_t i;
    rows[0].kind = MU_RECORD_USER;
    rows[0].data.user = text("What is the count?");
    for (i = 0; i < 2; i++) {
        mu_record_t *batch = rows + 1 + 3 * i;
        batch[0].kind = MU_RECORD_DECISION;
        batch[0].request_id = 1 + 2 * i;
        batch[0].data.decision.kind = MU_DECISION_ACTIONS;
        batch[1].kind = MU_RECORD_ACTION;
        batch[1].request_id = batch[0].request_id;
        batch[1].data.action = (mu_action_t){1, text("read"), text(i ? "label" : "count")};
        batch[2].kind = MU_RECORD_OBSERVATION;
        batch[2].request_id = batch[0].request_id + 1;
        batch[2].data.observation.model_request_id = batch[0].request_id;
        batch[2].data.observation.action_id = 1;
        batch[2].data.observation.status = MU_ACTION_OK;
        batch[2].data.observation.output = text(i ? "unit=items" : "count=17");
    }
    for (i = 0; i < 7; ++i) {
        rows[i].run_id = 1;
    }
    assert(policy.plan(policy.configuration, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_OK);
    assert(plan.mode == MU_MEMORY_SUMMARY && plan.first_record == 7);
    for (i = 0; i < sizeof(samples) / sizeof(samples[0]); i++) {
        mu_bytes_t out = {0};
        mu_result_t rc = policy.finish(policy.configuration, &source, &plan,
                                       text(samples[i]), &out);
        printf("%zu %s %s\n", i, rc == MU_OK ? "accepted" : "rejected", samples[i]);
        assert((i < 2 && rc == MU_OK) || (i >= 2 && rc == MU_INVALID_ARGUMENT));
    }
    return 0;
}
C
cc -std=c99 -Wall -Wextra -Wpedantic -Wconversion -Wshadow -Wstrict-prototypes \
   -Werror -Iinclude "$w/check-summary.c" -L"$w/eval" \
   -lmu_session -lmu_host -lmukernel -lmu_projection -lmu_memory -lmu_json \
   -lmu_yyjson -o "$w/check-summary"
"$w/check-summary"
```

## D. 从历史请求复算每成功成本

### 试次选择

遵循[冻结清单](../benchmarks/live/memory-inventory.csv)和[原筛选规则](../benchmarks/live/experiments.md#5-keep-与-adaptive)。首批保留 54 个完整位置。恢复批填入 1 个中断位置及 5 个未启动位置。早先中断的那次即使已有外部评分 1 也不进入比较，替代试次的评分为 0。有效试次 60 个，共 915 次 HTTP 200。另有 12 次中断试次的尝试，其中 11 次费用已知，最后一次未知。两次摘要因输出上限而中止，均保留在有效试次中。

| 输入文件 | SHA-256 |
| --- | --- |
| [memory.csv](../benchmarks/live/memory.csv) | `f2526afa625b50351efa913484aee1c6f921872513bb65be96fa09f9269a1608` |
| [49092402629.jsonl.gz](../benchmarks/live/evidence/49092402629.jsonl.gz) | `8e8908dd933081b1720fbc59aee7ba09900853ce047921701b1f202f76ba8b14` |
| [49098194005.jsonl.gz](../benchmarks/live/evidence/49098194005.jsonl.gz) | `a4c4f9baa0c4e0b224de0b5adb3206c18b8f71c1f66336f14e9e2528dfe40d82` |

### 请求怎样分组

每个试次独立，先识别辅助摘要，再区分首个请求、紧接摘要的主请求和其他主请求。直接用事件顺序，不从 `generations` 或 `reasoning_replays` 猜测。一次换代可以使用原文，摘要也可能未能发布。这里使用的命中率是命中输入之和除以总输入之和。

| 组 | 次数 | 命中输入 | 未命中输入 | 输出含推理 | 命中率 | 估算元 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keep 首次 | 30 | 37,248 | 7,680 | 15,847 | 82.91% | 0.07181 |
| Keep 其余主请求 | 406 | 6,615,808 | 252,346 | 593,008 | 96.33% | 2.75669 |
| Adaptive 首次 | 30 | 38,400 | 6,528 | 36,049 | 85.47% | 0.15149 |
| Adaptive 其余主请求 | 322 | 2,106,240 | 275,493 | 635,510 | 88.43% | 2.85966 |
| Adaptive 辅助摘要 | 65 | 4,608 | 641,366 | 244,885 | 0.71% | 1.62100 |
| Adaptive 紧跟摘要的主请求 | 62 | 87,808 | 98,136 | 97,581 | 47.22% | 0.49022 |

最后两行占 Adaptive 未命中输入的 `739502 / 1021523 = 72.4%`。两组首次输入都为 44,928 token，此时还未进行压缩，输出已经不同。因而不能把观察到的全部差额归因于压缩。费用按历史[计价函数](../benchmarks/live/report.py)估算，含失败试次，不含机器费或中断试次。

### 稳健性与单价

10 题逐题汇总，每题三次总费用的 Adaptive / Keep 比都大于 1，介于 1.63 与 2.57 之间。两组均零通过的题仍计入总费用。轮流删除一道题在两组的全部六个试次，其余九题的每成功费用比为 1.98～2.19。这个范围只检验单题影响，不能当置信区间。

令 `H`、`M`、`O` 为各组总命中输入、未命中输入和输出 token 数，`P` 为该组外部验收通过数。每百万 token 的单价分别设为 `x`、1、4 元。固定全部轨迹后，每成功费用为 `(H*x + M + 4*O) / (1000000*P)`。本批在 `x=0.02` 时与逐请求历史计价相符。两条直线交于 `x≈0.78368`。没有改变命中率、任务结果、服务配置或等待时间。

| 命中单价相对未命中单价 | Keep 元 / 成功 | Adaptive 元 / 成功 | Adaptive / Keep |
| ---: | ---: | ---: | ---: |
| 2% | 0.1286 | 0.2696 | 2.10 |
| 10% | 0.1528 | 0.2790 | 1.83 |
| 50% | 0.2737 | 0.3261 | 1.19 |
| 100% | 0.4249 | 0.3850 | 0.91 |

### 复算命令

`verify.sh` 在临时目录中重建并按字节比对已发布的 CSV 和中断清单。下列分析复用同一恢复规则及计价函数，另外按照请求位置拆账，并核实所有样本位置唯一。

```bash
bash benchmarks/live/verify.sh
(
  cd benchmarks/live
  sha256sum memory.csv evidence/49092402629.jsonl.gz evidence/49098194005.jsonl.gz
  python3 -B - <<'PY'
from collections import Counter, defaultdict
import gzip
import json
import report

records = []
for run in (49092402629, 49098194005):
    with gzip.open(f"evidence/{run}.jsonl.gz") as stream:
        records.extend(map(json.loads, stream))
rows = list(report.reconcile("memory", records))
assert len(rows) == len({(r["task"], r["client"], r["sample"]) for r in rows}) == 60
groups, tasks, totals = (defaultdict(Counter) for _ in range(3))
endings, last = Counter(), Counter()
for r in rows:
    arm, task, passed = r["client"][3:], r["task"], int(r["reward"])
    endings[arm, r["stop"], passed] += 1
    events = r["events"]
    if events[-1]["summary"]:
        last[r["stop"], events[-1]["finish"]] += 1
    by_task = tasks[task, arm]
    by_task.update(trials=1, passed=passed)
    for i, e in enumerate(events):
        assert e["status"] == 200 and e["model"] == "deepseek-flash"
        if e["summary"]:
            kind = "summary"
        elif i == 0:
            kind = "first"
        else:
            kind = "after_summary" if events[i - 1]["summary"] else "other_main"
        u = Counter({k: e[k] for k in ("input", "hit", "miss", "output")})
        u.update(calls=1, yuan=report.amount(e))
        groups[arm, kind].update(u)
        by_task.update(u)

def unit(u, x):
    return (x * u["hit"] + u["miss"] + 4 * u["output"]) / (1e6 * u["passed"])

for name in sorted({r["task"] for r in rows}):
    pair = [tasks[name, arm] for arm in ("keep", "adaptive")]
    assert all(u["trials"] == 3 for u in pair)
    print(name, [(u["passed"], round(u["yuan"], 5)) for u in pair])
for (name, arm), counts in tasks.items():
    totals[arm].update(counts)
for key, u in sorted(groups.items()):
    print(key, u, f'hit rate {u["hit"]/u["input"]:.3%}')
print("stops", endings, "trailing summary", last)
k, a = totals["keep"], totals["adaptive"]
print("keep", k, "adaptive", a)
assert (k["calls"], a["calls"], k["passed"], a["passed"]) == (436, 479, 22, 19)
for u in (k, a):
    assert abs(unit(u, 0.02) * u["passed"] - u["yuan"]) < 1e-8
s = groups["adaptive", "summary"] + groups["adaptive", "after_summary"]
print("call and miss shares", s["calls"]/a["calls"], s["miss"]/a["miss"])
for x in (0.02, 0.1, 0.5, 1.0):
    print(x, unit(k, x), unit(a, x), unit(a, x) / unit(k, x))
gap0, gap1 = (unit(a, x) - unit(k, x) for x in (0, 1))
print("equal unit cost at", gap0 / (gap0 - gap1))
ratios = [unit(a - tasks[t, "adaptive"], 0.02) / unit(k - tasks[t, "keep"], 0.02)
          for t in sorted({r["task"] for r in rows})]
print("leave one task out", min(ratios), max(ratios))
PY
)
```

[返回调研结论](agent-memory-survey.md)
