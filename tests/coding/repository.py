"""Explicit disposable Linux guest only. No network, secrets or model calls."""
import difflib
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

SOURCES = ('app/decimal.h', 'env/evidence/range.h', 'env/evidence/log.h',
           'include/mu_cancel.h', 'include/mu_workspace_id.h')
GUEST = 1000
SIZES = ('edges','oversized','large','large-over','large-grow','file-over','patch-over','large-drift')
OWNED = ('owned-close','owned-publish','owned-discard','owned-read','owned-idle','owned-cancel','owned-deny','owned-bad-check')
RECORDED = ('owned-store','decision-store', 'recorded', 'publish-fault', 'launch-fault', 'edit-fault')
MAKE = '''check: /scratch/main.o /scratch/range.o
\tcc $^ -o /scratch/check
\t/scratch/check
/scratch/%.o: %.c
\tcc -Iinclude -c $< -o $@
'''
MAIN = r'''#include "app/decimal.h"
#include <stdio.h>
int ranges(void);
int main(void) {
    size_t n=123;
    int a=mu_decimal("0",&n) && !n;
    int b=ranges();
    for (int i=0;i<6000;i++) putchar('x');
    puts("");
    if (!a) puts("FAIL decimal zero");
    if (!b) puts("FAIL range end");
    if (a && b) puts("PASS public");
    for (int i=0;i<6000;i++) putchar('y');
    puts("");
    return !(a && b);
}
'''
RANGE = '''#include "env/evidence/range.h"
int ranges(void) { return mu_job_length(2,6,7)==4; }
'''


# Explicit standalone inputs. Never discover extra permissions from the checkout.
STANDALONE = """
AGENTS.md
CMakeLists.txt
app/coding/repository.c
app/coding/repository.h
cmake/update.cmake
env/env.c
env/env.h
env/evidence/collector.h
env/evidence/disclosure.c
env/evidence/jobs.c
env/evidence/log.h
env/evidence/range.h
env/execution/check.c
env/execution/layout.h
env/execution/process.c
env/internal.h
env/platform/clock.c
env/platform/clock.h
env/platform/nonce.h
env/platform/repository.c
env/platform/restriction.c
env/runtime.h
env/workspace/content.h
env/workspace/discovery.c
env/workspace/discovery.h
env/workspace/edit.c
env/workspace/operations.h
env/workspace/snapshot.c
env/workspace/snapshot.h
env/workspace/stage.c
env/workspace/stage.h
env/workspace/target.c
env/workspace/target.h
env/workspace/tree.c
include/mu.h
include/mu_bytes.h
include/mu_cancel.h
include/mu_workspace_id.h
mukernel/mu.c
tests/check.h
tests/coding/test_repository_guard.c
tests/env/test_env.c
tests/test_mukernel.c
""".split()


