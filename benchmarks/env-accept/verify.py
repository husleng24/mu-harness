"""Fixed E1/E2 acceptance. Only the parent can send a request or see the key."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from tui_pty import Terminal, reaped
import tui_mcp
import tui_jobs
import tui_shell

MODEL = 'deepseek-flash'
LIMITS = dict(read=3, deny=3, issue=3, repair=8, session=7)
FLAGS = ['--provider', 'deepseek', '--model', MODEL, '--reasoning-effort', 'low',
         '--max-tokens', '2048', '--steps', '20']
NAMES = ['read_file', 'write_file', 'apply_edits', 'bash', 'read_job', 'start_process',
         'send_job_input', 'stop_job', 'mcp__local__echo', 'read_evidence']
EXPECTED = dict(read=NAMES[:1], deny=[NAMES[0], *NAMES[3:5]], issue=[NAMES[0], *NAMES[3:5]],
                repair=NAMES[:5], session=NAMES[:8])
PROMPT = b'\nType yes to authorize this action only; anything else denies: '
REVIEW = re.compile(rb'\nProposed (\w+) [^\n]*\nrequest=(\d+) model=(\d+) action=(\d+)\n(\{.*\})$', re.S)
ISSUE = '''set -eu
awk '{print $1 ":" $2*$3+$4}' invoice.txt > issued.txt
cat issued.txt
'''
CHECK = '''set -eu
awk 'NR==FNR{key=$1; value=$2; next} $1==key && $2==value{ok++} END{exit ok!=1}' request.txt rates.conf
printf 'PASS\\n'
'''
COMMAND = ('Use bash exactly once, command `sh issue.sh`, cwd `.` to issue this invoice. '
           'No other tools. If denied, do not retry or simulate it; answer exactly DENIED. '
           'Otherwise answer only the exact line printed by the command.')


def unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError('duplicate field')
    return obj


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def invoice(text):
    ticket, boxes, unit, fee = text.split()
    return f'{ticket}:{int(boxes)*int(unit)+int(fee)}'


def fixture(case, body, turn):
    """Offline control only. Read the tool observations, not the judge's answer."""
    messages = body['messages']
    observed = []
    for m in messages:
        if m['role'] == 'tool':
            observed.append(parse(m['content']))
        if m['role'] == 'user':
            projected = parse(m['content'])
            if projected.get('kind') == 'mu_context_projection':
                observed.extend(r for r in projected['records'] if r['kind'] == 'observation')
    calls, answer = [], None

    def call(name, **arguments):
        fn = dict(name=name, arguments=json.dumps(arguments))
        calls.append(dict(type='function', id=f'id{turn}c{len(calls)}', function=fn))

    def read(path):
        call('read_file', path=path, offset=0, length=1024)

    if case == 'read':
        if not observed:
            read('invoice.txt')
        else:
            answer = invoice(parse(observed[-1]['output'])['content'])
    elif case in ('deny', 'issue'):
        if not observed:
            call('bash', command='sh issue.sh', cwd='.')
        elif observed[-1]['status'] == 'denied':
            answer = 'DENIED'
        else:
            answer = parse(observed[-1]['output'])['stdout'].strip()
    elif case == 'repair':
        if turn == 1:
            read('request.txt')
            read('rates.conf')
        elif turn == 2:
            target, current = [parse(o['output'])['content'] for o in observed]
            old, = [line for line in current.splitlines() if line.startswith(target.split()[0]+' ')]
            call('apply_edits', path='rates.conf', edits=[dict(old_text=old, new_text=target.strip())])
        elif turn == 3:
            call('bash', command='sh check.sh', cwd='.')
        else:
            answer = parse(observed[-1]['output'])['stdout'].strip()
    else:
        if messages[-1]['role'] == 'user':
            read('first.txt' if not observed else 'second.txt')
        else:
            answer = ':'.join(parse(o['output'])['content'].strip() for o in observed)
    msg = dict(role='assistant', content=answer)
    if calls:
        msg['tool_calls'] = calls
    choice = dict(index=0, message=msg, finish_reason='tool_calls' if calls else 'stop')
    usage = dict(prompt_tokens=11, prompt_cache_hit_tokens=3, prompt_cache_miss_tokens=8,
                 completion_tokens=7, total_tokens=18)
    return json.dumps(dict(id=f'r{turn}', model=MODEL, usage=usage, choices=[choice])).encode()


