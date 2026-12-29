"""Per-attempt desktop decisions for approved public work on a disposable task copy."""
from base64 import b64encode
import re

from clients import cli_paths
from verify_goal import canonical, fingerprint, object_digest, parse, require, sha
from . import cases, grading_guest, link, native_console, service


def client_body(release, payload, policy):
    """Bind the same task, public scope and input bytes to each arm."""
    prompt = release['prompt']+'\n\n'+release['scope']
    require(type(payload) is bytes and payload and 0 < len(prompt.encode()) <= 16384
            and '\0' not in prompt and not service._PRIVATE.search(prompt.encode()),
            'invalid public task')
    return cases._encode(dict(case_sha256=release['case_sha256'], input_sha256=release['input_sha256'],
                              deps_sha256=release['deps_sha256'], task=prompt, requests=policy['max_requests'],
                              max_tokens=policy['max_tokens'], payload=b64encode(payload).decode()))


def _source(path):
    # Only apply public rules here. No hidden test names can be disclosed by a vote.
    return cli_paths.literal(path) and grading_guest._production(path, {'tests': ()})


def _vote(entry, item):
    name, args = item['tool'], item['args']
    if entry == 'mu run':
        if name == 'bash':
            return (args.keys() == {'command', 'cwd'} and type(args['command']) is str
                    and 0 < len(args['command'].encode()) <= 65536 and '\0' not in args['command']
                    and (args['cwd'] == '.' or cli_paths.literal(args['cwd']))), []
        paths = [args.get('path')] if name in ('apply_edits', 'write_file') else []
    elif name in ('bash', 'exec_command'):
        correct = name == ('bash' if entry == 'pi' else 'exec_command')
        return correct and native_console._mode(name, args, {}) == 'execute', []
    elif entry == 'pi':
        if name == 'read':
            return cli_paths.literal(args.get('path')), []
        paths = [args.get('path')] if name in ('edit', 'write') else []
    else:
        paths = (cli_paths.targets(args['input']) if name == 'apply_patch'
                 and type(args.get('input')) is str else [])
    return bool(paths) and all(map(_source, paths)), paths


def _diff_paths(diff):
    # Git emits --no-renames --no-prefix on the independently checked a/ and b/ trees.
    # Reject quoted/ambiguous names, unmatched targets, metadata-only and binary changes.
    if not (type(diff) is bytes and 0 < len(diff) <= link.DIFF and diff.startswith(b'diff --git ')
            and not service._PRIVATE.search(diff) and b'\0' not in diff):
        return []
    paths = []
    for part in (b'\n'+diff).split(b'\ndiff --git ')[1:]:
        header, sep, patch = part.partition(b'\n')
        # --no-prefix names both sides after the existing tree for a new file.
        added = patch.startswith(b'new file mode ')
        match = re.fullmatch(rb'b/(.+) b/\1' if added else rb'a/(.+) b/\1', header)
        if not sep or not match or b'\n@@ ' not in patch:
            return []
        original = b'/dev/null' if added else b'a/'+match[1]
        file_headers = b'--- '+original+b'\n+++ b/'+match[1]+b'\n'
        if not patch.partition(b'@@ ')[0].endswith(file_headers):
            return []
        try:
            path = match[1].decode()
        except UnicodeError:
            return []
        if not _source(path) or path in paths:
            return []
        paths.append(path)
    return paths


