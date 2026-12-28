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
        program = runner.grader.job(cache, archive, spec, mode)
        # The exact verifier has already written and emitted its reward when
        # this read-only observer begins. The observer gets no project grants.
        observer = Path(grade_signals.__file__).read_bytes()
        program += runner.grader.grade.put('tests/signals.py', observer).encode()
        program += b'inside /bin/bash -eu -c "exec python3 -IB /tests/signals.py" </run/grade 2>/run/probe-errors\n'
        identity = runner.initrd(project, program, spec['disk']['bytes']//512)
        path = project/'probe.job'
        with path.open('xb') as output:
            output.write(program)
        runner.workspace.check_disk(disk, spec['disk'])
        try:
            raw = runner.runner_grade.execute(project, '--job', path, '--disk', disk,
                                              '--expect-initrd', identity, timeout=1800)
        finally:
            runner.workspace.check_disk(disk, spec['disk'])
        runner_commit._boot(raw, spec, program)
        expected = dict(job_sha256=v.sha(program), initrd_sha256=identity)
        row = runner.grader.receipt(raw, spec, mode, expected)
        result = dict(diagnostic=True, slot=spec['slot'], signals=extract(raw))
        result[mode] = row
    return v.canonical(result).encode()
