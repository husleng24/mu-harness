"""Collect offline product checks from an unprivileged Mac and review disconnected guest counters."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as xml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'benchmarks'), str(ROOT/'tests/guest')]
from amd64 import matrix
from goal import diagnostic_driver as d

v = d.v
SUITES = dict(zip(matrix.SUITES[:4], v.CTEST))
RELEASE = ['-DCMAKE_BUILD_TYPE=Release'] + ['-DMU_BUILD_'+k+'=ON' for k in
           'TUI STORE CODEX ANTHROPIC KIMI GLM DEEPSEEK DOUBAO GEMINI'.split()]
DEBUG = ['-DCMAKE_BUILD_TYPE=Debug', '-DMU_ENABLE_SANITIZERS=ON']
FLAGS = dict(baseline=RELEASE, tools=DEBUG+['-DMU_BUILD_TOOLS=ON', '-DMU_BUILD_STORE=OFF'],
             store=DEBUG+['-DMU_BUILD_TOOLS=ON', '-DMU_BUILD_STORE=ON'],
             environment=DEBUG+['-DMU_BUILD_HOST=OFF', '-DMU_BUILD_ENVIRONMENT=ON'])


def offline(lines):
    rows = [v.parse(line.encode()) for line in lines if line.startswith('{')]
    v.require(len(rows) == 4*len(v.SCENARIOS)+len(v.CHAT), 'missing offline scenarios')
    pairs = {}
    for mode in ('decision', 'keep'):
        prefix = mode+' offline decisions=4 completed=True approved=True bytes=True readback=True'
        v.require(lines.count(prefix) == lines.count(mode+' independent_checks=2') == 1, 'missing pair')
        pairs[mode] = [4, 1, 2]
    total, = [int(m[1]) for line in lines if (m := re.fullmatch(r'Ran (\d+) tests? in [\d.]+s', line))]
    v.require(lines.count('OK') == 1 and lines.count(
        'All trial tables, interruption inventories and long-task receipts match.') == 1, 'offline checks')
    details = dict(environment_pair=pairs, chat_smoke=rows[-len(v.CHAT):], historical_tables=dict(exit=0),
                   live_unit=dict(exit=0, total=total))
    for name, pair in v.LONG.items():
        details[name] = [x for x in rows if (x.get('mode'), x.get('storage')) == pair]
    for name in v.OFFLINE:
        v.check_control({}, 'R41/F/linux', name, details[name])
    return details


def ctest(lines):
    rows = [m.groups() for line in lines if (m := re.fullmatch(
        r'(\d+)/(\d+) Test\s+#(\d+): ([\w.+-]+) +\.+ *Passed +[\d.]+ sec', line))]
    series = list(range(1, len(rows)+1))
    names = sorted(v.names([r[3] for r in rows]))
    digest = v.sha(('\n'.join(names)+'\n').encode())
    v.require(rows and [int(r[0]) for r in rows] == series and sorted(int(r[2]) for r in rows) == series
              and all(int(r[1]) == len(rows) for r in rows)
              and [line for line in lines if line.startswith('CTEST_VERIFIED ')] ==
              [f'CTEST_VERIFIED {len(rows)} {digest}'], 'CTest list, execution or receipt mismatch')
    return names


def guest_checks(folder, commit, source, *, repository_folder=None):
    details, suites, archives = {}, {}, set()
    for suite in matrix.SUITES:
        separate = suite not in SUITES and repository_folder is not None
        item = d.load(repository_folder if separate else folder, suite+'.json')
        v.require(matrix.complete(item) and item['suite'] == suite and item['commit'] == commit
                  and item['accelerator'] == 'kvm' and item['arch'] == 'x86_64'
                  and item['source_sha256'] == v.sha(matrix.canonical(source)), 'guest or source drift')
        for key in ('log_sha256', 'initrd_sha256'):
            v.fingerprint(item[key])
        v.require(item['initrd_sha256'] not in archives, 'repeated initrd')
        archives.add(item['initrd_sha256'])
        lines = item['observed']
        v.require(any(s.startswith('Linux ') and ' x86_64 ' in s for s in lines), 'guest architecture')
        summary = {k: val for k, val in item.items() if k != 'observed'}
        if separate:
            v.fingerprint(item['installer_sha256'])
            loader = [s for s in lines if s.startswith('LOADER ')]
            v.require(len(loader) == 4 and loader[0] == 'LOADER bash original missing'
                      and re.fullmatch(r'LOADER bash and cc verified [1-9]\d*', loader[1])
                      and loader[2:] == ['LOADER linker original missing', 'LOADER restricted compile and run verified'],
                      'missing loader checks')
            summary['loader'] = loader
        for name in ('memory.peak', 'pids.peak'):
            count, = [int(line.split()[1]) for line in lines if line.startswith(name+' ')]
            summary[name] = v.integer(count, 1)
        if suite != 'supervisor':
            marker = 'SOURCE_VERIFIED '+str(len(source))+' '+item['source_sha256']
            v.require([s for s in lines if s.startswith('SOURCE_VERIFIED ')] == [marker]*2
                      and any(s.startswith('glibc ') for s in lines)
                      and 'uid=1000(mu) gid=1000(mu) groups=1000(mu)' in lines
                      and any(s.split() == ['NoNewPrivs:', '1'] for s in lines), 'unverified build context')
        if suite in SUITES:
            passed = ctest(lines)
            result = dict(summary, total=len(passed), passed=passed, skipped=[], flags=FLAGS[suite])
            details[SUITES[suite]] = result
            if suite == 'baseline':
                result['binary_sha256'], = [s.split()[0] for s in lines if s.endswith('  /tmp/build/mu')]
                result['minimal'] = [s for s in lines if s.startswith('fixture=')]
                v.require('CLI source help=0 update=1' in lines and 'PROBE default=0 custom=0' in lines,
                          'missing integrated CLI or dual-root checks')
                details.update(offline(lines))
            else:
                result.update(asan='linked libasan' in lines, ubsan='linked libubsan' in lines)
        else:
            summary['passed'] = v.names([s[5:] for s in lines if s.startswith('PASS ')])
            summary['populated'] = 0
            if suite == 'supervisor':
                summary['receipts'] = [v.parse(line.encode()) for line in lines if line.startswith('{')]
            else:
                summary['self_build'] = [s for s in lines if s.startswith('self-')]
            suites[suite] = summary
    v.check_repository_suites(suites)
    details['repository'] = dict(exit=0, passed=v.CASES['repository'], log_sha256=v.object_digest(suites), suites=suites)
    return details


def junit(inventory, report):
    registered = v.names([x['name'] for x in json.loads(inventory)['tests']])
    cases = xml.parse(report).findall('testcase')
    v.require(v.names([row.get('name') for row in cases]) == registered and
              all(row.get('status') == 'run' and all(row.find(tag) is None for tag in
                  ('skipped', 'failure', 'error')) for row in cases), 'missing or failed CTest')
    return registered


def darwin(source, folder, suite, selected):
    """Use fresh short absolute paths for each build and keep raw command logs outside the study."""
    v.require(sys.platform == 'darwin' and os.getuid() != 0, 'native unprivileged macOS required')
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp, (folder/(suite+'.log')).open('xb') as log:
        work = Path(tmp)
        root, build, home = work/'src', work/'build', work/'home'
        home.mkdir(mode=0o700)
        for name, (mode, data) in source.items():
            path = root/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode & 0o777)
        env = dict(PATH=str(Path(sys.executable).parent)+':/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin',
                   HOME=str(home), TMPDIR=tmp, LC_ALL='C', TERM='xterm-256color', PYTHONDONTWRITEBYTECODE='1')
        if suite != 'baseline':
            env.update(ASAN_OPTIONS='halt_on_error=1', UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')

        def run(*args, expected=0):
            log.write(matrix.canonical(list(map(str, args)))+b'\n')
            log.flush()
            proc = subprocess.run(args, env=env, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, timeout=1200)
            log.write(proc.stdout)
            log.write(f'\nexit {proc.returncode}\n'.encode())
            v.require(proc.returncode == expected, f'{suite} {args[0]} failed with {proc.returncode}')
            return proc.stdout

        run('cmake', '-S', '.', '-B', build, *FLAGS[suite])
        run('cmake', '--build', build, '--parallel', '4')
        cmd = ['ctest', '--test-dir', build]
        registered = run(*cmd, '--show-only=json-v1')
        out = work/'results.xml'
        run(*cmd, '-j2', '--output-on-failure', '--no-tests=error', '--output-junit', out)
        passed = junit(registered, out)
        if suite == 'baseline':
            v.require(run(build/'mu-minimal') == b'fixture=7 answer=8\nfixture=9 answer=10\n', 'incorrect example')
            v.require(b'(source)' in run(build/'mu', '--version') and b'mu run ' in run(build/'mu', '--help') and
                      b'Rebuild' in run(build/'mu', 'update', '--check', expected=1), 'invalid source CLI')
            peer = build/'decision_peer'
            outputs = [run('python3', '-B', 'benchmarks/decision/environment_pair.py', peer)]
            for opts in ([], ['--store'], ['--checkpoint'], ['--checkpoint', '--store']):
                outputs.append(run('python3', '-B', 'benchmarks/decision/long_tasks.py', peer, *opts))
            outputs.append(run('python3', '-B', 'benchmarks/decision/chat_budget.py', peer,
                               'benchmarks/live/evidence/long-70/b_tengo.zip', '--smoke'))
            outputs.append(run('bash', 'benchmarks/live/verify.sh'))
            outputs.append(run('python3', '-B', '-m', 'unittest', 'discover', '-s', 'benchmarks/live'))
            details = offline(matrix.summary(b'\n'.join(outputs), 0)['observed'])
            # Replay the exact diagnostic on the new peer. Its executable digest is
            # independent of the observations and can vary with the build path.
            script = 'candidate.py' if selected == 'C' else 'history_cost.py'
            actual = v.parse(run('python3', '-IB', ROOT/'benchmarks/diagnosis'/script, peer))
            before = d.load(d.ROOT, 'evidence/history-'+selected.lower()+'.json')
            v.require(actual == dict(before, peer_sha256=v.sha(peer.read_bytes())), 'changed default decisions')
            d.save(folder, 'decisions.json', actual)
            extra = dict(minimal=['fixture=7 answer=8', 'fixture=9 answer=10'],
                         binary_sha256=v.sha((build/'mu').read_bytes()))
        else:
            target = build/'test_environment'
            links = run('otool', '-L', target)
            symbols = run('nm', '-u', target)
            v.require(b'libclang_rt.asan' in links and b'__asan_' in symbols and b'__ubsan_' in symbols,
                      'missing sanitizer instrumentation')
            details = {}
            extra = dict(asan=True, ubsan=True, linked_example=target.name, symbols_sha256=v.sha(symbols))
        observed = {str(p.relative_to(root)): (p.stat().st_mode, p.read_bytes())
                    for p in root.rglob('*') if p.is_file()}
        v.require(observed == source, 'Darwin source changed')
        log.flush()
        details[SUITES[suite]] = dict(arch=platform.machine(), exit=0, passed=passed, total=len(passed),
                                     skipped=[], flags=FLAGS[suite], log_sha256=v.sha(Path(log.name).read_bytes()), **extra)
        return details


def inputs(commit):
    source = {k: value for k, value in matrix.launch.snapshot(commit, 'clean').items() if matrix.selected(k)}
    manifest = {k: [mode, len(data), v.sha(data)] for k, (mode, data) in source.items()}
    return source, manifest


def verify_results(plan, selected, system, details):
    """Compare inventories by name with B Release and the corresponding A debug configurations."""
    group = 'R41/F/'+system
    earlier = d.load(d.ROOT, 'evidence/a-'+system+'.json')['details']
    b = d.load(d.ROOT, 'evidence/b-matrix.json')['platforms'][system]
    v.require(set(details) == set(v.OFFLINE+v.CTEST+(['repository'] if system == 'linux' else [])), 'missing checks')
    added = {}
    for name in v.CTEST:
        prior = (b['details'] if name == 'release' else earlier)[name]
        before, now = set(prior['passed']), set(details[name]['passed'])
        v.require(before <= now, 'missing tests in '+name+': '+str(sorted(before-now)))
        added[name] = sorted(now-before)
    for key, item in details.items():
        v.check_control(plan, group, key, item)
    return dict(commit=plan['versions'][selected]['commit'], platform=system, added=added,
                checks={k: True for k in details}, details=details)


def collect_mac(folder):
    report, plan, _, _, _ = v._review(d.ROOT)
    selected = report['summary']['selected']
    v.require(selected in ('B', 'C'), 'validation incomplete')
    folder.mkdir(mode=0o700)
    commit = plan['versions'][selected]['commit']
    source, manifest = inputs(commit)
    all_details = {}
    for suite in SUITES:
        results = darwin(source, folder, suite, selected)
        print(suite, results[SUITES[suite]]['total'], flush=True)
        all_details.update(results)
    receipt = verify_results(plan, selected, 'darwin', all_details)
    receipt.update(source_sha256=v.sha(matrix.canonical(manifest)), files=len(manifest))
    d.save(folder, 'darwin.json', receipt)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    collect_mac(parser.parse_args().directory)
