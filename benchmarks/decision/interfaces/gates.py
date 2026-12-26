"""Credential-free dry run of the meter, end-to-end data reconciliation and stop rules."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live as l
from scenario import canonical, fake, parse
from trial import model_request, response

assert __debug__ and not os.getenv('BENCH_MODEL_API_KEY')
binary, offline = sys.argv[1:]
l.report(offline, False)
controls = [parse(line) for line in Path(offline).read_bytes().splitlines()]


def reject(op):
    try:
        op()
    except ValueError:
        return
    raise AssertionError('expected refusal')


def stub(payload):
    sent.append(payload)
    turn = meter.turn
    value = parse(response(fake(parse(payload), turn, 'native'), turn))
    value.update(model=l.MODEL, usage=dict(prompt_cache_hit_tokens=5, prompt_cache_miss_tokens=8,
                                          completion_tokens=7, prompt_tokens=13, total_tokens=20))
    return 200, canonical(value)


with tempfile.TemporaryDirectory() as home, redirect_stdout(io.StringIO()):
    sent = []
    path = Path(home)/'dry'
    with open(path, 'x') as log:
        meter = l.Meter(log, stub, controls)
        meter.sweep(Path(binary).resolve(), 'a'*40)
    summaries = l.report(path, True)
    assert len(sent) == 18 and len(summaries) == 3 and all(s['full'] == 2 for s in summaries)
    assert sum(s['units'] for s in summaries) == meter.units == 18*(5*4+8*200+7*800)
    payload = sent[0]
    body = model_request(payload, 'bash')
    for change in (dict(reasoning_effort='max'), dict(model='other'), dict(max_tokens=2049),
                   dict(stream=True), dict(tools=[]), dict(tool_choice='required')):
        reject(lambda: model_request(canonical(dict(body, **change)), 'bash'))
    reject(lambda: model_request(payload+b' '*65536, 'bash'))
    reject(lambda: parse('{"x":"a","x":"b"}'))
    events = path.read_bytes().splitlines()
    for idx in (1, 2, -1):
        path.write_bytes(b'\n'.join(events[:idx]+(events[idx+1:] if idx >= 0 else [])))
        try:
            l.report(path, True)
        except (RuntimeError, StopIteration, KeyError, ValueError):
            continue
        raise AssertionError('incomplete evidence accepted')
    with tempfile.TemporaryFile(mode='w+') as log:
        sent.clear()
        meter = l.Meter(log, stub, controls)
        meter.arm, meter.position = 'bash', 1
        for meter.turn, meter.attempts, meter.units in ((4, 0, 0), (0, 24, 0), (0, 0, l.UNIT)):
            reject(lambda: meter.exchange(payload, body, meter.turn+1))
        assert not sent
        meter.units -= 1
        meter.exchange(payload, body, 1)
        reject(lambda: meter.exchange(payload, body, 2))
        assert sent == [payload]
        for failure in ('http', 'usage', 'pairing'):
            def broken(raw):
                _, data = stub(raw)
                reply = parse(data)
                reply['usage']['total_tokens'] += 1
                return (503 if failure == 'http' else 200), canonical(reply)
            meter = l.Meter(log, broken, controls)
            meter.arm, meter.position, meter.turn = 'bash', 1, 0
            altered = payload+b' ' if failure == 'pairing' else payload
            sent.clear()
            reject(lambda: meter.exchange(altered, body, 1))
            reject(lambda: meter.exchange(payload, body, meter.turn+1))
            assert len(sent) == (0 if failure == 'pairing' else 1)
print('Dry meter: six positions, 18 synthetic responses; pairing, budgets, tampering and no-retry controls passed.')
