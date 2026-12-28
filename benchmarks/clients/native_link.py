"""One authenticated diagnostic conversation. No runner-side approval or billing authority."""
import base64
from queue import Empty
import time

import guest
import linked_host
import native_frames as frames
from native_frames import check

# Attachment, build, trial and one independent grade. Four-second idle polls.
SECONDS = 300+600+10800+1800
# Private tasks require attachment before image preparation. The client
# still has the same three-hour clock measured inside the new guest.
PREPARE = 1300
FLIGHTS = SECONDS//4 + frames.MAX_RECORDS + 8
PROBE = b'synthetic-segment-check-v1'


def synthetic_flight():
    return bytes(range(256))*1024


class Study(linked_host.Delivery):
    """One disposable runner. No console text is forwarded to the endpoint.

    launch(transcript) checks the actual boot, project and client measurements
    and returns only the current task and public launch inputs. The owner
    validates teardown and the independent grade before calling complete.
    """
    codec = frames
    seconds = SECONDS
    flights = FLIGHTS
    flag = '--native-study'

    def __init__(self, folder, run, pin, launch, *, slot=None):
        super().__init__(folder, run, pin)
        self.slot, self.assignment = slot, None
        if slot is not None:
            self.seconds += PREPARE
            self.flights += PREPARE//4
        self.launch = launch
        self.marks = set()
        self.ready = self.closed = self.probed = False

    def process(self, args, env):
        # The private link already delivered a task but no open permission.
        # The public D link is attached only after boot measurement.
        check(args[-1] == self.flag)
        if self.slot:
            check(self.thread.ident and self.started.is_set() and self.assignment and not self.failed.is_set())
            return self._worker(args, env)
        check(not self.thread.ident)
        measure = self.launch

        def attach(raw):
            self.launch = None
            verified = measure(raw)
            print('Study launch verified', flush=True)
            self._attach()
            return verified

        self.launch = attach
        return self._worker(args, env)

    def receive_assignment(self):
        """Attach before building a private disk. The same channel later checks the launch."""
        check(self.slot and not self.thread.ident)
        self._attach()
        check(self.assignment and not self.failed.is_set())
        return self.assignment

    def _wait(self):
        while not self.failed.is_set():
            try:
                return self.incoming.get(timeout=1)
            except Empty:
                continue
        raise ValueError('study interrupted')

    def handle(self, reply):
        check(not self.failed.is_set() and not self.finished)
        if not self.started.is_set():
            # One fixed transport-only preflight. No guest message, model,
            # action, vote or change to the trial clock.
            if reply == PROBE:
                check(not self.probed)
                self.probed = True
                return synthetic_flight()
            if self.slot is None:
                check(reply == b'begin')
            else:
                import heldout_link
                check(reply.startswith(b'begin '))
                self.assignment = heldout_link.assigned(reply[6:], self.slot)
            self.started.set()
        elif self.pending is None:
            check(reply == b'poll')
        elif self.pending in (b'start', b'grade'):
            check(reply == self.pending)
            self.incoming.put_nowait(reply)
            self.pending = None
        else:
            tag, kind = self.pending
            name, payload = reply.split(b' ', 1)
            check(name == tag)
            self.codec.answer(self.count+1, kind, payload)
            self.count += 1
            self.pending = None
            self.incoming.put_nowait(payload)
        try:
            raw = self.outgoing.get(timeout=4)
        except Empty:
            check(not self.failed.is_set())
            return b'wait'
        if not self.ready:
            check(raw.startswith(b'launch ') and 0 < len(raw)-7 <= 65536)
            self.pending, self.ready = b'start', True
        elif self.closed:
            check(raw.startswith(b'checked ') and 0 < len(raw)-8 <= 262144)
            self.finished = True
        elif raw == b'closed':
            check(self.count > 0)
            self.pending, self.closed = b'grade', True
        else:
            tag, frame = raw.split(b' ', 1)
            check(tag == self.codec.key(self.count+1))
            self.pending = (tag, self.codec.question(self.count+1, frame))
        return raw

    def _console(self, source, dest):
        transcript = bytearray()
        sent = 0
        while line := source.readline(guest.BODY_BYTES+80):
            check(line.endswith(b'\n') and not self.failed.is_set())
            if not line.startswith(b'EXCHANGE '):
                # Includes the frozen Git bundle encoded once for the collector.
                check(len(transcript)+len(line) <= 16*1048576)
                for marker, signals in (
                    ('source', (b'SOURCE mu-a',)), ('built', (b'BUILD mu-b',)),
                    ('disks', (b'JOINT_DISKS=verified',)), ('work', (b'WORKSPACE=ext4',)),
                    ('view', (b'MAPPED_VIEW',)), ('prepared', (b'NATIVE_READY',)),
                    ('end', (b'NATIVE_END ',)), ('collection', (b'NATIVE_COLLECTION ',)),
                    ('exit', (b'GUEST_EXIT=0',)), ('argument', (b'Invalid argument',)),
                    ('namespace', (b'workspace namespace failed',)), ('mapping', (b'workspace owner',)),
                    ('flags', (b'unexpected workspace mount',)), ('attach', (b'mount_setattr', b'move_mount')),
                    ('helper', (b'project helper failed',)), ('proxy', (b'invalid native shell exchange',)),
                    ('mount', (b'mounting', b'cannot mount', b'cannot remount')),
                    ('permission', (b'Permission denied', b'Operation not permitted')),
                    ('dependency', (b'ModuleNotFoundError', b'ImportError', b'No such file')),
                    ('deadline', (b'Timeout',)), ('failed', (b'Traceback', b'ValueError', b'OSError'))):
                    if any(s in line for s in signals):
                        self.marks.add(marker)
                for label in ('parent nnp caps groups group cwd exe hook shell argv exited event directory '
                              'model agent identity tool args read stage snapshot login before first pending empty '
                              'notready hookcmd init multiline large atverify atlive athandle atishook atpump atpost '
                              'atlocal atshell atenter atreceive atsend athook atvote atcheck atobservations '
                              'executed denied header suffix stripped reason contains mismatch longer shorter').split():
                    if line.strip() == b'CONTROL '+label.encode():
                        self.marks.add(label)
                if line.strip().startswith(b'SITE '):
                    site = line.strip()[5:]
                    if 2 <= len(site) <= 4 and site[:1] in b'bfshrp' and all(97 <= c <= 106 for c in site[1:]):
                        self.marks.add(site.decode())
                # Public, synthetic-only diagnostic. Map reviewed guest source locations to fixed labels.
                for file, prefix in (('codex_bridge', 'b'), ('codex_feedback', 'f'), ('codex_session', 's'),
                                     ('cli_process', 'p'), ('cli_http', 'h'), ('cli_stream', 'r'),
                                     ('codex_job', 'j'), ('cli_frames', 'c'), ('guest', 'g')):
                    key = b'File "/'+file.encode()+b'.py", line '
                    if key in line:
                        position = line.split(key, 1)[1].split(b',', 1)[0]
                        if position.isdigit() and len(position) <= 3:
                            self.marks.add(prefix+''.join(chr(97+n-48) for n in position))
                transcript += line
                continue
            tag, body = line[9:-1].removesuffix(b'\r').split(b' ', 1)
            check(tag == self.codec.key(sent+1))
            raw = base64.b64decode(body, validate=True)
            kind = self.codec.question(sent+1, raw)
            if sent == 0:
                self.outgoing.put_nowait(b'launch '+self.launch(bytes(transcript)))
                check(self._wait() == b'start')
            self.outgoing.put_nowait(tag+b' '+raw)
            payload = self._wait()
            self.codec.answer(sent+1, kind, payload)
            guest.write_reply(dest, tag, payload, linked_host.sha(payload))
            sent += 1
        check(sent > 0 and sent == self.count)
        return bytes(transcript)

    def grade(self):
        """Signal EOF only after independent inspection of process exit and teardown."""
        check(self.ready and not self.closed and not self.failed.is_set())
        self.outgoing.put_nowait(b'closed')
        check(self._wait() == b'grade')

    def complete(self, raw):
        check(self.closed and not self.failed.is_set() and 0 < len(raw) <= 262144)
        self.outgoing.put_nowait(b'checked '+raw)
        self.thread.join(40)
        check(self.finished and self.proof and not self.failed.is_set())
        # The private result may never be logged or archived in the public repository.
        return self.proof


