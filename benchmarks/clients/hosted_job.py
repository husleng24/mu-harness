"""Render or audit a public diagnostic workflow using local Git objects only.

The caller must compare the destination branch tip with before immediately
before a non-forced push. This module neither reads the remote nor writes files.
"""
import hashlib
import os
from pathlib import Path
import re
import subprocess


BASE = '2d696ead3bfbff41bb78ff917fb3949296cbaaf8'
BRANCH = 'bench/r34-controls-01'
WORKFLOW = '.github/workflows/deep-swe.yml'
# Each reviewed transition replaces the whole normalized tree pin.
# The saved-part reader, D3 receipt collector and pre-guest input cache
# have separate pins. None changes the guest program or scoring.
BEFORE_PARTS = '4790af540b07d874ba8b8927fc2111478915fb78'
PARTS_TREE = bytes.fromhex('15336707c7b6bc172b0c3284eb3608e4a3f1471b01938ab43ccf669c142d7152')
DATABASE_TREE = bytes.fromhex('6036ac537decdb1f1d41067fd8963dd185de7ef0b3cd7a259d444c946c4e0127')
BEFORE_CACHE = 'bcbddf86c5e4b7a425646018be17ce1da69f79cd'
CACHE_TREE = bytes.fromhex('42b5cb6c8051ab902e381f7b1f4edd2fb50fe6ec5e987344467bcd37837b88b6')
BEFORE_C_BUILD = 'dc0c6508878f94740347e8ddd62a2a6027458c62'
C_BUILD = 'a29ff2489f87199b253e09dff00f3f70438eeca1'
C_TREE = bytes.fromhex('63c091559649e4b065a303bc20fafe8cd0cb84e45d00e705f47b354624f1e97a')
# Full public trees with the assignment reader and either frozen product
# in the shared mu-b build slot. Neither contains a task assignment.
VALIDATION = {
    'B': bytes.fromhex('3e6b304338c6471c9d1207a1b85a61b2b3b24b967924a44131253674a06a68ac'),
    'C': bytes.fromhex('a0c4d52e655b1a07cfd080a2cdd6bfb9e3126a1955e2ce97777704f813045beb'),
}
# Post-verifier counters only. This input can never start a paid job or score.
PROBE = bytes.fromhex('4331bab9e08b05d37120202bfece318c97360e7e87436b16bd593b19de39b612')
# Both products after this probe share the same grader-only localhost fix.
AFTER_PROBE = 'cdd65c478d1049dbad2ae8af815f5d86abb27c17'
RECHECK = {
    'B': bytes.fromhex('a4d7e231b5243ae727c54d5e297a70036de5809466d63307f79ddd7115b5b1b7'),
    'C': bytes.fromhex('8f15be20e65781e95b3dbec331e0c11a2705e7a74b7f72a7ffdefa045e968d45'),
}
# Only for the failed T1 calibration and its reviewed non-scoring observer.
GRADER_DIAGNOSTICS = {
    '043d0b9c5c6af22e4d79b899da558a60a00dd12f':
        bytes.fromhex('a78b3b3184b99264a89d35f1ebd1c2d687e0acb2a98af13732019061c31acd43'),
    '58e9a1fcc14817ee94419815236e736c20872955':
        bytes.fromhex('e9d7383acd42ebcb054a001a271f67f226d455ab9ac853023c7f198ce4dc1883'),
    '41dad818d00f882ec57896f5436009d7df492437':
        bytes.fromhex('836954baaa4e7b8d61060819ec153d44809ae6fb3a439f6635ad80d987055274'),
    'd2375d18a3ad720957ddc8a85d164b190bb6abe5':
        bytes.fromhex('836954baaa4e7b8d61060819ec153d44809ae6fb3a439f6635ad80d987055274'),
    '580580c7338394c9a8788ff5ddbced52fca2e690':
        bytes.fromhex('6079ab4ef468aa84317629428ae4672eeeae928b7b07b128e17f172888e65282'),
    '5d4803176023279313b1f05906be7309d00d3ed0':
        bytes.fromhex('312c6872be6075db1408f905f2cf4aefcfa09b8fe1f0394d23de6f0e1bf86c5f'),
    '0aabdbb98c181612df492bf6b2a03ee057c3c1e9':
        bytes.fromhex('a5ecc589bff21aa7730e57d3d033ff6b41f8260dcfa7f1041b2b7f3a3f528549'),
    '0c5acaa82c680ad455425622cadd15f2a3c7adb3':
        bytes.fromhex('44452f015acc55df9439d58b672eb625c5c803135d8b8bc6d8b95fa8e1f82486'),
}
# T1 alone releases the collection clone before the verifier. All three
# clients keep the same frozen binaries and use the same grader for this slot.
RECLAIM_FROM = '0f5e0eefd6ab3a748e7c4ce18ae60713f75fa12a'
T1_GRADER = bytes.fromhex('9d0d38b66fef015328b2e2a56e7badbcba42604d857e5d1e6185c7730bb91c1f')
# The public D1 probe emits only fixed failure sites and cannot certify a client.
CODEX_DIAGNOSTICS = {
    '90714e3608435f442fc96d8769c654969720e224':
        bytes.fromhex('9287cee1bbef9ff7155c5170e7e8fe6de7ba46ec2715b80fe9316c25d3c9b2fa'),
    '80f4317672ce8d397852e68758e28d16396892d0':
        bytes.fromhex('caec2c6e87d88523833bad6723196d5f1f34dc41befc152982d4b990c2cc884b'),
    '98bedc59175759a5aa372a4c374def42fd1e06d5':
        bytes.fromhex('1e066814dd8272fbf0755114bb475415de5362e3b4e01afac14f1cc640a1f07e'),
    '1ece820c809c853819f07da979b87de4c59dfe7c':
        bytes.fromhex('3aec3aa9bf6591c159cbce94cdbcbb9ecd73349ba5c76ccff878376b38cb29b1'),
    'e595a316e4dc2822186a60bd8c3a7b4050bb77fd':
        bytes.fromhex('e9fdb90e633da5f58a35da81da31c7a8129f2319cdfc3dde860b06d73c8bba64'),
    '38e9ad054ec6a44a7a8c9d92080187007f1e4f67':
        bytes.fromhex('5542a83d62db70ab1b8b1f5f3bb3120857eeb585f47fe385def31b2d91a9e604'),
    '3749828c22a492c6422af1f92461819a54c3b05c':
        bytes.fromhex('ca321bd9ee8a17acfcf9c039ee0515d1b8160e5638e9a9f906bd087a14442876'),
    'bffa86d142d497d5d8fe2372838790d7109c2138':
        bytes.fromhex('2e7ad32d30f44ccbd56e75f25d5d3fa0729801e9cdc418450954d5637ad71fa1'),
    'abea81c0498fb12c06bf3be8334c98072fd2a9ab':
        bytes.fromhex('2012d60a739eef989df3ab0b96bf7bb7447e508ab2d7e4ff806a1db999243f1e'),
    'f6abe31c2c8259010a4dfed0df56e460edd15281':
        bytes.fromhex('11d581267fa4b67794fbd1210523a994ef9f3322241e92e0d743db200d873b0a'),
    'a3dac2b72dc7068605618ee13e860d317718f3cb':
        bytes.fromhex('bf5fc657c769b96a3b1e3fa01c22033e13fcf520c8e612fc30f97ac70dee7ade'),
}
# Preserve the client, complete input tree and consumed pin of every D1
# job superseded or stopped before certification. None counts as evidence.
PRIOR_TREE = bytes.fromhex('2f79e7460f40da12d2f2a08453ebcd94fcb158a2b83ad0a23b5b8d5f7e0e5e95')
PRIOR_CLIENTS = {
    '1c9880a93a698f1c881dcd9b45a88ca1565387a6': ('mu-b',
        bytes.fromhex('fe6a90d2b136ec1838c8b1e755603bb3399e2d9c8e0a9ca41da09957f669886c')),
    '76b2a1a113e63c5bd51c7e57574f0142c749a432': ('mu-b', PRIOR_TREE),
    'f72375fc0609ba86693f5006d48666dbdb2dcc05': ('pi', PRIOR_TREE),
    'a3dac2b72dc7068605618ee13e860d317718f3cb': ('codex', PRIOR_TREE),
    'abea81c0498fb12c06bf3be8334c98072fd2a9ab': ('codex',
        bytes.fromhex('451d8ac62a3dc1f009017a305fb4cdcef6e59df84fc39ab7fa9a6f9f3cbcbb49')),
}
# Only on the D1 control after V3/C. Freeze the same normalized tree
# across all three clients, the T calibrations and the graded tasks.
FINAL = {
    'B': bytes.fromhex('cb01d455529529e289fff3a1f3a58acc1c2dc105b425483dacc62c41f0088002'),
    'C': bytes.fromhex('e0e07f3e6df91bc02806b701951c3ebccb078b39625577208f8ca93380fd4d64'),
}
RESTORE_TOOLS = b"""      - name: Restore public client inputs
        uses: actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9
        id: tools
        with:
          key: mu-public-x64-v1-${{ hashFiles('tests/guest/launch.py', 'tests/guest/amd64/*.lock', 'benchmarks/clients/packages*.json', 'benchmarks/clients/runner_inputs.py') }}
          path: ${{ runner.temp }}/mu-public/tools
"""
RESTORE_DISK = b"""      - name: Restore original @SLOT@ disk
        uses: actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9
        id: disk
        with:
          key: mu-public-disk-@SLOT@-v1-${{ hashFiles('benchmarks/goal/public.json', 'benchmarks/goal/source.json') }}
          path: ${{ runner.temp }}/mu-public/@SLOT@
"""
VERIFY_INPUTS = b"""      - name: Verify public inputs before use or storage
        run: |
          set -euo pipefail
          umask 077
          env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB benchmarks/clients/runner_cache.py "$RUNNER_TEMP/mu-public" @SLOT@
      - name: Save verified public client inputs
        if: steps.tools.outputs.cache-hit != 'true'
        uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9
        with:
          key: ${{ steps.tools.outputs.cache-primary-key }}
          path: ${{ runner.temp }}/mu-public/tools
"""
SAVE_DISK = b"""      - name: Save verified public disk
        if: steps.disk.outputs.cache-hit != 'true'
        uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9
        with:
          key: ${{ steps.disk.outputs.cache-primary-key }}
          path: ${{ runner.temp }}/mu-public/@SLOT@
"""
CACHE_STEPS = RESTORE_TOOLS + RESTORE_DISK + VERIFY_INPUTS + SAVE_DISK
TOOLS_ONLY = RESTORE_TOOLS + VERIFY_INPUTS.replace(b'@SLOT@', b'tools')
ARGS = re.compile(rb'--slot ([DVT][123])(?: --client (mu-[ab]|pi|codex))? --run "\$GITHUB_RUN_ID" --pin ([a-f0-9]{64})')


