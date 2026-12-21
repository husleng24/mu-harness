"""Check native Responses and replay each public trial through the same CLI."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "live")]
from agent import reply, unique
from paired import compact
from runner import LIMIT as BODY_CAP, billable_usage
from experience.cases import DEFAULT_ARMS, DESIGNS, LIMIT, case
from experience.review import synthetic
from experience.trial import require, run, with_examples

MODEL = "deepseek-flash"
TOOLS = {"find_paths", "search_text", "read_file", "read_evidence", "write_file", "edit_file"}
INDICES = tuple(range(1, len(DESIGNS) + 1))


def packet(body, task):
    """Forward only the checked synthetic envelope and public tool history."""
    user = json.loads(body["input"][1]["content"])
    require(user["task"] == task.task and user["workspace_rules"] is None, "unexpected task")
    require(body["model"] == "local" and body["tools"] and all(
        t["type"] == "function" and t["name"] in TOOLS for t in body["tools"]), "unexpected tools")
    for item in body["input"]:
        kind = item.get("type", "message")
        require(kind in ("message", "function_call", "function_call_output"), "unexpected input type")
        if kind == "message":
            require(item["role"] in ("developer", "user", "assistant") and isinstance(item["content"], str),
                    "unexpected message")
    data = dict(model=MODEL, input=body["input"], tools=body["tools"], tool_choice="auto", stream=False,
                reasoning={"effort": "none"}, temperature=0.6, max_output_tokens=LIMIT)
    encoded = compact(data).encode()
    require(0 < LIMIT <= 512 and len(encoded) <= 65536, "oversized request")
    return encoded


def decode(raw, event):
    require(len(raw) <= BODY_CAP, "oversized response")
    response = json.loads(raw, object_pairs_hook=unique)
    usage = response["usage"]
    hit = usage["input_tokens_details"]["cached_tokens"]
    event.update(model=response["model"], input=usage["input_tokens"], output=usage["output_tokens"],
                 hit=hit, miss=usage["input_tokens"]-hit, total=usage["total_tokens"])
    require(billable_usage(event) and event["output"] <= LIMIT, "unexpected model or usage")
    meta = {k: event[k] for k in ("input", "output", "prompt")}
    if response["status"] != "completed":
        return meta, "incomplete_response"
    meta["native_event"] = dict(type="response.completed", response=response)
    return meta, None


def fixture(text, turn):
    response = reply(text, turn + 1)["response"]
    response.update(model=MODEL, usage=dict(input_tokens=60, output_tokens=20, total_tokens=80,
                                           input_tokens_details=dict(cached_tokens=10)))
    return compact(response).encode()


def compare(directory, task, work, stores, arm, reader):
    args = (directory, work, stores, task, arm, 0)
    row = run(*args, reader=reader, use_default=True)
    require(1 <= len(row["steps"]) <= 8, "request count")
    score = synthetic("decision", MODEL, row)
    replay = run(*args, replay=row, use_default=True)
    require(replay == row, "native CLI replay mismatch")
    # Replay happens before export. Do not archive provider IDs or hidden fields.
    for step in row["steps"]:
        step.pop("native_event", None)
    return row, score


def controls(directory):
    count = 0
    for index in INDICES:
        for side in "AB":
            task = case(index, side)

            def scripted(body, turn):
                data = packet(body, task)
                event = dict(prompt=sha256(data).hexdigest())
                return decode(fixture(task.reference()[turn], turn), event)

            def check(work, stores):
                for arm in DEFAULT_ARMS:
                    row, _ = compare(directory, task, work, stores, arm, scripted)
                    require(row["passed"], "failed reference")

            with_examples(directory, task, check)
            count += len(DEFAULT_ARMS)
    print(f"Native fixture: {count} trials replayed, no API calls")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    require(not os.environ.get("BENCH_MODEL_API_KEY"), "preflight must run without credentials")
    controls(args.directory)
