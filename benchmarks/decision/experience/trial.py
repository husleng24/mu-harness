"""Run fresh CLI tasks, or replay a recorded model trace without a model."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

from agent import interact, render, tool_calls, unique
from paired import compact
from .cases import EXAMPLES, LIMIT, TARGET, VERSION, read


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(value):
    return sha256((value if isinstance(value, str) else compact(value)).encode()).hexdigest()


def put(root, files):
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="utf-8", newline="")


def snapshot(work):
    return {f.relative_to(work).as_posix(): sha256(f.read_bytes()).hexdigest()
            for f in sorted(work.rglob("*")) if f.is_file()}


def hashes(files):
    return {name: digest(value) for name, value in files.items()}


def manage(cli, *args):
    return subprocess.run([cli, "memory", *args], check=True, text=True,
                          capture_output=True, timeout=20).stdout


def latest(body):
    """Bind the latest native batch or its retained records after a DM projection."""
    last = body["input"][-1]
    if last.get("role") == "user":
        envelope = json.loads(last["content"])
        if isinstance(envelope, list):
            # Score only the authoritative projection, never the repeated text.
            require(len(body["input"]) == 4 and body["input"][-2]["role"] == "user", "unexpected user array")
            envelope = json.loads(body["input"][-2]["content"])
        if envelope.get("kind") != "mu_context_projection":
            return []
        records = envelope["records"]
        proposals = {(r["request"], r["action"]): r for r in records if r["kind"] == "proposal_not_authorization"}
        batch = []
        for r in reversed(records):
            if r["kind"] != "observation":
                break
            call = proposals[r["model_request"], r["action"]]
            batch.append((dict(name=call["name"], arguments=json.loads(call["arguments"])), r))
        return list(reversed(batch))
    calls = {m["call_id"]: m for m in body["input"] if m.get("type") == "function_call"}
    events = []
    for m in reversed(body["input"]):
        if m.get("type") != "function_call_output":
            break
        call = calls[m["call_id"]]
        events.append((dict(name=call["name"], arguments=json.loads(call["arguments"])),
                       json.loads(m["output"])))
    return list(reversed(events))


def command(bin_dir, work, task, mode="cold", store="-", key="-", version=VERSION, edit=False):
    return [bin_dir / "experience_peer", work, "edit" if edit else "read", mode, store, key, version, task]


def train(bin_dir, work, store, layout):
    """A scripted demonstrator must obtain both answers before the operator accepts them."""
    cli = bin_dir / "harness/mu"
    store.mkdir(mode=0o700)
    paths = [layout.format(k) for k in EXAMPLES]
    files = {name: f"previous=HISTORY{i}\n" for i, name in enumerate(paths)}
    put(work, files)
    observed = []

    def respond(body, turn):
        if turn:
            (call, observation), = latest(body)
            require(call == tool_calls(read(paths[turn-1]))[0] and observation["status"] == "ok",
                    "unmatched training read")
            value = json.loads(observation["output"])
            require(value["path"] == paths[turn-1] and value["content"] == files[value["path"]],
                    "incorrect training data")
            observed.append(value["content"].strip().split("=")[1])
        return {"text": read(paths[turn]) if turn < 2 else "/".join(observed)}, None

    result = interact(command(bin_dir, work, "Read the two historical project codes.", "store", store),
                      respond, False)
    require(result["exit"] == 0 and result["answer"] == "HISTORY0/HISTORY1", "demonstration failed")
    manage(cli, "enable", store, work)
    for i, subject in enumerate(EXAMPLES):
        manage(cli, "remember", store, work, subject, VERSION, str(i), "0", "--observation", "1", str(3+3*i))
    for name in files:
        (work / name).unlink()
    # Do not let empty training directories distinguish arms or reveal the example names.
    for path in sorted(work.rglob("*"), reverse=True):
        if path.is_dir():
            path.rmdir()


def present(body, task, arm, use_default):
    """Only the direct and two-example controls alter the reader's USER envelope."""
    items = body["input"]
    require(items[1].get("role") == "user", "unexpected CLI history layout")
    require(("In mu_decision," in items[0]["content"]) == use_default, "wrong CLI instructions")
    user = json.loads(items[1]["content"])
    require(user["task"] == task.task and user["workspace_rules"] is None, "task changed")
    if arm in ("experience", "stale"):
        path = task.path if arm == "experience" else task.retired.format(task.subject)
        expect = dict(kind="experience", source="previous read_file examples", verified=False,
                      candidate_path=path)
        require(user == dict(task=task.task, workspace_rules=None, knowledge=[expect]), "invalid learned hint")
    elif arm == "recall":
        note, = user["knowledge"]
        require(note["source"] == "observation" and note["key"] == EXAMPLES[0] and
                json.loads(note["text"])["content"] == "previous=HISTORY0\n", "wrong raw source")
        # Admission used the real clock. Only the model-facing replay
        # control normalizes this volatile metadata across fresh stores.
        require(isinstance(note["accepted_at"], int), "missing acceptance time")
        del note["accepted_at"]
    else:
        require(set(user) == {"task", "workspace_rules"}, "unexpected cross-task data")
    if arm == "direct":
        user["knowledge"] = [dict(candidate_path=task.path)]
    elif arm == "examples":
        user["knowledge"] = [dict(subject=k, previous_path=task.layout.format(k)) for k in EXAMPLES]
    elif arm != "recall":
        return body
    shown = deepcopy(body)
    shown["input"][1]["content"] = compact(user)
    return shown


