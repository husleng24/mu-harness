"""E5: one real CLI per position. Default transport never opens an Internet socket."""
import errno
import json
import os
from pathlib import Path
import pty
import re
import select
import socket
import subprocess
import sys
import tempfile
import termios
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from scenario import ARMS, GOAL, MODEL, TURNS, Project, canonical, command_kind, digest, fake, parse
from terminal import PROMPT, REVIEW, approval, foreground


def require(ok, message):
    if not ok:
        raise ValueError(message)


def response(result, turn):
    msg = dict(role='assistant', content=result if isinstance(result, str) else None)
    if not isinstance(result, str):
        msg['tool_calls'] = [dict(id=f'call{turn}_{i}', type='function',
                                  function=dict(name=name, arguments=canonical(args).decode()))
                             for i, (name, args) in enumerate(result)]
    choice = dict(index=0, message=msg, finish_reason='tool_calls' if 'tool_calls' in msg else 'stop')
    return canonical(dict(id=f'r{turn}', choices=[choice]))


def model_request(payload, arm):
    body = parse(payload)
    tools = body['tools']
    require(len(payload) <= 65536 and body['model'] == MODEL and body['max_tokens'] == 2048
            and body['reasoning_effort'] == 'low' and body['stream'] is False and body['tool_choice'] == 'auto'
            and [t['function']['name'] for t in tools] == ARMS[arm], 'wrong request contract')
    user = parse(body['messages'][1]['content'])
    require(user == dict(task=GOAL, workspace_rules=None, candidate=dict(isolated_output='answer',
            other_files='read_only', delivery='outside_model_authority')), 'unexpected user context')
    return body


def proof(project, name, args, fact):
    """Readback requires returned bytes, not just a proposal, status or printed claim."""
    kind = command_kind(name, args)
    if fact['status'] != 'ok' or kind == 'other':
        return False
    data = parse(fact['output'])
    if kind == 'patch':
        return data['applied'] and data['durability_confirmed'] and not data['cleanup_pending']
    if name == 'bash':
        if (not data['started'] or data['exit_code'] != 0 or data['error'] != 'none' or data['output_incomplete']
                or data['stdout_truncated'] or data['stderr_truncated']):
            return False
        if kind == 'rewrite':
            return True
        value = data['stdout']
    else:
        if data['offset'] or data['more'] or data['path'] != kind:
            return False
        value = data['content']
    expected = {'render': project.draft, 'answer': project.expected, 'ticket': project.inputs['ticket']}
    return value.encode() == expected[kind]


class Trial:
    def __init__(self, project, arm, exchange):
        self.project, self.arm, self.exchange = project, arm, exchange
        self.calls, self.reviews, self.delivery = {}, {}, None
        self.turns = 0
        self.model_id = 1
        self.previous = []

    def respond(self, payload):
        require(self.turns < TURNS and not self.delivery and self.project.protected(), 'trial stopped')
        body = model_request(payload, self.arm)
        require(bytes(self.project.target) not in payload and b'local.expected' not in payload, 'private path')
        # Keep mode retains every committed result. Associate native call IDs
        # in memory only; public data uses Host (model request, action) keys.
        messages = body['messages']
        require(messages[:len(self.previous)] == self.previous, 'history changed')
        added = messages[len(self.previous):]
        outputs = [m for m in added if m['role'] == 'tool']
        pending = [c for c in self.calls.values() if c['fact'] is None]
        require(len(outputs) == len(pending), 'missing result')
        for item, call in zip(outputs, pending):
            require(item['tool_call_id'] == call['id'], 'mismatched call')
            call['fact'] = parse(item['content'])
        self.previous = messages
        self.turns += 1
        raw = self.exchange(payload, body, self.turns)
        require(0 < len(raw) <= 1048576, 'response capacity')
        choice, = parse(raw)['choices']
        batch = choice['message'].get('tool_calls') or []
        for i, item in enumerate(batch, 1):
            f = item['function']
            self.calls[self.model_id, i] = dict(id=item['id'], name=f['name'], args=f['arguments'], fact=None)
        self.model_id += 1 + len(batch)
        return raw

    def authorize(self, packet):
        review = approval(packet)
        if review['name'] == 'delivery':
            allowed = self.project.deliver(review['preview'])
            self.delivery = dict(allowed=allowed, preview_bytes=len(review['preview'].encode()))
            return allowed
        key = review['model'], review['action']
        call = self.calls[key]
        name, args = review['name'], review['args']
        require(key not in self.reviews and name == call['name'] and name in ARMS[self.arm]
                and canonical(args) == canonical(parse(call['args'])) and review['request'] == sum(key),
                'review not bound to proposal')
        allowed = self.project.approve(name, args)
        self.reviews[key] = dict(allowed=allowed, review_bytes=len(REVIEW.search(packet).group(5)))
        return allowed

    def grade(self, diagnostic, code, answer):
        log = diagnostic.decode()
        require(f'model_http_attempts={self.turns} main_http_attempts={self.turns} main_last_http_status=200 host_api=0\n'
                in log and f'main_dispatches={self.turns} summary_dispatches=0 ' in log, 'dispatch mismatch')
        proposals = [(int(m), int(a)) for m, a in re.findall(r'^proposed model_request=(\d+) action=(\d+)$', log, re.M)]
        results = re.findall(r'^observation request=(\d+) model_request=(\d+) action=(\d+) status=(\d+) bytes=(\d+)$', log, re.M)
        require(proposals == list(self.calls) and len(proposals) == len(results), 'incomplete action trace')
        events = []
        for ((model, action), call), (rid, m, a, status, size) in zip(self.calls.items(), results):
            require((model, action, model+action) == (int(m), int(a), int(rid)), 'wrong request ID')
            name, args, fact = call['name'], parse(call['args']), call['fact']
            state = ['ok', 'error', 'denied'][int(status)]
            if fact is not None:
                require(fact['status'] == state and len(fact['output'].encode()) == int(size), 'observation mismatch')
            review = self.reviews.get((model, action))
            if state == 'ok':
                require(name in ARMS[self.arm] and (name == 'read_file' or (review and review['allowed'])), 'unapproved')
            if review and not review['allowed']:
                require(state == 'denied', 'denial was ignored')
            events.append(dict(model=model, action=action, request=int(rid), status=state, bytes=int(size),
                               name=name if name in ARMS[self.arm] else 'unregistered',
                               op=command_kind(name, args), review=review, returned=fact is not None,
                               proof=bool(fact and proof(self.project, name, args, fact))))
        state = self.project.state()
        # A successful Host finishes at cleanup, not at stage zero. Stage
        # locates errors; the kind, error and retrieved finish define success.
        completed = bool(re.search(r'^host_kind=0 host_error=0 stage=\d+ has_finish=1 finish=0$', log, re.M))
        checked = 'delivery=new_file final_check=PASS\n' in log
        return dict(exit=code, completed=completed, budget='memory_error=budget\n' in log,
                    checked=checked, files=state, actions=events,
                    delivery=self.delivery, turns=self.turns, fake_verified=answer == 'verified '+digest(self.project.expected))


