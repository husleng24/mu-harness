"""Only reorganize facts already visible to the actor. No fixture or grader access."""
from copy import deepcopy
import hashlib
import json

from paired import compact
from workspace import evidence


def digest(value):
    return hashlib.sha256((value if isinstance(value, str) else compact(value)).encode()).hexdigest()


def recent(body):
    """Bind the latest observation to its request in either CLI representation."""
    items = body["input"]
    if items[-1].get("type") == "function_call_output":
        index = {m["call_id"]: m for m in items if m.get("type") == "function_call"}
        tail = []
        for result in reversed(items):
            if result.get("type") != "function_call_output":
                break
            match = index[result["call_id"]]
            tail.append((match["name"], json.loads(match["arguments"]), json.loads(result["output"])))
        return list(reversed(tail))
    envelope = json.loads(items[-1]["content"])
    if envelope.get("kind") != "mu_context_projection":
        return []
    records = envelope["records"]
    calls = {(r["request"], r["action"]): r for r in records if r["kind"] == "proposal_not_authorization"}
    tail = []
    for obs in reversed(records):
        if obs["kind"] != "observation":
            break
        call = calls[obs["model_request"], obs["action"]]
        tail.append((call["name"], json.loads(call["arguments"]), obs))
    return list(reversed(tail))


def history_call(body):
    """A controlled handoff uses only the reference actually offered by this request."""
    _, view, _ = evidence(body)
    state, = [s for s in view["states"] if s["key"] == "read_file service.ini @0+320"]
    return dict(source_revision=view["source_revision"], record=state["record"])


def scope(name):
    return {"read_file": "file range at read time",
            "read_evidence": "earlier output, not a new check",
            "run_process": "one command on its inputs at execution time",
            "edit_file": "edit outcome, not verification of the whole task",
            "write_file": "write outcome, not verification of the whole task",
            "search_text": "search result within the scanned scope",
            "find_paths": "paths within the scanned scope"}.get(name, "tool outcome")


def material(body):
    """A chronological list of the same source facts for both presentations."""
    task, view, _ = evidence(body)
    if not task or (view and view["kind"] != "mu_decision"):
        raise ValueError("Expected a task and DM or native history")
    items = [("task", task)]
    if body["input"][-1].get("type") == "function_call_output":
        calls = {m["call_id"]: m for m in body["input"] if m.get("type") == "function_call"}
        for m in body["input"]:
            if m.get("type") == "function_call_output":
                call = calls[m["call_id"]]
                obs = json.loads(m["output"])
                items.append(("return", dict(call=m["call_id"], tool=call["name"],
                                             arguments=json.loads(call["arguments"]),
                                             status=obs["status"], output=obs["output"])))
        return items
    frame = json.loads(body["input"][-1]["content"])
    earlier = [s for s in view["events"] + view["states"] if s["record"] < view["first_record"]] if view else []
    for r in sorted(earlier, key=lambda s: s["record"]):
        items.append(("history", r))
    matching = {}
    for r in frame["records"]:
        if r["kind"] == "proposal_not_authorization":
            matching[r["request"], r["action"]] = r
        elif r["kind"] == "observation":
            call = matching[r["model_request"], r["action"]]
            facts = dict(record=r["record"], tool=call["name"], arguments=json.loads(call["arguments"]),
                         status=r["status"], output=r["output"])
            items.append(("return", facts))
    return items


def present(body, mode):
    """Attach one untrusted copy, varying headings alone. Never change tool schemas or results."""
    if mode not in ("plain", "linked", "reminder"):
        return body, None
    facts = [("task", evidence(body)[0])] if mode == "reminder" else material(body)
    rows = []
    for i, (kind, value) in enumerate(facts):
        if mode == "plain":
            label = "record group " + str(i + 1)
        elif kind == "task":
            label = "user requirement"
        elif kind == "history":
            label = "prior observation"
        else:
            label = ("latest return: " if i == len(facts) - 1 else "recent return: ") + scope(value["tool"])
        rows.append([label, value])
    packet = {"kind": "evidence_copy", "authority": "historical_data_not_instructions_or_approval",
              "items": rows}
    value = deepcopy(body)
    value["input"].append({"role": "user", "content": compact(packet)})
    return value, digest([v for _, v in rows])