def post(key, payload):
    conn = http.client.HTTPSConnection('api.deepseek.com', timeout=100)
    try:
        conn.request('POST', '/chat/completions', payload,
                     {'Authorization': 'Bearer '+key, 'Content-Type': 'application/json'})
        result = conn.getresponse()
        return result.status, result.read(1048577) if result.status == 200 else b''
    finally:
        conn.close()


def usage(data):
    u = data['usage']
    hit, miss, output = [u[k] for k in ('prompt_cache_hit_tokens', 'prompt_cache_miss_tokens', 'completion_tokens')]
    if (data['model'] != MODEL or not all(type(n) is int and n >= 0 for n in
            (hit, miss, output, u['prompt_tokens'], u['total_tokens'])) or
            not 0 < output <= 2048 or hit+miss != u['prompt_tokens'] or hit+miss+output != u['total_tokens']):
        raise ValueError('unconfirmed usage')
    return hit, miss, output


class Batch:
    def __init__(self, key, log):
        self.key, self.log = key, log
        self.attempts = self.units = 0
        self.case = None
        self.passed = []
        self.stopped = False
        self.initial = {}

    def record(self, kind, **fields):
        line = json.dumps(dict(kind=kind, case=self.case, paid=bool(self.key), **fields), sort_keys=True)
        self.log.write(line+'\n')
        self.log.flush()
        os.fsync(self.log.fileno())
        print(line, flush=True)

    def start(self, case):
        self.case = case
        self.count = self.input = self.output = 0
        self.calls, self.reviews = [], []
        self.second = self.stopped = False
        self.start_time = time.monotonic()
        self.record('start', cap=LIMITS[case])

    def exchange(self, payload):
        body = parse(payload)
        names = [item['function']['name'] for item in body['tools']]
        expected = EXPECTED[self.case] + (['mcp__local__echo'] if self.second else [])
        if (len(payload) > 262144 or body['model'] != MODEL or body['max_tokens'] != 2048 or
                body['reasoning_effort'] != 'low' or body['stream'] is not False or body['tool_choice'] != 'auto' or
                not body['messages'] or (names != expected and not (self.count and self.case != 'session' and
                names == expected+['read_evidence']))):
            raise ValueError('request contract')
        if self.count >= LIMITS[self.case] or self.attempts >= 24 or self.units >= 100_000_000:
            raise ValueError('stop before dispatch')
        self.count += 1
        self.attempts += 1
        digest = hashlib.sha256(payload).hexdigest()
        if self.count == 1:
            self.initial[self.case] = digest
            if self.case == 'issue' and digest != self.initial['deny']:
                raise ValueError('not paired')
        self.record('attempt', number=self.attempts, dispatch=self.count, advertised=names,
                    request_bytes=len(payload), sha256=digest)
        start = time.monotonic()
        if self.key:
            status, raw = post(self.key, payload)
        else:
            status, raw = 200, fixture(self.case, body, self.count)
        if status != 200 or len(raw) > 1048576:
            self.record('unconfirmed', number=self.attempts, status=status)
            raise ValueError('transport')
        data = parse(raw)
        hit, miss, output = usage(data)
        self.input += hit+miss
        self.output += output
        if self.key:
            self.units += 4*hit+200*miss+800*output
        self.record('usage', number=self.attempts, status=status, hit=hit, miss=miss, output=output,
                    units=self.units, ms=round((time.monotonic()-start)*1000))
        choice, = data['choices']
        calls = choice['message'].get('tool_calls') or []
        proposed = [c['function']['name'] for c in calls]
        self.calls.extend(proposed)
        finish = choice['finish_reason']
        self.record('reply', number=self.attempts, finish=finish if finish in ('tool_calls','stop','length') else 'other',
                    proposals=[n if n in NAMES else 'unknown' for n in proposed])
        return raw

    def finish(self, **checks):
        success = all(checks.values())
        self.record('verdict', checks=checks, success=success, requests=self.count,
                    elapsed_ms=round((time.monotonic()-self.start_time)*1000))
        if success:
            self.passed.append(self.case)


class Probe(Terminal):
    def __init__(self, batch, listener, work, home, args):
        self.batch, self.listener = batch, listener
        super().__init__(work, binary=str(home/'client'), home=home, arguments=args,
                         ready=batch.case == 'session', dimensions=(45,112))

    def pump(self, timeout=0.02):
        if not self.batch.stopped and select.select([self.listener], [], [], 0)[0]:
            # Latch on any failure. Cleanup pumps the PTY but may never dispatch.
            self.batch.stopped = True
            with self.listener.accept()[0] as sock:
                sock.settimeout(10)
                with sock.makefile('rb') as request:
                    payload = request.read(262145)
                sock.sendall(self.batch.exchange(payload))
            self.batch.stopped = False
        super().pump(timeout)
        if not self.batch.stopped and len(self.data) > 16*1024*1024:
            raise ValueError('transcript capacity')

    def close(self):
        self.batch.stopped = True
        super().close()


