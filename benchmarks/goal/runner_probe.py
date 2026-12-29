"""Replay one failed grader control in a disposable KVM guest. Never eligible for scoring."""
from pathlib import Path
import re
import shlex
import tempfile

import grade_signals
import runner_holdout as runner
from runner_holdout import require_guest, v


def failed(raw):
    """Emit only allowlisted milestones on the diagnostic guest's failure path."""
    lines = set(raw.splitlines())
    labels = [(b'PREPARE', 'boot'), (b'UNPACKED', 'unpacked'),
              (b'COLLECTED', 'collected'), (b'VERIFIER_EXIT=0', 'verified'),
              (b'END_REWARD', 'reward'), (b'PROBE_REPLAY_1', 'one'), (b'PROBE_REPLAY_2', 'two'),
              (b'PROBE_FIRST', 'first'), (b'PROBE_SECOND', 'second'),
              (b'PROBE_READABLE', 'readable'), (b'PROBE_STARTED', 'observer'),
              (b'PROBE_ERROR=AttributeError', 'attribute'), (b'PROBE_ERROR=ValueError', 'value'),
              (b'PROBE_ERROR=PermissionError', 'permission'), (b'PROBE_ERROR=FileNotFoundError', 'missing'),
              (b'PROBE_ERROR=SyntaxError', 'syntax'), (b'PROBE_ERROR=TypeError', 'type'),
              (b'PROBE_ERROR=NameError', 'name'), (b'PROBE_ERROR=OSError', 'system'),
              (b'PROBE_ERROR=other', 'uncategorized')]
    stage = ','.join(label for key, label in labels if key in lines) or 'noexit'
    print('Study stages '+stage, flush=True)


def extract(raw):
    marker, = [line for line in raw.splitlines() if line.startswith(b'SIGNALS ')]
    data = v.parse(marker[8:])
    v.require('verifier' in data and set(data) <= {'verifier', *grade_signals.LOGS},
              'invalid diagnostic sources')
    for counts in data.values():
        v.require(type(counts) is dict and
                  ((set(counts) == {'oversized'} and counts['oversized'] is True)
                   or ('bytes' in counts and set(counts) <= {'bytes', *grade_signals.SIGNS, *grade_signals.LOCATIONS}
                       and all(v.integer(n) <= grade_signals.CAP for n in counts.values()))),
                  'invalid diagnostic counts')
    return data


def observe_go(program, script, observer):
    """After the original verdict only, replay the two literal Go invocations without log filters."""
    put = runner.grader.grade.put
    v.require(program.count(put('tests/test.sh', script).encode()) == 1, 'unexpected diagnostic script')
    lines = script.decode().splitlines()
    lookup = 'export PATH="$(go env GOPATH 2>/dev/null)/bin:$PATH"'
    cache, = [line for line in lines if line.startswith('export GOCACHE=')]
    v.require(lookup in lines and re.fullmatch(r'export GOCACHE="\$\{GOCACHE:-/app/\.[\w-]+\}"', cache),
              'unexpected build environment')
    commands = [line.partition(' | ')[0] for line in lines if line.startswith('go test -json ')]
    v.require(len(commands) == 2, 'unexpected diagnostic pipeline count')
    result = program+put('tests/signals.py', observer).encode()
    result += b'mkdir -m 700 /mnt/tmp/grade-streams\nchown 1000:1000 /mnt/tmp/grade-streams\n'
    for number, command in enumerate(commands, 1):
        argv = shlex.split(command)
        paths = argv[6:-3]
        if paths[:1] == ['-tags']:
            v.require(len(paths) >= 3 and re.fullmatch(r'[\w,]+', paths[1]), 'unexpected Go build tags')
            paths = paths[2:]
        v.require(argv[:6] == ['go', 'test', '-json', '-count=1', '-timeout', '300s']
                  and paths and all(re.fullmatch(r'\./[\w./-]+', p) and '..' not in p.split('/') for p in paths)
                  and argv[-3] == '-run' and argv[-1] == '2>>$RUN_LOG', 'unexpected Go test invocation')
        # An ordinary negative Go test is expected. Preserve capture failures,
        # launch failures and signals instead of confusing them with that result.
        replay = '\n'.join(['cd /app', lookup, cache, 'set +e',
                            shlex.join(argv[:-1])+f' 2>&1 | python3 -IB /tests/signals.py {number} >/dev/null',
                            'codes=("${PIPESTATUS[@]}")',
                            'test "${#codes[@]}" = 2 && test "${codes[0]}" -le 1 && test "${codes[1]}" = 0'])
        result += ('inside /bin/bash -eu -c '+shlex.quote(replay)+' >/run/replay 2>&1\n'
                   +f'echo PROBE_REPLAY_{number}\n').encode()
    return result


def measure(folder, spec, *, prepared=None):
    import runner_commit
    require_guest()
    runner.grader.validate(spec)
    # Select the failed control locally. The remote assignment specifies no operation.
    modes = {'V1': 'nop', 'T1': 'oracle'}
    v.require(spec['slot'] in modes, 'no diagnostic for this slot')
    mode = modes[spec['slot']]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        project = Path(tmp)
        cache, archive = runner.provision(project, spec, prepared=prepared)
        disk = project/'input.disk'
        print('Study stages prepared', flush=True)
        program = runner.grader.job(cache, archive, spec, mode)
        observer = Path(grade_signals.__file__).read_bytes()
        if mode == 'oracle':
            files, _ = runner.grader.material(cache, archive, spec)
            program = observe_go(program, files['tests/test.sh'], observer)
        else:
            program += runner.grader.grade.put('tests/signals.py', observer).encode()
        # Only after scoring can the guest export the fixed categories.
        program += b'''if test -s /mnt/tmp/grade-streams/go-1.stream; then echo PROBE_FIRST; fi
if test -s /mnt/tmp/grade-streams/go-2.stream; then echo PROBE_SECOND; fi
if test -s /mnt/tests/signals.py; then echo PROBE_READABLE; fi
echo PROBE_STARTED
if ! inside /bin/bash -eu -c "exec python3 -IB /tests/signals.py" </run/grade 2>/run/probe-errors; then
    for kind in AttributeError ValueError PermissionError FileNotFoundError SyntaxError TypeError NameError OSError; do
        if grep -q "^${kind}:" /run/probe-errors; then echo "PROBE_ERROR=$kind"; exit 1; fi
    done
    echo PROBE_ERROR=other
    exit 1
fi
'''
        identity = runner.initrd(project, program, spec['disk']['bytes']//512)
        path = project/'probe.job'
        with path.open('xb') as output:
            output.write(program)
        runner.workspace.check_disk(disk, spec['disk'])
        print('Study stages assembled', flush=True)
        try:
            raw = runner.runner_grade.execute(project, '--job', path, '--disk', disk,
                                              '--expect-initrd', identity, timeout=1800)
        finally:
            runner.workspace.check_disk(disk, spec['disk'])
        print('Study stages exited', flush=True)
        runner_commit._boot(raw, spec, program)
        expected = dict(job_sha256=v.sha(program), initrd_sha256=identity)
        row = runner.grader.receipt(raw, spec, mode, expected)
        print('Study stages receipt', flush=True)
        signals = extract(raw)
        print('Study stages observed', flush=True)
        if mode == 'oracle':
            v.require(all(key in signals for key in grade_signals.STREAMS), 'missing diagnostic observations')
        print('Study stages checked', flush=True)
        result = dict(diagnostic=True, slot=spec['slot'], signals=signals)
        result[mode] = row
    return v.canonical(result).encode()