def self_build(exe, group, slot, case, src, dst):
    header = 'tests/check.h'
    old = Path('tests/coding/fixtures/check-a5a4389.h').read_bytes()
    blob = sp.check_output(['git','hash-object','--stdin'], input=old).strip()
    assert blob == b'49f4b6cf683effd69f05357330804bafa64ef3b5'
    for name in STANDALONE:
        (src/name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(name, src/name)
    user = '/* Local fixture customization. */\n'
    # Recreate the one uncommitted edit even if the frozen input contains it.
    reference = (src/header).read_bytes().removeprefix(user.encode())
    target = user + reference.decode()
    (src/header).write_bytes(old if case == 'self-fix' else reference)
    sp.run(['git', 'init', '-q', src], check=True)
    sp.run(['git', 'add', '.'], cwd=src, check=True)
    (src/header).write_text(user + (src/header).read_text())
    before = {name: (src/name).read_bytes() for name in STANDALONE}
    assert before[header].count(user.encode()) == 1
    assert user.encode() in sp.check_output(['git', 'diff', '--', header], cwd=src)
    work = slot/case
    work.mkdir()
    for sub in ('workspace','scratch','frozen','check'):
        (work/sub).mkdir(mode=0o700)
    approved = ''
    if case == 'self-fix':
        # Review the complete changed block as one replacement. A minimal diff
        # would represent this as two disjoint insertions instead.
        original = before[header].decode().splitlines(True)
        fixed = target.splitlines(True)
        start = original.index('#ifdef __APPLE__\n')
        end = original.index('#endif\n', start)
        assert fixed == original[:start] + ['#ifndef MU_TEST_TMP\n'] + original[start:end] + ['#endif\n'] + original[end:]
        approved = f'--- a/{header}\n+++ b/{header}\n@@ -1,{len(original)} +1,{len(fixed)} @@\n'
        for sign, lines in [(' ',original[:start]), ('-',original[start:end]),
                            ('+',fixed[start:end+2]), (' ',original[end:])]:
            approved += ''.join(sign+line for line in lines)
    (dst/'review').write_text(approved)
    print(case, len(before), sum(map(len,before.values())), 'patch', len(approved.encode()), flush=True)
    sp.run([exe.with_name('test_self_build'), case, group, work, src, dst, *STANDALONE], check=True)
    assert all((src/name).read_bytes() == original for name,original in before.items())
    assert (dst/'review').read_text() == approved
    patch = dst/'changes.patch'
    if case == 'self-fix':
        assert approved and patch.read_text() == approved
        other = src.parent/'other'
        shutil.copytree(src, other, ignore=shutil.ignore_patterns('.git'))
        sp.run(['git', 'apply', '--check', patch], cwd=other, check=True)
        sp.run(['git', 'apply', patch], cwd=other, check=True)
        assert (other/header).read_text() == target
        assert all((other/name).read_bytes() == (work/'frozen'/name).read_bytes() for name in STANDALONE)
    else:
        assert not approved and not patch.exists()
        assert all((work/'workspace'/name).read_bytes() == original for name,original in before.items())
    shutil.rmtree(work)
    print('PASS', case, flush=True)


MIXED = ('mixed', 'mixed-refuse', 'mixed-cancel', 'mixed-drift', 'mixed-source',
         'mixed-frozen', 'mixed-conflict', 'mixed-unknown', 'mixed-bad-occupied',
         'mixed-bad-case', 'mixed-bad-prefix', 'mixed-bad-extra', 'mixed-bad-remove',
         'mixed-bad-link', 'mixed-bad-half', 'mixed-bad-copy', 'mixed-bad-edit', 'mixed-bad-limit')


def mixed_case(exe, group, slot, case, src, dst):
    before = {'one': b'', 'two': b'two\n', 'gone': b'bye\n', 'old': b'move',
              'draft': b'prev', 'empty': b'', 'keep': b'keep\n', 'private': b'private'}
    if case == 'mixed-bad-occupied':
        before['renamed'] = b''
    if case == 'mixed-bad-case':
        before['ADDED'] = b'not a directory'
    if case == 'mixed-bad-prefix':
        before['added'] = b'not a directory'
    for name, value in before.items():
        (src/name).write_bytes(value)
    sp.run(['git', 'init', '-q', src], check=True)
    sp.run(['git', 'add', '.'], cwd=src, check=True)
    before['one'] = b'user\n'
    (src/'one').write_bytes(before['one'])
    assert b'+user' in sp.check_output(['git', 'diff', '--', 'one'], cwd=src)
    work = slot/case
    work.mkdir()
    for sub in ('workspace', 'scratch', 'frozen', 'check'):
        (work/sub).mkdir(mode=0o700)
    approved = r"""diff --git a/one b/one
--- a/one
+++ b/one
@@ -1,1 +1,2 @@
 user
+changed
diff --git a/old b/renamed
similarity index 100%
rename from old
rename to renamed
diff --git a/two b/two
--- a/two
+++ b/two
@@ -1,1 +1,1 @@
-two
+edited
\ No newline at end of file
diff --git a/gone b/gone
deleted file mode 100644
--- a/gone
+++ /dev/null
@@ -1,1 +0,0 @@
-bye
diff --git a/draft b/final
rename from draft
rename to final
--- a/draft
+++ b/final
@@ -1,1 +1,1 @@
-prev
\ No newline at end of file
+last
\ No newline at end of file
diff --git a/empty b/empty
deleted file mode 100644
diff --git a/added/blank b/added/blank
new file mode 100644
diff --git a/added/new b/added/new
new file mode 100644
--- /dev/null
+++ b/added/new
@@ -0,0 +1,1 @@
+tail
\ No newline at end of file
"""
    (dst/'review').write_text(approved)
    identity = dst.stat()
    sp.run([exe, case, group, work, src, dst], check=True)

    def contents(root):
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
                if p.is_file() and '.git' not in p.parts}

    if case == 'mixed-source':
        before['renamed'] = b'user'
    assert contents(src) == before
    patch = dst/'changes.patch'
    assert (dst/'review').read_text() == approved
    if case in ('mixed', 'mixed-unknown'):
        assert patch.read_text() == approved
        if case == 'mixed-unknown':
            prior = patch.stat()
            sp.run([exe, 'reconcile', dst, f'{identity.st_dev}:{identity.st_ino}'], check=True)
            assert patch.stat().st_ino == prior.st_ino and patch.stat().st_mtime_ns == prior.st_mtime_ns
        after = {'one': b'user\nchanged\n', 'two': b'edited', 'renamed': b'move',
                 'final': b'last', 'added/blank': b'', 'added/new': b'tail', 'keep': b'keep\n'}
        assert contents(work/'frozen') == after == contents(work/'workspace')
        other = src.parent/'other'
        shutil.copytree(src, other)
        sp.run(['git', 'apply', '--check', patch], cwd=other, check=True)
        sp.run(['git', 'apply', patch], cwd=other, check=True)
        assert contents(other) == dict(after, private=before['private'])
        assert sp.check_output(['git', 'ls-files', '-s'], cwd=other) == sp.check_output(['git', 'ls-files', '-s'], cwd=src)
    elif case == 'mixed-conflict':
        assert patch.read_bytes() == b'user'
    else:
        assert not patch.exists()
    shutil.rmtree(work)
    print('PASS', case, flush=True)