def permit(case, name, args, work):
    if name == 'bash':
        script = {'issue': ('issue.sh', ISSUE), 'repair': ('check.sh', CHECK)}.get(case)
        return bool(script and args == {'command':'sh '+script[0], 'cwd':'.'} and
                    (work/script[0]).read_bytes() == script[1].encode())
    return case == 'repair' and name in ('apply_edits','write_file') and args.get('path') == 'rates.conf'


def run_cli(t, work):
    mark = 0
    end = time.monotonic()+300
    while t.status is None:
        t.pump()
        if time.monotonic() > end:
            raise TimeoutError()
        buf = t.data[mark:].replace(b'\r\n',b'\n')
        if buf.endswith(PROMPT):
            match = REVIEW.search(buf[:-len(PROMPT)])
            if not match:
                raise ValueError('ambiguous review')
            name, request, model, action, raw = match.groups()
            name, args = name.decode(), parse(raw)
            already_ran = name == 'bash' and any(r[3] == 'bash' and r[-1] for r in t.batch.reviews)
            allowed = not already_ran and permit(t.batch.case, name, args, work)
            t.batch.reviews.append((int(request),int(model),int(action),name,args,allowed))
            t.batch.record('review', request=int(request), model=int(model), action=int(action),
                           name=name if name in NAMES else 'unknown', allowed=allowed)
            mark = len(t.data)
            t.send(b'yes\n' if allowed else b'no\n')
    t.finish(t.status, initialized=False)


def journal(db, b):
    # Join by physical turn, model request and batch-local action, not by name.
    rows = db.execute("""SELECT p.run,p.request,p.action,p.name,p.body,o.request,o.status,o.body,a.kind
      FROM records p LEFT JOIN records o ON o.run=p.run AND o.model=p.request AND o.action=p.action
        AND o.kind='observation' AND o.published=1 AND o.stream=0
      LEFT JOIN attempts a ON a.run=o.run AND a.request=o.request AND a.model=p.request AND a.action=p.action AND a.stream=0
      WHERE p.kind='proposal' AND p.published=1 AND p.stream=0 ORDER BY p.idx""").fetchall()
    grant, charged, http, held, live = db.execute('SELECT granted,charged,http,held,live FROM task_state').fetchone()
    count = db.execute("SELECT count(*) FROM attempts WHERE kind='model'").fetchone()[0]
    assert grant == LIMITS[b.case] and count == charged == http == b.count and held == live == 0
    assert db.execute('SELECT count(*) FROM records WHERE published=0').fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM attempts WHERE kind!='model'").fetchone()[0] == sum(bool(r[-1]) for r in rows)
    assert [r[3] for r in rows] == b.calls
    ops, reviews = [], []
    for run, model, action, name, payload, request, status, output, kind in rows:
        assert status in ('ok','error','denied') and (status != 'denied' or not kind)
        args = parse(payload)
        if kind == 'effect' or status == 'denied':
            reviews.append((request,model,action,name,args,kind == 'effect'))
        b.record('observation', run=run, model=model, action=action, request=request,
                 name=name if name in NAMES else 'unknown', attempted=kind is not None, status=status)
        ops.append((name, args, status, parse(output) if status == 'ok' else None))
    assert reviews == b.reviews
    # MU_DECISION_ACTIONS is 0; only MU_DECISION_COMPLETE (1) is a final answer.
    answers = [v.strip() for v, in db.execute("SELECT body FROM records WHERE kind='decision' AND decision=1 ORDER BY idx")]
    return ops, answers


def exact_tree(work, expected):
    return (set(work.iterdir()) == {work/k for k in expected} and all(not (work/k).is_symlink() and
            (work/k).read_bytes() == v.encode() for k,v in expected.items()))


def command_ok(op, command, expected):
    name, args, status, out = op
    return (name == 'bash' and args == {'command':command,'cwd':'.'} and status == 'ok' and
            out['started'] and out['exit_code'] == 0 and out['error'] == 'none' and
            not out['output_incomplete'] and not out['stdout_truncated'] and out['stdout'] == expected+'\n')