class Decisions:
    """Authorize one measured production launch. Only the guest may perform an action."""

    def __init__(self, audit, position, trial, job, *, manifest, executor, record):
        audit.allow_dispatch(position, trial)
        self.position, self.trial = position, trial
        slot, arm = position.split('/')
        self.version = audit.versions[arm]
        self.entry = self.version['entry']
        fingerprint(manifest)
        self.manifest = manifest
        self.stamps = audit.stamps.copy()
        self.job = parse(job)
        del self.job['payload']
        policy = audit.m['policy']
        cal = audit.calibrations[slot]
        require(self.job['case_sha256'] == cal['case_sha256'] and self.job['input_sha256'] == cal['input_sha256']
                and self.job['requests'] == policy['max_requests'] and self.job['max_tokens'] == policy['max_tokens']
                and executor == self.version['executor_sha256'], 'unregistered job')
        self.expected = dict(entry=self.entry, effort=policy['effort'], model=policy['api_model'],
                             requests=policy['max_requests'], max_tokens=policy['max_tokens'], timeout_ms=120000)
        if self.entry == 'mu run':
            self.expected.update(check_fd=True, collector=True, store=True)
            require(self.version['source_sha256'] == manifest and
                    self.version['config_sha256'] == object_digest(self.expected), 'wrong mu build')
        self._record = record
        self._paths = set()
        self._actions = []
        self.launch = self.approved = None
        self.models = self.previous = 0
        self.closed = False

    def admit(self, raw):
        require(not self.closed and not self.launch, 'repeated launch')
        candidate = parse(raw)
        require(cases._encode(candidate) == raw and candidate['config'] == self.expected
                and candidate['manifest_sha256'] == self.manifest
                and candidate['binary_sha256'] == self.version['binary_sha256']
                and candidate['product_sha256'] == self.version.get('product_sha256', self.version['binary_sha256'])
                and candidate['prompt_sha256'] == sha(self.job['task'].encode())
                and all(candidate[k] == self.job[k] for k in ('input_sha256', 'deps_sha256', 'case_sha256'))
                and (self.entry == 'mu run' or candidate['version'] == self.version), 'launch drift')
        workspace, channel = candidate['workspace_sha256'], candidate['channel_sha256']
        require(all(cases._hash(pin) and pin not in self.stamps for pin in (workspace, channel))
                and workspace != channel, 'reused guest')
        self._record('launch', candidate)
        self.launch = candidate
        return True

    def approve_body(self, position, seq, body):
        # The service has already checked the exact provider protocol, disclosure
        # boundaries, first task and prior feedback. No post-approval conversion.
        require(self.launch and not self.closed and self.position == position
                and seq == self.models+1 <= self.job['requests'] and 0 < len(body) <= link.BLOCK,
                'out-of-order disclosure')
        self._record('model', dict(seq=seq, body_sha256=sha(body)))
        self.models = seq
        return sha(body)

    def authorize(self, item, digest):
        require(self.models and not self.closed, 'unexpected review')
        link._vote(dict(item=item, digest=digest), self.previous)
        allowed, paths = _vote(self.entry, item)
        action = dict(item=item, revision_sha256=digest, allowed=allowed)
        self._record('action', action)
        self._actions.append(action)
        self.previous = item['request']
        if allowed:
            self._paths.update(paths)
        return allowed

    def export(self, diff):
        require(self.models and not self.closed, 'repeated export')
        self.closed = True
        paths = _diff_paths(diff)
        allowed = bool(paths) and set(paths) <= self._paths
        self._record('export', dict(diff_sha256=sha(diff), allowed=allowed))
        self.approved = sha(diff) if allowed else None
        return allowed

    def confirm(self, raw):
        self.closed = True
        result = parse(raw)
        require(cases._encode(result) == raw and self.launch and result['launch'] == self.launch
                and self.models and (result['delivery']['patch'] is not None) == (self.approved is not None)
                and (not self.approved or self.approved == result['delivery']['patch_sha256'])
                and all(set(c['files']) <= self._paths for c in result['changes']), 'unconfirmed client')
        check_votes(result, self._actions, self.entry)
        return result


def check_votes(result, decisions, entry):
    """Check permission per request both before grader release and during offline replay."""
    allowed = {}
    for decision in decisions:
        if decision['allowed']:
            item = decision['item']
            eligible, paths = _vote(entry, item)
            require(eligible, 'unexpected approved operation')
            allowed[item['request']] = set(paths)
    for change in result['changes']:
        request = change['request']
        require(request in allowed and set(change['files']) <= allowed[request],
                'unapproved change for operation')
    if entry != 'mu run':
        from .native_record import check_votes as native_votes
        native_votes(result, decisions)
    else:
        observed = {r['request']: r for r in result['observations']}
        calls = (call for turn in result['trace']['turns'] for call in turn['calls']
                 if call['approved'] is not None)
        for call, decision in zip(calls, decisions, strict=True):
            item = decision['item']
            shown = observed[item['request']]
            require(all(item[k] == call[k] for k in ('request', 'model', 'action'))
                    and decision['allowed'] is call['approved']
                    and decision['revision_sha256'] == call['before_sha256']
                    and shown['tool'] == item['tool']
                    and canonical(parse(shown['arguments'])) == canonical(item['args']), 'unmatched mu vote')
    return allowed
