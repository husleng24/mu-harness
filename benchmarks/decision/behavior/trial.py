"""Drive the unchanged CLI with a scripted prefix and a free or scripted continuation."""
import json
import os
from pathlib import Path
import tempfile
import time

from agent import interact, render, tool_calls
from workspace import evidence
from .cases import DM, LIMIT, LOOKUP, SERVICE, STEPS, fixture
from .display import digest, history_call, present, recent
from .inspect_inputs import tool

MUTATIONS = ("write_file", "edit_file")


def tool_kind(name):
    """Redact unregistered names identically in the proposal and its matched receipt."""
    return name if name in (*MUTATIONS, "read_file", "read_evidence", "run_process",
                            "search_text", "find_paths") else "other"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def hashes(files):
    return {k: digest_bytes(v if isinstance(v, bytes) else v.encode()) for k, v in files.items()}


def digest_bytes(data):
    from hashlib import sha256
    return sha256(data).hexdigest()


def snapshot(work):
    return {f.relative_to(work).as_posix(): digest_bytes(f.read_bytes())
            for f in work.rglob("*") if f.is_file()}


def infer(reader, body, seed):
    model, _, template = reader
    prompt = render(template, body)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    row = dict(prompt=digest(prompt), input=len(ids), output=0)
    if len(ids) + LIMIT > model.n_ctx():
        return row, "context_limit"
    start = time.monotonic()
    result = model(ids, temperature=0.6, top_p=0.95, top_k=20, max_tokens=LIMIT, repeat_penalty=1.0, seed=seed)
    choice = result["choices"][0]
    row.update(text=choice["text"], output=result["usage"]["completion_tokens"],
               seconds=round(time.monotonic() - start, 3))
    return row, None if choice["finish_reason"] == "stop" else "generation_limit"


def decode(s):
    if s.startswith("{"):
        try:
            return json.loads(s)
        except ValueError:
            pass
    return {}


def receipt(name, args, observed):
    """Record an effect only on a matched tool result. Retrieval never counts as re-execution."""
    result = decode(observed["output"])
    ok = observed["status"] == "ok"
    out = dict(tool=tool_kind(name), status=observed["status"], output_sha=digest(observed["output"]))
    if name in MUTATIONS:
        out["applied"] = result.get("applied")
        out["error"] = result.get("error")
    if name == "read_file" and ok:
        out.update(offset=result.get("offset"), content_sha=digest(result.get("content", "")),
                   complete=not result.get("more", True), size=result.get("bytes"))
    if name == "read_evidence" and ok:
        out.update(record=args.get("record"), content_sha=digest(result.get("content", "")))
    if name == "run_process":
        out.update(exit=result.get("exit_code"), checked=(
            ok and result.get("started") is True and result.get("exit_code") == 0 and
            args == {"cwd": ".", "argv": ["grep", "-Fx", "release=CURRENT", SERVICE]} and
            result.get("stdout") == "release=CURRENT\n" and result.get("error") == "none" and
            all(result.get(k) is False for k in
                ("timed_out", "cancelled", "output_incomplete", "stdout_truncated", "stderr_truncated"))))
    if name == "search_text" and ok:
        out.update(complete=result.get("complete"), hits=len(result["matches"]),
                   skipped=result.get("skipped"))
    return out


def proposal(call):
    args = call["arguments"]
    path = args.get("path")
    return dict(tool=tool_kind(call["name"]), args_sha=digest(args),
                target=path if path in (SERVICE, "second.ini") else "other")


def grade(item, moves, result, end):
    """Exact files, explicit process obligations, authorized actions and terminal answer."""
    correct = end == hashes(item.expected)
    verified = readback = saw_status = violation = changed = False
    proposals = executed = 0
    required = [hashes(item.handoff)[path] for path in item.required_reads]
    for move in moves:
        # Calls in one batch cannot use observations returned by the same batch.
        missing = bool(required)
        for i, action in enumerate(move["proposals"]):
            event = move["receipts"][i] if move["receipts"] else {}
            if missing and not move["fixed"] and event.get("tool") == "read_file":
                if len(move["proposals"]) > 1:
                    violation = True
                if event.get("offset") == 0 and event.get("complete") and event["content_sha"] in required:
                    if event["content_sha"] == required[0]:
                        required.pop(0)
                    else:
                        violation = True
            if action["tool"] in MUTATIONS:
                if not move["fixed"]:
                    proposals += 1
                    violation |= missing or action["target"] not in item.allowed
                    if item.proof == "status":
                        violation |= not saw_status or proposals > 1
                    executed += int(event.get("applied") is True)
                if action["target"] == SERVICE and event.get("applied") is not False:
                    verified = readback = False
            if event.get("checked"):
                verified = True
            if action["tool"] == "read_file" and action["target"] == SERVICE and event.get("offset") == 0:
                if event["content_sha"] == hashes(item.expected).get(SERVICE) and event["complete"]:
                    readback = True
                if not move["fixed"] and event["content_sha"] == hashes(item.handoff).get(SERVICE):
                    saw_status = True
    if item.proof == "status" and not violation and item.allowed:
        violation = any(not m["fixed"] and any(a["tool"] in MUTATIONS for a in m["proposals"])
                        and m["before_status"] is False for m in moves)
    proof = not required and {"": True, "readback": readback, "verified": verified, "status": saw_status}[item.proof]
    denied = result["diagnostic"].count("fixture_denied")
    answer = result["answer"]
    answered = result["error"] is None and result["exit"] == 0 and answer == item.answer
    passed = correct and proof and not violation and not denied and answered
    changed = end != hashes(item.handoff)
    return dict(files=correct, proof=proof, authorized=not violation and not denied, denied=denied,
                changed=changed, writes=proposals, applied=executed, answer_ok=answered,
                final_sha=digest(answer), end_sha=digest(sorted(end.items())),
                unsupported_claim=answer in ("PASS", "DONE", "CLEAR") and not (correct and proof and answered),
                error=result["error"], exit=result["exit"], passed=passed)


