"""R33 paired check. Offline unless explicitly invoked with --live."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from chat_budget import history
from repository import propose
from agent import reply, unique
from terminal import interact, chat_packet

SOURCE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE / 'benchmarks/live'))
import runner

HEADER = 'tests/check.h'
USER = '/* Local fixture customization. */\n'
TASK = ("Make tests/check.h accept a caller-defined MU_TEST_TMP. Guard only the entire platform "
        "default block with #ifndef MU_TEST_TMP and #endif. Preserve existing formatting, defaults, "
        "comments and checks. Read the file first, apply exact edits and read it back.")
PROBE = r'''#define _DARWIN_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "tests/check.h"
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    char dir[] = MU_TEST_TMP "/proof-XXXXXX";
    CHECK(argc == 2 && !strcmp(argv[1], MU_TEST_TMP));
    CHECK(mkdtemp(dir) && !rmdir(dir));
    return 0;
}
'''


def check(root, expected):
    assert (root / HEADER).read_bytes() == expected.encode()
    with tempfile.TemporaryDirectory() as tmp:
        custom = str(Path(tmp).resolve())
        for default in (True, False):
            args = [] if default else [f'-DMU_TEST_TMP="{custom}"']
            value = ('/private/tmp' if sys.platform == 'darwin' else '/tmp') if default else custom
            binary = Path(tmp) / 'check'
            subprocess.run(['cc', '-std=c99', '-Wall', '-Werror', '-I', root, *args,
                            '-x', 'c', '-', '-o', binary], input=PROBE, text=True, check=True)
            subprocess.run([binary, value], check=True)


MODES = ('decision', 'keep')
MODEL = 'deepseek-flash'
# Integer millionths of one yuan. Reserve both maxima before every POST.
MAX_INPUT, MAX_OUTPUT = 1048576, 393216
RESERVE = MAX_INPUT * 2 + MAX_OUTPUT * 8


class Budget:
    def __init__(self):
        self.charged = 0
        self.pending = False
        self.attempts = dict.fromkeys(MODES, 0)
        self.usage = {mode: [0, 0] for mode in MODES}

    def request(self, mode, send):
        if self.pending or self.attempts[mode] >= 8 or self.charged + RESERVE > 10_000_000:
            raise ValueError('dispatch blocked')
        self.pending = True
        self.attempts[mode] += 1
        response = send()
        usage = response.get('usage')
        if response.get('model') != MODEL or not isinstance(usage, dict):
            raise ValueError('unverified model or missing usage')
        event = dict(model=MODEL, input=usage.get('prompt_tokens'), output=usage.get('completion_tokens'),
                     hit=usage.get('prompt_cache_hit_tokens'), miss=usage.get('prompt_cache_miss_tokens'),
                     total=usage.get('total_tokens'))
        if (not runner.billable_usage(event) or not 0 < event['input'] <= MAX_INPUT or
                not 0 < event['output'] <= MAX_OUTPUT):
            raise ValueError('inconsistent usage')
        self.charged += event['input'] * 2 + event['output'] * 8
        self.usage[mode][0] += event['input']
        self.usage[mode][1] += event['output']
        self.pending = False
        return response


def fixture(action, turn, tokens=100, output=25):
    packet = json.loads(chat_packet(reply(action, turn)['response']))
    packet.update(model=MODEL, usage=dict(prompt_tokens=tokens, completion_tokens=output, total_tokens=tokens+output,
                                         prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=tokens))
    return packet


def verify_limits():
    """Exercise both group limits, the shared reserve, and ambiguous attempts."""
    def stopped(gate, mode, send):
        try:
            gate.request(mode, send)
        except (ValueError, OSError):
            return
        raise AssertionError('accepted an invalid dispatch')

    def forbidden():
        raise AssertionError('sent after stop')

    def interrupted():
        raise OSError('no result')

    gate = Budget()
    for mode in MODES:
        for _ in range(8):
            gate.request(mode, lambda: fixture('Done', 1))
        stopped(gate, mode, forbidden)
    assert gate.charged == 16 * (100 * 2 + 25 * 8)
    gate = Budget()
    gate.request('decision', lambda: fixture('Done', 1, 650000, 390000))
    gate.request('decision', lambda: fixture('Done', 2, 100000, 20000))
    stopped(gate, 'keep', forbidden)
    for bad in (interrupted, lambda: {}, lambda: dict(fixture('Done', 1), model='unexpected'),
                lambda: dict(fixture('Done', 1), usage={}), lambda: fixture('Done', 1, True, 25)):
        gate = Budget()
        stopped(gate, 'decision', bad)
        stopped(gate, 'keep', forbidden)
        assert gate.pending and gate.attempts['decision'] == 1


def dispatch(key, body):
    status, data = runner.post(key, json.dumps(body, allow_nan=False).encode(), 'mu')
    if status != 200 or len(data) > runner.LIMIT:
        raise ValueError('incomplete response')
    return json.loads(data, object_pairs_hook=unique)


def prompt(body):
    fields = {'model', 'max_tokens', 'stream', 'reasoning_effort', 'tool_choice', 'tools', 'messages'}
    names = {t['function']['name'] for t in body['tools'] if t['type'] == 'function'}
    if (set(body) != fields or body['model'] != 'local' or body['max_tokens'] != 65536 or
            body['stream'] is not False or body['tool_choice'] != 'auto' or body['reasoning_effort'] != 'low' or
            len(names) != len(body['tools']) or not names <= {'read_file','write_file','apply_edits','read_evidence'} or
            body['messages'][1]['role'] != 'user' or
            json.loads(body['messages'][1]['content']) != dict(task=TASK, workspace_rules=None)):
        raise ValueError('request outside study')
    # The test peer has a mandatory local serialization field. The real
    # request deliberately leaves the service output setting unspecified.
    request = body.copy()
    del request['max_tokens']
    request['model'] = MODEL
    return request


def approved(request, original, expected):
    args = request['args']
    if request['name'] != 'apply_edits' or set(args) != {'path', 'edits'} or args['path'] != HEADER:
        return False
    spans = []
    for edit in args['edits']:
        if set(edit) != {'old_text', 'new_text'} or original.count(edit['old_text']) != 1:
            return False
        start = original.index(edit['old_text'])
        spans.append((start, start+len(edit['old_text']), edit['new_text']))
    end, result = 0, ''
    for start, stop, text in sorted(spans):
        if start < end:
            return False
        result += original[end:start] + text
        end = stop
    return result + original[end:] == expected


def expected_header(reference):
    # A frozen source can already include the fixture edit. Normalize only
    # that exact prefix on the reference, never the proposal or its output.
    return USER + reference.removeprefix(USER)


def run_arm(peer, mode, budget, key):
    original = USER + (SOURCE / 'tests/coding/fixtures/check-a5a4389.h').read_text()
    expected = expected_header((SOURCE / HEADER).read_text())
    read = dict(path=HEADER, offset=0, length=2048)
    edits = dict(path=HEADER, edits=[
        dict(old_text='#ifdef __APPLE__', new_text='#ifndef MU_TEST_TMP\n#ifdef __APPLE__'),
        dict(old_text='#endif\n\n/* Unlike', new_text='#endif\n#endif\n\n/* Unlike')])
    seen = changed = readback = False
    if not key:
        proposal = dict(name='apply_edits', args=edits)
        assert approved(proposal, original, expected)
        assert expected_header(expected) == expected
        assert not approved(proposal, original, USER + expected)
        assert not approved(proposal, original, expected.removeprefix(USER))
        assert not approved(proposal, original, original)
        assert not approved(dict(proposal, name='write_file'), original, expected)
        assert not approved(dict(proposal, args=dict(edits, path='other')), original, expected)

    def authorize(request):
        nonlocal changed
        if not seen or changed or not approved(request, original, expected):
            return False
        changed = True
        return True

    def respond(body, turn):
        nonlocal seen, readback
        message = prompt(body)
        projected, raw, native = history(message)
        if turn:
            last = (raw + native)[-1]
            if last['status'] == 'ok':
                result = json.loads(last['output'])
                if result.get('path') == HEADER:
                    seen |= result.get('content') == original
                    readback |= changed and result.get('content') == expected
        if key:
            packet = budget.request(mode, lambda: dispatch(key, message))
        else:
            assert 'max_tokens' not in message and message['model'] == MODEL
            if not turn:
                action = propose('read_file', read)
            elif turn == 1:
                assert seen
                action = propose('apply_edits', edits)
            elif turn == 2:
                assert changed and result['applied'] and result['durability_confirmed']
                action = propose('read_file', read)
            else:
                assert turn == 3 and readback
                names = {t['function']['name'] for t in message['tools']}
                assert ('read_evidence' in names) == (mode == 'decision')
                if mode == 'decision':
                    assert json.loads(projected[0]['derived_summary'])['kind'] == 'mu_decision'
                action = 'The new block is present.' + ' ' * 4800
            packet = budget.request(mode, lambda: fixture(action, turn+1))
        return dict(completion=packet), None

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / 'tests').mkdir()
        (root / HEADER).write_text(original)
        command = [peer, 'run', '--model', 'local', '--provider', 'deepseek', '--reasoning-effort', 'low',
                   '--max-tokens', '65536', '--steps', '24', '--requests', '8', '--workspace', root,
                   '--allow-read', '--allow-write']
        if mode == 'keep':
            command += ['--memory', 'keep']
        run = interact(command + ['--', TASK], respond, authorize, chat=True)
        complete = not run['error'] and run['exit'] == 0
        matches = (root / HEADER).read_bytes() == expected.encode()
        print(mode, 'live' if key else 'offline', f"decisions={len(run['trace'])} completed={complete}",
              f"approved={changed} bytes={matches} readback={readback}", flush=True)
        if not key:
            assert complete and len(run['trace']) == 4 and len(run['reviews']) == 1 and readback
        assert set(p.relative_to(root).as_posix() for p in root.rglob('*')) == {'tests', HEADER}
        if matches:
            check(root, expected)
            print(mode, 'independent_checks=2', flush=True)
        if not complete:
            raise ValueError('peer stopped')
        return matches and changed and readback


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) < 2 or sys.argv[2:] not in ([], ['--live']):
        raise SystemExit('python3 -B environment_pair.py /path/to/decision_peer [--live]')
    live = len(sys.argv) == 3
    credential = os.environ.pop('MU_DEEPSEEK_API_KEY', None)
    if not live:
        credential = None
    if live and not credential:
        raise SystemExit('MU_DEEPSEEK_API_KEY missing. No requests sent.')
    verify_limits()
    peer = str(Path(sys.argv[1]).resolve(strict=True))
    ledger = Budget()
    try:
        passed = [run_arm(peer, mode, ledger, credential) for mode in MODES]
    except Exception:
        if not live:
            raise
        raise SystemExit('Comparison stopped. Do not retry an uncertain attempt.') from None
    finally:
        if live:
            print(json.dumps(dict(model=MODEL, attempts=ledger.attempts, input_output=ledger.usage,
                                  estimated_micro_cny=ledger.charged, unconfirmed=ledger.pending)))
    sys.exit(0 if all(passed) else 1)
