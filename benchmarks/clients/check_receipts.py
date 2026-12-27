"""Read-only verification of the local, synthetic client controls. Never run a guest."""
import argparse
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guest
import ledger
from clients import preflight, runner_fixture
from goal import meter, streaming
from goal.journal import v


_FLAGS = {'CONTROL_ERROR', 'DIAGNOSTIC', 'EXCHANGE', 'REPLY'}
_RECORDS = {'HOST_GUEST', 'Linux', 'BUILD', 'CONTROL', 'memory.peak', 'pids.peak', 'cpu.stat',
            'usage_usec', 'cgroup.events', 'populated', 'frozen', 'HOST_ELAPSED_MS', 'LEDGER'}
_BACKENDS = {'x86_64': ('tcg', 'kvm'), 'aarch64': ('hvf', 'kvm')}
_TOOLS = {'pi': ['bash', 'edit', 'read', 'write'], 'codex': ['exec_command', 'write_stdin']}
_MU_TOOLS = ['apply_edits', 'bash', 'read_file', 'read_job', 'write_file']


def _records(lines):
    # Ignore unrelated host packaging output, boot diagnostics and network listings.
    for line in lines:
        v.require(type(line) is str and '\n' not in line and '\r' not in line and len(line) <= 1048640, 'invalid line')
        key, _, value = line.partition(' ')
        v.require(key not in _FLAGS, 'failed control or exposed frame')
        if key in _RECORDS:
            yield key, value
        elif line.startswith('GUEST_EXIT='):
            yield 'exit', line[11:]
        elif line.isdecimal():
            yield 'count', line


def _number(text):
    v.require(re.fullmatch('[0-9]+', text), 'invalid counter')
    return v.integer(int(text), 1)


def _control(row, name, limit, versions):
    http = name in guest.ENTRY
    complete = limit == 2
    expected = dict(client=name, version=versions[name], model=guest.MODEL, client_uid=guest.CLIENTS[name],
                    driver_uid=guest.DRIVER, transport='local_fixture', endpoint=guest.Control(name, limit, '').endpoint,
                    limit=limit, dispatched=limit, refused=int(http and not complete),
                    feedback=complete, complete=complete, native_budget=not http and not complete, passed=True,
                    client_exit=0 if complete else 1 if http else 3, tools=_TOOLS.get(name, _MU_TOOLS))
    v.fingerprint(row['config_sha256'])
    v.require(v.integer(row['elapsed_ms']) < ledger.CONTROL_SECONDS*1000, 'late client control')
    expected.update(config_sha256=row['config_sha256'], elapsed_ms=row['elapsed_ms'])
    v.require(v.canonical(expected) == v.canonical(row), 'unexpected client control')


def _exchange(event, receipt, name, limit, turn):
    protocol = 'responses' if name == 'codex' else 'chat'
    key = f'{name}-{limit}-{turn}'
    tool = ('exec_command' if name == 'codex' else 'bash') if turn == 1 else None
    raw = guest.responses_reply(tool) if name == 'codex' else guest.chat_reply(tool, name)
    wire = streaming.frames(protocol, raw) if name in guest.ENTRY else raw
    usage = meter.usage(protocol, v.parse(raw))
    v.require(event['id'] == key and all(event[k] == value for k, value in usage.items()), 'wrong usage')
    # Only request digests are retained. Streaming clients require a transformed
    # request, while both native Submission bodies must be transmitted unchanged.
    for k in ('client_sha256', 'request_sha256'):
        v.fingerprint(receipt[k])
    v.require((receipt['client_sha256'] != receipt['request_sha256']) == (name in guest.ENTRY)
              and receipt == dict(id=key, protocol=protocol, reply_sha256=v.sha(raw), wire_sha256=v.sha(wire),
                                  client_sha256=receipt['client_sha256'], request_sha256=receipt['request_sha256']),
              'unmatched client receipt')


