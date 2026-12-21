"""Re-execute the first three public action batches. Vary only the last exchange's presentation."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import reply
from paired import compact
from experience.audit import independent_score, lines
from experience.cases import case, read
from experience.flash import LIMIT, MAX_REQUESTS, MODEL, Meter, billable_usage, fixture, packet, verify
from experience.trial import digest, latest, require, run, with_examples

BOUNDARY = 3
CONDITIONS = ("text", "native")


def exchange(body):
    """Use only a completed batch from the live Host. No actions are submitted by this conversion."""
    items = body["input"]
    view = json.loads(items[-1]["content"])
    require(len(items) == 3 and items[-1]["role"] == "user" and view["kind"] == "mu_context_projection",
            "not a fresh projection")
    calls, outputs = [], []
    for action, result in latest(body):
        rid, aid = result["model_request"], result["action"]
        source, = [r for r in view["records"] if r["kind"] == "proposal_not_authorization"
                   and r["request"] == rid and r["action"] == aid]
        link = f"mu_{rid}_{aid}"
        calls.append(dict(type="function_call", id="fc_"+link, call_id=link, name=action["name"],
                          arguments=source["arguments"]))
        encoded = compact({k: result[k] for k in ("status", "output")})
        outputs.append(dict(type="function_call_output", call_id=link, output=encoded))
    require(calls, "empty tool batch")
    return calls + outputs


def continuation(directory, work, stores, task, parent, condition, meter):
    evidence = {}
    history = parent["steps"]
    arm = parent["arm"]

    def project(body, turn):
        if turn == 0:
            require(digest(body) == history[0]["frame"], "different initial task or tools")
        if 0 < turn <= BOUNDARY:
            batch = latest(body)
            step = history[turn-1]
            require([c for c, _ in batch] == step["calls"] and
                    [(r["status"], digest(r["output"])) for _, r in batch] ==
                    [(r["status"], r["receipt"]) for r in step["results"]], "changed CLI receipt")
        if turn < BOUNDARY:
            # The service's opaque item IDs were discarded at export. Assign
            # local IDs and replay only the actual proposals against fresh files.
            actions = history[turn]["calls"]
            text = "".join("<tool_call>"+compact(c)+"</tool_call>" for c in actions)
            event = reply(text, turn+1)
            for item, action in zip(event["response"]["output"], actions, strict=True):
                # The CLI preserves the original argument JSON inside its
                # record, including the spaces in a standard JSON encoding.
                item["arguments"] = json.dumps(action["arguments"])
            return body, dict(native_event=event, error=None)
        items = exchange(body)
        if turn == BOUNDARY:
            require(digest(body) == history[turn]["frame"] and
                    digest(packet(body, task).decode()) == history[turn]["prompt"], "unmatched original projection")
            evidence.update(frame=digest(body), batch=digest(items))
        if condition == "revision":
            view = json.loads(body["input"][-1]["content"])
            extra = [dict(role="user", content=compact(dict(source_revision=view["source_revision"])))]
        elif condition == "text":
            extra = [dict(role="user", content=compact(items))]
        else:
            require(condition == "native", "unknown presentation")
            extra = items
        return dict(body, input=body["input"] + extra), None

    def reader(shown, turn):
        require(BOUNDARY <= turn < 8, "attempt outside continuation")
        return meter.request(shown, turn, task, arm+"/"+condition)

    args = (directory, work, stores, task, arm, 0)
    row = run(*args, reader=reader, use_default=True, intervention=project)
    require(len(row["steps"]) > BOUNDARY and row["steps"][BOUNDARY]["prompt"] != history[BOUNDARY]["prompt"],
            "missing intervention")
    independent_score(task, row)
    check = run(*args, replay=row, use_default=True, intervention=project)
    require(row == check, "replay discrepancy")
    for step in row["steps"]:
        step.pop("native_event", None)
    return dict(condition=condition, parent=digest(parent), origin=evidence, **row)


def schedule(original, previous):
    used = sum(len(r["steps"]) for r in original)
    require(used == 315, "wrong original ledger")
    if previous is None:
        eligible = [r for r in original if len(r["steps"]) > BOUNDARY]
        require(len(eligible) == 26, "incomplete projected cohort")
        modes = CONDITIONS
    else:
        used += sum(len(r["steps"])-BOUNDARY for r in previous)
        eligible = [r for r in original if len(r["steps"]) == 8 and r["exit"] and not r["error"]]
        require(len(eligible) == 24 and used == 453, "wrong control cohort or ledger")
        modes = ("revision",)
    require(used+len(eligible)*len(modes)*(8-BOUNDARY) <= MAX_REQUESTS, "budget exceeded")
    return eligible, modes, used


def verify_continuations(original, out, model, previous=None):
    """Bind new outcomes to the untouched parent and the remaining paid allowance."""
    eligible, modes, used = schedule(original, previous)
    parents = {digest(r): r for r in eligible}
    expected = {(k, mode) for k in parents for mode in modes}
    events = lines((out / "usage.jsonl").read_bytes())
    rows = lines((out / "trials.jsonl").read_bytes())
    pairs = {r["parent"]: r["origin"] for r in previous or ()}
    cost = 0
    for r in rows:
        key, mode = r["parent"], r["condition"]
        expected.remove((key, mode))
        parent = parents[key]
        require(r["model"] == model and r["case"] == parent["case"] and r["arm"] == parent["arm"] and
                BOUNDARY < len(r["steps"]) <= 8, "incorrect trial attribution")
        require(r["origin"]["frame"] == parent["steps"][BOUNDARY]["frame"] and
                pairs.setdefault(key, r["origin"]) == r["origin"], "inconsistent fork")
        independent_score(case(int(r["case"][:2]), r["case"][-1]), r)
        for turn, step in enumerate(r["steps"]):
            if turn < BOUNDARY:
                before = parent["steps"][turn]
                require(all(step[k] == before[k] for k in ("results", "calls")) and "prompt" not in step,
                        "inconsistent prefix")
                continue
            attempt, event = events[2*cost:2*cost+2]
            cost += 1
            require(attempt == {"attempt": cost} and event["request"] == cost and event["status"] == 200 and
                    (event["case"], event["arm"], event["turn"]) == (r["case"], r["arm"]+"/"+mode, turn) and
                    event["cap"] == LIMIT and event["output"] <= LIMIT and billable_usage(event) and
                    all(event[k] == step[k] for k in ("input", "output", "prompt")), "usage mismatch")
    require(not expected and len(events) == 2*cost and used+cost <= MAX_REQUESTS, "incomplete continuation ledger")
    return rows


def experiment(directory, source, out, roles=None, transport=None):
    original = verify(source, MODEL)
    previous = verify_continuations(original, roles, MODEL) if roles else None
    eligible, modes, used = schedule(original, previous)
    prior = {s["prompt"] for r in original+(previous or []) for s in r["steps"] if "prompt" in s}
    counts = {mode: 0 for mode in modes}

    def send(data):
        require(len(meter.attempts) + used <= MAX_REQUESTS and digest(data.decode()) not in prior,
                "budget or repeated parent request")
        if transport:
            return transport(data)
        # Use every possible slot in the script to check the worst-case bound.
        return 200, fixture(read("index.txt"), len(meter.attempts)+50)

    with (out / "usage.jsonl").open("x") as log, (out / "trials.jsonl").open("x") as stream:
        meter = Meter(log, send)
        for index, parent in enumerate(eligible):
            task = case(int(parent["case"][:2]), parent["case"][-1])
            order = modes[::-1] if index % 2 else modes

            def collect(work, stores):
                pair = []
                for mode in order:
                    row = continuation(directory, work, stores, task, parent, mode, meter)
                    pair.append(row)
                    counts[mode] += int(row["passed"])
                    print(compact(dict(model=MODEL if transport else "fixture", revision=os.environ["GITHUB_SHA"],
                                       **row)), file=stream, flush=True)
                if len(pair) == 2:
                    first, second = pair
                    require(first["origin"] == second["origin"] and
                            first["steps"][:BOUNDARY] == second["steps"][:BOUNDARY] and
                            first["steps"][BOUNDARY]["prompt"] != second["steps"][BOUNDARY]["prompt"],
                            "unmatched intervention")
            with_examples(directory, task, collect)
            print(task.key, parent["arm"], "requests", len(meter.attempts), flush=True)
    verify_continuations(original, out, MODEL if transport else "fixture", previous)
    require(transport or len(meter.attempts) == (120 if roles else 260), "unexpected scripted continuation length")
    print("matched", len(eligible), "delivered", counts, "cumulative requests", used + len(meter.attempts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--roles", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    key = os.environ.pop("BENCH_MODEL_API_KEY", "").strip()
    if args.live:
        from runner import post
        require(key and os.environ.get("GITHUB_REF") == "refs/heads/bench/experience-revision-01" and
                os.environ.get("GITHUB_EVENT_NAME") == "push" and os.environ.get("GITHUB_RUN_ATTEMPT") == "1" and
                os.environ.get("GITHUB_REPOSITORY") == "husleng24/mu-harness" and
                os.environ.get("GITHUB_ACTOR") == "husleng24" and
                json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["created"] is True,
                "unauthorized metered run")
        experiment(args.directory, args.source, args.out, args.roles, lambda data: post(key, data, "codex"))
    else:
        require(not key, "preflight must run without credentials")
        experiment(args.directory, args.source, args.out, args.roles)