class CliStudy(Study):
    """The trusted caller selects the console before the first guest message."""
    flag = '--cli-study'

    def __init__(self, folder, run, pin, launch, *, slot=None):
        import cli_frames
        check(slot in (None, 'T1', 'T2', 'T3'))
        super().__init__(folder, run, pin, launch, slot=slot)
        self.codec = cli_frames
        self.flights += cli_frames.MAX_RECORDS - frames.MAX_RECORDS


def conversation(channel, admit, *, assignment=None):
    """Use one authenticated channel. admit(launch) returns one native supervisor callback.

    The callback takes a request/reply function and must verify the pipe
    outcome. Return the encrypted peer's private report to the caller, who
    owns independent validation, evidence writing and journal closure.
    """
    opening = b'begin'
    end = time.monotonic()+SECONDS
    if assignment is not None:
        import heldout_link
        heldout_link.grader.validate(assignment)
        raw = heldout_link.encode(assignment)
        check(len(raw) <= 16384)
        opening += b' '+raw
        end += PREPARE

    def request(outgoing):
        while time.monotonic() < end:
            reply = channel.exchange(outgoing)
            if reply != b'wait':
                return reply
            outgoing = b'poll'
        raise TimeoutError('study expired')

    launch = request(opening)
    check(launch.startswith(b'launch ') and 0 < len(launch)-7 <= 65536)
    counts = admit(launch[7:])(request)
    checked = request(b'grade')
    check(checked.startswith(b'checked ') and 0 < len(checked)-8 <= 262144)
    return counts, checked[8:], channel.close()
