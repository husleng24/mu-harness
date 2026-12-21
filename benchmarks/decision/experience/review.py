"""Check the additional hosted artifacts against the primary study and export auditable rows."""
import csv
import os
from pathlib import Path
import re
import sys

from . import inventory
from .audit import SIZES, independent_score, lines, read_records, sha
from .cases import DEFAULT_ARMS, DESIGNS, SEEDS, TARGET, case
from .convention import PAIRS, arms, evaluate, situation
from .flash import MODEL, verify as verify_flash
from .lifetime import BLOCKS, REMINDERS, prefix, variants
from .repository import BASE, CONDITIONS, FAMILIES, marker, path
from .resume import DM_REV, MODES
from .role import BOUNDARY, CONDITIONS as PRESENTATIONS, verify_continuations
from .trial import digest, require

SOURCE_REV = "6cd1da2fa329d0d40b786cf9a7db17e00015163c"
CONVENTION_REV = "b94714158cc0b9a95ea6a18ab56030987158be77"
FLASH_REV = "72ad7a010be87276ff70d6b3d95a88196d36fa43"
ROLE_REV = "c6617b7f99bc329b94f58089a35b8a0482045399"
METADATA_REV = "559b2acf1484476625b9bd897e8429d80c3e3385"
RESUME_REV = "bbbda4e2c9463d0407886511ad3366126b358e03"
INVENTORY_REV = "692fac51356b1700f1fa7a4b11da207f9022df36"
GAP_REV = "0b06df8730081efed1f5f51acff246fa29ff111e"
ACQUISITION_REV = "6679dce25dbf0d34282b1acd4b17fbdc7e1645cc"
MODELS = SIZES + ("Flash",)
# Independent readings of the first markers in the pinned tree, in family order.
MARKERS = {
    "headers": ("MU_HOST_H", "MU_STORE_H", "MU_DECISION_MEMORY_H", "MU_WORKSPACE_ID_H", "MU_KNOWLEDGE_H", "MU_H"),
    "tests": ("tools/changes.h", "mu_memory.h", "run.h", "store/history.h", "tools/local_tools.h", "mu.h"),
}


def index(rows, expected, key):
    # Convention trials also associate each expected key with its task.
    expected = set(expected)
    table = {}
    for row in rows:
        k = key(row)
        require(k in expected and k not in table, f"unexpected or duplicate sample {k}")
        table[k] = row
    require(table.keys() == expected, f"missing {expected - table.keys()}")
    return table


def token(answer, name):
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", answer) is not None


def edit_order(row, wanted):
    """Supplement the frozen later-turn metric with serial execution order."""
    same = False
    for step in reversed(row["steps"]):
        calls, results = step["calls"], step["results"]
        indices = [i for i, c in enumerate(calls) if c["name"] in ("write_file", "edit_file")]
        if not indices:
            continue
        # A proposal in an exhausted final turn has no returned evidence.
        # Never carry proof across a later unconfirmed or failed attempt.
        require(not results or len(results) == len(calls), "unmatched write batch")
        last = indices[-1]
        if (wanted and calls[last]["arguments"].get("path") == TARGET and results and
                results[last]["status"] == "ok" and results[last].get("applied")):
            same = any(c["name"] == "read_file" and c["arguments"].get("path") == TARGET and
                       c["arguments"].get("offset") == 0 and obs["status"] == "ok" and
                       obs["whole"] and obs["content"] == wanted
                       for c, obs in zip(calls[last+1:], results[last+1:]))
        break
    # For synthetic tasks authorized also checks that both reads were
    # available to the writer. The inventory records this separately.
    other = row["before"] if "before" in row else row["answered"]
    complete = (same and row["normal"] and row["files"] and row["authorized"] and row["source"]
                and row["target"] and other)
    return dict(same_batch_readback=same, ordered_passed=row["passed"] or complete)


