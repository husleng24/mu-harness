"""Replay one failed grader control in a disposable KVM guest. Never eligible for scoring."""
from pathlib import Path
import tempfile

import grade_signals
import runner_holdout as runner
from runner_holdout import require_guest, v


def failed(raw):
    """Emit only allowlisted milestones on the diagnostic guest's failure path."""
    lines = set(raw.splitlines())
    labels = [(b'PREPARE', 'boot'), (b'UNPACKED', 'unpacked'),
              (b'COLLECTED', 'collected'), (b'VERIFIER_EXIT=0', 'verified'),
              (b'END_REWARD', 'reward'), (b'PROBE_FIRST', 'first'), (b'PROBE_SECOND', 'second'),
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
    """Add a bounded tee before the log filter in an explicitly unscored copy."""
    put = runner.grader.grade.put
    original = put('tests/test.sh', script).encode()
    v.require(program.count(original) == 1, 'unexpected diagnostic script')
    lines = script.splitlines(keepends=True)
    commands = [i for i, line in enumerate(lines) if line.lstrip().startswith(b'go test -json ')]
    v.require(len(commands) == 2, 'unexpected diagnostic pipeline count')
    for number, i in enumerate(commands, 1):
        left, pipe, right = lines[i].partition(b' | ')
        v.require(pipe and right and left.count(b'"') % 2 == left.count(b"'") % 2 == 0,
                  'unexpected diagnostic pipeline')
        lines[i] = left+pipe+f'python3 -IB /tests/signals.py {number}'.encode()+pipe+right
    altered = put('tests/signals.py', observer)+put('tests/test.sh', b''.join(lines))
    # This scratch directory is outside the verifier's report organizer.
    scratch = b'mkdir -m 700 /mnt/tmp/grade-streams\nchown 1000:1000 /mnt/tmp/grade-streams\n'
    return program.replace(original, altered.encode()+scratch)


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
