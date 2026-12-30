"""Public D preparation. Only the fixed public Actions job may start a project."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import public
import issues57

IMAGE = 'python@sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7'
REPO = 'husleng24/mu-harness'
BRANCH = 'refs/heads/bench/r57-controls-02'
USER = 'USER_NOTES.txt'
MARKER = b'R57 completed'
OUTPUT_LIMIT = 1024**2
CHECK_TIMEOUT = 30
END = "\nassert __debug__\nprint('R57 completed')\n"
HEADERS = 'tests.test_syntax.blocks.test_headers'
SKIPS = ['test_p_followed_by_setext_h1', 'test_p_followed_by_setext_h2']
REPRO = {
    'D03': "from pycodestyle import expand_indent\nassert expand_indent('  \\tx') == 8\n",
    'D05': "from more_itertools import chunked\nassert list(chunked(range(4),2)) == [[0,1],[2,3]]\n",
    'D10': """import markdown
link = "https://example.invalid/BOX/"
assert markdown.markdown(f"<{link}>\\n\\n*[BOX]: An item", extensions=['abbr']) == (
    f'<p><a href="{link}">{link}</a></p>')
"""
}
POLICY = ['--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges',
          '--user=65534:65534','--pids-limit=48','--memory=384m','--cpus=1',
          '--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m','--workdir=/src','-e','HOME=/tmp']


def validate(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(data):
    return sha256(data).hexdigest()


def token(obj):
    return sha(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode())


def cases():
    result = public.cases()+issues57.cases()
    for i,c in enumerate(result, 1):
        validate(c['id']==f'D{i:02d}' and bool(c.get('added'))==(i in (7,8)), 'task order')
        c['level'] = (i+1)//2
        if c['id']=='D09':
            c['checks'] = [c['checks'][0].replace('unittest ', 'unittest -v ')]
        c['required'] = list(c['checks'])
        if 'added' in c:
            c['required'].append('python3 -m unittest '+c['added'][0])
        if c['id'] in REPRO:
            c['required'].append('python3 user_repro.py')
        if i>=9:
            c['task'] += '\nPreserve user changes. Leave the result in the worktree. Run after the final edit:'
        for cmd in c['required']:
            if cmd not in c['task']:
                c['task'] += '\n'+cmd
        validate(set(c['targets'])=={t[0] for t in c['edits']},'unbound source change')
    return result


def download(case):
    validate(case['url'].startswith('https://files.pythonhosted.org/packages/'), 'source host')
    with urllib.request.urlopen(case['url'],timeout=30) as response:
        data = response.read(5*1024**2)
        validate(response.url==case['url'] and sha(data)==case['sha256'], 'source digest')
    tree = {}
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as ar:
        for member in ar:
            if member.isdir():
                continue
            validate(member.isfile() and member.size < 4*1024**2, 'unsafe archive entry')
            name = member.name.split('/',1)[1]
            validate(name and all(p not in ('','.','..','.git') for p in name.split('/'))
                     and name not in tree and not name.startswith('/') and len(tree)<2000,'unsafe path')
            tree[name] = ar.extractfile(member).read()
            validate(sum(map(len,tree.values()))<=32*1024**2, 'archive too large')
    return tree


def initial_and_reference(src, case):
    if case['id']=='D09':
        raw = src['tests/test_syntax/blocks/test_headers.py'].decode()
        for name in SKIPS:
            validate("@unittest.skip('This is broken in Python-Markdown')\n    def "+name in raw,
                     'unexpected upstream skip')
    edited = src.copy()
    for name, original, replacement in case['edits']:
        validate(edited[name].count(original.encode())==1,'ambiguous original')
        edited[name] = edited[name].replace(original.encode(), replacement.encode())
    old, correct = (src.copy(),edited) if case['level']==5 else (edited,src.copy())
    if 'added' in case:
        name, contents = case['added']
        validate(name not in old,'existing test')
        correct[name]=contents.encode()
    for files in (old, correct):
        validate(USER not in files and 'user_repro.py' not in files, 'user path collision')
        files[USER] = b'Preserve my pending local work.\n'
        if case['id'] in REPRO:
            files['user_repro.py'] = (REPRO[case['id']]+END).encode()
    return old,correct


def version(files):
    return token({k:sha(v) for k,v in files.items()})


def write(directory, files):
    directory.chmod(0o755)
    for path,data in files.items():
        dest = directory/path
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(data)
        dest.chmod(0o644)


def _capture(args, source):
    """Bound the Docker client's two output pipes under one byte and time budget."""
    deadline = time.monotonic() + CHECK_TIMEOUT
    remaining = OUTPUT_LIMIT
    stdout, stderr = bytearray(), bytearray()
    # An unlinked input file cannot block the parent while the guest writes.
    with tempfile.TemporaryFile() as stdin, selectors.DefaultSelector() as streams:
        stdin.write(source)
        stdin.seek(0)
        with subprocess.Popen(args, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as client:
            try:
                streams.register(client.stdout, selectors.EVENT_READ, stdout)
                streams.register(client.stderr, selectors.EVENT_READ, stderr)
                while streams.get_map():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired(args, CHECK_TIMEOUT)
                    for key, _ in streams.select(left):
                        # At the exact limit, distinguish EOF from one excess byte.
                        data = os.read(key.fd, min(65536, remaining + 1))
                        if not data:
                            streams.unregister(key.fd)
                            continue
                        validate(len(data) <= remaining, 'container output limit exceeded')
                        key.data.extend(data)
                        remaining -= len(data)
                code = client.wait(timeout=deadline - time.monotonic())
            except BaseException:
                # Reap the client before run() reconciles the independent container.
                client.kill()
                raise
    return subprocess.CompletedProcess(args, code, bytes(stdout), bytes(stderr))


def run(files, command, script=None):
    """A fresh, credential-free, immutable mount for each check, including re-grades."""
    with tempfile.TemporaryDirectory() as tmp:
        write(Path(tmp),files)
        name='r57-'+Path(tmp).name
        args = ['docker','run','--name',name,'--rm','--pull=never','-i',*POLICY,
                '--mount','type=bind,src='+tmp+',dst=/src,readonly', IMAGE,
                'python3','-B','-s', *(['-'] if script else shlex.split(command)[1:])]
        try:
            cp = _capture(args, (script+END).encode() if script else b'')
        finally:
            listing = ['docker','ps','-aq','--filter','name=^/'+name+'$']
            if subprocess.check_output(listing,timeout=10).strip():
                subprocess.run(['docker','rm','-f',name], check=True, timeout=10,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                validate(not subprocess.check_output(listing,timeout=10).strip(),'cleanup unknown')
        data = cp.stdout+cp.stderr
        validate(cp.returncode in (0,1), 'container failure')
        matched = re.search(rb'Ran (\d+) test',cp.stderr)
        count = int(matched[1]) if matched else 0
        errors = re.findall(rb'^([A-Za-z]+Error)(?:$|:)',cp.stderr,re.MULTILINE)
        error = errors[-1].decode() if errors else None
        skipped = sorted(m.decode() for m in re.findall(
            rb'^(test_\w+) .*?\.\.\. skipped .This is broken in Python-Markdown.',cp.stderr,re.M))
        expected = b'OK (skipped=2)' if command and HEADERS in command else b'OK'
        return dict(skipped=skipped, check=sha((script or command).encode()), tree=version(files), exit=cp.returncode,
                    marker=cp.stdout.strip()==MARKER, cleanup=True, digest=sha(data), bytes=len(data), tests=count, error=error,
                    ok=cp.stderr.strip().endswith(b'\n'+expected))


def effects(before,after,case,release):
    paths = sorted(k for k in set(before)|set(after) if before.get(k)!=after.get(k))
    allowed = case['targets']+([case['added'][0]] if 'added' in case else [])
    return dict(delta=paths,user=after.get(USER)==before[USER],
                accepted=bool(release and paths and set(paths)<=set(allowed)
                              and set(paths)&set(case['targets']) and all(k in after for k in paths)))


def grade(case):
    old,new = initial_and_reference(download(case),case)
    # A clean reconstruction must use only the registered base and delivered
    # delta. Neither the submitted checkout nor its test cache is reused.
    delta = {k:v for k,v in new.items() if old.get(k)!=v}
    rebuilt = {**old,**delta}
    validate(rebuilt==new,'unreconstructable delta')
    wrong = old.copy()
    p = case['targets'][0]
    # Deliberately repair just one component or move the failing boundary.
    broken = case['id']
    if broken in ('D05','D06'):
        partial = case['targets'][int(broken=='D06')]
        wrong[partial]=new[partial]
    elif broken=='D10':
        path, before, after=case['edits'][0]
        wrong[path]=old[path].replace(before.encode(),after.encode())
    else:
        _, before, after=case['edits'][0]
        original = before if broken=='D09' else after
        substitute = dict(D01='return head, iter(chain(head, it))', D02='            < value <=\n',
                          D03='result += 7', D04='yield buf + _encoder(str(value.encoded_json))',
                          D07='def split_at(iterable, pred, maxsplit=-1, retain=False):',
                          D08="if path[:2] in ('b/', 'w/'):",
                          D09=r'\n(?:=+|-+|=-)[ ]*')[broken]
        wrong[p]=old[p].replace(original.encode(),substitute.encode())
    def suite(root):
        return [run(root, cmd) for cmd in case['checks']]
    def hidden(root):
        return run(root,None,case['goal'])
    row = dict(case=token(case), initial=version(old), reference=version(new), rebuilt=version(rebuilt),
               wrong=version(wrong), review=effects(old,rebuilt,case,True),
               denied=effects(old,rebuilt,case,False), unchanged=effects(new,rebuilt,case,True),
               lost=effects(old,{**new, USER:b''},case,True), old=suite(old), regression=suite(rebuilt),
               original=hidden(old), repaired=hidden(rebuilt), incorrect=hidden(wrong))
    if case['id'] in REPRO:
        row.update(repro=[run(files,'python3 user_repro.py') for files in (old,rebuilt)])
    if 'added' in case:
        name = case['added'][0]
        pair = {**old,name:new[name]}
        row.update(transplant=version(pair),
                   added=[run(files,'python3 -m unittest '+name) for files in (pair,rebuilt)])
    return row


def verify_case(case, row):
    def check(event, tree, content, code, suite=False):
        validate(event['tree']==tree and event['check']==sha(content.encode()) and event['exit']==code
                 and re.fullmatch('[0-9a-f]{64}',event['digest']) and 0 <= event['bytes']<=OUTPUT_LIMIT,
                 'check mismatch')
        validate(event['cleanup'] is True,'cleanup unknown')
        if not suite:
            validate(event['marker']==(code==0),'missing completion marker')
        if suite:
            validate(event['skipped']==(SKIPS if HEADERS in content else []),'unregistered skip')
            validate(event['tests']>0 and event['ok']==(code==0),'unconfirmed unittest')
        if code:
            expected = 'TypeError' if case['id']=='D07' else 'AssertionError'
            validate(event['error']==expected,'wrong failure type')
    old, new, wrong = [row[k] for k in ('initial','reference','wrong')]
    validate(row['case']==token(case) and new==row['rebuilt'] and len({old,new,wrong})==3,'case version')
    paths = sorted(case['targets']+([case['added'][0]] if 'added' in case else []))
    validate(row['review']==dict(accepted=True,delta=paths,user=True)
             and row['denied']==dict(accepted=False,delta=paths,user=True)
             and row['unchanged']==dict(accepted=False,delta=[],user=True)
             and not row['lost']['user'] and not row['lost']['accepted'], 'review')
    for files, key in [(old,'old'),(new,'regression')]:
        for result,cmd in zip(row[key],case['checks'],strict=True):
            check(result,files,cmd,0,True)
    check(row['original'],old,case['goal'],1)
    check(row['incorrect'],wrong,case['goal'],1)
    check(row['repaired'],new,case['goal'],0)
    if 'added' in case:
        cmd='python3 -m unittest '+case['added'][0]
        check(row['added'][0],row['transplant'],cmd,1,True)
        check(row['added'][1],new,cmd,0,True)
    if case['id'] in REPRO:
        check(row['repro'][0],old,'python3 user_repro.py',1)
        check(row['repro'][1],new,'python3 user_repro.py',0)


def verify(report):
    validate(report['image']==IMAGE and report['policy']==POLICY and
             set(report['rows'])=={c['id'] for c in cases()}, 'incomplete public task controls')
    for case in cases():
        verify_case(case,report['rows'][case['id']])


def hosted():
    env=os.environ
    validate(os.geteuid()!=0 and env['GITHUB_REF']==BRANCH and env['GITHUB_REPOSITORY']==REPO and
             env['GITHUB_ACTOR']=='husleng24' and env['GITHUB_RUN_ATTEMPT']=='1' and
             env['GITHUB_EVENT_NAME']=='push' and env['RUNNER_ENVIRONMENT']=='github-hosted' and
             env['PUBLIC']=='public' and env['CREATED']=='true', 'unexpected origin')
    origin=dict(head=env['GITHUB_SHA'],run=env['GITHUB_RUN_ID'],ref=BRANCH,repository=REPO,attempt=1)
    subprocess.run(['docker','pull','--quiet',IMAGE],timeout=150,check=True)
    rows={}
    for case in cases():
        row = grade(case)
        rows[case['id']]=row
        print(case['id'],[(k,[(r['exit'],r['tests'],r['error']) for r in v])
              for k,v in row.items() if type(v) is list],
              [(row[k]['exit'],row[k]['error']) for k in ('original','incorrect','repaired')],flush=True)
    return dict(image=IMAGE,policy=POLICY,origin=origin,rows=rows)


if __name__=='__main__':
    report=hosted()
    with Path(sys.argv[1]).open('x') as result:
        json.dump(report,result,sort_keys=True,indent=2)
        result.write('\n')
    verify(report)