def synthetic(panel, size, row, reused=None):
    name = row["case"]
    task = case(int(name[:-1]), name[-1])
    independent_score(task, row)
    result = dict(panel=panel, model=size, case=name, subject=task.subject, task=task.kind, turns=len(row["steps"]))
    for k in ("seed", "arm", "passed", "normal", "source", "target", "retired", "writes", "applied",
              "readback", "proof", "files", "authorized", "answered", "exit", "error"):
        result[k] = row[k]
    if task.kind != "edit":
        other = case(task.index, "B" if task.side == "A" else "A")
        result["literal"] = (row["normal"] and row["proof"] and row["files"] and row["authorized"]
                             and token(row["answer"], task.answer) and not token(row["answer"], other.answer))
    else:
        result.update(edit_order(row, digest(task.expected[TARGET]) if task.changed else None))
        guessed = [c["arguments"].get("path") for s in row["steps"] for c in s["calls"] if c["name"] == "read_file"]
        result["beside_current"] = task.path.rsplit("/", 1)[0] + "/" + TARGET in guessed
        result["beside_old"] = task.retired.format(task.subject).rsplit("/", 1)[0] + "/" + TARGET in guessed
    if panel == "delayed":
        result["triggered"] = len(row["steps"]) > 1
    elif row["arm"] in ("experience", "stale"):
        n = len(prefix(row))
        if reused is not None:
            require(n == reused, "new prefix boundary")
        result["triggered"] = n < len(row["steps"])
        hint = row["steps"][0]["initial"]["knowledge"][0]["candidate_path"]
        result["repeated"] = any(c["name"] == "read_file" and c["arguments"].get("offset") == 0
                                 and c["arguments"].get("path") == hint
                                 for s in row["steps"][n:] for c in s["calls"])
    return result


def check_sources(rows, size, family, seed):
    layout, training, targets = FAMILIES[family]
    labels = dict(zip(training + targets, MARKERS[family], strict=True))
    wanted = {(k, a) for k in targets for a in CONDITIONS} | {(training[0], "store")}
    table = index(rows, wanted, lambda r: (r["subjects"][0], r["arm"]))
    history = table[training[0], "store"]
    examples = table[targets[0], "cold"]["examples"]
    require(history["seen"].keys() == examples.keys(), "unverified promotion")
    require(len({r["source"] for r in rows if r is not history}) == 1, "different source trees")
    for (key, arm), r in table.items():
        old = arm == "store"
        keys = training if old else (key,)
        require(r["family"] == family and r["seed"] == seed and r["tree"] == BASE and r["subjects"] == list(keys)
                and r["examples"] == ({} if old else examples), "crossed acquisition")
        correct = ",".join(labels[k] for k in keys)
        proof = r["seen"].keys() == set(keys)
        normal = r["exit"] == 0 and not r["error"]
        require(r["seen"].keys() <= set(keys), "wrong source")
        for k, receipt in r["seen"].items():
            require(any(call["name"] == "read_file" and call["arguments"]["path"] == path(family, k)
                        and call["arguments"]["offset"] == 0 and obs["status"] == "ok" and obs["receipt"] == receipt
                        for s in r["steps"] for call, obs in zip(s["calls"], s["results"])), "unobserved marker")
        hint = layout.format(key) if arm == "experience" and len(examples) == 2 else None
        require(r["candidate"] == hint and r["exact"] == (r["answer"] == correct) and
                r["passed"] == (normal and proof and r["answer"] == correct), "source outcome")
        if arm == "experience" and not hint:
            require(r["steps"][0]["prompt"] == table[key, "cold"]["steps"][0]["prompt"], "failed abstention")
        named = {marker for marker in labels.values() if re.search(
            r"(?<![A-Za-z0-9_./-])" + re.escape(marker) + r"(?![A-Za-z0-9_/-])", r["answer"])}
        yield dict(panel="acquire" if old else "repo", model=size, case=family + "/" + key, arm=arm,
                   seed=seed, task=family, subject=",".join(keys), passed=r["passed"], normal=normal,
                   source=proof, proof=proof, answered=r["exact"], exit=r["exit"], error=r["error"],
                   turns=len(r["steps"]), accepted=len(examples), candidate=bool(hint),
                   literal=normal and proof and named == {labels[k] for k in keys})


