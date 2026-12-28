"""Join approved Codex hooks, the corresponding isolated operation, and the next actual turn."""
import hashlib
import json

if __package__:
    from . import codex_feedback as feedback
else:
    import codex_feedback as feedback

_check = feedback._check


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


class Codex:
    """Serial supervisor API for one guest and one exclusively owned project.

    Authenticate the unprivileged client and its fixed helper processes before
    entering. Stop the guest on any error, failed delivery, or unresolved grant.
    The project must enforce a read-only client view outside an approved patch.
    """
    def __init__(self, console, project):
        self.console, self.project = console, project
        self.turn, self.ready = 0, True
        self.actions, self.completed, self.pending = [], {}, {}
        self.patch = self.session = None
        self.order = 0

    def _enter(self):
        _check(self.ready)
        self.ready = False

    def post(self, body):
        self._enter()
        _check(not self.pending and self.patch is None and self.turn < 70)
        observed = feedback.observations(body, list(self.completed.values()))
        reply = self.console.post(body, observed)
        self.completed.clear()
        self.turn += 1
        self.ready = True
        return reply

    def hook(self, raw):
        self._enter()
        _check(self.turn and type(raw) is bytes and 0 < len(raw) <= feedback.cli_frames.guest.BODY_BYTES)
        item = json.loads(raw.decode(), object_pairs_hook=feedback.cli_frames._unique)
        _check(type(item) is dict)
        key = item['tool_use_id']
        if item['hook_event_name'] == 'PreToolUse':
            result = self._review(key, item, raw)
        else:
            self._complete(key, raw)
            result = True
        self.ready = True
        return result

    def _review(self, key, item, raw):
        feedback._local(item, 'PreToolUse')
        _check(self.patch is None and key not in self.completed and key not in self.pending
               and len(self.pending)+len(self.completed) < 8)
        if self.session is None:
            self.session = item['session_id']
        _check(self.session == item['session_id'])
        mode = self.console.vote(raw)
        patch = item['tool_name'] == 'apply_patch'
        _check(mode == b'deny' or (mode == b'write' if patch else mode in (b'execute', b'git')))
        record = dict(turn=self.turn, callback_sha256=_sha(raw), name=item['tool_name'], mode=mode.decode())
        self.actions.append(record)
        if mode == b'deny':
            self.completed[key] = feedback.denied(item)
            return False
        script = item['tool_input']['command']
        _check(0 < len(script.encode()) <= 65536 and '\0' not in script)
        if patch:
            _check(not self.pending)
            self._begin(record)
            self.project.begin_patch(script)
            self.patch = key
        else:
            # The native shell carries the command but no tool ID. An
            # ambiguous match must never consume a neighbouring permission.
            _check(all('status' in row or pre['tool_input']['command'] != script
                       for pre, row in self.pending.values()))
        self.pending[key] = item, record
        return True

    def _begin(self, record):
        self.order += 1
        record.update(order=self.order, before_sha256=self.project.revision())

    def shell(self, script):
        """Called by the supervisor only for the literal command of a measured foreground shell."""
        self._enter()
        _check(self.patch is None and type(script) is str)
        record, = (row for pre, row in self.pending.values()
                   if 'status' not in row and pre['tool_input']['command'] == script)
        self._begin(record)
        status, data = self.project.run(script, 120000, delivery=record['mode'] == 'git')
        _check(type(status) is int and 0 <= status <= 255 and type(data) is bytes and len(data) <= 131072)
        record.update(status=status, bytes=len(data), output_sha256=_sha(data),
                      after_sha256=self.project.revision())
        self.ready = True
        return status, data

    def _complete(self, key, raw):
        _check(type(key) is str and key in self.pending)
        pre, record = self.pending.pop(key)
        if self.patch is not None:
            _check(key == self.patch)
            self.project.finish_patch()
            self.patch = None
            record['after_sha256'] = self.project.revision()
        else:
            if 'status' not in record:
                response = json.loads(raw).get('tool_response')
                print('CONTROL noexit', flush=True)
                for marker in feedback.cli_frames.guest.categories(str(response)).split():
                    if marker.isalpha():
                        print('CONTROL '+marker, flush=True)
                for word in ('shell', 'bash', 'seccomp', 'apparmor', 'landlock', 'spawn', 'network', 'mount',
                             'helper', 'traceback', 'argument', 'could not', 'exec', 'namespace', 'device', 'path',
                             'failed', 'wrapper', 'setting', 'policy', 'empty', 'hook', 'command', 'execute',
                             'protected', 'unix', 'socket', 'missing', 'cannot', 'running', 'stdin', 'chunk'):
                    if word in str(response).lower():
                        print('CONTROL '+word.replace(' ', ''), flush=True)
                from pathlib import Path
                import os, stat
                if 'error building bubblewrap command' in str(response).lower():
                    print('CONTROL plan', flush=True)
                if 'read-only file system (os error 30)' in str(response).lower():
                    print('CONTROL erofs', flush=True)
                known = {"5a5cfab43f11a857":"agents","6bfffa47448cfde3":"git","4832753269e78f0c":"codex","e13a5353249cfb8d":"jj","5ebb5f5d01b7b5a2":"gitconfig","a580d45336ed59b0":"hooks","cd531b80397c8900":"home","ed8fc7c5f0500767":"rootcodex","60e69d9535f579e6":"rootagents","e8fbc9723b2ea7d0":"tmpagents","063cebc15e007869":"tmpcodex","9dddf21f25fb79fe":"tmpgit","57206e9d3b4679e5":"projectcodex","9fa971007ae9845c":"projectagents"}
                root = Path('/tmp/codex-bwrap-synthetic-mount-targets-1004')
                if root.exists() and stat.S_ISDIR(root.lstat().st_mode):
                    print('CONTROL registry', flush=True)
                    for entry in root.iterdir():
                        if len(entry.name) == 16:
                            print('CONTROL '+known.get(entry.name, 'different'), flush=True)
                for path, tag in (('/src', 'projectro'), ('/tmp','tempro'), ('/src/.git','gitro')):
                    if os.statvfs(path).f_flag & os.ST_RDONLY:
                        print('CONTROL '+tag, flush=True)
                for folder, tag in (('/src/.codex', 'hascodex'),('/src/.agents', 'hasagents')):
                    if os.path.isdir(folder):
                        print('CONTROL '+tag, flush=True)
                if not response:
                    print('CONTROL blank', flush=True)
                for step in ('identity','guest','socket','argv','create','connect','peer','receive','reply'):
                    if 'stage '+step in str(response):
                        print('CONTROL at'+step, flush=True)
            _check('status' in record)
        self.completed[key] = feedback.completed(pre, raw, record.get('status'))
        record['post_sha256'] = _sha(raw)
