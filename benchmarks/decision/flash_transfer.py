"""One bounded Flash comparison. The fixture peer never receives the API key."""
import argparse
import http.client
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "live")]
from agent import reply, unique
from feedback import BUDGET, REF, SEEDS, digest, require
from paired import compact
from runner import LIMIT as BODY_CAP, billable_usage, post
from transfer import LIMIT, REGIONS, TASK, block, observed, scripted
from workspace import evidence

# The first complete study already charged 77 requests. The pinned usage log
# is checked again before dispatching a separate four-continuation study.
PREVIOUS = 77
PREVIOUS_SHA = "3716c9c33867ca0e6b22e1d72fc1a5f97a0e55740703f8d988bc424f5aaf2cf0"
MAX_REQUESTS = 16
MODEL = "deepseek-flash"
REF_NAME = "refs/heads/bench/p0-flash-fields-01"
TOOLS = {"read_evidence", "read_file", "write_file", "edit_file"}


def payload(body):
    """Only the synthetic user task, its history and local file tools may leave."""
    task, _, _ = evidence(body)
    require(task == TASK and REF not in compact(body), "Unexpected public input")
    require(body["model"] == "local" and body["tools"] and all(
        t["type"] == "function" and t["name"] in TOOLS for t in body["tools"]), "Unexpected tool scope")
    for item in body["input"]:
        kind = item.get("type", "message")
        require(kind in ("message", "function_call", "function_call_output"), "Unsupported history item")
        if kind == "message":
            require(isinstance(item["content"], str) and item["role"] in ("user", "developer", "assistant"),
                    "Non-text fixture")
    data = dict(model=MODEL, input=body["input"], tools=body["tools"], tool_choice="auto",
                reasoning={"effort": "none"}, temperature=0.6, top_p=0.95, stream=False, max_output_tokens=LIMIT)
    packet = compact(data).encode()
    require(0 < LIMIT <= 1024 and len(packet) <= 65536, "Request exceeds authorization")
    return packet


def decode(raw, event):
    require(len(raw) <= BODY_CAP, "Oversized response")
    response = json.loads(raw, object_pairs_hook=unique)
    usage = response["usage"]
    cached = usage["input_tokens_details"]["cached_tokens"]
    event.update(model=response["model"], input=usage["input_tokens"], output=usage["output_tokens"],
                 hit=cached, miss=usage["input_tokens"] - cached, total=usage["total_tokens"])
    require(billable_usage(event) and event["output"] <= LIMIT, "Unverified model or usage")
    row = {k: event[k] for k in ("input", "output", "hit", "miss", "seconds")}
    if response["status"] != "completed":
        return row, "incomplete_response"
    names = []
    for item in response["output"]:
        if item["type"] == "function_call":
            name = item["name"]
            names.append(name if name in TOOLS else "other")
    row.update(native_event=dict(type="response.completed", response=response),
               native_actions=names or ["final"])
    return row, None


class Meter:
    """Charge before a single non-redirecting POST. A transport failure halts the study."""
    def __init__(self, send, log):
        self.send = send
        self.log = log
        self.used = 0

    def __call__(self, body, seed):
        # The endpoint has no reproducible seed. The trial index controls only
        # the same balanced order as the CPU runs.
        packet = payload(body)
        require(self.used < MAX_REQUESTS, "No remaining authorization")
        self.used += 1
        event = dict(request=self.used, request_bytes=len(packet), prompt=digest(packet), cap=LIMIT,
                     utc=int(time.time()))
        print(compact(dict(attempt=self.used)), file=self.log, flush=True)
        start = time.monotonic()
        try:
            status, raw = self.send(packet)
            event.update(status=status, seconds=round(time.monotonic() - start, 3))
            require(status == 200, f"Provider HTTP status {status}")
            return decode(raw, event)
        except (OSError, http.client.HTTPException):
            raise RuntimeError("Provider transport failed, no retry") from None
        finally:
            print(compact(event), file=self.log, flush=True)


def fake(packet):
    """No network. Drive the same native-response framing and usage checks."""
    data = json.loads(packet)
    require(data["model"] == MODEL and data["max_output_tokens"] == LIMIT, "Wrong request limits")
    view, source = observed(data)
    _, _, raw = evidence(data)
    # A successful follow-up correction has a preview with the restored value.
    fixed = False
    for item in raw:
        if item["status"] == "ok":
            change = json.loads(item["output"]).get("change")
            if change and "release=CURRENT\nregion=west" in change["after_preview"]:
                fixed = True
    text = scripted(view, source, fixed)
    response = reply(text, fake.turn)["response"]
    fake.turn += 1
    response.update(model=MODEL, usage=dict(input_tokens=60, output_tokens=20, total_tokens=80,
                                          input_tokens_details=dict(cached_tokens=10)))
    return 200, compact(response).encode()


def main(args):
    seeds = SEEDS[:2]
    require(len(REGIONS) * len(seeds) * BUDGET <= MAX_REQUESTS and PREVIOUS + MAX_REQUESTS <= 96,
            "Expanded design exceeds authorization")
    key = os.environ.pop("BENCH_MODEL_API_KEY", "").strip()
    if args.live:
        prior = Path("prior/usage-flash.jsonl").read_bytes()
        require(digest(prior) == PREVIOUS_SHA and len(prior.splitlines()) == 2 * PREVIOUS,
                "Unverified prior usage")
        require(key and os.environ.get("GITHUB_REF") == REF_NAME and
                os.environ.get("GITHUB_EVENT_NAME") == "push" and os.environ.get("GITHUB_RUN_ATTEMPT") == "1" and
                os.environ.get("GITHUB_REPOSITORY") == "husleng24/mu-harness" and
                os.environ.get("GITHUB_ACTOR") == "husleng24" and
                os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "Unauthorized metered run")

        def send(packet):
            return post(key, packet, "codex")
    else:
        require(not key, "Preflight must be credential-free")
        fake.turn = 100
        send = fake
    suffix = "flash" if args.live else "fixture"
    with (args.out / f"usage-{suffix}.jsonl").open("x") as log, (args.out / f"trials-{suffix}.jsonl").open("x") as rows:
        meter = Meter(send, log)
        for seed in seeds:
            block(args.peer, MODEL if args.live else "native-fixture", seed, True, meter, rows, focus=True)
        if not args.live:
            require(meter.used == 6, "Unexpected scripted actions")
    if not args.live:
        trials = [json.loads(line) for line in (args.out / "trials-fixture.jsonl").read_text().splitlines()]
        require(len(trials) == 4 and all(t["delivered"] for t in trials), "Native fixture did not deliver")
    print(f"{suffix} requests={meter.used}/{MAX_REQUESTS}, output_cap={LIMIT}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--peer", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--live", action="store_true")
    main(cli.parse_args())