def _check(ok):
    if not ok:
        raise ValueError('unverified hosted job')


def _git(*args):
    env = dict(PATH=os.environ['PATH'], GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git', '--no-replace-objects', '-c', 'protocol.allow=never', *args],
                                   cwd=Path(__file__).resolve().parents[2], env=env,
                                   stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)


def _tree(commit):
    # Compare every path, mode, object type and ID. Only the workflow blob
    # and the two tree IDs containing it may differ, including empty trees.
    raw = _git('ls-tree', '--full-tree', '-r', '-t', '-z', commit)
    for entry in (b'040000 tree .github', b'040000 tree .github/workflows',
                  b'100644 blob '+WORKFLOW.encode()):
        prefix, path = entry.rsplit(b' ', 1)
        rule = rb'(?<![^\x00])'+prefix+rb' [0-9a-f]{40}\t'+re.escape(path)+rb'\x00'
        raw, n = re.subn(rule, entry+b'\0', raw)
        _check(n == 1)
    return hashlib.sha256(raw).digest()


def _selection(commit, pin, slot, client):
    _check(re.fullmatch('[a-f0-9]{40}', commit) and re.fullmatch('[a-f0-9]{64}', pin)
           and ((slot in ('D1', 'D2', 'D3') and client in ('mu-a', 'mu-b'))
                or (re.fullmatch('[VT][123]', slot) and client in ('calibration', 'mu-b'))
                or (slot in ('D1', 'T1', 'T2', 'T3') and client in ('pi', 'codex'))))