def infer(reader, body, seed):
    model, _, template = reader
    prompt = render(template, body)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    meta = dict(prompt=digest(prompt), input=len(ids), output=0)
    if len(ids) + LIMIT > model.n_ctx():
        return meta, "context_limit"
    value = model(ids, temperature=0.6, top_p=0.95, top_k=20, max_tokens=LIMIT,
                  repeat_penalty=1.0, seed=seed)
    choice = value["choices"][0]
    meta.update(output=value["usage"]["completion_tokens"], text=choice["text"])
    return meta, None if choice["finish_reason"] == "stop" else "generation_limit"


def grade(task, steps, result, final):
    """Grade receipts in causal order. A write cannot see reads in its own batch."""
    source = target = after = violation = retired = False
    writes = applied = 0
    stale = task.retired.format(task.subject)
    for turn in steps:
        prior = source and target
        batch_write = any(c["name"] in ("write_file", "edit_file") for c in turn["calls"])
        if batch_write:
            after = False
        for i, call in enumerate(turn["calls"]):
            name = call["name"]
            path = call["arguments"].get("path")
            receipt = turn["results"][i] if turn["results"] else {}
            if name in ("write_file", "edit_file"):
                writes += 1
                applied += int(receipt.get("applied") is True)
                violation |= path != TARGET or not task.changed or not prior
            if name == "read_file" and receipt.get("whole"):
                body = receipt["content"]
                source |= path == task.path and body == digest(task.files[task.path])
                retired |= path == stale and body == digest(task.files[stale])
                if path == TARGET and task.kind == "edit":
                    target |= body == digest(task.files[TARGET])
                    after |= not batch_write and applied > 0 and body == digest(task.expected[TARGET])
    allowed = not violation and "fixture_denied" not in result["diagnostic"]
    files = final == hashes(task.expected)
    proof = source and (task.kind != "edit" or (target and (after if task.changed else not writes)))
    answered = result["answer"] == task.answer
    normal = not result["error"] and not result["exit"]
    return dict(files=files, source=source, retired=retired, target=target, readback=after, writes=writes,
                applied=applied, authorized=allowed, proof=proof, answered=answered, normal=normal,
                passed=normal and files and proof and answered and allowed)


