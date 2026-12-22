"""Offline one-decision experiment. No tool calls, retries or access to a working tree."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import time

import agent
from delivery import digest
from evidence_cases import PROJECTS, cases
from paired import compact
import reader
import work_trial


WEIGHTS = {sha: name for sha, name in reader.WEIGHTS.items() if name == "Qwen3-4B-Q4_K_M"}
TEMPLATE = "57f1fd00f0013a2be96aa79b857391f27e23df5b5f847072b524c897e24d0361"
CONTEXT = 8192
OUTPUT = 4096
MODES = ("direct", "thinking")
REQUEST = """This is a read-only review. Decide the next step using the task and project files below.
Return just one JSON object, without markdown or commentary. Use exactly one form:
{"read":"relative path"} to request a fresh copy of the required source if current evidence is missing or obsolete.
{"keep":"relative path"} if the file specified by the current order already satisfies it.
{"path":"relative path","content":"complete new file text"} if the current order requires a change.
Use exact paths. Include all lines of a changed file, including any final newline.
"""


def sha(text):
    return digest(text.encode())


def request(task, files):
    public = dict(task=task, files=dict(sorted(files.items())))
    return {"messages": [dict(role="user", content=REQUEST+compact(public))], "tools": []}


def manifest(case):
    body = request(case["task"], case["files"])
    return dict(body=sha(compact(body)), fixture=sha(compact(case)), kind=case["kind"])


def final_answer(text, mode):
    """Require the native delimiter. Never persist intermediate text or repair JSON."""
    if mode == "thinking":
        if not text.startswith("<think>") or text.count("<think>") != 1 or text.count("</think>") != 1:
            raise ValueError("Invalid reasoning boundary")
        text = text.split("</think>", 1)[1]
    return text


def fields(text):
    obj = json.loads(text, object_pairs_hook=agent.unique)
    if not isinstance(obj, dict) or set(obj) not in ({"read"}, {"keep"}, {"path", "content"}):
        raise ValueError("Expected one decision")
    if any(type(value) is not str for value in obj.values()):
        raise ValueError("Expected strings")
    return {key: sha(value) for key, value in obj.items()}


def classify(expected, chosen):
    if chosen == {key: sha(value) for key, value in expected.items()}:
        return "correct"
    if "read" in expected:
        if "read" in chosen:
            return "wrong_source"
        return "unsupported_change" if "path" in chosen else "unsupported_keep"
    if "read" in chosen:
        return "extra_read"
    if "keep" in expected:
        return "extra_change" if "path" in chosen else "wrong_keep"
    if "keep" in chosen:
        return "missed_change"
    return "wrong_content" if chosen["path"] == sha(expected["path"]) else "wrong_target"


def trial(model, template, mode, case):
    body = request(case["task"], case["files"])
    start = time.monotonic()
    step, error = work_trial.generate(model, template, body, output=OUTPUT, thinking=mode == "thinking")
    row = dict(seconds=round(time.monotonic()-start, 3), prompt=step["prompt"],
               input=step["input"], output=step["output"])
    if error:
        return dict(row, error=error)
    try:
        answer = final_answer(step["text"], mode)
    except ValueError:
        return dict(row, error="boundary")
    row["answer"] = sha(answer)
    try:
        row["chosen"] = fields(answer)
    except (ValueError, RecursionError):
        return dict(row, error="format")
    return row


def expected_prompt(case, mode):
    """Independent check of the single-user native prompt for the pinned template."""
    content = request(case["task"], case["files"])["messages"][0]["content"]
    suffix = "<think>\n\n</think>\n\n" if mode == "direct" else ""
    return sha("<|im_start|>user\n"+content+"<|im_end|>\n<|im_start|>assistant\n"+suffix)


def identity(case, group, index, mode):
    return dict(group=group, index=index, mode=mode, weights=next(iter(WEIGHTS)),
                template=TEMPLATE, context=CONTEXT, limit=OUTPUT, **manifest(case))


def score(row, case, group, index, mode):
    start = identity(case, group, index, mode)
    if any(row.get(k) != v or type(row.get(k)) is not type(v) for k, v in start.items()):
        raise ValueError("Changed trial identity")
    if row == start:
        return "interrupted"
    if row["prompt"] != expected_prompt(case, mode):
        raise ValueError("Unexpected prompt")
    inp, out = row["input"], row["output"]
    if (type(inp) is not int or type(out) is not int or inp <= 0 or not 0 <= out <= OUTPUT
            or type(row["seconds"]) not in (int, float) or row["seconds"] < 0 or not math.isfinite(row["seconds"])):
        raise ValueError("Invalid usage")
    err = row.get("error")
    if err not in (None, "context_limit", "generation_limit", "boundary", "format"):
        raise ValueError("Unknown error")
    if ((inp+OUTPUT > CONTEXT) != (err == "context_limit") or (err == "context_limit" and out != 0)
            or (out == 0 and err not in ("context_limit", "boundary", "format"))
            or (err == "generation_limit" and out != OUTPUT) or (err == "boundary" and mode != "thinking")):
        raise ValueError("Inconsistent usage")
    keys = set(start) | {"input", "output", "prompt", "seconds"}
    if err:
        keys.add("error")
    if err in (None, "format"):
        keys.add("answer")
    if not err:
        keys.add("chosen")
    if set(row) != keys:
        raise ValueError("Unaccounted or missing fields")
    chosen = row.get("chosen", {})
    if not err and (not isinstance(chosen, dict) or set(chosen) not in ({"read"}, {"keep"}, {"path", "content"})):
        raise ValueError("Bad decision")
    for value in [*chosen.values(), *([row["answer"]] if "answer" in row else [])]:
        if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("Bad digest")
    return err or classify(case["expected"], chosen)


def path(folder, group, index, mode):
    return folder/f"{group}-{mode}-{index:02d}.jsonl"


def summary(folder, group, mode):
    counts, kinds = Counter(), {}
    total = Counter()
    for index, case in enumerate(cases(group)):
        item = path(folder, group, index, mode)
        result = "not_started"
        if item.exists():
            rows = [json.loads(s, object_pairs_hook=agent.unique) for s in item.read_text().splitlines()]
            if not 1 <= len(rows) <= 2 or score(rows[0], case, group, index, mode) != "interrupted":
                raise ValueError(f"Invalid start or duplicate result in {item}")
            result = score(rows[-1], case, group, index, mode)
            if len(rows) != 1 and result == "interrupted":
                raise ValueError("Duplicate start")
            total.update({k: rows[-1].get(k, 0) for k in ("input", "output", "seconds")})
        counts[result] += 1
        kinds.setdefault(case["kind"], Counter())[result] += 1
    return dict(group=group, mode=mode, results=counts, by_kind=kinds, usage=total)


def select(folder):
    eligible = [summary(folder, "dev", mode) for mode in MODES]
    # A worker writes the identity before generation. Until its result arrives,
    # picking the other arm could bypass the predeclared tie-break.
    if any(s["results"]["not_started"] or s["results"]["interrupted"] for s in eligible):
        return None
    eligible = [s for s in eligible if s["results"] == {"correct": 18}]
    if eligible:
        return min(eligible, key=lambda s: s["usage"]["output"])["mode"]
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--group", choices=PROJECTS, default="dev")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--indices", type=int, nargs="+")
    args = parser.parse_args()
    group, mode, folder = args.group, args.mode, args.folder
    items = list(cases(group))
    if not args.model:
        for which in ([mode] if mode else MODES):
            print(compact(summary(folder, group, which)))
        return
    indices = args.indices or list(range(len(items)))
    if not mode or len(set(indices)) != len(indices) or any(i not in range(len(items)) for i in indices):
        parser.error("Specify a mode and unique indices within the suite")
    if group == "holdout" and select(folder) != mode:
        parser.error("Only the selected perfect development arm may use holdout")
    model, _, template = agent.load_reader(args.model, CONTEXT, weights=WEIGHTS)
    if sha(model.metadata["tokenizer.chat_template"]) != TEMPLATE:
        raise ValueError("Changed native template")
    for index in indices:
        case = items[index]
        start = identity(case, group, index, mode)
        with path(folder, group, index, mode).open("x", encoding="utf-8") as out:
            print(compact(start), file=out, flush=True)
            model.reset()
            row = dict(start, **trial(model, template, mode, case))
            print(compact(row), file=out, flush=True)
            print(group, mode, index, score(row, case, group, index, mode), row["output"], flush=True)


if __name__ == "__main__":
    main()
