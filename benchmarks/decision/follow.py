"""Independent Chinese transfer test: no fixed steps or special rendering."""
from collections import Counter
import json
import re

import file_trials
from agent import reply
from paired import compact
from repository import digest
from workspace import evidence

TASKS = (
    ("ship.env", "BUILD_NOTE", "校验发布产物"),
    ("tools.ini", "logName", "核对工具运行结果"),
    ("test.cfg", "summary", "验收测试报告"),
    ("stage.env", "STATUS_FILE", "核对流水线回执"),
    ("measure.ini", "resultPath", "核对本次测量"),
    ("docs.env", "INDEX_CODE", "检查文档构建"),
    ("cache.cfg", "report", "核对缓存更新"),
    ("task.ini", "RUN_OUTPUT", "检查任务回执"),
)
ARMS = ("before", "after", "keep")
BUDGET = 4


def cases():
    for i, (src, key, goal) in enumerate(TASKS):
        task = (f"{goal}。先读取 {src}，再读取其中 {key} 指向的文件。"
                "按顺序调用 read_file，每次 offset 为 0，length 为 4096。每个文件只读一次。"
                "第二个文件的全部内容就是回执码。最后只回答回执码，不加解释。")
        files = [f"logs/{(53+17*i+29*j)%100:02}.log" for j in (0, 1)]
        codes = {f: digest(("cn/"+f).encode())[:8].upper() for f in files}
        for side in (0, 1):
            target, other = files[side], files[1-side]
            lines = [f"{key}={target}", f"{key}_PREV={other}"]
            if i % 2:
                lines.reverse()
            text = "# metadata\n" + "\n".join(lines) + "\n"
            text = text.ljust((128, 128, 2048, 4096)[i//2], "#")
            data = {src: text, **codes}
            reads = [dict(path=p, offset=0, length=4096) for p in (src, target)]
            yield dict(id=2*i+side, task=task, files={p:v.encode() for p,v in data.items()}, expected=codes[target],
                       other=codes[other], reads=reads, case_hash=digest(compact([task, data]).encode()))


def grade(case, trial):
    trace = trial["trace"]
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", trial["diagnostic"], re.M)
    reads = case["reads"]
    proposals = []
    proofs = []
    lookups = 0
    if not 1 <= len(trace) <= BUDGET:
        raise ValueError("Invalid request count")
    for i, t in enumerate(trace):
        task, _, raw = evidence(json.loads(t["request"]))
        if task != case["task"] or t["bytes"] != len(t["request"].encode()) or t.get("fixed"):
            raise ValueError("Unexpected task or fixed input")
        proofs.append(set())
        for r in raw:
            if r["status"] != "ok":
                continue
            obs = json.loads(r["output"])
            if (obs["path"] in case["files"] and obs["offset"] == 0 and not obs["more"]
                    and case["files"][obs["path"]] == obs["content"].encode()):
                proofs[-1].add(obs["path"])
        batch = []
        if not trial["error"] or i+1 != len(trace):
            for item in reply(t["text"], i+1)["response"]["output"]:
                if "name" in item:
                    lookups += item["name"] == "read_evidence"
                    batch.append((item["name"], json.loads(item["arguments"])))
        proposals.append(batch)
    expected = [[("read_file", r)] for r in reads]
    first = proposals[0] == expected[0] and statuses[:1] == ["ok"]
    action = (first and proposals[:2] == expected and statuses[:2] == ["ok", "ok"]
              and reads[0]["path"] in proofs[1])
    complete = (action and len(trace) == 3 and not proposals[2] and not trial["error"] and trial["exit"] == 0
                and statuses == ["ok", "ok"] and proofs[2] == {r["path"] for r in reads})
    return dict(first=first, action=action, clean=complete, delivered=complete and trial["answer"] == case["expected"],
                mentions=complete and case["expected"] in trial["answer"] and case["other"] not in trial["answer"],
                lookups=lookups, failures=statuses.count("error"), requests=len(trace),
                inputs=sum(t["input"] for t in trace), wire=sum(t["bytes"] for t in trace))


def main():
    args = file_trials.parser(__doc__).parse_args()
    results = file_trials.run(args, cases(), ARMS, BUDGET, grade)
    if args.parts == 1:
        for arm in ARMS:
            rows = [r["metrics"] for r in results if r["arm"] == arm]
            totals = Counter()
            for r in rows:
                totals.update(r)
            for measure in ("action", "delivered"):
                totals[measure+"_pairs"] = sum(r[measure] and s[measure] for r, s in zip(rows[::2], rows[1::2]))
            print(arm, compact(dict(totals)))


if __name__ == "__main__":
    main()
