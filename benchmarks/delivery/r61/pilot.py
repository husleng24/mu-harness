"""Supervise one isolated peer. The guest has no network, credential or grading data."""
import ctypes
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade61
import meter61
from control import container, digest, encoded, remove, require, tree, version
from goal import native_scope
from r51_r57 import locate
from r58_r60 import runner
import receipts
import variants


def token(obj):
    return digest(encoded(obj))


def policy(item, task):
    """Exact public checks and bounded source discovery with no shell writes."""
    name, args = item['name'], item['args']
    kind = native_scope.classify(name.encode(), encoded(args))
    if name in receipts.WRITES:
        return kind == 'write' and args['path'].removeprefix('./') in task['targets'], None
    if name == 'read_job':
        return kind == 'log', None
    if name != 'bash' or set(args) != {'command','cwd'} or args['cwd'] != '.':
        return False, None
    cmd = args['command']
    if cmd in task['required']:
        return True, task['required'].index(cmd)
    # All pipeline stages must be read-only. Never grant an interpreter,
    # a build tool, a path outside the project or options that write output.
    if kind != 'execute' or re.search(
            r'\b(python3?|go|npm|yarn|pnpm|make|cmake|ctest|pytest|gofmt|tsc|sort|uniq)\b'
            r'|--(output|exec|pre|open-files-in-pager|ext-diff|textconv|config|pager)|'
            r'git\s+(?!grep\b|ls-files\b|diff\b|status\b)|\s-o\s+/', cmd):
        return False, None
    if re.search(r'\bgit\b',cmd) and not re.fullmatch(
            r"git (?:grep|ls-files|diff|status)(?: [\w./*:,=' \"+-]+)?",cmd):
        return False, None
    return True, None


class Watch:
    """Reject even a restored tree if a supposedly read-only command wrote it."""
    def __init__(self, root):
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        require(self.fd >= 0, 'watch unavailable')
        try:
            for p in [root, *root.rglob('*')]:
                if '.git' not in p.parts and p.is_dir():
                    require(libc.inotify_add_watch(self.fd,os.fsencode(p),0xfce) >= 0, 'watch failed')
        except BaseException:
            os.close(self.fd)
            raise

    def finish(self):
        try:
            try:
                os.read(self.fd,65536)
            except BlockingIOError:
                return
            raise ValueError('unexpected command write')
        finally:
            os.close(self.fd)


def _grep_source(args, text, targets):
    """Recognize simple line displays only. Approval covers more than this evidence format."""
    command = args.get('command','')
    if args.get('cwd') != '.' or not text or re.search(r'[;&|<>\n]', command):
        return {}
    try:
        words = shlex.split(command)
    except ValueError:
        return {}
    if words[:2] == ['git','grep']:
        flags, words = r'-[nHFiwxsvE]+', words[2:]
    elif words and words[0] == 'grep':
        flags, words = r'-[nHFiwxsvErR]+', words[1:]
    elif words and words[0] == 'rg':
        flags, words = r'-[nHFiwxsv]+', words[1:]
    else:
        return {}
    # Counts, filenames, byte offsets, replacements and partial matches may
    # also begin with a target path. Only allow known line-oriented flags.
    numbered = context = False
    options = iter(words)
    for word in options:
        if word == '--':
            break
        if not word.startswith('-'):
            continue
        # The pattern after -e (attached or separate) can itself look like flags.
        if word.startswith('-e'):
            if word == '-e' and next(options, None) is None:
                return {}
            continue
        if word == '--line-number':
            numbered = True
        elif re.fullmatch(flags,word):
            numbered |= 'n' in word
        elif re.fullmatch(r'-[ABC][0-9]*',word):
            context = True
        elif not re.fullmatch(r'--(?:fixed-strings|with-filename|ignore-case)',word):
            return {}
    prefix = '|'.join(map(re.escape,targets))
    separator = '[:-]' if context else ':'
    columns = rf'(?P<sep>{separator})(?P<number>[1-9][0-9]{{0,8}})(?P=sep)' if numbered else separator
    pattern = re.compile(r'(?:\./)?(?P<path>'+prefix+')'+columns+r'(?P<code>.+)')
    paths, following = {}, None
    for line in text.split('\n'):
        match = pattern.fullmatch(line)
        if not match or not match['code'].strip():
            following = None
            continue
        path, code = match['path'], match['code']
        pieces = paths.setdefault(path,[])
        number = int(match['number']) if numbered else None
        if following == (path, number):
            pieces[-1] += '\n'+code
        else:
            pieces.append(code)
        following = (path, number+1) if numbered else None
    return {path:tuple(pieces) for path,pieces in paths.items()}


def source(row, task):
    """Group displayed, contiguous source excerpts by registered target."""
    if row['status'] != 'ok':
        return {}
    try:
        data = json.loads(row['output'])
    except ValueError:
        return {}
    if type(data) != dict:
        return {}
    if row['name'] == 'read_file':
        name = data['path'].removeprefix('./')
        content = data['content']
        if name in task['targets'] and content.strip():
            return {name:(content,)}
    if row['name'] == 'bash':
        return _grep_source(row.get('args',{}), data.get('stdout',''), task['targets'])
    return {}