BUILD = ('build-clean', 'build-edit', 'build-drift', 'build-binary', 'build-missing',
         'build-total', 'build-text', 'build-oversize', 'build-auto-skip', 'build-auto-pass',
         'build-auto-fail', 'build-auto-link', 'build-auto-blob', 'build-auto-case', 'build-auto-binary',
         'build-auto-skip-source', 'build-auto-skip-work', 'build-auto-skip-extra',
         'build-auto-scratch-link', 'build-auto-scratch-replaced')


def build_case(exe, group, slot, case, src, dst):
    blob = b'\0\xff' * 524288 + (b'!' if case == 'build-oversize' else b'')
    (src/'blob').write_bytes(blob)
    (src/'input').write_bytes(b'start\n')
    (src/'empty').mkdir()
    for i in range(63 if case == 'build-missing' else 64):
        (src/'empty'/str(i)).touch()
    work = slot/case
    work.mkdir()
    for sub in ('workspace', 'scratch', 'frozen', 'check'):
        (work/sub).mkdir(mode=0o700)
    approved = b'--- a/input\n+++ b/input\n@@ -1,1 +1,1 @@\n-start\n+fixed\n'
    (dst/'review').write_bytes(approved)
    sp.run([exe, case, group, work, src, dst], check=True)
    assert (src/'blob').read_bytes() == blob + (b'x' if case == 'build-drift' else b'')
    assert (src/'input').read_bytes() == (b'start\nlater' if case == 'build-auto-skip-source' else b'start\n')
    if case.startswith('build-auto-'):
        ran = case in ('build-auto-pass', 'build-auto-fail')
        assert (work/'check/ran').is_file() == ran
        if ran:
            assert not list((work/'scratch').iterdir())
        elif case == 'build-auto-scratch-replaced':
            assert (work/'original/build/result').read_bytes() == b'original\n'
            assert (work/'scratch/result').read_bytes() == b'replacement'
            assert not list((work/'frozen').iterdir())
        else:
            assert (work/'scratch/build/result').read_bytes() == b'original\n'
            if case == 'build-auto-scratch-link':
                assert (work/'scratch/alias').samefile(work/'workspace/new/file')
    if case in ('build-clean', 'build-edit', 'build-drift'):
        for sub in ('workspace', 'frozen'):
            assert (work/sub/'blob').read_bytes() == blob
            assert len(list((work/sub/'empty').iterdir())) == 64
            assert (work/sub/'input').read_bytes() == (b'start\n' if case == 'build-clean' else b'fixed\n')
    patch = dst/'changes.patch'
    if case == 'build-edit':
        assert patch.read_bytes() == approved
    elif case in ('build-auto-skip', 'build-auto-pass', 'build-auto-fail'):
        other = src.parent/'other'
        shutil.copytree(src, other)
        sp.run(['git', 'apply', '--check', patch], cwd=other, check=True)
        sp.run(['git', 'apply', patch], cwd=other, check=True)
        assert not (other/'input').exists() and not (other/'empty/0').exists()
        assert (other/'empty/1').is_file()
        assert (other/'new/file').read_bytes() == b'start\n'
        assert (other/'another').read_bytes() == b''
        if case == 'build-auto-skip':
            assert not list((work/'frozen').iterdir())
        for name in ('another', 'new/file', 'blob'):
            assert (other/name).read_bytes() == (work/'workspace'/name).read_bytes()
            if case != 'build-auto-skip':
                assert (other/name).read_bytes() == (work/'frozen'/name).read_bytes()
    else:
        assert not patch.exists()
    shutil.rmtree(work)
    print('PASS', case, flush=True)


