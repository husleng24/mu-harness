"""One authorized HTTPX localization attempt. This runner exists only on the one-shot ref."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import localization as study
import delivery_trials as delivery
import long_trials
import runner
from localization_report import frozen


def permitted(env, event, task, name):
    return (task == study.TASK and name in {j['client'] for j in study.plan()}
            and long_trials.permitted(env, event, ref=study.REF))


def main():
    key = os.environ.pop('BENCH_MODEL_API_KEY', None)
    task, name = sys.argv[1:]
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    if not permitted(os.environ, event, task, name):
        raise SystemExit('not the approved first push or position')
    if not key or not key.isascii() or not key.isprintable() or not key.strip():
        raise SystemExit('missing or invalid credential format')
    expected = frozen()[name]
    controls = json.loads((delivery.RESULTS / 'preflight.json').read_text())
    if study.require_controls(name, controls) != expected:
        raise SystemExit('changed controls, first prompt or initial commit')
    prepared = delivery.prepare(task, False)

    def transport(_tools):
        return lambda data: runner.post(key.strip(), data, delivery.CLIENT)

    with (delivery.RESULTS / 'paid.json').open('x') as out, (delivery.RESULTS / 'ledger.jsonl').open('x') as log:
        row = study.trial(name, prepared, transport, ledger=log, frozen=expected)
        json.dump(row, out)
    print(name, 'reward', row['reward'], 'stop', row['stop'], 'attempts', len(row['events']))
    if row['error']:
        raise SystemExit('service, integration or metering failure')


if __name__ == '__main__':
    main()
