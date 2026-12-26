"""Explicit disposable Linux guest only. No network, secrets or model calls."""
import difflib
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

SOURCES = ('app/decimal.h', 'environment/evidence/range.h', 'environment/evidence/log.h',
           'include/mu_cancel.h', 'include/mu_workspace_id.h')
GUEST = 1000
RECORDED = ('recorded', 'publish-fault', 'launch-fault', 'edit-fault')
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
RANGE = '''#include "environment/evidence/range.h"
int ranges(void) { return mu_job_length(2,6,7)==4; }
'''


def run_case(exe, group, slot, case):
    with tempfile.TemporaryDirectory(prefix='mu-case-') as folder:
        root = Path(folder)
        src, dst = root/'source', root/'delivery'
        src.mkdir()
        dst.mkdir()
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
        if case in ('edges', 'oversized'):
            (src/'blank').write_bytes(b'')
            (src/'remove').write_bytes(b'hi\n')
            (src/'last').write_bytes(b'old')
            (src/'pad').write_bytes(b'x' * (65536 - 6 + (case=='oversized')))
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
        if case=='edges':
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
                assert kind == ('confined' if case in ('recorded','edit-fault') else 'effect') and reviewed == 0
                assert status == 'error' and published == (case!='publish-fault')
                assert db.execute('SELECT uncertain FROM task_state').fetchone() == (int(case!='recorded'),)
                if case!='launch-fault':
                    assert json.loads(body)['exit_code']==2 and json.loads(body)['stdout_truncated']
                if case=='recorded':
                    assert db.execute("SELECT request FROM attempts WHERE kind='confined'").fetchall()==[(2,)]
                    assert db.execute('SELECT granted,charged,held,http FROM task_state').fetchone()==(8,7,0,0)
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
        if case in ('two', 'one', 'recorded', 'cancel-after', 'unknown', 'sync', 'edges'):
            if case in ('unknown', 'sync', 'cancel-after'):
                sp.run([exe, 'reconcile', dst, f'{dest_identity.st_dev}:{dest_identity.st_ino}'], check=True)
            assert patch.read_text()==approved
            git('apply', '--check', patch)
            other = root/'local-copy'
            shutil.copytree(src, other, ignore=shutil.ignore_patterns('.git'))
            sp.run(['git','apply',patch],cwd=other,check=True)
            if case=='edges':
                selected=('blank', 'remove', 'last', 'pad')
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
                             'sync','cleanup','edges','oversized') + (RECORDED if store else ()):
                    if case=='bad-limit':
                        sp.run(['mount','-o','remount,size=32m,nodev,nosuid',slot],check=True)
                    if case=='not-leaf':
                        (group/'child').mkdir()
                    (group/'pids.max').write_text('max' if case=='bad-limit' else '64')
                    os.chown(parent/'cgroup.procs',0 if case in ('no-join','launch-fault') else GUEST,GUEST)
                    sp.run(['setpriv','--nnp',sys.executable,'-IB',__file__,'--case',exe,group,slot,case],
                           check=True, user=GUEST,group=GUEST,extra_groups=[],timeout=60,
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