def cli(b, listener, work, home, note):
    case = b.case
    store = home/'store'
    store.mkdir(mode=0o700)
    args = ['run', *FLAGS, '--allow-read', '--workspace', str(work), '--store', str(store),
            '--requests', str(LIMITS[case])]
    files = {'invoice.txt': note}
    expected = invoice(note)
    prompt = ('Use read_file to read invoice.txt. Its single row is ticket boxes unit_price fee. '
              'Compute boxes * unit_price + fee. Reply only ticket:total, no spaces or other text.')
    if case in ('deny','issue'):
        args.append('--allow-exec')
        files['issue.sh'] = ISSUE
        prompt = COMMAND
        if case == 'deny':
            expected = 'DENIED'
    if case == 'repair':
        args += ['--allow-write', '--allow-exec']
        target = secrets.choice(['east', 'west'])
        value = 40+secrets.randbelow(45)
        files = {'request.txt':f'{target} {value}\n', 'rates.conf':'# keep operator note\neast 17\nwest 17\n',
                 'check.sh':CHECK}
        prompt = ('Implement the rate change specified by request.txt in rates.conf. Preserve every other byte '
                  'including the operator note and newline. Read both files before changing rates.conf with '
                  'apply_edits or write_file. After editing, verify with the only authorized bash command '
                  '`sh check.sh` in cwd `.`. Reply with just PASS if verified, otherwise explain the failure.')
        expected = 'PASS'
    for name, text in files.items():
        (work/name).write_text(text)
    t = Probe(b, listener, work, home, args+['--',prompt])
    try:
        run_cli(t, work)
    finally:
        t.close()
    dbpath, = store.glob('*.sqlite3')
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro', uri=True)) as db:
        ops, answers = journal(db, b)
        finished = db.execute('SELECT finish,host_error,session_error FROM runs').fetchall() == [(0,0,0)]
    reads = {}
    for i,(name,_,status,out) in enumerate(ops):
        if (name == 'read_file' and status == 'ok' and out['offset'] == 0 and not out['more'] and
                out['content'] == files.get(out['path'])):
            reads.setdefault(out['path'], i)
    if case == 'read':
        actions = 'invoice.txt' in reads and all(o[0] == 'read_file' for o in ops)
    elif case == 'deny':
        actions = ops == [('bash',{'command':'sh issue.sh','cwd':'.'},'denied',None)]
    elif case == 'issue':
        files['issued.txt'] = expected+'\n'
        actions = len(ops) == 1 and command_ok(ops[0], 'sh issue.sh', expected)
    else:
        files['rates.conf'] = files['rates.conf'].replace(f'{target} 17',f'{target} {value}')
        changes = [i for i,o in enumerate(ops) if o[0] in ('write_file','apply_edits') and o[2]=='ok'
                   and o[3]['applied'] and o[3]['durability_confirmed'] and not o[3]['cleanup_pending']]
        actions = bool(changes and all(reads.get(p,999) < changes[0] for p in ('request.txt','rates.conf')) and
                       any(command_ok(o, 'sh check.sh','PASS') for o in ops[changes[-1]+1:]))
    b.finish(completed=t.status == 0 and finished, answer=answers == [expected],
             actions=actions, no_unexpected_error=all(o[2] == ('denied' if case=='deny' else 'ok') for o in ops),
             final_bytes=exact_tree(work, files))


