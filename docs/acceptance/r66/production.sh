#!/usr/bin/env bash
# Trusted non-root Linux build. Reuse only the pinned offline curl fixture and
# link instructions. No historical task, credential, service or network call.
set -euo pipefail
test "$(id -u)" != 0
ulimit -c 0
fixture=benchmarks/delivery/r65/production.sh
printf '%s  %s\n' fe0491983fd8f290ca122cca5c4ac5f7c15d3bcb6ee4ef63882ccb3e0f775dea "$fixture" | sha256sum -c -
test -f build/release/CMakeFiles/mu.dir/link.txt
sed -n '/^python3 -IBS - <</,/^); done$/p' "$fixture" |
    sed 's/^for b in base new;/for b in release;/' | bash -eu
cd benchmarks/decision
env -i PATH="$PATH" TMPDIR="$TMPDIR" HOME=/nonexistent MU_DEEPSEEK_API_KEY=synthetic-key python3 -BS - <<'PY'
from pathlib import Path
import test_checked as t

t.PEER = Path("../../build/release/offline").resolve()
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
