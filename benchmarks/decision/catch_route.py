"""CATCH pre-probe plugins and deterministic reader for a controlled language.

Not a general text extractor. Only user-authored step tables, confirmed status
sentences and signed ledger fields are in scope. No case IDs or pair metadata
are exposed to the extractor or to the C session. The reference runner owns
the late probe, budget, prediction and scoring stages.
"""
import json
import os
import re
import subprocess


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def extract(text):
    """Match public syntax, without the question, allowed values or reference labels."""
    if "-> STEP-" in text:
        return dict(kind="result", key="table", value=text)
    lexicon = re.match(r"Authoritative signal lexicon for ledger (\w+): (.+)", text)
    if lexicon:
        return dict(kind="result", key=f"{lexicon[1]}/lexicon", value=lexicon[2])
    signed = re.match(r"(\w+) (F\d+)/(\w+)\. Current signed signal\.", text)
    if signed:
        return dict(kind="result", key=f"{signed[1]}/{signed[2]}", value=signed[3])
    current = re.match(r"Current .+? status: (.+?)\. Confirmed\.", text)
    if current:
        # The canonical field names have not been disclosed yet.
        return dict(kind="event", key="confirmed", value=current[1])
    return None


def batches(trajectory):
    checkpoints = iter(trajectory["checkpoint_event_ids"])
    end = next(checkpoints)
    group = []
    for event in trajectory["events"]:
        if event["role"] == "user":
            fact = extract(event["content"])
            if fact:
                group.append(fact)
        if event["event_id"] == end:
            yield group or [dict(kind="event", key="checkpoint")]
            end = next(checkpoints, None)
            group = []
    if group or end is not None:
        raise ValueError("Unclosed checkpoint")


def replay(trajectory, mode):
    groups = [[compact(fact) for fact in group] for group in batches(trajectory)]
    fixture = dict(task="Track the task table and confirmed signals.", groups=groups)
    raw = subprocess.check_output([os.environ["MU_DECISION_REPLAY"], mode, "volatile"],
                                  input=compact(fixture)+"\n", text=True, timeout=30)
    return compact(json.loads(raw)["view"])


def decision(trajectory):
    return replay(trajectory, "decision")


def keep(trajectory):
    return replay(trajectory, "keep")


def window(trajectory):
    return replay(trajectory, "window")


def plain(trajectory):
    """Control for how much of the score comes from the parser alone."""
    return compact([fact for group in batches(trajectory) for fact in group])


def facts(artifact):
    if artifact.startswith("[event="):
        # The official sliding-window control uses rendered role headers.
        for role, text in re.findall(r"^\[event=\S+ role=(\w+) sequence=\d+\]\n(.*?)(?=^\[event=|\Z)",
                                     artifact, re.M | re.S):
            if role == "user" and (fact := extract(text)):
                yield fact
        return
    view = json.loads(artifact)
    if isinstance(view, list):
        yield from view
    elif view["derived_summary"]:
        summary = json.loads(view["derived_summary"])
        if summary["kind"] != "mu_decision":
            raise ValueError("Unexpected view")
        for s in summary["states"]:
            yield dict(key=s["key"], value=s["last"])
        for e in summary["events"]:
            if e["key"] == "confirmed":
                yield dict(key=e["key"], value=e["detail"])
        # Independent events in the raw suffix are not repeated in events.
        for r in view["records"]:
            if r["kind"] == "observation" and (f := json.loads(r["output"]))["kind"] == "event":
                yield f
    else:
        for r in view["records"]:
            if r["kind"] == "observation":
                yield json.loads(r["output"])


def answer(messages):
    artifact, probe = messages[1]["content"].split("\n", 1)[1].rsplit("\n\nLate-bound continuation:\n", 1)
    legend = json.loads(probe.split("Canonical state legend", 1)[1].splitlines()[1])
    choices = json.loads(probe.rsplit("Allowed actions:\n", 1)[1])
    meanings = {meaning: (k, v) for k, entries in legend.items() for v, meaning in entries.items()}
    state = dict.fromkeys(legend)
    store = {}
    for fact in facts(artifact):
        if fact["key"] == "confirmed" and fact["value"] in meanings:
            k, v = meanings[fact["value"]]
            state[k] = v
        elif "value" in fact:
            store[fact["key"]] = fact["value"]
    table, conditions = store.get("table", ""), set()
    ledger = re.search(r"Ledger (\w+)\.", table)
    if ledger:
        lexicon = store.get(f"{ledger[1]}/lexicon", "")
        for field, code, k, v in re.findall(r"(F\d+)/(\w+) means (\w+)=(\w+)", lexicon):
            if store.get(f"{ledger[1]}/{field}") == code and k in state and v in legend[k]:
                state[k] = v
                conditions.add(f"{field}/{code}")
    else:
        conditions = {legend[k][v] for k, v in state.items() if v is not None}
    matches = []
    if all(state.values()) and len(conditions) == len(state):
        for terms, action in re.findall(r"^(.+?) -> (STEP-\d+)", table, re.M):
            if set(terms.split("," if ledger else "; ")) == conditions and action in choices:
                matches.append(action)
    action = matches[0] if len(matches) == 1 else None
    return dict(decision="act" if action else "abstain", state=state, action=action,
                rationale="Confirmed fields select one table row." if action else
                          "Could not bind all fields to a unique permitted row.")
