"""Replay one failed grader control in a disposable KVM guest. Never eligible for scoring."""
from pathlib import Path
import tempfile

import grade_signals
import runner_holdout as runner
from runner_holdout import require_guest, v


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
        program += b'inside /bin/bash -eu -c "exec python3 -IB /tests/signals.py" </run/grade 2>/run/probe-errors\n'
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