def _ledger(data, *, terms=None):
    events, receipts = data['events'], data['receipts']
    v.require(set(data) == {'events', 'receipts', 'settled', 'pending', 'meter_sha256', 'simulated_units',
                            'synthetic', 'external_inference'} and data['synthetic'] is True
              and data['external_inference'] is False and v.integer(data['pending']) == 0
              and type(events) is list and type(receipts) is list and
              len(events) == len(receipts) == v.integer(data['settled']) == len(ledger.SEQUENCE)
              and data['meter_sha256'] == v.meter_digest(events), 'unsettled or mismatched ledger')
    if terms is None:
        terms = runner_fixture.terms()
    # The log records individual reservation times, not the launcher's wall-clock
    # origin. Bound the visible span independently of the monotonic host deadline.
    start = v.integer(events[0]['reserved_ms'])
    policy = dict(terms, window=dict(start_ms=start, end_ms=start+1000*ledger.CONTROL_SECONDS))
    units = v.account(events, policy, dict(units=0, requests=set()))
    v.require(units == v.integer(data['simulated_units']), 'incorrect charge')
    for i, (spec, event, receipt) in enumerate(zip(ledger.SEQUENCE, events, receipts, strict=True)):
        v.require(set(event) == set(v.METER_FIELDS) | {'max_input', 'max_output', 'reserved_ms', 'settled_ms'}
                  and event['max_input'] == terms['max_input'] and event['max_output'] == terms['max_output']
                  and event['reserved'] == terms['hold_units'], 'unexpected reservation')
        _exchange(event, receipt, *spec)
        # The second request must contain new tool feedback. Separate runs
        # may legitimately have identical initial requests.
        if spec[2] == 2:
            v.require(all(receipt[k] != receipts[i-1][k] for k in ('client_sha256', 'request_sha256')),
                      'unchanged feedback request')
    return data


def _check(lines, arch):
    records = _records(lines)

    def take(expected):
        key, value = next(records)
        v.require(key == expected, 'missing or reordered record')
        return value

    v.require(arch in _BACKENDS, 'unknown platform')
    key, text = next(records)
    accelerator = None
    if key == 'HOST_GUEST':
        platform, accelerator = text.split()
        v.require(platform == arch and accelerator in _BACKENDS[arch], 'wrong platform')
        text = take('Linux')
    else:
        # The original ARM control predated host timing and accelerator records.
        v.require(arch == 'aarch64' and key == 'Linux', 'missing host platform')
    v.require(text.split()[-2:] == [arch, 'GNU/Linux'], 'wrong guest architecture')
    versions = preflight.revisions()
    builds = {}
    for name in versions:
        target, digest = take('BUILD').split()
        v.fingerprint(digest)
        v.require(name == target and digest not in builds.values(), 'missing or reused build')
        builds[target] = digest
    packages = v.parse((HERE/'packages.json').read_bytes())
    versions['pi'] = packages['@earendil-works/pi-coding-agent']['version']
    versions['codex'] = 'codex-cli '+packages['@openai/codex']['version'].removesuffix('-linux-arm64')
    controls = []
    for name in guest.CLIENTS:
        for limit in (2, 1):
            row = v.parse(take('CONTROL'))
            _control(row, name, limit, versions)
            if limit == 1:
                v.require((row['config_sha256'] == controls[-1]['config_sha256']) == (name in guest.ENTRY),
                          'unexpected configuration change')
            controls.append(row)
    v.require(take('memory.peak') == '', 'invalid memory counter')
    memory = _number(take('count'))
    v.require(take('pids.peak') == '', 'invalid process counter')
    pids = _number(take('count'))
    v.require(take('cpu.stat') == '', 'missing CPU counters')
    cpu = _number(take('usage_usec'))
    v.require(take('cgroup.events') == '' and take('populated') == take('frozen') == take('exit') == '0',
              'guest cleanup or exit failed')
    elapsed = None
    if accelerator:
        elapsed = _number(take('HOST_ELAPSED_MS'))
        v.require(elapsed < ledger.CONTROL_SECONDS*1000, 'late guest completion')
    data = _ledger(v.parse(take('LEDGER')))
    v.require(next(records, None) is None, 'unexpected extra record')
    return dict(arch=arch, accelerator=accelerator, builds=builds, controls=controls,
                memory_peak_bytes=memory, pids_peak=pids, cpu_usage_usec=cpu, final_populated=0,
                guest_exit=0, host_elapsed_ms=elapsed, offline_ledger=data)


def check(lines, arch):
    """Validate stripped stdout lines in order. Return only known, redacted fields.

    This is an offline consistency check. The caller must separately verify the
    executable inputs and process exit status. Legacy ARM logs without host
    markers have no measured accelerator or wall time and return None for both.
    """
    try:
        return _check(lines, arch)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, RecursionError, OSError):
        raise ValueError('invalid offline client receipts') from None


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('arch', choices=tuple(_BACKENDS))
    try:
        print(guest.compact(check((line.rstrip('\r\n') for line in sys.stdin), parser.parse_args().arch)))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
