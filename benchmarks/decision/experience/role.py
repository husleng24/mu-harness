"""Re-execute the first three public action batches. Vary only the last exchange's presentation."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import reply
from paired import compact
from experience.audit import independent_score
from experience.cases import case, read
from experience.flash import MAX_REQUESTS, MODEL, Meter, fixture, packet, verify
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
            same = digest(body) == history[turn]["frame"]
            require(same == (digest(packet(body, task).decode()) == history[turn]["prompt"]),
                    "native and CLI input comparison disagree")
            evidence.update(frame=digest(body), identical=same, batch=digest(items))
        extra = [dict(role="user", content=compact(items))] if condition == "text" else items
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


def experiment(directory, source, out, transport=None):
    original = verify(source, MODEL)
    used = sum(len(r["steps"]) for r in original)
    eligible = [r for r in original if len(r["steps"]) > BOUNDARY]
    require(used == 315 and len(eligible) == 26 and
            used+len(eligible)*len(CONDITIONS)*(8-BOUNDARY) <= MAX_REQUESTS, "unexpected cohort or cost")
    prior = {s["prompt"] for r in original for s in r["steps"]}
    counts = {mode: 0 for mode in CONDITIONS}
    matched = 0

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
            order = CONDITIONS[::-1] if index % 2 else CONDITIONS

            def collect(work, stores):
                pair = []
                for mode in order:
                    row = continuation(directory, work, stores, task, parent, mode, meter)
                    pair.append(row)
                    counts[mode] += int(row["passed"])
                    print(compact(dict(model=MODEL if transport else "fixture", revision=os.environ["GITHUB_SHA"],
                                       **row)), file=stream, flush=True)
                first, second = pair
                require(first["origin"] == second["origin"] and
                        first["steps"][:BOUNDARY] == second["steps"][:BOUNDARY] and
                        first["steps"][BOUNDARY]["prompt"] != second["steps"][BOUNDARY]["prompt"],
                        "unmatched intervention")
                return first["origin"]["identical"]

            match = with_examples(directory, task, collect)
            matched += int(match)
            print(task.key, parent["arm"], "matched", match, "requests", len(meter.attempts), flush=True)
    require(transport or len(meter.attempts) == 260, "unexpected scripted continuation length")
    print("matching original projections", matched, "/", len(eligible), "delivered", counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and
            not os.environ.get("BENCH_MODEL_API_KEY"), "hosted preflight without credentials only")
    experiment(args.directory, args.source, args.out)