def _render(template, before, pin, slot, client, *, cached=False):
    _selection(before, pin, slot, client)
    assigned = slot[0] in 'VT'
    _check(not assigned or cached)
    calibration = client == 'calibration'
    mode = b'calibration' if calibration else b'trial'
    title = b'Grader calibration' if calibration else b'Native diagnostic trial'
    selection = f'--slot {slot}'
    if calibration:
        runner = b'benchmarks/clients/native_runner.py'
        _check(cached and template.count(runner) == 1)
        template = template.replace(runner, b'benchmarks/clients/heldout_link.py')
    else:
        selection += f' --client {client}'
    # For assigned trials the disk is fetched after authentication, inside
    # the wait loop. The total job and guest budgets stay unchanged.
    wait = b'{1..14900}' if assigned and not calibration else b'{1..13600}'
    before_field, = re.findall(rb"github.event.before == '[a-f0-9]{40}'", template)
    original, = [m.group() for m in ARGS.finditer(template)]
    for old, new in (
            (before_field, f"github.event.before == '{before}'".encode()),
            (original, f'{selection} --run "$GITHUB_RUN_ID" --pin {pin}'.encode()),
            (b'name: HTTPX native rehearsal', b'name: '+title),
            (b'timeout-minutes: 45', b'timeout-minutes: 255'),
            (b'{1..950}', wait),
            (b'Await one rehearsal and the independent grader',
             b'Await one '+mode+b' and the independent grader'),
            (b'Publish only synthetic receipt', b'Publish only redacted receipt')):
        _check(template.count(old) == 1)
        template = template.replace(old, new)
    if cached:
        anchor = b'      - name: Prepare disposable test identity and fixed endpoint'
        marker = b'"$root" --slot '
        _check(template.count(anchor) == template.count(marker) == 1)
        steps = TOOLS_ONLY if assigned else CACHE_STEPS.replace(b'@SLOT@', slot.encode())
        template = template.replace(anchor, steps + anchor)
        template = template.replace(marker, b'"$root" --prepared "$RUNNER_TEMP/mu-public" --slot ')
    return template