class Trial:
    def __init__(self, root, slot, meter, persist):
        task,self.arm = slot.split('-')
        self.task = grade61.case(task)
        self.root, self.meter, self.persist = root,meter,persist
        self.view = locate.View(self.arm,grants=runner.GRANTS)
        self.votes, self.turns, self.rows, self.pending = [],[],[],{}
        self.evidence, self.watch, self.limit = {}, None, False
        self.start = time.monotonic()
        self.programs = None

    def elapsed(self):
        return int((time.monotonic()-self.start)*1000)

    def flush(self):
        if self.watch is not None:
            monitor,self.watch = self.watch,None
            monitor.finish()

    def approve(self, item):
        require(item['model'] == self.turns[-1]['model'] and not self.limit, 'mismatched action')
        q, name, args = item['request'],item['name'],item['args']
        allowed, check = policy(item,self.task)
        stamp = version(self.root)
        target = args.get('path','').removeprefix('./')
        basis = []
        if allowed and name == 'apply_edits':
            # Only evidence from an earlier decision can support the edit.
            for (seen, path), (excerpts, content_hash) in self.evidence.items():
                if (path == target and digest((self.root/path).read_bytes()) == content_hash
                        and all(edit['old_text'] and any(edit['old_text'] in part for part in excerpts)
                                for edit in args['edits'])):
                    basis.append(seen)
        vote = dict(request=q,model=item['model'],action=item['action'],name=name,check=check,
                    allowed=allowed,before=stamp,signature=token([name,args]))
        event = dict(kind='review',vote=vote,at=self.elapsed(),basis=basis,
                     target=self.task['targets'].index(target) if target in self.task['targets'] else None)
        self.persist(event)
        require(stamp == version(self.root) and self.elapsed() < 1800000,'changed before approval')
        self.votes.append(vote)
        self.pending[q] = stamp
        self.rows.append(event)
        if allowed and name == 'bash':
            self.watch = Watch(self.root)
        return allowed

    def infer(self, body):
        inventory = tree(self.root)
        stamp = token(inventory)
        batch = variants.observations(body)
        shown = self.view.request(body, revision=stamp, before=self.pending, files=inventory)
        self.pending.clear()
        raw, event = runner._wire(body,shown,self.arm)
        note = runner.envelope(shown).get(runner.FIELDS[self.arm])
        paths = []
        if note:
            paths = ([entry['path'] for entry in note['possible_imports']] if self.arm == 'C52'
                     else [note['path'].removeprefix('./')])
        targets = self.task['targets']
        visible = []
        for row in batch:
            evidence = source(row,self.task)
            for path, excerpts in evidence.items():
                if path in inventory:
                    self.evidence[row['request'],path] = (excerpts, inventory[path][1])
            visible.append(dict(model=row['model_request'],request=row['request'],name=row['name'],
                                status=row['status'],arguments=token([row['name'],row['args']]),
                                targets=[targets.index(k) for k in evidence],
                                output=digest(row['output'].encode())))
        event.update(model=batch[-1]['request']+1 if batch else 1,version=stamp,
                     visible=visible,at=self.elapsed(),tools=runner.tools(shown),
                     targets=[targets.index(k) for k in paths if k in targets],
                     linked=note['request'] if note else None)
        try:
            response = self.meter.exchange(raw,len(self.turns))
        except meter61.Capacity:
            self.limit = True
            if len(self.meter.events) == 2*len(self.turns):
                self.last = visible
                return None
            response = None
        self.turns.append(event)
        return response

    def run(self, image):
        name = 'pilot-'+uuid.uuid4().hex
        args = container(self.root,name)+['-i',image,'/usr/local/bin/python3','-IBS','/worker/delivery/bridge.py']
        child = subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        closed = None
        try:
            while closed is None:
                frame = child.stdout.readline(1<<23)
                require(frame.endswith(b'\n'),'incomplete worker frame')
                kind,item = json.loads(frame)
                self.flush()
                require(self.elapsed() < 1800000,'trial time limit')
                if kind == 'open':
                    require(self.programs is None and all(item[k] for k in ('git','grep','bash','python3')),
                            'incomplete solver')
                    self.programs = item
                    result = variants.command('/build/decision_peer','/src',self.task['task'],'M',
                                              grants=runner.GRANTS)
                elif kind == 'review':
                    result = self.approve(item)
                elif kind == 'model':
                    result = self.infer(item)
                else:
                    require(kind == 'closed','bad worker frame')
                    closed,result = item,None
                child.stdin.write(encoded(result)+b'\n')
                child.stdin.flush()
            require(child.wait(timeout=15)==0,'worker failure')
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            child.stdin.close()
            child.stdout.close()
            remove(name)
            self.flush()
        final = version(self.root)
        actions = receipts.actions(closed['diagnostic'],self.votes,final)
        require(self.programs and self.turns and all(a['status'] in ('ok','denied','error')
                for a in actions),'incomplete operation')
        return dict(turns=self.turns,reviews=self.rows,actions=actions,last=getattr(self,'last',[]),
                    elapsed=self.elapsed(),exit=closed['exit'],error=bool(closed['error']),
                    limit=self.limit,final=final,programs=self.programs)


def expire(*_):
    raise TimeoutError('trial expired')


def supervise(root, slot, image, meter, persist):
    signal.signal(signal.SIGALRM,expire)
    signal.alarm(1800)
    try:
        return Trial(root,slot,meter,persist).run(image)
    finally:
        signal.alarm(0)