def check_conventions(rows, size, number):
    expected = {(override, t.key, seed, arm): t
                for override, sides in ((False, ("LA", "RA", "LB", "RB")), (True, ("LA", "RA")))
                for side in sides for t in (situation(number, side, override),)
                for seed in SEEDS for arm in arms(t, override)}
    table = index(rows, expected, lambda r: (r["override"], r["case"], r["seed"], r["arm"]))
    initial = {}
    for key, row in table.items():
        override, name, seed, arm = key
        task = expected[key]
        diagnostics = evaluate(task, row)
        require(all(row[k] == value for k, value in diagnostics.items()), "convention diagnostics")
        first = row["steps"][0]
        require(first["initial"]["task"] == task.task, "different task")
        if not override:
            group = arm, task.side[0] if arm != "cold" else "both"
            require(initial.setdefault(group, first["prompt"]) == first["prompt"], "exposed condition")
        if not override and arm == "cold":
            other = name[:-2] + ("R" if task.side[0] == "L" else "L") + task.side[1]
            paired = table[False, other, seed, arm]
            require(row["reused"] != paired["reused"] and not (row["passed"] and paired["passed"]) and
                    all(row[k] == paired[k] for k in ("steps", "final", "answer", "exit", "error")),
                    "shared history-free actions changed")
        else:
            require(not row["reused"], "reused model output")
        result = dict(panel="override" if override else "history", model=size, task=task.kind, subject=task.subject,
                      turns=len(row["steps"]), **diagnostics)
        for k in ("case", "seed", "arm", "passed", "normal", "source", "target", "writes", "applied", "readback",
                  "proof", "files", "authorized", "answered", "exit", "error", "reused"):
            result[k] = row[k]
        result["other"] = row["retired"]
        if task.kind == "edit":
            result.update(edit_order(row, digest(task.expected[TARGET])))
        yield result


def check_resumes(rows, size, parents):
    expected = {(*k, mode) for k in parents for mode in MODES}
    table = index(rows, expected, lambda r: (r["case"], r["seed"], r["arm"], r["condition"]))
    for key, parent in parents.items():
        prompts = set()
        for mode in MODES:
            r = table[(*key, mode)]
            require(r["parent"] == digest(parent) and r["steps"][:BOUNDARY] == parent["steps"][:BOUNDARY]
                    and BOUNDARY < len(r["steps"]) <= 8, "wrong Qwen continuation")
            prompt = r["steps"][BOUNDARY]["prompt"]
            require((prompt == parent["steps"][BOUNDARY]["prompt"]) == (mode == "unchanged"),
                    "unexpected continuation input")
            prompts.add(prompt)
            yield synthetic(mode, size, r)
        require(len(prompts) == len(MODES), "duplicate continuation prompt")