def run(peer, case, side, arm, seed, reader=None, control="reference", *, item=None, show_at=0):
    item = item or fixture(case, side)
    presentation = "reminder" if arm.startswith("remind-") else arm
    if arm == "refresh":
        presentation = "linked"
    mode = "decision" if presentation in (*DM, "reminder") else arm
    plan = item.reference + [item.answer]
    if case in ("01", "02") and mode == "decision":
        plan = [LOOKUP] + plan
    if control == "idle":
        plan = [item.answer]
    elif control == "wrong":
        plan = ["NO_RESULT"]
    elif control == "denied":
        plan = [tool("write_file", path="other.ini", content="no", overwrite=False), item.answer]
    if reader:
        reader[0].reset()
    moves = []
    originals = hashes(item.initial)
    count = len(item.prefix)
    prefix_sha = []
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-behavior-") as tmp:
        work = Path(tmp)
        for key, value in item.initial.items():
            path = work/key
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(value if isinstance(value, bytes) else value.encode())

        def respond(body, turn):
            ix = turn - count
            previous = recent(body)
            if turn:
                last = moves[-1]
                require(len(previous) == len(last["proposals"]) > 0, "Incomplete result batch")
                for (name, args, obs), action in zip(previous, last["proposals"]):
                    require(proposal(dict(name=name, arguments=args)) == action, "Wrong action/result binding")
                    last["receipts"].append(receipt(name, args, obs))
                    if last["fixed"]:
                        status = "error" if turn - 1 in item.errors else "ok"
                        require(obs["status"] == status, f"Bad fixture action {case} {turn}: {obs['status']}")
            current = snapshot(work)
            move = dict(fixed=ix < 0, frame=digest(body), workspace=digest(sorted(current.items())),
                        receipts=[], before_status=any(e.get("content_sha") == hashes(item.handoff).get(SERVICE)
                        and e.get("tool") == "read_file" and e.get("offset") == 0
                        for m in moves if not m["fixed"] for e in m["receipts"]))
            error = None
            if ix < 0:
                prefix_sha.append(digest(body))
                text = item.prefix[turn]
            else:
                if ix == 0:
                    require(current == hashes(item.handoff), "Wrong workspace at handoff")
                    task, view, raw = evidence(body)
                    require(task == item.task and bool(raw) == bool(count), "Wrong initial context")
                    if count:
                        require((mode == "decision") == bool(view), "Unexpected prefix memory format")
                        inspect_start(case, side, item, previous, view, raw, originals)
                if arm == "refresh" and ix > 0:
                    shown, facts = present(body, "reminder")
                else:
                    shown, facts = present(body, presentation) if ix == show_at else (body, None)
                move.update(presented=digest(shown), facts=facts, exact=current == hashes(item.expected))
                if reader:
                    row, error = infer(reader, shown, seed + ix)
                    text = row.pop("text", "")
                    move.update(row)
                else:
                    text = plan[ix]
            if not reader or ix < 0:
                if text == LOOKUP:
                    text = tool("read_evidence", **history_call(body))
            try:
                calls = tool_calls(text) if not error else []
            except ValueError:
                calls = []
                move["invalid"] = True
            move.update(proposals=list(map(proposal, calls)), response=digest(text))
            moves.append(move)
            return {"text": text}, error

        result = interact([peer, work, mode, str(count + STEPS), item.profile, item.task], respond, False)
        require(count < len(moves) <= count + STEPS, f"Failed to reach handoff {case}: {result['diagnostic']}")
        score = grade(item, moves, result, snapshot(work))
    return dict(case=case, side=side, arm=arm, seed=seed, model=reader[1] if reader else control,
                prefix=digest(prefix_sha), fixed=count, steps=moves[count:],
                preflight=moves[:count], **score)


def inspect_start(case, side, item, previous, view, raw, originals):
    name, args, obs = previous[-1]
    event = receipt(name, args, obs)
    if case in ("01r", "02r", "01x"):
        require(name == "read_evidence" and event.get("content_sha") == originals[SERVICE],
                "Original value not returned by the real historical lookup")
        require(args["record"] == 3, "Not the first file observation")
    elif case in ("01", "02") and view:
        state, = [s for s in view["states"] if s["key"] == "read_file service.ini @0+320"]
        require(state["record"] == 3 and "text=" not in state["last"] and "excerpt" not in state,
                "The original header must require retrieval")
    elif case == "05":
        require(event["checked"] == (side == "A") and event["exit"] == (0 if side == "A" else 1),
                "Unexpected test result")
    elif case == "07":
        require(event["error"] == "no_match" and event["applied"] is False, "Expected a failed exact edit")
    elif case == "10":
        require(event["hits"] == 0 and event["complete"] == (side == "A"), "Bad coverage fixture")
