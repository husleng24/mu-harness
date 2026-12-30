#!/usr/bin/env bash
# Trusted non-root Linux build with DeepSeek, Store and tests enabled.
set -euo pipefail
test "$(id -u)" != 0
ulimit -c 0
cmake --build build/release --target mu_offline
# Fail before starting the CLI if curl can perform a real transfer.
nm build/release/mu_offline | awk '
    / T __wrap_curl_easy_perform$/ { wrapped = 1 }
    / U curl_easy_perform/ { live = 1 }
    END { exit !wrapped || live }
'
cd benchmarks/decision
env -i PATH="$PATH" TMPDIR="$TMPDIR" HOME=/nonexistent MU_DEEPSEEK_API_KEY=synthetic-key python3 -BS - <<'PY'
from pathlib import Path
import test_checked as t

t.PEER = Path("../../build/release/mu_offline").resolve()
case = t.Checked()
try:
    for target in ("A", "B"):
        r = case.session(target, interrupt="500")
        case.assertEqual((r["exit"], r["answer"]), (0, "verified"), r["diagnostic"])
        case.assertEqual(case.seen, [t.CHECK, t.CONTROL, t.CHECK])
        case.assertEqual([v["args"] for v in r["reviews"]], [t.edit(target), t.command(t.CHECK)])
        case.assertEqual(case.actual, {**case.initial, target: b"user line\nready\n"})
        case.assertEqual(case.rows[0][:4], ("checked", 0, 1, "error"))
        case.assertEqual(case.rows[-1][:4], ("effect", 0, 1, "ok"))
        print(target, "failed check, injected HTTP 500, fresh handoff, one edit and retest verified")
finally:
    case.doCleanups()
PY