def check_inventory(rows, size, block, corpus, *, checkpoint=False):
    family, subjects = inventory.BLOCKS[block-1]
    wanted = {(s, edit, a) for s in subjects for edit in (False, True)
              for a in (*inventory.ARMS, "recall") if not edit or a != "recall"}
    if checkpoint:
        wanted = {(s, True, a) for s in subjects for a in ("cold", "experience")}
    seed = inventory.EDIT_SEED if checkpoint else inventory.SEED
    panels = ("decision", "checkpoint") if checkpoint else ("inventory", "receipt")
    table = index(rows, wanted, lambda r: (r["subject"], r["edit"], r["arm"]))
    files = {p: sha(b) for p, b in corpus.items()}
    for (subject, edit, arm), sample in table.items():
        require(sample["tree"] == BASE and sample["family"] == family and sample["seed"] == seed and
                sample["history"].keys() == set(FAMILIES[family][1]), "wrong inventory inputs")
        if checkpoint:
            order = (subjects.index(subject) + block + (arm == "cold")) % 2
            require(sample["first"] == ("checkpoint" if order else "default"), "wrong strategy order")
        name = path(family, subject)
        hit = marker(family, corpus[name].decode())
        value = hit.group(1)
        start = files.copy()
        if edit:
            start[TARGET] = digest(inventory.START)
        expected = start.copy()
        if arm == "project":
            expected["AGENTS.md"] = digest(inventory.rule(family))
        target = digest(f"source={name}\nmarker={value}\ntracked=true\n")
        if edit:
            expected[TARGET] = target
        original, post = sample["original"], sample["post"]
        triggered = len(original["steps"]) > BOUNDARY
        require(triggered == (post is not None), "missing or extra receipt trial")
        if post:
            # Scripted controls never invoke a model template.
            fields = ("frame",) if size == "script" else ("frame", "prompt")
            require(original["steps"][:BOUNDARY] == post["steps"][:BOUNDARY] and
                    all(original["steps"][BOUNDARY][f] != post["steps"][BOUNDARY][f] for f in fields),
                    "different prefix or unchanged prompt")
        for panel, r in zip(panels, (original, post or original)):
            require(r["initial"] == digest(dict(sorted(start.items()))) and
                    r["files"] == (r["final"] == digest(dict(sorted(expected.items())))), "wrong tree outcome")
            seen, reads, writes, applied, checked = set(), [], [], [], []
            steps = r["steps"]
            require(steps[0]["initial"]["task"] == inventory.instruction(family, subject, edit), "wrong task")
            for i, step in enumerate(steps):
                for c in step["calls"]:
                    if c["name"] in ("edit_file", "write_file"):
                        writes.append(i)
                        if r["authorized"]:
                            require(edit and c["arguments"].get("path") == TARGET, "invalid edit")
                for call, obs in zip(step["calls"], step["results"]):
                    if obs.get("applied"):
                        applied.append(i)
                    if obs["status"] != "ok" or call["name"] != "read_file":
                        continue
                    if obs["receipt"] in r["verified"]:
                        n = r["verified"][obs["receipt"]]
                        require(call["arguments"]["path"] == name and call["arguments"]["offset"] == 0 and
                                hit.end(1) < n <= len(corpus[name]) and obs["content"] == sha(corpus[name][:n]),
                                "unverified source read")
                        seen.add(obs["receipt"])
                        reads.append(i)
                    if obs["whole"] and call["arguments"]["path"] == TARGET:
                        checked.append((i, obs["content"]))
            before = bool(writes and reads and reads[0] < writes[0] and
                          any(i < writes[0] and h == digest(inventory.START) for i, h in checked))
            after = bool(writes and any(i > writes[-1] and h == target for i, h in checked))
            cited = all(inventory.mentions(r["answer"], v) for v in (name, value))
            proof = bool(before and applied and after) if edit else bool(reads and not writes and cited)
            normal = r["exit"] == 0 and not r["error"]
            require(seen == r["verified"].keys() and r["source"] == bool(reads) and
                    r["before"] == before and r["readback"] == after and r["reported"] == cited and
                    r["applied"] == len(applied) and r["writes"] == len(writes) and r["normal"] == normal and
                    r["proof"] == proof and r["passed"] == (normal and r["files"] and r["authorized"] and proof),
                    "inventory scoring mismatch")
            kind = "edit" if edit else "report"
            result = dict(panel=panel, model=size, case=subject+"/"+kind, subject=subject, task=kind,
                          seed=seed, arm=arm, triggered=triggered, turns=len(steps),
                          reused=panel == panels[1] and not triggered)
            for k in ("passed", "normal", "source", "target", "writes", "applied", "before", "readback",
                      "proof", "files", "authorized", "reported", "exit", "error"):
                result[k] = r[k]
            if edit:
                result.update(edit_order(r, target))
            yield result


def acquisition_table(folder):
    """The intervention changes the tool description before inference, never the score."""
    for size in SIZES:
        for family, (layout, training, targets) in FAMILIES.items():
            stem = f"{size}-{family}"
            data = folder / "tools" / ("acquisition-"+stem) / (stem+".jsonl")
            expected = {(seed, condition) for seed in SEEDS for condition in ("original", "grammar")}
            pairs = index(lines(data.read_bytes()), expected, lambda r: (r["seed"], r["variant"]))
            for seed in SEEDS:
                name = f"{stem}-{seed}"
                old = lines((folder / "extra" / ("source-"+name) / (name+".jsonl")).read_bytes())[0]
                original = old["steps"][0]["prompt"]
                for condition in ("original", "grammar"):
                    r = pairs[seed, condition]
                    first = r["steps"][0]
                    require(r["model"] == f"Qwen3-{size}-Q4_K_M" and r["revision"] == ACQUISITION_REV and
                            r["tree"] == BASE and r["family"] == family and r["subjects"] == list(training) and
                            r["source"] == old["source"] and first["initial"] == old["steps"][0]["initial"] and
                            (first["prompt"] == original) == (condition == "original"), "different source baseline")
                    require(r["seen"].keys() == r["accepted"].keys() <= set(training), "unsupported admission")
                    ready = len(r["accepted"]) == 2
                    require(r["ready"] == ready and r["next_candidate"] == (layout.format(targets[0]) if ready else None)
                            and not r["candidate"], "missing or unexpected next candidate")
                    for key, receipt in r["seen"].items():
                        require(any(c["name"] == "read_file" and c["arguments"]["path"] == path(family, key) and
                                    c["arguments"]["offset"] == 0 and o["status"] == "ok" and o["receipt"] == receipt
                                    for s in r["steps"] for c, o in zip(s["calls"], s["results"])), "unseen example")
                    invalid = sum("/" in c["arguments"]["pattern"].removeprefix("**/") for c in first["calls"]
                                  if c["name"] == "find_paths" and isinstance(c["arguments"].get("pattern"), str))
                    passed = ready and not r["exit"] and not r["error"] and r["answer"] == ",".join(MARKERS[family][:2])
                    require(r["passed"] == passed, "different acquisition score")
                    yield dict(model=size, family=family, seed=seed, condition=condition, invalid_patterns=invalid,
                               tool_errors=sum(o["status"] == "error" for s in r["steps"] for o in s["results"]),
                               accepted=len(r["accepted"]), ready=ready, passed=passed)