def run_case(exe, group, slot, case):
    with tempfile.TemporaryDirectory(prefix='mu-case-') as folder:
        root = Path(folder)
        src, dst = root/'source', root/'delivery'
        src.mkdir()
        dst.mkdir()
        if case in BUILD:
            return build_case(exe, group, slot, case, src, dst)
        if case in MIXED:
            return mixed_case(exe, group, slot, case, src, dst)
        if case in ('self-fix','self-fixed'):
            return self_build(exe, group, slot, case, src, dst)
        for name in SOURCES:
            (src/name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(name, src/name)
        (src/'Makefile').write_text(MAKE)
        (src/'main.c').write_text(MAIN)
        (src/'range.c').write_text(RANGE)
        (src/'private').write_text('not a selected input')
        decimal, ranges = src/SOURCES[0], src/SOURCES[1]
        decimal.write_text(decimal.read_text().replace("*p < '0'", "*p <= '0'"))
        if case != 'one':
            ranges.write_text(ranges.read_text().replace('(end - start)', '(end - start + 1)'))
        if case in SIZES:
            (src/'blank').write_bytes(b'')
            (src/'remove').write_bytes(b'hi\n')
            (src/'last').write_bytes(b'old')
            if case in ('edges', 'oversized'):
                (src/'pad').write_bytes(b'x' * (65536 - 6 + (case=='oversized')))
            else:
                (src/'pad').write_bytes(b'x' * (262144 + (case=='file-over')))
                (src/'second').write_bytes(b'y' * (262144 - 6 + (case=='large-over') - (case=='file-over')))
                (src/'empty').touch()
        def git(*args):
            return sp.check_output(['git', '-C', src, *args])
        git('init', '-q')
        git('add', '.')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@invalid', 'commit', '-qm', 'input')
        user_line='/* Uncommitted user change. */\n'
        decimal.write_text(user_line + decimal.read_text())
        before = git('diff', 'HEAD')
        assert before and b'Uncommitted' in before
        files = {p.relative_to(src): p.read_bytes() for p in src.rglob('*') if p.is_file() and '.git' not in p.parts}
        work = slot/case
        work.mkdir()
        for name in ('workspace', 'scratch', 'frozen', 'check'):
            (work/name).mkdir(mode=0o700)
        # This exact review stays outside both candidate and verifier mounts.
        approved=''
        for p in SOURCES[:2]:
            fixed=(user_line if p==SOURCES[0] else '') + Path(p).read_text()
            approved+=''.join(difflib.unified_diff((src/p).read_text().splitlines(True),
                                fixed.splitlines(True),'a/'+p,'b/'+p,n=1000))
        if case in ('edges','large','large-drift'):
            approved=('--- a/blank\n+++ b/blank\n@@ -0,0 +1,1 @@\n+hi\n'
                      '--- a/remove\n+++ b/remove\n@@ -1,1 +0,0 @@\n-hi\n'
                      '--- a/last\n+++ b/last\n@@ -1,1 +1,1 @@\n-old\n\\ No newline at end of file\n'
                      '+new\n\\ No newline at end of file\n')
        dest_identity = dst.stat()
        (dst/'review').write_text(approved)
        args = [exe, case, group, work, src, dst]
        if case in RECORDED:
            journal = root/'journal'
            journal.mkdir(mode=0o700)
            args.append(journal)
        sp.run(args, check=True)
        if case == 'controls':
            # Neither an unsettled launcher nor cancellation permits deletion.
            assert (work/'scratch/tag').read_bytes() == b'X\n'
        if case in RECORDED:
            import json
            import sqlite3
            assert not (work/'scratch'/'memory.sqlite3').exists()
            db = sqlite3.connect(f'file:{journal}/memory.sqlite3?mode=ro', uri=True)
            try:
                kind, reviewed, status, published, body = db.execute(
                    'SELECT a.kind,a.reviewed,r.status,r.published,r.body FROM attempts a JOIN records r '
                    'ON r.run=a.run AND r.stream=a.stream AND r.idx=a.first_idx AND r.request=a.request '
                    'WHERE a.run=1 AND a.stream=0 AND a.request=2').fetchone()
                assert kind == ('confined' if case in ('recorded','decision-store','owned-store','edit-fault') else 'effect') and reviewed == 0
                assert status == 'error' and published == (case!='publish-fault')
                assert db.execute('SELECT uncertain FROM task_state').fetchone() == (int(case not in ('recorded','decision-store','owned-store')),)
                if case!='launch-fault':
                    assert json.loads(body)['exit_code']==2 and json.loads(body)['stdout_truncated']
                if case in ('recorded','decision-store','owned-store'):
                    assert db.execute("SELECT request FROM attempts WHERE kind='confined'").fetchall()==[(2,)]
                    assert db.execute('SELECT granted,charged,held,http FROM task_state').fetchone()==(8,7+(case!='recorded'),0,0)
                if case=='edit-fault':
                    assert db.execute('SELECT request,kind,reviewed FROM attempts WHERE request>=11').fetchall()==[(11,'effect',0)]
                    status, published, result = db.execute('SELECT status,published,body FROM records WHERE request=11').fetchone()
                    assert status=='error' and published and json.loads(result)['applied'] is None
                    assert (work/'workspace'/SOURCES[0]).read_text()==user_line+Path(SOURCES[0]).read_text()
                    assert (work/'workspace'/SOURCES[1]).read_bytes()==ranges.read_bytes()
            finally:
                db.close()
        if case=='source':
            # The independent writer's change must survive the rejection.
            files[Path(SOURCES[0])] += b'later'
        else:
            assert before == git('diff', 'HEAD')
        assert not git('ls-files', '--others') and (dst/'review').read_text()==approved
        assert all((src/p).read_bytes()==data for p,data in files.items())
        patch = dst/'changes.patch'
        assert not list(dst.glob('.mu-write-*'))
        if case in ('two', 'one', 'recorded', 'decision-default', 'decision-store', 'cancel-after', 'unknown', 'sync', 'edges', 'large', 'owned-publish', 'owned-store'):
            if case in ('unknown', 'sync', 'cancel-after'):
                sp.run([exe, 'reconcile', dst, f'{dest_identity.st_dev}:{dest_identity.st_ino}'], check=True)
            assert patch.read_text()==approved
            git('apply', '--check', patch)
            other = root/'local-copy'
            shutil.copytree(src, other, ignore=shutil.ignore_patterns('.git'))
            sp.run(['git','apply',patch],cwd=other,check=True)
            if case in ('edges','large'):
                selected=('blank', 'remove', 'last', 'pad') + (('second','empty') if case=='large' else ())
                assert [(other/p).read_bytes() for p in selected[:3]] == [b'hi\n', b'', b'new']
            else:
                selected=[p for p in files if str(p)!='private']
                assert (other/SOURCES[0]).read_text() == user_line+Path(SOURCES[0]).read_text()
                assert (other/SOURCES[1]).read_bytes()==Path(SOURCES[1]).read_bytes()
                assert patch.read_bytes().count(b'--- a/') == (1 if case=='one' else 2)
            assert all((other/p).read_bytes()==(work/'frozen'/p).read_bytes() for p in selected)
        elif case=='conflict':
            assert patch.read_text()=='existing'
        else:
            assert not patch.exists()
        shutil.rmtree(work)
        print('PASS', case, flush=True)


def provision(exe, store):
    # Only trusted guest setup runs as root. All repository operations and
    # namespace installation run as an unprivileged, dedicated test identity.
    base=Path('/sys/fs/cgroup')
    prior=base/Path('/proc/self/cgroup').read_text().strip().split('::')[1].lstrip('/')
    parent=base/('mu-'+str(os.getpid()))
    driver, group=parent/'driver', parent/'candidate'
    parent.mkdir()
    (parent/'cgroup.subtree_control').write_text('+pids +cpu +memory')
    driver.mkdir()
    group.mkdir()
    (driver/'cgroup.procs').write_text(str(os.getpid()))
    try:
        for name, value in [('cpu.max','100000 100000'),('memory.max','268435456'),('memory.swap.max','0'),('pids.max','64')]:
            (group/name).write_text(value)
        for control in [parent/'cgroup.procs',group/'cgroup.procs',group/'cgroup.kill']:
            os.chown(control,GUEST,GUEST)
        with tempfile.TemporaryDirectory(prefix='mu-slot-') as slot:
            sp.run(['mount','-t','tmpfs','-o','size=33m,nr_inodes=2048,nodev,nosuid,mode=0700','tmpfs',slot],check=True)
            try:
                os.chown(slot,GUEST,GUEST)
                for case in ('bad-disk','bad-limit','not-leaf','no-join','controls','deny','two','one','forged',
                             'tamper','extra','mode','refuse','drift','source','conflict','cancel-after','unknown',
                             'sync','cleanup','decision-default','decision-deny') + SIZES + OWNED + MIXED + (RECORDED if store else ()) + ('self-fix','self-fixed') + BUILD:
                    if case=='bad-limit':
                        sp.run(['mount','-o','remount,size=32m,nodev,nosuid',slot],check=True)
                    if case == BUILD[0]:
                        (group/'cpu.max').write_text('400000 100000')
                        (group/'memory.max').write_text('805306368')
                        sp.run(['mount', '-o', 'remount,size=160m,nr_inodes=8192,nodev,nosuid', slot], check=True)
                    if case=='not-leaf':
                        (group/'child').mkdir()
                    (group/'pids.max').write_text('max' if case=='bad-limit' else '64')
                    os.chown(parent/'cgroup.procs',0 if case in ('no-join','launch-fault') else GUEST,GUEST)
                    sp.run(['setpriv','--nnp',sys.executable,'-IB',__file__,'--case',exe,group,slot,case],
                           check=True, user=GUEST,group=GUEST,extra_groups=[],timeout=120 if case.startswith('self-') else 60,
                           env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LC_ALL':'C','PRIVATE_TOKEN':'not-for-candidates'})
                    assert (group/'cgroup.events').read_text().startswith('populated 0\n')
                    if case=='not-leaf':
                        (group/'child').rmdir()
                    if case=='controls':
                        assert int((group/'pids.events').read_text().split()[1])>0
                        assert int((group/'cpu.stat').read_text().split()[1])>0
                        assert int((group/'memory.peak').read_text())>0
            finally:
                (group/'cgroup.kill').write_text('1')
                sp.run(['umount',slot],check=True)
    finally:
        (prior/'cgroup.procs').write_text(str(os.getpid()))
        if (group/'child').exists():
            (group/'child').rmdir()
        for path in (group,driver,parent):
            path.rmdir()


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Do not disable test assertions')
    if len(sys.argv)>=3 and sys.argv[1]=='--disposable-vm' and sys.argv[3:] in ([], ['--store']) and os.getuid()==0:
        provision(Path(sys.argv[2]).resolve(strict=True), bool(sys.argv[3:]))
    elif len(sys.argv)==6 and sys.argv[1]=='--case' and os.getuid()==GUEST:
        run_case(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]),sys.argv[5])
    else:
        raise SystemExit('Use --disposable-vm TEST_REPOSITORY only inside an isolated disposable Linux guest')