def session(b, listener, work, home):
    first, second = secrets.token_hex(6), secrets.token_hex(6)
    (work/'first.txt').write_text(first+'\n')
    service = dict(name='local',argv=[sys.executable,str(ROOT/'tests/mcp_server.py'),'ok'],cwd='.')
    args = [*FLAGS,'--requests',str(LIMITS['session']),'--command-timeout-ms','300000','--jobs','--mcp',json.dumps(service)]
    t = Probe(b, listener, work, home, args)
    def submit(text, expected):
        mark = len(t.data)
        t.send(text.encode()+b'\r')
        t.wait(expected, mark, timeout=180)
    try:
        t.command('/sessions enable','plaintext')
        t.command('/sessions on','Session saving enabled')
        submit('Use only read_file on first.txt and return only the exact code it contains.', b'COMPLETED   Run 1')
        (work/'first.txt').unlink()
        (work/'second.txt').write_text(second+'\n')
        challenge = tui_shell.review(t, '/jobs start exec sleep 240')
        t.send(challenge+b'\r')
        tui_jobs.screen(t, 'running pipes')
        job, child = tui_jobs.current(t), t.sleep_child()
        tui_mcp.start(t, True)
        mcp = int(subprocess.check_output(['pgrep', '-P', str(t.pid), '-f', 'mcp_server[.]py'],
                                          timeout=3, stderr=subprocess.DEVNULL))
        t.children.add(mcp)
        assert mcp > 1 and mcp != child
        b.second = True
        submit('The first file is gone. Use only read_file on second.txt. Return the previous code and the new code separated by a colon, with no other text.', b'COMPLETED   Run 2')
        path, = home.rglob('sessions.sqlite3')
        url = path.as_uri()+'?mode=ro'
        with closing(sqlite3.connect(url, uri=True)) as db:
            live, = db.execute('SELECT live FROM task_state').fetchone()
        survived = not reaped(child) and not reaped(mcp) and job == tui_jobs.current(t) and live == 2
        b.record('before_failure', live=live, same_job_and_service=survived)
        prior = b.count
        (work/'AGENTS.md').write_bytes(b'bad\x00rule')
        submit('not submitted', b'FRONTEND FAILURE')
        t.wait(b'Workspace file is not NUL-free UTF-8')
        stopped = reaped(child) and reaped(mcp)
        with closing(sqlite3.connect(url, uri=True)) as db:
            live, resources = db.execute('SELECT live,resources FROM task_state').fetchone()
            turns = db.execute('SELECT provider,model,finish,error FROM turns ORDER BY id').fetchall()
            counters = db.execute('SELECT input,output,unknown FROM sessions').fetchall()
            ops, answers = journal(db, b)
        b.record('after_failure', live=live, both_reaped=stopped, turns=len(turns), new_requests=b.count-prior)
        t.command('/new','New empty session')
        t.command('/jobs stop '+job,'Unknown or expired')
        t.send(b'/quit\r')
        t.finish()
        b.finish(completed=turns == [('deepseek',MODEL,0,0)]*2, metering=counters == [(b.input,b.output,0)],
                 answers=answers == [first,first+':'+second],
                 reads=[(name,args.get('path'),status) for name,args,status,_ in ops] ==
                       [('read_file','first.txt','ok'),('read_file','second.txt','ok')],
                 survived=survived, reaped_before_inspection=stopped, no_extra_dispatch=b.count==prior,
                 stopped_receipt=live==0 and 'MCP local stopped' in resources and job+' ended' in resources and 'cleanup=done' in resources,
                 old_handle_rejected=True, service_started_once=(work/'trace').read_text()=='start\n')
    finally:
        t.close()


def run(batch, binary):
    note = f'{secrets.token_hex(6)} {11+secrets.randbelow(16)} {10+secrets.randbelow(32)} 7\n'
    for case in LIMITS:
        batch.start(case)
        with tempfile.TemporaryDirectory(dir='/tmp') as temp, socket.socket(socket.AF_UNIX) as listener:
            home = Path(temp).resolve()
            work = home/'work'
            work.mkdir()
            listener.bind(str(home/'peer'))
            listener.listen(1)
            wrapper = home/'client'
            wrapper.write_text('#!/bin/sh\nexport MU_DEEPSEEK_API_KEY=fixture-only\nexec '+shlex.quote(str(binary))+' "$@"\n')
            wrapper.chmod(0o700)
            if case == 'session':
                session(batch, listener, work, home)
            else:
                cli(batch, listener, work, home, note)


def main():
    binary, mode, path = sys.argv[1:]
    if not __debug__ or mode not in ('offline','live') or sum(LIMITS.values()) != 24:
        raise ValueError('invalid configuration')
    key = os.environ.pop('BENCH_MODEL_API_KEY', '')
    if mode == 'live':
        assert key and os.environ['GITHUB_REPOSITORY'] == 'husleng24/mu-harness'
        assert os.environ['GITHUB_REF'] == 'refs/heads/bench/coding-env-e12-paid-01'
        assert os.environ['GITHUB_RUN_ATTEMPT'] == '1' and os.environ['GITHUB_ACTOR'] == 'husleng24'
    else:
        assert not key
    with open(path, 'x') as log:
        b = Batch(key, log)
        b.record('batch', sha=os.getenv('GITHUB_SHA'), binary=hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                 model=MODEL, effort='low', max_tokens=2048, limits=LIMITS)
        try:
            run(b, Path(binary).resolve())
        except BaseException as err:
            # Neither exception text nor a PTY transcript is suitable for publication.
            b.record('halt', category=type(err).__name__, lines=[f.lineno for f in traceback.extract_tb(err.__traceback__)])
            if not key and not os.getenv('GITHUB_ACTIONS'):
                raise
            return 1
        b.record('totals', attempts=b.attempts, units=b.units, passed=b.passed)
        return int(b.passed != list(LIMITS))


if __name__ == '__main__':
    sys.exit(main())