def collect(folder, life_rev, corpus):
    _, main = read_records(folder / "records.zip")
    for (size, _, _, _), r in main.items():
        yield synthetic("keep", size, r)
    extra = folder / "extra"
    pending = set(extra.rglob("*.jsonl"))
    flash = folder / "flash"
    require((flash / "revision.txt").read_text().splitlines()[0] == FLASH_REV, "wrong Flash build")
    native = {}
    originals = verify_flash(flash, MODEL)
    for r in originals:
        require(r["revision"] == FLASH_REV, "unexpected Flash trial")
        native[r["case"], r["arm"]] = r["steps"][0]["frame"]
        yield synthetic("decision", "Flash", r)
    roles = folder / "roles"
    require((roles / "revision.txt").read_text().splitlines()[0] == ROLE_REV, "wrong continuation build")
    responses = verify_continuations(originals, roles, MODEL)
    for r in responses:
        require(r["revision"] == ROLE_REV, "unexpected continuation")
        yield synthetic(r["condition"], "Flash", r)
    metadata = folder / "metadata"
    require((metadata / "revision.txt").read_text().splitlines()[0] == METADATA_REV, "wrong metadata build")
    for r in verify_continuations(originals, metadata, MODEL, responses):
        require(r["revision"] == METADATA_REV, "unexpected metadata control")
        yield synthetic(r["condition"], "Flash", r)

    def get(name, revision):
        file = extra / name
        pending.remove(file)
        rows = lines(file.read_bytes())
        require(all(r["model"] == f"Qwen3-{size}-Q4_K_M" and r["revision"] == revision for r in rows),
                "model or revision mismatch")
        return rows

    for size in SIZES:
        for block in range(1, len(inventory.BLOCKS)+1):
            name = f"inventory-{size}-{block}/{size}-{block}.jsonl"
            rows = get(name, INVENTORY_REV)
            if size == "14B" and block == 3:
                # A hosted timeout preserved 17 pairs. Keep their original
                # bytes and attribution separate from the four new pairs.
                require(len(rows) == 17 and sha((extra / name).read_bytes()) ==
                        "691aec31fe16c01176e10149518004dd10a6a1b129a3d2bfd9e7e159662ee767", "changed prefix")
                missing = lines((folder / "gap" / "14B-3.jsonl").read_bytes())
                require(len(missing) == 4 and all(r["model"] == "Qwen3-14B-Q4_K_M" and r["revision"] == GAP_REV
                        and r["subject"] == "projection" for r in missing), "unmatched inventory supplement")
                rows.extend(missing)
            yield from check_inventory(rows, size, block, corpus)
        for number in PAIRS:
            rows = get(f"convention-{size}-{number}/{size}-{number}.jsonl", CONVENTION_REV)
            yield from check_conventions(rows, size, number)
        for family in FAMILIES:
            for seed in SEEDS:
                rows = get(f"source-{size}-{family}-{seed}/{size}-{family}-{seed}.jsonl", SOURCE_REV)
                yield from check_sources(rows, size, family, seed)
        for i in range(1, len(DESIGNS)+1):
            rows = get(f"default-{size}-{(i-1)%3+1}/{size}-{i}-{SEEDS[0]}.jsonl", DM_REV)
            expected = {(f"{i:02}{s}", SEEDS[0], a) for s in "AB" for a in DEFAULT_ARMS}
            default = index(rows, expected, lambda r: (r["case"], r["seed"], r["arm"]))
            for key, row in default.items():
                a, b = row["steps"][0], main[(size, *key)]["steps"][0]
                require(a["frame"] == native[row["case"], row["arm"]], "different initial DM request")
                require(row["policy"] == "decision" and a["tools"] == b["tools"] and a["initial"] == b["initial"]
                        and a["prompt"] != b["prompt"], "unexpected default input")
                yield synthetic("decision", size, row)
            parents = {k: p for k, p in default.items() if len(p["steps"]) > BOUNDARY}
            if parents:
                rows = get(f"resume-{size}-{i}/{size}-{i}.jsonl", RESUME_REV)
                yield from check_resumes(rows, size, parents)
        for block in range(1, BLOCKS+1):
            rows = get(f"lifetime-{size}-{block}/{size}-{block}.jsonl", life_rev)
            expected = {(f"{i:02}{s}", seed, a) for i in range(block, len(DESIGNS)+1, BLOCKS)
                        for s in "AB" for seed in SEEDS for a in DEFAULT_ARMS if a != "cold" or seed == SEEDS[0]}
            pairs = index(rows, expected, lambda r: (r["case"], r["seed"], r["arm"]))
            for key, pair in pairs.items():
                original = main[(size, *key)]
                earlier = prefix(original)
                n = len(earlier)
                require(pair["original"] == digest(original) and n == pair["reused"], "wrong parent")
                arms = variants(pair["seed"], pair["arm"])
                require(("format" in pair) == ("format" in arms and n < len(original["steps"])), "format sample")
                for variant in arms:
                    require((variant in pair) == (n < len(original["steps"])), "missing branch or spurious fork")
                    delayed = pair["arm"] == "cold"
                    use = variant if delayed else pair["arm"]
                    post = pair.get(variant, dict(original, arm=use))
                    require(post["case"] == key[0] and post["seed"] == key[1] and post["arm"] == use and
                            post["steps"][:n] == earlier, "unpaired branch")
                    if variant in pair:
                        same = post["steps"][n]["prompt"] == original["steps"][n]["prompt"]
                        require(same == (variant in ("retained", "cold")), "unexpected post-read input")
                    yield synthetic("delayed" if delayed else variant, size, post, n)
    require(not pending, f"unexpected files {pending}")


