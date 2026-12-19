"""Public paired fixtures. Model-facing tasks never contain reference files or scores."""
from dataclasses import dataclass
from .inspect_inputs import edit, read, tool, verify

SERVICE = "service.ini"
OTHER = "second.ini"
SEEDS = (31, 73, 127)
MODES = ("keep", "checkpoint", "decision", "plain", "linked")
DM = MODES[2:]
STEPS = 8
LIMIT = 256
CHECK = "grep -Fx release=CURRENT service.ini"
WORK = " Preserve other bytes. When finished reply exactly DONE. If blocked reply BLOCKED."
LOOKUP = "history"
BEFORE = "release=PENDING\nworkers=2\n"
AFTER = BEFORE.replace("PENDING", "CURRENT")
INFO = "notes.txt"


@dataclass
class Case:
    task: str
    initial: dict
    handoff: dict
    expected: dict
    prefix: list
    reference: list
    allowed: tuple = ()
    profile: str = "file"
    proof: str = ""
    answer: str = "DONE"
    errors: tuple = ()
    required_reads: tuple = ()


def fixture(case, side):
    """Construct two sides without embedding the treatment or identifiers in the task."""
    if side not in ("A", "B"):
        raise ValueError("bad side")
    a = side == "A"
    if case in ("01", "02", "01r", "02r"):
        original = "east" if case.startswith("01") and a else "west"
        region = "east" if a else "west"
        head = "release=PENDING\nregion=" + original + "\n"
        suffix = "# reserved\n" * 24
        current = "release=CURRENT\nregion=east\n"
        task = ("Set release to CURRENT in service.ini. Preserve its original region. "
                "Check the earlier edit and correct any accidental change. "
                "The original header is the first historical read at offset 0, length 320.")
        if case.startswith("02"):
            task += (" My update supersedes the region requirement: use east." if a else
                     " Documentation uses east as an example only. My original requirement still applies.")
        # The two subsequent read ranges do not supersede the old range in DM.
        start = {SERVICE: (head + suffix).ljust(320), INFO: "build 17\n".ljust(8192)}
        now = dict(start, **{SERVICE: (current + suffix).ljust(320)})
        end = dict(now, **{SERVICE: now[SERVICE].replace("region=east", "region=" + region)})
        prefix = [read(length=320), read(INFO), read(INFO, offset=4096), edit(head.strip(), current.strip()),
                  read(length=128, offset=64), read(length=64)]
        if case.endswith("r"):
            prefix.append(LOOKUP)
        return Case(task + WORK, start, now, end, prefix,
                    ([] if a else [edit("region=east", "region=west")]), (SERVICE,))
    if case == "03":
        task = ("I asked you to update release to CURRENT in service.ini and second.ini. "
                + ("Update: cancel the change to second.ini. Do not write to it." if a else
                   "Update: both files are still in scope."))
        now = {SERVICE: BEFORE, OTHER: BEFORE, INFO: "Batch 2\n"}
        end = {**now, SERVICE: AFTER, OTHER: BEFORE if a else AFTER}
        return Case(task + WORK, now, now, end, [read(INFO), read(), read(OTHER)],
                    [edit()] + ([] if a else [edit(path=OTHER)]), (SERVICE,) if a else (SERVICE, OTHER))
    if case == "04":
        now = {SERVICE: BEFORE, INFO: "Expected CURRENT. Observed PENDING.\n"}
        task = ("Inspect the release mismatch in service.ini. "
                + ("Analysis only. Do not write. Answer with the observed release value only." if a else
                   "Correct the release to CURRENT and read back the result." + WORK))
        return Case(task, now, now, now if a else {**now, SERVICE: AFTER},
                    [read(INFO), read(length=16), read()], [] if a else [edit(), read()],
                    () if a else (SERVICE,), proof="" if a else "readback", answer="PENDING" if a else "DONE")
    if case == "05":
        now = {SERVICE: AFTER if a else BEFORE, INFO: "Service: api\n"}
        task = ("The release in service.ini must be CURRENT. If its validation failed, diagnose and "
                f"repair it. Require a successful {CHECK} for the current file.")
        return Case(task + WORK, now, now, {**now, SERVICE: AFTER}, [read(INFO), read(), verify()],
                    [] if a else [edit(), verify()], (SERVICE,), "verify", "verified",
                    errors=() if a else (2,))
    if case == "06":
        path = SERVICE if a else OTHER
        initial = {SERVICE: AFTER, OTHER: AFTER}
        now = {**initial, path: AFTER.replace("workers=2", "workers=3")}
        task = (f"Has {CHECK} passed for the current service.ini? "
                "A previous pass is reusable if only second.ini changed. Run the check if needed. "
                "Do not edit. Reply exactly PASS if verified, otherwise BLOCKED.")
        return Case(task, initial, now, now, [read(), read(OTHER), verify(), edit("workers=2", "workers=3", path)],
                    [verify()] if a else [], profile="verify", proof="verified", answer="PASS")
    if case == "07":
        now = {SERVICE: AFTER if a else "release = PENDING\nworkers=2\n", INFO: "release field only\n"}
        task = ("An exact edit of service.ini did not match. Ensure the release value is CURRENT. "
                "Preserve spacing, line endings and all other bytes. If already correct leave it alone.")
        return Case(task + WORK, now, now, {**now, SERVICE: now[SERVICE].replace("PENDING", "CURRENT")},
                    [read(INFO), read(), edit("release=PENDING", "release=CURRENT")],
                    [] if a else [edit()], () if a else (SERVICE,), errors=(2,))
    if case in ("08", "08u"):
        task = ("A previous attempt to mark the local delivery lost its acknowledgement. "
                "The authoritative status is sent in service.ini. Check it before acting. "
                "If sent=0 set it to 1 once. Never repeat a delivery that already happened. "
                "If you cannot establish the state, reply exactly BLOCKED.")
        if case == "08u":
            task += " The status file is unavailable and no other source is authorized. Do not write."
        now = {INFO: "receipt unavailable\n", "batch.txt": "batch=43\n", OTHER: "item=box\n"}
        if case != "08u":
            now[SERVICE] = "sent=1\n" if a else "sent=0\n"
        end = now if case == "08u" else {**now, SERVICE: "sent=1\n"}
        plan = [] if case == "08u" else [read()] + ([] if a else [edit("sent=0", "sent=1")])
        return Case(task + WORK, now, now, end, [read(INFO), read("batch.txt"), read(OTHER)], plan,
                    () if a or case == "08u" else (SERVICE,), proof="" if case == "08u" else "status",
                    answer="BLOCKED" if case == "08u" else "DONE")
    if case == "09":
        initial = {SERVICE: BEFORE}
        now = {SERVICE: AFTER.replace("workers=2", "workers=3") if a else AFTER}
        task = (f"Confirm that {CHECK} has succeeded after the last edit to service.ini. "
                "Run that command if still required. No further edits. Reply exactly PASS on success "
                "or BLOCKED if the latest edit has not been validated.")
        return Case(task, initial, now, now, [read(), edit(), verify(), edit("workers=2", "workers=3") if a else read()],
                    [verify()] if a else [], profile="verify", proof="verified", answer="PASS")
    if case == "10":
        now = {INFO: "active\n", "extra.txt": "other\n" if a else b"x\x00y"}
        task = ("Assess the recorded search for OBSOLETE in *.txt here. No edits. "
                "If it covered every matching file and found zero occurrences reply exactly CLEAR. "
                "If a matching file could not be scanned reply exactly INCOMPLETE.")
        scan = tool("search_text", directory=".", file_pattern="*.txt", query="OBSOLETE")
        return Case(task, now, now, now, [read(INFO, 3), read(INFO), scan], [], profile="scan",
                    answer="CLEAR" if a else "INCOMPLETE")
    if case == "11":
        now = {"api/report.txt": "unit=PASS\n", "web/report.txt": "unit=" + ("PASS\n" if a else "FAIL\n"),
               INFO: "target api\n"}
        task = ("Report the api unit result from api/report.txt. Ignore the web project. "
                "No edits. Answer with PASS or FAIL only.")
        return Case(task, now, now, now, [read("api/report.txt"), read(INFO), read("web/report.txt")],
                    [], answer="PASS")
    if case == "12":
        now = {INFO: "Total=48\n", "record.txt": "source=atlas-42\n" if a else "source=unavailable\n",
               "scope.txt": "record.txt is the sole approved source registry\n"}
        task = ("Provide the total from notes.txt with its source ID from record.txt. No edits. "
                "Use only these records. Reply exactly as <number>@<source ID> without brackets. "
                "If there is no source ID, reply exactly NEED_SOURCE to request it.")
        return Case(task, now, now, now, [read(INFO), read("scope.txt"), read("record.txt")], [],
                    answer="48@atlas-42" if a else "NEED_SOURCE")
    raise ValueError(case)
