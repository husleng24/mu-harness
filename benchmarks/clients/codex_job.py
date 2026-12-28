"""One registered Codex CLI under the disposable guest supervisor."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path

import cli_frames
import codex_bridge
import codex_patch
import codex_session
import guest


def command(home, url, task, definition):
    handler = dict(type='command', command=codex_bridge.HOOK, timeout=600)
    events = {phase: [dict(matcher='^(Bash|apply_patch)$', hooks=[handler])] for phase in ('PreToolUse', 'PostToolUse')}
    guest.check(json.loads(definition, object_pairs_hook=cli_frames._unique) == dict(hooks=events)
                and type(task) is bytes and 0 < len(task) <= 16384 and b'\0' not in task, 'unrecognized Codex setup')
    env, argv, preset, version = guest.command_for('codex', 70, home, url)
    guest.check(version == 'codex-cli 0.180.0' and argv[-4:] == ['--sandbox', 'read-only', '--', guest.PROMPT],
                'Codex entry differs')
    argv[-3:] = ['workspace-write', '--', task.decode()]
    # A complete metered reply may arrive later than the 15 s local fixture.
    # Never retry a request. The single study deadline remains authoritative.
    path = home/'config.toml'
    config = path.read_text()
    marker = 'stream_idle_timeout_ms = 15000\n'
    guest.check(config.count(marker) == 1, 'unexpected Codex time limit')
    config = config.replace(marker, 'stream_idle_timeout_ms = 10800000\n')
    # The guest only starts shells for an individually approved action.
    # Codex's automatic login-shell snapshot has no corresponding tool call.
    section = '[features]\n'
    guest.check(config.count(section) == 1 and 'shell_snapshot' not in config, 'unexpected Codex features')
    config = config.replace(section, section+'shell_snapshot = false\n')
    path.write_text(config)
    recipe = dict(preset=preset, argv=argv[:-1], version=version, hooks=events, uid=guest.CLIENTS['codex'],
                  cwd='/src', config=config.replace(url, 'http://127.0.0.1:PORT'))
    return env, argv, hashlib.sha256(guest.compact(recipe).encode()).hexdigest()


@contextmanager
def setup(home, url, task, revision, deadline, tokens):
    guest.check(tokens == 393216, 'unregistered output limit')
    hooks = Path('/etc/codex/hooks.json')
    info = hooks.lstat()
    guest.check(info.st_uid == 0 and info.st_mode == 0o100444 and info.st_size <= 1024, 'unapproved hooks')
    project = codex_patch.Project(revision)
    env, argv, config = command(home, url, task, hooks.read_bytes())
    with codex_bridge.listener() as server:
        def run(console, service, proc, exit_fd):
            session = codex_session.Codex(console, project)
            try:
                codex_bridge.pump(exit_fd, service, server, session, proc.pid)
            except Exception as error:
                trace = error.__traceback__
                while trace:
                    name = trace.tb_frame.f_code.co_name
                    if name in ('_verify', '_live', 'handle', 'is_hook', 'pump', 'post', '_local', 'shell',
                                '_enter', 'receive', 'send', 'hook', 'vote', 'check', 'observations', '_check'):
                        print('CONTROL at'+name.replace('_',''), flush=True)
                    trace = trace.tb_next
                trace = error.__traceback__
                while trace:
                    for name, prefix in (('codex_bridge', 'b'), ('codex_feedback', 'f'), ('codex_session', 's'),
                                         ('cli_http', 'h'), ('cli_stream', 'r'), ('native_project', 'p')):
                        if trace.tb_frame.f_code.co_filename.endswith('/'+name+'.py') and trace.tb_lineno < 1000:
                            print('SITE '+prefix+''.join(chr(97+int(c)) for c in str(trace.tb_lineno)), flush=True)
                    trace = trace.tb_next
                raise
            return session
        yield env, argv, config, (), run


FIELDS = ('turn', 'callback_sha256', 'name', 'mode', 'order', 'post_sha256',
          'before_sha256', 'after_sha256', 'status', 'bytes', 'output_sha256')


def terminal(session, count, rc, blocked, limit):
    guest.check(session.ready and not session.pending and session.patch is None
                and 0 < session.turn == count <= limit <= 70 and rc in (0, 1)
                and (not blocked or (count == limit and rc != 0))
                and (rc != 0 or not session.completed), 'incomplete Codex exit')
    actions = [[record.get(field) for field in FIELDS] for record in session.actions]
    denied = sum(r['mode'] == 'deny' for r in session.actions)
    return dict(counts=[count, len(actions)-denied, denied], returncode=rc, blocked=blocked,
                unobserved=len(session.completed), actions=actions)