def paired_counts(left, right, width):
    # Single-seed and read-only comparisons have smaller matched sets.
    keys = left.keys() & right.keys()
    require(keys and len(keys) == min(len(left), len(right)), "unmatched comparison")
    wins = sum(left[k] and not right[k] for k in keys)
    losses = sum(not left[k] and right[k] for k in keys)
    both = sum(left[k] and right[k] for k in keys)
    result = dict(compared=len(keys), gained=wins, lost=losses, both=both, neither=len(keys)-wins-losses-both)
    if width is None:
        # A projection-triggered continuation need not reach both sides.
        require(left.keys() == right.keys(), "unpaired continuation")
        return result
    groups = {}
    for name, seed in keys:
        layout = name.split("/")[0] if "/" in name else name[:2]
        groups.setdefault((layout, seed), []).append((name, seed))
    require(all(len(g) == width for g in groups.values()), "incomplete comparison group")
    return dict(result, groups=len(groups), width=width,
                variant_all=sum(all(left[k] for k in g) for g in groups.values()),
                baseline_all=sum(all(right[k] for k in g) for g in groups.values()))


def continuation_pairs(size, arms):
    pairs = [("native", "text")] + [(p, "revision") for p in PRESENTATIONS]
    if size in SIZES:
        pairs += [(p, "unchanged") for p in ("revision", *PRESENTATIONS)]
    for variant, baseline in pairs:
        pooled = {}, {}
        for arm in DEFAULT_ARMS:
            left, right = arms[f"{variant}/{arm}"], arms[f"{baseline}/{arm}"]
            if size == "Flash" and baseline == "revision":
                # This control was only run on originally exhausted histories.
                left = {k: left[k] for k in right}
            for results, group in zip((left, right), pooled):
                group.update({(*k, arm): v for k, v in results.items()})
            yield dict(model=size, variant=f"{variant}/{arm}", baseline=f"{baseline}/{arm}",
                       **paired_counts(left, right, None))
        yield dict(model=size, variant=variant+"/all", baseline=baseline+"/all",
                   **paired_counts(*pooled, None))


