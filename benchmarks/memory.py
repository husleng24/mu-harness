"""Run the existing inventory oracle in paired Release builds. No inference."""
import itertools
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


POLICIES = ("keep", "window", "summary", "adaptive")
STORAGE = ("volatile", "sqlite")
ROUNDS = 20


def sample(binary, policy, storage):
    output = subprocess.check_output([binary, policy, storage], text=True, timeout=45)
    rows = [json.loads(line) for line in output.splitlines()]
    if len(rows) != 5 or len({(r['as_of'], r['correction']) for r in rows}) != 5:
        raise ValueError('expected the five distinct inventory fixtures')
    return rows


def measure(control, candidate, out):
    builds = [('control', control), ('candidate', candidate)]
    cases = list(itertools.product(POLICIES, STORAGE))
    samples = defaultdict(list)
    with (out / 'samples.jsonl').open('w') as raw:
        for iteration in range(ROUNDS):
            # Reverse the case order and alternate which revision runs first.
            for i, case in enumerate(cases[::1 if iteration % 2 == 0 else -1]):
                policy, storage = case
                order = 1 if (i + iteration // 2) % 2 == 0 else -1
                for revision, binary in builds[::order]:
                    for row in sample(binary, policy, storage):
                        print(json.dumps(dict(row, revision=revision, policy=policy,
                                              storage=storage, iteration=iteration)), file=raw)
                        samples[revision, policy, storage].append(row)
    return samples


def summarize(samples, report):
    print('## Inventory benchmark (deterministic, no model service)\n', file=report)
    print('Quality uses five distinct questions, not 100 independent tasks. '
          'CTest fixture checks the exact answer and absolute citation. '
          'Times are nearest ranks over 20 processes × 5 sessions, including DB setup and close, '
          'excluding process startup and reopen. View slots exclude summary text.\n', file=report)
    print('|Build|Policy|Store|Exact + source|Correct refusal|Main + aux|Tools|Peak slots|Session p50 / p95 µs|DB bytes|', file=report)
    print('|---|---|---|---:|---:|---:|---:|---:|---:|---:|', file=report)
    for (revision, policy, storage), rows in sorted(samples.items()):
        # Exclude timing and cumulative per-process RSS from repeatability checks.
        def facts(r):
            return {k: v for k, v in r.items() if k not in ('session_us', 'reopen_us', 'process_maxrss_kib', 'db_bytes')}
        if [facts(r) for r in rows] != [facts(r) for r in rows[:5]] * ROUNDS:
            raise ValueError(f'inconsistent repeated trials: {revision} {policy} {storage}')
        hits = sum(r['answerable'] and r['answered'] for r in rows[:5])
        refused = sum(not r['answerable'] and not r['answered'] for r in rows[:5])
        times = sorted(r['session_us'] for r in rows)
        r = rows[0]
        print(f"|{revision}|{policy}|{storage}|{hits}/4|{refused}/1|{r['main']} + {r['aux']}|"
              f"{r['tools']}|{max(t['peak_view_records'] for t in rows)}|{times[49]:.1f} / {times[94]:.1f}|"
              f"{max(t['db_bytes'] for t in rows)}|", file=report)


if __name__ == '__main__':
    _, baseline, current, directory = sys.argv
    destination = Path(directory)
    destination.mkdir(parents=True, exist_ok=True)
    measurements = measure(baseline, current, destination)
    with (destination / 'summary.md').open('w') as stream:
        summarize(measurements, stream)