MATRIX = {
    'B': bytes.fromhex('1afa0098e1e8578f4c102e92b968b01fdc6370fa2c18d5dcd9d2b1a83210ed77'),
    'C': bytes.fromhex('15077b1194ded93e979d0ba33f7d2e4db1e8eda90cea9988a1e3c79c8f7df5e3'),
}


def _matrix(template, before):
    """Retain only checkout and KVM setup. No endpoint, credentials, task inputs or disk cache."""
    header, _ = template.split(b'      - name: Prepare disposable test identity and fixed endpoint')
    field, = re.findall(rb"github.event.before == '[a-f0-9]{40}'", header)
    header = header.replace(field, f"github.event.before == '{before}'".encode())
    header = header.replace(b'HTTPX native rehearsal', b'Offline product verification')
    return header + TOOLS_ONLY + b"""      - name: Verify in disconnected disposable guests
        run: |
          set -euo pipefail
          test "${{ runner.environment }}" = github-hosted
          test "$(uname -m)" = x86_64
          umask 077
          env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -IB tests/guest/amd64/matrix.py "$RUNNER_TEMP/mu-public/tools/client" "$RUNNER_TEMP/matrix"
      - name: Publish offline counters
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: release-verification
          path: ${{ runner.temp }}/matrix/*.json
          if-no-files-found: error
          retention-days: 1
      - name: Clear offline counters
        if: always()
        run: rm -rf -- "${RUNNER_TEMP:?}/matrix"
"""