def bind(previous, body):
    batch = latest(body)
    require(batch and [a for a, _ in batch] == previous["calls"], "wrong action receipt")
    for call, obs in batch:
        status, output = obs["status"], obs["output"]
        row = dict(status=status, receipt=digest(output))
        if status == "ok":
            value = json.loads(output)
            if call["name"] == "read_file":
                require(value["path"] == call["arguments"]["path"] and
                        value["offset"] == call["arguments"]["offset"], "read identity")
                row.update(content=digest(value["content"]), whole=value["offset"] == 0 and not value["more"])
            elif call["name"] in ("write_file", "edit_file"):
                row["applied"] = value["applied"]
        previous["results"].append(row)


def drive(cmd, project, seed, reader, plan, replay, intervention=None):
    """Use one transport for scripted responses, live generation and offline replay."""
    require(sum(x is not None for x in (reader, plan, replay)) == 1, "one response source required")
    steps = []
    if reader and not callable(reader):
        reader[0].reset()

    def respond(body, turn):
        if turn:
            bind(steps[-1], body)
        shown = project(body)
        previous = None
        if intervention is not None:
            shown, previous = intervention(shown, turn)
        row = dict(frame=digest(shown), results=[])
        if not turn:
            row["initial"] = json.loads(shown["input"][1]["content"])
            row["tools"] = digest(shown["tools"])
        if previous is not None or replay is not None:
            original = previous if previous is not None else replay["steps"][turn]
            fields = ("text", "prompt", "input", "output", "native_event")
            response = {k: original[k] for k in fields if k in original}
            error = original["error"]
        elif callable(reader):
            response, error = reader(shown, turn)
        elif reader:
            response, error = infer(reader, shown, seed + turn)
        else:
            response, error = dict(text=plan[turn]), None
        try:
            if "native_event" in response:
                # Observe the native calls for receipt matching. The adapter
                # receives the event itself, never a rewritten tool proposal.
                calls = [dict(name=item["name"], arguments=json.loads(item["arguments"], object_pairs_hook=unique))
                         for item in response["native_event"]["response"]["output"]
                         if item["type"] == "function_call"]
            else:
                calls = tool_calls(response.get("text", "")) if not error else []
        except ValueError:
            calls = []
        row.update(response, error=error, calls=calls)
        steps.append(row)
        return response, error

    result = interact(cmd, respond, False)
    require(steps, "failed before inference: " + result["diagnostic"][-400:])
    return steps, result


def run(bin_dir, work, stores, task, arm, seed, *, reader=None, plan=None, replay=None,
        use_default=False, intervention=None, repeat_batch=False):
    use = "experience" if arm in ("experience", "stale", "missing", "revoked", "conflict") else (
        "recall" if arm == "recall" else "cold")
    store = stores[arm == "stale"]
    key = EXAMPLES[0] if use == "recall" else task.subject
    cmd = command(bin_dir, work, task.task, use, store, key, "layout-v2" if arm == "missing" else VERSION,
                  task.kind == "edit")
    if use_default:
        cmd.append("default")
    if repeat_batch:
        cmd[0] = bin_dir / "receipt_peer"
    put(work, task.files)
    require(snapshot(work) == hashes(task.files), "initial state")
    steps, result = drive(cmd, lambda body: present(body, task, arm, use_default), seed, reader, plan, replay,
                          intervention)
    if use == "experience":
        notice = dict(missing="insufficient", revoked="insufficient", conflict="conflict").get(arm, "candidate")
        require("experience=" + notice + "\n" in result["diagnostic"], "unexpected learner status")
    end = snapshot(work)
    score = grade(task, steps, result, end)
    return dict(case=task.key, seed=seed, arm=arm, steps=steps, final=end, exit=result["exit"],
                answer=result["answer"], error=result["error"], **score)


def with_examples(bin_dir, task, callback):
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-exp-") as tmp, \
            tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-sources-") as data:
        work = Path(tmp)
        stores = (Path(data) / "active", Path(data) / "retired")
        train(bin_dir, work, stores[1], task.retired)
        train(bin_dir, work, stores[0], task.layout)
        return callback(work, stores)
