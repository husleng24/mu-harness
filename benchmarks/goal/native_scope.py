"""Desktop policy for one verified, clean and exclusively owned public diagnostic.

Only the isolated guest can enforce filesystem ownership, network denial,
the read-only Git/worktree split, tool preconditions and resource limits.
Never use these votes to run a local command or publish a patch. The caller
separately checks the actual launch, outbound disclosure and final delivery.
"""
import re
import time

from clients import native_frames, native_shell
from .journal import v
from .native_review import NativeReview


def _text(value):
    return type(value) is str and b'\0' not in value.encode()


def _path(value):
    return (_text(value) and 0 < len(value.encode()) <= 1023 and value.isprintable() and '\\' not in value
            and all(part and not part.startswith('.') for part in value.split('/')))


def _search(name, obj):
    root = obj.get('directory')
    if not _text(root) or not 1 <= len(root.encode()) <= 1023:
        return 'deny'
    while root.startswith('./'):
        root = root[2:]
    if root not in ('', '.') and not _path(root):
        return 'deny'
    if name == b'find_paths' and obj.keys() == {'directory', 'pattern'} and _text(obj['pattern']):
        pattern = obj['pattern'].removeprefix('**/')
    elif name == b'search_text' and obj.keys() == {'directory', 'query', 'file_pattern'}:
        query, pattern = obj['query'], obj['file_pattern']
        if not _text(query) or not 1 <= len(query.encode()) <= 256 or '\r' in query or '\n' in query:
            return 'deny'
    else:
        return 'deny'
    return 'search' if _text(pattern) and 1 <= len(pattern.encode()) <= 256 and '/' not in pattern else 'deny'


def _file(name, obj):
    if name == b'read_job' and obj.keys() == {'job', 'stream', 'offset', 'limit'}:
        offset = obj['offset']
        if type(offset) is dict:
            if (offset.keys() != {'from', 'find'} or not _text(offset['find'])
                    or not 1 <= len(offset['find'].encode()) <= 256):
                return 'deny'
            offset = offset['from']
        if (_text(obj['job']) and re.fullmatch('[0-9a-f]{16}', obj['job']) and obj['stream'] in ('stdout', 'stderr')
                and type(offset) is int and 0 <= offset < 2**64
                and type(obj['limit']) is int and 1 <= obj['limit'] <= 4096):
            return 'log'
        return 'deny'
    if name == b'read_evidence':
        if obj.keys() == {'source_revision', 'record'} and all(type(n) is int and n > 0 for n in obj.values()):
            return 'evidence'
    if not _path(obj.get('path')):
        return 'deny'
    if name == b'read_file' and obj.keys() == {'path', 'offset', 'length'}:
        start, size = obj['offset'], obj['length']
        if type(start) is int and type(size) is int and 0 <= start < 2**64 and 1 <= size <= 24576:
            return 'read'
    if name == b'write_file' and obj.keys() == {'path', 'overwrite', 'content'}:
        if type(obj['overwrite']) is bool and _text(obj['content']):
            return 'write'
    if name == b'apply_edits' and obj.keys() == {'path', 'edits'}:
        edits = obj['edits']
        if (type(edits) is list and 1 <= len(edits) <= 8
                and all(type(e) is dict and e.keys() == {'old_text', 'new_text'}
                        and _text(e['old_text']) and e['old_text'] and _text(e['new_text']) for e in edits)):
            return 'write'
    return 'deny'


# Restrict *delivery* to literal Git arguments. Neither shell expansion,
# configuration options, other programs nor output redirection are in scope.
# The original proposal always travels unchanged to the guest.
_ADD_PATH = re.compile(r'(?:\./)?[a-zA-Z0-9_][a-zA-Z0-9_./+-]*')
_MESSAGE = re.compile(r''' "[^"$\x60\\]*" | '[^']*' | [A-Za-z0-9_./:+-]+ ''', re.X)


def _add(args):
    if args and args[0] in ('-A', '-u', '--all', '--update'):
        args = args[1:]
        if not args:
            return True
    if args and args[0] == '--':
        args = args[1:]
    return bool(args) and all(p == '.' or (_ADD_PATH.fullmatch(p) and _path(p.removeprefix('./').removesuffix('/')))
                              for p in args)