# The first x86 guest stopped after no-join. Keep its four successful
# builds and bind the three remaining guest suites to this exact predecessor.
REPOSITORY_JOBS = {
    'e2d6fde3ffd252852eb41ffcb0e1497300f5556e':
        bytes.fromhex('191bbb8b8158d09cf8a28aebae113bb632b108938e54a05cd997e8a3c1a696b9'),
    '0c084677cd3baabc08c77369fcde8aa93c387cd1':
        bytes.fromhex('7578d489a0d609cc7abc67da34afb4764370cee2bdf9f31c08b4dbd50e87a09c'),
}


def _repository(template, before):
    result = _matrix(template, before)
    for field, extra in [(b'qemu-system-x86 seabios', b' patchelf'),
                         (b'"$RUNNER_TEMP/matrix"\n', b' --repository-only')]:
        _check(result.count(field) == 1)
        result = result.replace(field, field.rstrip()+extra+field[len(field.rstrip()):])
    return result


def render_repository(before):
    _check(before in REPOSITORY_JOBS)
    verify_matrix(before, 'B')
    return _repository(_git('cat-file', 'blob', BASE+':'+WORKFLOW), before)


def _last_validation(report):
    _check(report and report.get('slot') == 'V3' and report['client'] == 'mu-b' and report['product'] == 'C')


def render_matrix(before):
    _check(re.fullmatch('[0-9a-f]{40}', before))
    source, _, report, cached = _history(before)
    _check(cached)
    _last_validation(report)
    return _matrix(source, before)


def verify_matrix(head, version):
    _check(re.fullmatch('[0-9a-f]{40}', head) and version in MATRIX)
    _, _, report, _ = _history(head)
    _check(report and report.get('offline') and report['product'] == version)
    return report


# This pins only the supervisor variant. The desktop separately checks
# the manifest, previous bill and explicit amendment before any assignment.
BATCH_FROM = '270def65b93b06a1f959b4cfc725606fb1631da2'
BATCH = bytes.fromhex('0fd53c0cd4b232d206aec44c8fbddc6e7be235314d99e148169a528f4ca98965')
T1_BATCH = bytes.fromhex('0934a585de5261a74776a3f2c879c1c2dce9869b4fe689f593c52ccb4a0b145c')
# These offline delivery builds have no client identity or trial.
# Pin each parent to one child and its complete tree including the workflow.
DELIVERY_BUILDS = {
    '0f8860921b36f8be7c13b4a23d0de9bdedefa1b3':
        ('8daee3d322d1894f1729405a88d6b097d2b450a8', '2d582fc8e56c21425edd39cab0223408ab4daa4c'),
    '8daee3d322d1894f1729405a88d6b097d2b450a8':
        ('f1535d4571b65d9ac2e6f1661f64f1f9d82e4ddc', '85218ca5f836958a2cfde39bc678a6f0a5086b46'),
    'f1535d4571b65d9ac2e6f1661f64f1f9d82e4ddc':
        ('f37538bd11e887399de16ea9a9d1fcebb2e8fc7a', 'a02a71f0e5d1eb38af038c2814045a0ec8d453d9'),
}
# Only a public D1 synthetic control can follow these exact deployments.
BATCH_PROBES = {
    '409fe8507eaf255c8857df696334b3db584d5848': FINAL['B'],
    'ce3a47197235660be8971ecc3fad9626da4f2063': BATCH,
    'faef9cd565fe24f3283eb606f52def92d6b5c524': BATCH,
    'fac8313e58db2e7e8bd9edbc73a9d70e838f6fec': BATCH,
    '942bc69e9a143261007da348dbe84e22073f05cf': BATCH,
    '37b49ce4b4b6333013045938e80aa332bc485da1': BATCH,
    'f37538bd11e887399de16ea9a9d1fcebb2e8fc7a': BATCH,
    '772750c6ed81d8d51290b96bf9f80a516ee0cf9e': BATCH,
}