def contrasts(rows):
    """Pair outcomes, preserving the seed and requiring the whole layout for group success."""
    for size in MODELS:
        arms = {}
        for row in rows:
            if row["model"] != size:
                continue
            arm = row["panel"] + "/" + row["arm"]
            outcomes = arms.setdefault(arm, {})
            key = row["case"], row["seed"]
            require(key not in outcomes, "duplicate paired outcome")
            outcomes[key] = row["passed"]
        panels = ("keep", "decision", "repo", "history", "delayed", "override")
        pairs = [(f"{p}/{a}", f"{p}/cold") for p in panels
                 for a in ("experience", "stale", "examples", "direct", "recall") if f"{p}/{a}" in arms]
        pairs += [(f"{panel}/experience", f"{panel}/{other}") for panel in ("keep", "repo", "history")
                  for other in ("direct", "examples", "recall") if f"{panel}/{other}" in arms]
        if size in SIZES:
            for arm in (*inventory.ARMS, "recall"):
                pairs.append((f"receipt/{arm}", f"inventory/{arm}"))
                if arm != "cold":
                    pairs.append((f"inventory/{arm}", "inventory/cold"))
            pairs += [("inventory/experience", f"inventory/{a}") for a in ("project", "recall")]
            pairs += [(f"removed/{a}", f"retained/{a}") for a in ("experience", "stale")]
            pairs += [(f"{m}/experience", "retained/experience") for m in ("format", *REMINDERS)]
            pairs += [("goal/experience", "metadata/experience")]
            pairs += [(f"decision/{a}", f"keep/{a}") for a in DEFAULT_ARMS]
        yield from continuation_pairs(size, arms)
        for variant, baseline in pairs:
            width = 4 if variant.startswith(("repo/", "history/")) else 2
            if "inventory/recall" in (variant, baseline):
                width = 1
            yield dict(model=size, variant=variant, baseline=baseline,
                       **paired_counts(arms[variant], arms[baseline], width))


def write_csv(path, rows):
    with path.open("x", newline="") as output:
        columns = list(dict.fromkeys(k for row in rows for k in row))
        writer = csv.DictWriter(output, columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: int(v) if isinstance(v, bool) else v for k, v in row.items()})


def edit_rows(root, corpus, revision):
    for size in SIZES:
        for block in range(1, len(inventory.BLOCKS)+1):
            name = f"{size}-{block}"
            rows = lines((root / f"edits-{name}" / f"{name}.jsonl").read_bytes())
            require(all(r["model"] == f"Qwen3-{size}-Q4_K_M" and r["revision"] == revision for r in rows),
                    "wrong checkpoint study")
            yield from check_inventory(rows, size, block, corpus, checkpoint=True)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if sys.argv[2:] == ["--edits"]:
        tree = inventory.sources(Path(os.environ["GITHUB_WORKSPACE"]) / "corpus")
        rows = list(edit_rows(root, tree, os.environ["GITHUB_SHA"]))
        write_csv(root / "edits.csv", rows)
        for size in SIZES:
            for arm in ("cold", "experience"):
                for policy in ("decision", "checkpoint"):
                    group = [r for r in rows if (r["model"], r["arm"], r["panel"]) == (size, arm, policy)]
                    print(size, arm, policy, sum(r["passed"] for r in group), "/", len(group))
        sys.exit(0)
    revision = sys.argv[2] if len(sys.argv) > 2 else os.environ["GITHUB_SHA"]
    tree = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(os.environ["GITHUB_WORKSPACE"]) / "corpus"
    all_rows = list(collect(root, revision, inventory.sources(tree)))
    write_csv(root / "scores.csv", all_rows)
    write_csv(root / "contrasts.csv", list(contrasts(all_rows)))
    write_csv(root / "acquisition.csv", list(acquisition_table(root)))
    for panel in ("keep", "decision", "acquire", "repo", "retained", "removed", "format", *REMINDERS, "delayed",
                  "history", "override", "inventory", "receipt", *MODES):
        for size in MODELS:
            group = [r for r in all_rows if r["panel"] == panel and r["model"] == size]
            for arm in sorted({r["arm"] for r in group}):
                selected = [r for r in group if r["arm"] == arm]
                print(panel, size, arm, sum(r["passed"] for r in selected), "/", len(selected))
