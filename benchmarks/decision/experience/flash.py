"""Check native Responses and replay each public trial through the same CLI."""
from argparse import ArgumentParser
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "live")]
from agent import reply, unique
from paired import compact
from runner import LIMIT as BODY_CAP, billable_usage, post
from experience.cases import DEFAULT_ARMS, DESIGNS, LIMIT, case
from experience.review import synthetic
from experience.trial import require, run, with_examples

MODEL = "deepseek-flash"
TOOLS = {"find_paths", "search_text", "read_file", "read_evidence", "write_file", "edit_file"}
INDICES = tuple(range(1, len(DESIGNS) + 1))
MAX_REQUESTS = 576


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


class Meter:
    """Reserve each unique trial step once, before its single transport attempt."""
    def __init__(self, log, send):
        self.log = log
        self.send = send
        self.attempts = set()

    def request(self, body, turn, task, arm):
        data = packet(body, task)
        key = task.key, arm, turn
        require(0 <= turn < 8 and key not in self.attempts and len(self.attempts) < MAX_REQUESTS,
                "request cap or duplicate attempt")
        self.attempts.add(key)
        event = dict(request=len(self.attempts), case=task.key, arm=arm, turn=turn, cap=LIMIT, bytes=len(data),
                     prompt=sha256(data).hexdigest())
        print(compact(dict(attempt=event["request"])), file=self.log, flush=True)
        start = time.monotonic()
        try:
            if self.send is None:
                status, raw = 200, fixture(task.reference()[turn], turn)
            else:
                status, raw = self.send(data)
            event.update(status=status)
            require(status == 200, f"Provider HTTP status {status}")
            return decode(raw, event)
        except (OSError, http.client.HTTPException):
            raise RuntimeError("Provider transport failure, no retry") from None
        finally:
            event["seconds"] = round(time.monotonic() - start, 3)
            print(compact(event), file=self.log, flush=True)


def study(directory, out, send=None):
    require(len(INDICES)*2*len(DEFAULT_ARMS)*8 == MAX_REQUESTS, "unexpected study size")
    model = MODEL if send else "fixture"
    starts, scores = {}, {}
    with (out / "usage.jsonl").open("x") as log, (out / "trials.jsonl").open("x") as trials:
        meter = Meter(log, send)
        for index in INDICES:
            for side in ("AB" if index % 2 else "BA"):
                task = case(index, side)
                offset = (index + int(side == "B")) % len(DEFAULT_ARMS)

                def collect(work, stores):
                    for arm in DEFAULT_ARMS[offset:] + DEFAULT_ARMS[:offset]:
                        row, score = compare(directory, task, work, stores, arm,
                                             lambda body, turn: meter.request(body, turn, task, arm))
                        prompt = row["steps"][0]["prompt"]
                        require(starts.setdefault((index, arm), prompt) == prompt, "unpaired initial request")
                        require(send is not None or row["passed"], "failed reference")
                        scores[task.key, arm] = score["passed"]
                        print(compact(dict(model=model, policy="decision", revision=os.environ["GITHUB_SHA"],
                                           **row)), file=trials, flush=True)

                with_examples(directory, task, collect)
                print(model, task.key, len(scores), len(meter.attempts), flush=True)
    require(len(scores) == 72 and len(starts) == 36, "incomplete trial matrix")
    verify(out, model)
    if send is None:
        require(len(meter.attempts) == 180, "unexpected fixture length")
    print(model, "trials", len(scores), "requests", len(meter.attempts), "cap", LIMIT)


def verify(out, model):
    """Check the disk ledger against every request in the public trace."""
    events = [json.loads(line, object_pairs_hook=unique) for line in (out / "usage.jsonl").read_text().splitlines()]
    rows = [json.loads(line, object_pairs_hook=unique) for line in (out / "trials.jsonl").read_text().splitlines()]
    expected = {(case(i, s).key, a) for i in INDICES for s in "AB" for a in DEFAULT_ARMS}
    count = 0
    for row in rows:
        key, arm = row["case"], row["arm"]
        expected.remove((key, arm))
        require(row["model"] == model and row["policy"] == "decision", "mixed cohort")
        synthetic("decision", model, row)
        for turn, step in enumerate(row["steps"]):
            attempt, event = events[2*count:2*count+2]
            count += 1
            require(attempt == {"attempt": count} and event["request"] == count and event["status"] == 200 and
                    (event["case"], event["arm"], event["turn"]) == (key, arm, turn) and
                    event["cap"] == LIMIT and event["output"] <= LIMIT and billable_usage(event) and
                    all(event[k] == step[k] for k in ("input", "output", "prompt")), "inconsistent request ledger")
    require(not expected and len(events) == 2*count and count <= MAX_REQUESTS, "incomplete ledger")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--live", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    # Child processes never inherit the transport credential.
    key = os.environ.pop("BENCH_MODEL_API_KEY", "").strip()
    if args.live:
        require(key and os.environ.get("GITHUB_REF") == "refs/heads/bench/experience-flash-01" and
                os.environ.get("GITHUB_EVENT_NAME") == "push" and os.environ.get("GITHUB_RUN_ATTEMPT") == "1" and
                os.environ.get("GITHUB_REPOSITORY") == "husleng24/mu-harness" and
                os.environ.get("GITHUB_ACTOR") == "husleng24" and
                json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["created"] is True,
                "unauthorized metered run")
        study(args.directory, args.live, lambda data: post(key, data, "codex"))
    else:
        require(not key, "preflight must run without credentials")
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
            study(args.directory, Path(tmp))