def _git(script):
    # Keep quoted messages intact, even if they contain whitespace or &&.
    head, sep, tail = script.partition('&&')
    prefix = re.split('[ \t]+', head.rstrip(' \t'))
    if prefix[:2] == ['git', 'add']:
        if not _add(prefix[2:]):
            return False
        if not sep:
            return True
        script = tail.strip(' \t')
    start = re.match(r'git[ \t]+commit[ \t]+(?:(?:-a|-q|--all|--quiet)[ \t]+)*(?:-[aq]{0,2}m|--message)[ \t]+', script)
    if not start:
        return False
    message = _MESSAGE.match(script, start.end())
    if not message or not message.group().strip('\'" '):
        return False
    return script[message.end():].strip(' \t') in ('', '&& git rev-parse HEAD', '&& git status --short')


# Ordinary foreground commands can run arbitrary *project* code, including
# tests and build scripts. Always require the full worktree execution grant.
# Accept only literal words, simple sequencing, a pipeline and fixed stderr
# routing. Unrecognized shells never get writable Git, even after review.
_WORD = re.compile(r"""[a-zA-Z0-9_./:+,=@%-]+|"[^"$\x60\\\r\n]*"|'[^'\r\n]*'""")
_TOOLS = {'pwd', 'ls', 'cat', 'head', 'tail', 'wc', 'nl', 'grep', 'rg', 'sort', 'uniq', 'cut',
          'pytest', 'gofmt', 'make', 'cmake', 'ctest', 'tsc'}
_GIT_READ = {'status', 'diff', 'log', 'show', 'grep', 'rev-parse', 'ls-files'}


def _ordinary(args):
    name, *rest = args
    if any(s.startswith('/') or '=/' in s or '..' in s.split('/') or '.git' in s.split('/') for s in rest):
        return 'deny'
    if name == 'git':
        return 'execute' if rest and rest[0] in _GIT_READ else 'deny'
    if (name in _TOOLS or (name == 'sed' and len(rest) >= 2 and rest[0] == '-n'
                           and re.fullmatch(r'[0-9]+(?:,(?:[0-9]+|\$))?p', rest[1]))
            or (name in ('python', 'python3') and len(rest) >= 2 and rest[0] == '-m'
                and rest[1] in ('pytest', 'unittest', 'py_compile', 'compileall'))
            or (name == 'go' and rest and rest[0] in ('test', 'build', 'fmt', 'vet', 'list'))
            or (name in ('npm', 'yarn', 'pnpm') and (rest[:1] == ['test']
                or (len(rest) >= 2 and rest[0] == 'run' and rest[1] in ('build', 'test', 'lint', 'typecheck'))))):
        return 'execute'
    return 'review'


def _shell(script):
    command = script.strip(' \t\n')
    if not command:
        return 'deny'
    if '\r' not in command and '\n' not in command and _git(command):
        return 'git'
    command += '\n'  # Check the last command with the same rule as earlier pipeline segments.
    args, pos, result = [], 0, 'execute'
    while pos < len(command):
        if command[pos] in ' \t':
            pos += 1
            continue
        if command.startswith(('&&', '||', '|', ';', '\n'), pos):
            if not args:
                return 'deny'
            kind = _ordinary(args)
            if kind == 'deny':
                return kind
            if kind == 'review':
                result = kind
            args = []
            pos += 2 if command.startswith(('&&', '||'), pos) else 1
            continue
        if args and command.startswith(('2>&1', '2>/dev/null'), pos):
            pos += 4 if command.startswith('2>&1', pos) else 11
        else:
            match = _WORD.match(command, pos)
            if not match:
                return 'review'
            word = match.group()
            args.append(word[1:-1] if word[0] in '\'"' else word)
            pos = match.end()
        if pos < len(command) and command[pos] not in ' \t\n&|;':
            return 'review'
    return result


def classify(name, arguments):
    """Classify one native action, without authority. Unknown tools or invalid bytes are denied.

    Discovery and evidence require separate grants and registration by the
    actual client. Review can only request isolated, non-delivery execution.
    """
    if (type(name) is not bytes or type(arguments) is not bytes or not name or not arguments
            or len(name)+len(arguments) > 65536):
        return 'deny'
    try:
        obj = v.parse(arguments.decode())
        if name == b'bash':
            return _shell(obj['command']) if native_shell.supported(arguments) else 'deny'
        if name in (b'find_paths', b'search_text'):
            return _search(name, obj) if len(arguments) <= 8192 else 'deny'
        return _file(name, obj)
    except (ValueError, RecursionError):
        return 'deny'