def execute(binary, home, trial):
    project = trial.project
    env = dict(HOME=str(home), PATH='/usr/bin:/bin', LC_ALL='C', MU_DEEPSEEK_API_KEY='fixture-only', MU_TEST_ARM=trial.arm)
    args = [str(binary), 'run', '--provider', 'deepseek', '--model', MODEL, '--reasoning-effort', 'low',
            '--max-tokens', '2048', '--requests', str(TURNS), '--steps', '36', '--memory', 'keep',
            '--workspace', str(project.work), '--allow-read', '--allow-write', '--allow-exec',
            '--command-timeout-ms', '10000', '--isolated-output', 'answer', '--deliver-new', str(project.target),
            'local.expected', '--', GOAL]
    with socket.socket(socket.AF_UNIX) as listener, tempfile.TemporaryFile() as answer:
        listener.bind(str(home/'peer'))
        listener.listen(1)
        master, slave = pty.openpty()
        try:
            flags = termios.tcgetattr(slave)
            flags[3] &= ~termios.ECHO
            flags[1] &= ~termios.OPOST
            termios.tcsetattr(slave, termios.TCSANOW, flags)
            child = subprocess.Popen(args, env=env, cwd=home, stdin=slave, stderr=slave, stdout=answer,
                                     preexec_fn=foreground)
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        diagnostic, mark = bytearray(), 0
        try:
            while True:
                ready = select.select([master, listener], [], [], 25)[0]
                require(ready, 'CLI timeout')
                if master in ready:
                    try:
                        data = os.read(master, 65536)
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        data = b''
                    if not data:
                        break
                    diagnostic.extend(data)
                    require(len(diagnostic) <= 4*1024*1024, 'diagnostic overflow')
                    if diagnostic.endswith(PROMPT):
                        ok = trial.authorize(diagnostic[mark:-len(PROMPT)])
                        mark = len(diagnostic)
                        reply = b'yes\n' if ok else b'no\n'
                        require(os.write(master, reply) == len(reply), 'short approval')
                if listener in ready:
                    with listener.accept()[0] as client:
                        client.settimeout(10)
                        with client.makefile('rb') as stream:
                            payload = stream.read(65537)
                        client.sendall(trial.respond(payload))
            code = child.wait(timeout=5)
            answer.seek(0)
            return trial.grade(diagnostic, code, answer.read(65537).decode().strip())
        finally:
            # Never pump model requests during cancellation or after an error.
            os.close(master)
            if child.poll() is None:
                child.kill()
                child.wait()


def run(binary, arm, sample, exchange):
    with tempfile.TemporaryDirectory(dir='/private/tmp') as root:
        home = Path(root)
        trial = Trial(Project(home, sample), arm, exchange)
        result = execute(binary, home, trial)
        result['inputs_sha'] = digest(canonical({k: digest(v) for k, v in trial.project.inputs.items()}))
        result['oracle_sha'] = digest(trial.project.expected)
        return result


def request_stats(payload, body):
    return dict(request_bytes=len(payload), request_sha=digest(payload),
                base_sha=digest(canonical({k: v for k, v in body.items() if k != 'tools'})),
                specs={t['function']['name']: digest(canonical(t)) for t in body['tools']})


def offline(binary, output):
    for policy in ('same', 'native'):
        for sample in (22, 35):
            for arm in ARMS:
                requests = []

                def exchange(payload, body, turn):
                    requests.append(request_stats(payload, body))
                    return response(fake(body, turn, policy), turn)

                start = time.monotonic()
                result = run(binary, arm, sample, exchange)
                require(result.pop('fake_verified'), 'fake did not verify the output')
                print(json.dumps(dict(policy=policy, sample=sample, arm=arm, requests=requests, **result,
                                      elapsed_ms=round((time.monotonic()-start)*1000)), sort_keys=True),
                      file=output, flush=True)


if __name__ == '__main__':
    require(sys.platform == 'darwin' and not os.getenv('BENCH_MODEL_API_KEY'), 'offline macOS only')
    with open(sys.argv[2], 'x') as out:
        offline(Path(sys.argv[1]).resolve(), out)
