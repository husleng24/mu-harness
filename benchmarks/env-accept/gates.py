"""Offline negative controls. The transport here is a local function only."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify as v

assert __debug__ and 'BENCH_MODEL_API_KEY' not in os.environ
body = dict(model=v.MODEL, max_tokens=2048, reasoning_effort='low', tool_choice='auto', stream=False,
            messages=[dict(role='user', content='{}')], tools=[dict(function=dict(name='read_file'))])


def reject(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError('missing rejection')


with tempfile.TemporaryDirectory() as root, tempfile.TemporaryFile(mode='w+') as log, redirect_stdout(StringIO()):
    sends = []
    def stub(key, payload):
        sends.append(payload)
        return 200, v.fixture('read', v.parse(payload), 1)
    v.post = stub
    b = v.Batch('not-a-key', log)
    b.start('read')
    for override in [dict(max_tokens=2049), dict(model='unknown'), dict(reasoning_effort='max'), dict(tools=[])]:
        reject(lambda: b.exchange(json.dumps(dict(body, **override)).encode()))
    raw = json.dumps(body).encode()
    for b.units, b.attempts, b.count in [(100_000_000, 0, 0), (0, 24, 0), (0, 0, 3)]:
        reject(lambda: b.exchange(raw))
    assert not sends
    b.units, b.attempts, b.count = 99_999_999, 0, 0
    result = v.parse(b.exchange(raw))
    assert b.units == 99_999_999 + 3*4 + 8*200 + 7*800
    reject(lambda: b.exchange(raw))
    assert sends == [raw]
    result['usage']['total_tokens'] += 1
    reject(lambda: v.usage(result))
    reject(lambda: v.parse('{"command":"A","command":"B"}'))
    work = Path(root)
    tool = dict(command='sh issue.sh', cwd='.')
    (work/'issue.sh').write_text(v.ISSUE)
    assert v.permit('issue', 'bash', tool, work) and not v.permit('deny', 'bash', tool, work)
    assert not v.permit('issue', 'bash', dict(tool, command='sh issue.sh; true'), work)
    assert not v.permit('repair', 'write_file', dict(path='check.sh'), work)
    (work/'issue.sh').write_text('exit 0\n')
    assert not v.permit('issue', 'bash', tool, work)
    assert not v.exact_tree(work, {'issue.sh': v.ISSUE})
print('Offline metering, approval and independent judge negative controls passed.')
