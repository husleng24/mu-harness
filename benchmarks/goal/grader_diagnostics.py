"""Post-run guest diagnostics. Export coarse error counts only. No effect on grading."""
import collections
import json
from pathlib import Path
import re

# These are symptoms, not causal classifications. Prefer a specific I/O or
# service error over a downstream expectation failure in the same message.
SIGNALS = {
    "filesystem": r"\b(?:EACCES|EROFS|EPERM|ENOSPC|ENOENT|SQLITE_CANTOPEN)\b|permission denied",
    "resources": r"\b(?:EMFILE|ENOMEM|EAGAIN|SIGKILL|ENFILE)\b|heap out of memory",
    "service": r"\b(?:ECONNREFUSED|ECONNRESET|ENOTFOUND|EAI_AGAIN)\b|server selection|connection refused",
    "timeout": r"timed? ?out|exceeded time|\bETIMEDOUT\b|deadline exceeded",
    "module": r"cannot find module|MODULE_NOT_FOUND|failed to load|ERR_DLOPEN_FAILED",
    "assertion": r"\b(?:expected|received|assertionerror)\b|expect\(",
}
CAP = 8 * 1024 * 1024


def signals(text):
    return [label for label, pattern in SIGNALS.items() if re.search(pattern, text, re.IGNORECASE)]


def summarize(report):
    if not isinstance(report, dict) or not isinstance(report.get("results"), dict):
        raise ValueError("missing results")
    tests = report["results"].get("tests")
    if type(tests) is not list or not tests:
        raise ValueError("missing tests")
    counts = collections.Counter()
    for test in tests:
        if not isinstance(test, dict) or not isinstance(test.get("status"), str):
            raise ValueError("missing test status")
        status = test["status"]
        if status == "failed":
            hints = signals(str(test.get("message", "")) + "\n" + str(test.get("trace", "")))
            status = hints[0] if hints else "other"
        elif status not in ("passed", "skipped", "pending"):
            status = "unknown"
        counts[status] += 1
    return dict(counts)


def diagnose(folder):
    # The pinned verifier moves native reports after producing its reward.
    for name in ("reports/base_ctrf.json", "reports/new_ctrf.json", "ctrf.json", "run.log", "test-stdout.txt"):
        path = folder/name
        summary = None
        try:
            if not path.parent.is_symlink() and path.is_file() and not path.is_symlink():
                with path.open("rb") as stream:
                    raw = stream.read(CAP+1)
                if len(raw) <= CAP:
                    summary = (signals(raw.decode(errors="replace")) if not name.endswith(".json")
                               else summarize(json.loads(raw)))
        except (OSError, ValueError, RecursionError):
            pass
        # Missing or unsupported data remains unknown. Never emit parser errors.
        print("DIAGNOSTIC", name, json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    diagnose(Path("/logs/verifier"))