class Scope:
    """Supply to native_frames.Desktop after authenticating the diagnostic task and runner.

    Declare grants explicitly as a set of open, read, search, evidence, log, write, execute
    and git. Execution needs a writable disposable tree. Git is a separate
    vote for staging or committing only within this clean, public candidate.
    No user work, secret input, private criteria or external publication.
    The standard mode denies unusual scripts. If a human reviewer is bound,
    every proposal also needs a fresh NativeReview ticket. The reviewer must
    refuse any exceptional script outside the same foreground project grant.
    A ticket cannot extend the grant or switch an ordinary command to Git.

    Use only inside Attempt.serve_submission, which verifies the original
    proposal and journals each decision before release. votes records local
    decisions for comparison with that journal and subsequent guest receipts.
    It is neither an execution record nor proof of a completed operation.
    """

    def __init__(self, run, position, task, *, deadline_ms, grants, reviewer=None):
        v.require(type(run) is str and re.fullmatch('[1-9][0-9]{0,18}', run)
                  and type(position) is str and position in v.ORDER and not position.endswith(('/Pi', '/Codex'))
                  and type(task) is bytes and 0 < len(task) <= 16384 and b'\0' not in task
                  and type(deadline_ms) is int and 0 < deadline_ms < 2**63
                  and type(grants) in (set, frozenset)
                  and grants <= {'open', 'read', 'search', 'evidence', 'log', 'write', 'execute', 'git'},
                  'invalid diagnostic scope')
        self._grants = frozenset(grants)
        self._task = task
        self._review = None if reviewer is None else NativeReview(run, position, task, reviewer, deadline_ms=deadline_ms)
        self._end = deadline_ms*1_000_000
        start = time.monotonic_ns()
        self._wall = time.time_ns()
        self._limit = start+self._end-self._wall
        self._last = (0, 0, 0)
        self._closed = self._waiting = False
        self.votes = []
        self._check()

    def _check(self):
        now = time.time_ns()
        v.require(not self._closed and self._wall <= now < self._end and time.monotonic_ns() < self._limit,
                  'diagnostic scope expired')
        self._wall = now

    def close(self):
        self._closed = True
        if self._review:
            self._review.close()

    def __call__(self, seq, request, model, action, name, arguments):
        try:
            self._check()
            v.require(not self._waiting and all(type(n) is int for n in (seq, request, model, action))
                      and type(name) is bytes and type(arguments) is bytes, 'invalid proposal')
            self._waiting = True
            previous, last, origin = self._last
            if not previous:
                v.require((seq, request, model, action, name, arguments) == (1, 0, 0, 0, b'open', self._task),
                          'wrong task')
                kind = 'open'
            else:
                v.require(previous < seq <= native_frames.MAX_RECORDS and last < request < native_frames.MAX_RECORDS
                          and 1 <= action <= 8
                          and model > 0 and request == model+action and name != b'open'
                          and (model == origin if seq == previous+1 else model > last), 'wrong proposal')
                kind = classify(name, arguments)
            required = {'read', 'execute' if kind == 'review' else kind}
            if kind in ('execute', 'review', 'git'):
                required.update({'write', 'execute'})
            allowed = required <= self._grants and (kind != 'review' or self._review is not None)
            if self._review:
                allowed = self._review(seq, request, model, action, name, arguments) and allowed
            self._check()
            mode = {'open': b'open', 'git': b'git', 'execute': b'execute', 'review': b'execute'}.get(kind, b'approve')
            if not allowed:
                mode = b'deny'
                if kind == 'open':
                    self.close()
            self.votes.append(dict(seq=seq, request=request, model=model, action=action,
                                   name_sha256=v.sha(name), arguments_sha256=v.sha(arguments),
                                   scope=kind, mode=mode.decode(), human=self._review is not None))
            self._last = (seq, request, model)
            self._waiting = False
            return mode
        except Exception:
            self.close()
            raise ValueError('diagnostic vote stopped') from None