def _history(head):
    source = _git('cat-file', 'blob', BASE+':'+WORKFLOW)
    _check(f'branches: [{BRANCH}]'.encode() in source and f"github.ref == 'refs/heads/{BRANCH}'".encode() in source)
    pins = {ARGS.search(source)[3].decode()}
    last, report, cached = BASE, None, False
    if head != BASE:
        phase, products, reclaimed, batch = 'D', VALIDATION, False, False
        locked = _tree(BASE)
        lines = _git('log', '--first-parent', '--no-notes', '--no-show-signature', '--no-color',
                     '--format=%H %T %P', head, '^'+BASE).decode('ascii').strip().splitlines()
        for row in reversed(lines):
            commit, tree, parent = row.split()
            _check(parent == last)
            if parent == AFTER_PROBE:
                _check(phase == 'V' and locked == PROBE)
                products = RECHECK
            # This exact Git object is an offline build, with no desktop
            # identity or trial. Keep all previously consumed pins.
            if parent in DELIVERY_BUILDS:
                _check((commit, tree) == DELIVERY_BUILDS[parent] and phase == 'T' and batch
                       and products is FINAL and locked == FINAL['B'])
                last, report = commit, None
                continue
            if parent == BEFORE_C_BUILD:
                _check(cached and commit == C_BUILD and _tree(commit) == C_TREE)
                locked, last, report = C_TREE, commit, None
                continue
            raw = _git('cat-file', 'blob', commit+':'+WORKFLOW)
            actual = _tree(commit)
            if parent in REPOSITORY_JOBS:
                _check(phase == 'offline' and report['product'] == 'B' and actual == REPOSITORY_JOBS[parent]
                       and raw == _repository(source, parent))
                locked, last = actual, commit
                report = dict(offline=True, repository=True, before=parent, head=commit, tree=tree, branch=BRANCH,
                              workflow_sha256=hashlib.sha256(raw).hexdigest(), product='B')
                continue
            if actual in MATRIX.values():
                _check(phase == 'V' and cached and products is RECHECK and raw == _matrix(source, parent))
                _last_validation(report)
                version, = [key for key, value in MATRIX.items() if value == actual]
                phase, locked, last = 'offline', actual, commit
                report = dict(offline=True, before=parent, head=commit, tree=tree, branch=BRANCH,
                              workflow_sha256=hashlib.sha256(raw).hexdigest(), product=version)
                continue
            match, = ARGS.findall(raw)
            slot, client, pin = [part.decode() for part in match]
            if not client:
                client = 'calibration'
            if parent == BEFORE_PARTS:
                _check((slot, client) == ('D1', 'mu-a'))
                locked = PARTS_TREE
            if parent == BEFORE_CACHE:
                _check((slot, client) == ('D3', 'mu-a'))
                cached, locked = True, CACHE_TREE
            elif not cached and slot == 'D3':
                locked = DATABASE_TREE
            if commit in PRIOR_CLIENTS:
                prior_client, tree_digest = PRIOR_CLIENTS[commit]
                _check(phase == 'offline' and report['product'] == 'B'
                       and (slot, client) == ('D1', prior_client)
                       and actual == tree_digest and pin not in pins
                       and raw == _render(source, parent, pin, slot, client, cached=cached))
                pins.add(pin)
                last, report = commit, dict(failed=True, product='B')
                continue
            if parent in GRADER_DIAGNOSTICS or parent in CODEX_DIAGNOSTICS or parent in BATCH_PROBES:
                grader = parent in GRADER_DIAGNOSTICS
                if parent in BATCH_PROBES:
                    _check(phase == 'T' and products is FINAL and locked == FINAL['B'] and reclaimed
                           and (slot, client) == ('D1', 'codex') and actual == BATCH_PROBES[parent])
                elif grader:
                    _check(phase == 'T' and products is FINAL and locked == FINAL['B']
                           and (slot, client) == ('T1', 'calibration') and actual == GRADER_DIAGNOSTICS[parent])
                else:
                    _check(phase in ('offline', 'control') and report['product'] == 'B'
                           and (slot, client) == ('D1', 'codex') and actual == CODEX_DIAGNOSTICS[parent])
                _check(pin not in pins and raw == _render(source, parent, pin, slot, client, cached=cached))
                pins.add(pin)
                last = commit
                report = dict(base=BASE, before=parent, head=commit, tree=tree, branch=BRANCH,
                              workflow_sha256=hashlib.sha256(raw).hexdigest(), pin=pin, slot=slot, client=client,
                              product='B', diagnostic=True)
                if not grader:
                    report['control'] = True
                continue
            if parent == RECLAIM_FROM:
                _check(phase == 'T' and products is FINAL and locked == FINAL['B']
                       and report.get('diagnostic') and report.get('slot') == 'T1'
                       and (slot, client) == ('T1', 'calibration'))
                reclaimed = True
            if parent == BATCH_FROM:
                _check(phase == 'T' and reclaimed and report.get('diagnostic') and report['client'] == 'codex'
                       and (slot, client) == ('T1', 'codex'))
                batch = True
            # The offline job and every final client use the same measured product.
            if phase == 'offline':
                _check(slot == 'D1' and actual == FINAL[report['product']])
                products, locked, phase = FINAL, actual, 'control'
            if client in ('pi', 'codex'):
                _check(products is FINAL)
            if phase == 'control':
                _check((slot == 'D1' and client in ('mu-b', 'pi', 'codex')) or slot.startswith('T'))
                if slot.startswith('T'):
                    phase = 'T'
            elif phase == 'T':
                _check(slot.startswith('T'))
            elif slot[0] in 'VT':
                _check(slot[0] != 'T' or products is not RECHECK)
                if actual == PROBE:
                    _check(cached and products is VALIDATION and slot == 'V1' and client == 'calibration')
                else:
                    _check(cached and actual in products.values())
                phase, locked = slot[0], actual
            else:
                _check(phase == 'D')
            if batch and client == 'codex':
                _check(actual == (T1_BATCH if slot == 'T1' else BATCH))
            else:
                _check(actual == (T1_GRADER if reclaimed and slot == 'T1' else locked))
            _check(pin not in pins and raw == _render(source, parent, pin, slot, client, cached=cached))
            pins.add(pin)
            last = commit
            report = dict(base=BASE, before=parent, head=commit, tree=tree, branch=BRANCH,
                          workflow_sha256=hashlib.sha256(raw).hexdigest(), pin=pin, slot=slot, client=client)
            if actual == PROBE:
                report['diagnostic'] = True
            elif phase in ('V', 'T', 'control'):
                if phase == 'control':
                    report['control'] = True
                product, = [name for name, digest in products.items() if digest == locked]
                report['product'] = product
                if batch and client == 'codex':
                    report['batch_tree_sha256'] = actual.hex()
    _check(last == head)
    return source, pins, report, cached


def render(before, pin, slot, client):
    """Render a template only. The desktop separately enforces release order and admission."""
    _selection(before, pin, slot, client)
    source, pins, _, cached = _history(before)
    _check(pin not in pins)
    return _render(source, before, pin, slot, client, cached=cached or before == BEFORE_CACHE)


def verify(head, pin, slot, client, *, version=None):
    """Return a redacted summary for a direct, single-parent, reviewed job commit."""
    _selection(head, pin, slot, client)
    _, _, report, _ = _history(head)
    _check(report and not report.get('offline') and not report.get('failed')
           and (report['pin'], report['slot'], report['client']) == (pin, slot, client))
    if report.get('control') or slot[0] == 'T' or (slot[0] == 'V' and client == 'mu-b'):
        _check(version in VALIDATION and report.get('product') == version)
    return report
